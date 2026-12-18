"""Shared committee orchestration service with locking, checkpoints, reuse, and partial-report fallback."""

from __future__ import annotations

import hashlib
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Callable, Optional

from committee.config import AppSettings, sanitize_secrets
from committee.graph import build_symbol_graph, evaluate_symbol_with_graph
from committee.indicators import compute_indicators
from committee.llm_router import (
    LLMRouter,
    StructuredLLMClient,
    GeminiClientFactory,
    SingleClientFactory,
)
from committee.market_data import MarketDataProvider, YFinanceMarketDataProvider
from committee.persistence import PersistenceStore
from committee.reporting import write_report_files
from committee.schemas import (
    AgentStatus,
    CommitteeReport,
    MarketDataPacket,
    PortfolioConfig,
    ResolvedSymbol,
    StockUniverseConfig,
    SymbolReport,
    Verdict,
)
from committee.universe import load_portfolio_config, load_universe_config, resolve_universe


def _is_resumable_checkpoint(report: SymbolReport) -> bool:
    """Keep only checkpoints that are safe to reuse after an interruption.

    Non-NO_DECISION results are always reusable. NO_DECISION is reusable when no LLM
    agent was attempted (no market data) or when every agent finished (deterministic
    guard), but is discarded when an agent failed (e.g. billing exhaustion) so the
    symbol is re-evaluated once the provider recovers.
    """
    if report.verdict != Verdict.NO_DECISION:
        return True
    if not report.provenance:
        return True  # no LLM work attempted (e.g. no market data)
    return not any(p.status == AgentStatus.FAILED for p in report.provenance)


class CommitteeService:
    """Executes scheduled, catch-up, bootstrap, or CLI committee runs safely."""

    def __init__(
        self,
        settings: AppSettings,
        store: Optional[PersistenceStore] = None,
        market_provider: Optional[MarketDataProvider] = None,
        llm_client: Optional[StructuredLLMClient] = None,
        client_factory: Optional[GeminiClientFactory] = None,
        now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.settings = settings
        self.store = store or PersistenceStore(settings.resolved_db_path())
        self.market_provider = market_provider or YFinanceMarketDataProvider()
        self.llm_client = llm_client
        self.client_factory = client_factory
        self._now = now_fn
        self._run_lock = threading.Lock()
        self._active_run_id: Optional[str] = None

    def is_running(self) -> bool:
        return self._active_run_id is not None

    def _compute_config_hash(self, portfolio: PortfolioConfig, universe: StockUniverseConfig) -> str:
        payload = portfolio.model_dump_json() + "|" + universe.model_dump_json()
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def run_committee(
        self,
        trigger_type: str = "SCHEDULED",
        slot_id: Optional[str] = None,
        allow_reuse: bool = True,
        resume_run_id: Optional[str] = None,
    ) -> CommitteeReport:
        """Execute a full or resumed committee run under a single-run execution lock."""
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("A committee analysis run is already in progress.")

        now_iso = self._now().isoformat()
        run_id = resume_run_id or f"run-{self._now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        self._active_run_id = run_id

        try:
            portfolio = load_portfolio_config(self.settings.resolved_portfolio_path())
            universe = load_universe_config(self.settings.resolved_universe_path())
            config_hash = self._compute_config_hash(portfolio, universe)

            if slot_id and not self.store.claim_slot(slot_id, run_id, now_iso):
                raise RuntimeError(f"Schedule slot {slot_id} was already claimed or completed.")

            resolved_list, coverage = resolve_universe(portfolio, universe)
            self.store.create_run(
                run_id=run_id,
                slot_id=slot_id,
                trigger_type=trigger_type,
                started_at=now_iso,
                config_hash=config_hash,
                total_symbols=len(resolved_list),
            )

            # Check for existing checkpoints if resuming (explicit or interrupted run with same config)
            effective_resume_id = resume_run_id
            if effective_resume_id is None:
                prev_interrupted = self.store.get_resumable_run(config_hash)
                if prev_interrupted:
                    effective_resume_id = prev_interrupted["run_id"]
            checkpoints = self.store.load_checkpoints(effective_resume_id) if effective_resume_id else {}
            checkpoints = {
                symbol: report
                for symbol, report in checkpoints.items()
                if _is_resumable_checkpoint(report)
            }

            # Step 1: Fetch market data for all resolved symbols with bounded concurrency
            packets: dict[str, MarketDataPacket] = {}
            to_fetch = [item for item in resolved_list if item.symbol not in checkpoints]
            if to_fetch:
                with ThreadPoolExecutor(max_workers=min(6, max(1, len(to_fetch)))) as fetch_pool:
                    fetch_futures = {
                        fetch_pool.submit(
                            self.market_provider.fetch_daily_history,
                            item,
                            portfolio.analysis_settings.history_period,
                        ): item.symbol
                        for item in to_fetch
                    }
                    for fut in as_completed(fetch_futures):
                        sym = fetch_futures[fut]
                        packets[sym] = fut.result()

            valid_sessions = [
                p.session_date for p in packets.values() if p.valid and p.session_date
            ]
            latest_session_date = max(valid_sessions) if valid_sessions else None

            # Step 2: Check no-new-session reuse
            if allow_reuse and not checkpoints and latest_session_date:
                latest_prev = self.store.get_latest_successful_report()
                if latest_prev is not None:
                    prev_report, prev_hash = latest_prev
                    if (
                        prev_report.market_session_date == latest_session_date
                        and prev_hash == config_hash
                    ):
                        reused_id = f"rep-{self._now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
                        reused_report = prev_report.model_copy(
                            update={
                                "report_id": reused_id,
                                "run_id": run_id,
                                "slot_id": slot_id,
                                "generated_at": self._now().isoformat(),
                                "is_reused_session": True,
                                "reused_from_report_id": prev_report.report_id,
                                "planned_llm_calls": 0,
                                "actual_llm_calls": 0,
                                "warnings": list(
                                    dict.fromkeys(
                                        prev_report.warnings
                                        + [
                                            f"No newer market session than {latest_session_date} and configuration unchanged; reused previous results without duplicate LLM calls."
                                        ]
                                    )
                                ),
                            }
                        )
                        j_p, m_p, h_p = write_report_files(reused_report, self.settings.resolved_reports_dir())
                        self.store.save_report(reused_report, config_hash, j_p, m_p, h_p)
                        self.store.finish_run(
                            run_id=run_id,
                            status="REUSED",
                            finished_at=self._now().isoformat(),
                            market_session_date=latest_session_date,
                            planned_llm_calls=0,
                            actual_llm_calls=0,
                            completed_symbols=len(reused_report.symbols),
                            report_id=reused_id,
                        )
                        self.store.update_slot_status(slot_id, "REUSED", run_id, self._now().isoformat())
                        return reused_report

            # Step 3: Evaluate valid symbols via LangGraph committee, keep no-data symbols visible
            if self.client_factory is not None:
                router = LLMRouter(self.settings, client_factory=self.client_factory)
            elif self.llm_client is not None:
                router = LLMRouter(self.settings, client_factory=SingleClientFactory(self.llm_client))
            else:
                router = LLMRouter(self.settings)
            compiled_graph = build_symbol_graph(router)

            symbol_reports: dict[str, SymbolReport] = dict(checkpoints)
            valid_items: list[tuple[ResolvedSymbol, MarketDataPacket]] = []
            no_data_symbols: list[str] = []

            for item in resolved_list:
                if item.symbol in symbol_reports:
                    continue
                pkt = packets[item.symbol]
                if not pkt.valid:
                    no_data_symbols.append(item.symbol)
                    sr = SymbolReport(
                        symbol=item.symbol,
                        exchange=item.exchange,
                        ticker=item.ticker,
                        asset_class=item.asset_class,
                        sector=item.sector,
                        groups=item.groups,
                        group_names=item.group_names,
                        is_holding=item.is_holding,
                        holding_quantity=item.holding.quantity if item.holding else None,
                        holding_buy_price=item.holding.buy_price if item.holding else None,
                        verdict=Verdict.NO_DECISION,
                        daily_outlook="No valid market data available; LLM committee skipped.",
                        market_data_meta={
                            "source": pkt.source,
                            "freshness_status": pkt.freshness_status,
                            "is_delayed_or_eod": True,
                            "fetched_at": pkt.fetched_at,
                        },
                        warnings=pkt.data_warnings,
                        errors=[pkt.error] if pkt.error else ["No market data available."],
                    )
                    symbol_reports[item.symbol] = sr
                    self.store.save_checkpoint(run_id, sr, self._now().isoformat())
                else:
                    valid_items.append((item, pkt))

            planned_llm_calls = len(valid_items) * 4
            self.store.update_run_progress(
                run_id,
                completed_symbols=len(symbol_reports),
                planned_llm_calls=planned_llm_calls,
            )

            def _process_valid(pair: tuple[ResolvedSymbol, MarketDataPacket]) -> SymbolReport:
                res, pkt = pair
                indicators, chart_series = compute_indicators(
                    pkt, recent_sessions=portfolio.analysis_settings.recent_analysis_sessions
                )
                return evaluate_symbol_with_graph(
                    compiled_graph, res, portfolio, pkt, indicators, chart_series
                )

            actual_llm_calls = 0
            completed_count = len(symbol_reports)

            with ThreadPoolExecutor(max_workers=self.settings.llm_concurrency) as pool:
                future_map = {pool.submit(_process_valid, pair): pair[0] for pair in valid_items}
                for fut in as_completed(future_map):
                    res = future_map[fut]
                    try:
                        sr = fut.result()
                    except Exception as exc:
                        sr = SymbolReport(
                            symbol=res.symbol,
                            exchange=res.exchange,
                            ticker=res.ticker,
                            asset_class=res.asset_class,
                            sector=res.sector,
                            groups=res.groups,
                            group_names=res.group_names,
                            is_holding=res.is_holding,
                            verdict=Verdict.NO_DECISION,
                            daily_outlook="Evaluation failed with an unexpected error.",
                            errors=[sanitize_secrets(str(exc), self.settings)],
                        )
                    symbol_reports[res.symbol] = sr
                    actual_llm_calls += sum(
                        1 for p in sr.provenance if p.status != AgentStatus.SKIPPED and p.attempt_count > 0
                    )
                    completed_count += 1
                    self.store.save_checkpoint(run_id, sr, self._now().isoformat())
                    self.store.update_run_progress(
                        run_id,
                        completed_symbols=completed_count,
                        actual_llm_calls=actual_llm_calls,
                    )

            ordered_reports = [symbol_reports[item.symbol] for item in resolved_list]
            analyzed_count = sum(1 for r in ordered_reports if r.verdict != Verdict.NO_DECISION)
            no_data_count = len(no_data_symbols)
            failed_eval_count = sum(
                1 for r in ordered_reports if r.verdict == Verdict.NO_DECISION and r.symbol not in no_data_symbols
            )

            coverage.analyzed_count = analyzed_count
            coverage.no_data_count = no_data_count
            coverage.no_data_symbols = no_data_symbols

            verdict_dist: dict[str, int] = {}
            for r in ordered_reports:
                verdict_dist[r.verdict.value] = verdict_dist.get(r.verdict.value, 0) + 1

            is_partial = (no_data_count > 0 or failed_eval_count > 0) and analyzed_count > 0
            if analyzed_count == 0 and len(ordered_reports) > 0:
                status = "FAILED"
            elif is_partial:
                status = "PARTIAL"
            else:
                status = "SUCCESS"

            report_warnings: list[str] = []
            if no_data_count > 0:
                report_warnings.append(
                    f"{no_data_count} symbol(s) had no valid market data and were not sent to LLMs."
                )
            if failed_eval_count > 0:
                report_warnings.append(
                    f"{failed_eval_count} symbol(s) resulted in NO_DECISION due to agent or provider failures."
                )

            report_id = f"rep-{self._now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
            report = CommitteeReport(
                report_id=report_id,
                run_id=run_id,
                slot_id=slot_id,
                generated_at=self._now().isoformat(),
                market_session_date=latest_session_date,
                status=status,
                is_partial=is_partial,
                is_reused_session=False,
                portfolio_summary={
                    "total_liquid_bank_balance": portfolio.user_finances.total_liquid_bank_balance,
                    "free_cash_for_trading": portfolio.user_finances.free_cash_for_trading,
                    "risk_tolerance_per_trade_pct": portfolio.user_finances.risk_tolerance_per_trade_pct,
                    "holdings_count": len(portfolio.current_holdings),
                },
                coverage=coverage,
                verdict_distribution=verdict_dist,
                planned_llm_calls=planned_llm_calls,
                actual_llm_calls=actual_llm_calls,
                symbols=ordered_reports,
                warnings=report_warnings,
            )

            j_p, m_p, h_p = write_report_files(report, self.settings.resolved_reports_dir())
            self.store.save_report(report, config_hash, j_p, m_p, h_p)
            self.store.finish_run(
                run_id=run_id,
                status=status,
                finished_at=self._now().isoformat(),
                market_session_date=latest_session_date,
                planned_llm_calls=planned_llm_calls,
                actual_llm_calls=actual_llm_calls,
                completed_symbols=len(ordered_reports),
                report_id=report_id,
            )
            self.store.update_slot_status(slot_id, status, run_id, self._now().isoformat())
            return report

        except Exception as exc:
            err = sanitize_secrets(str(exc), self.settings)
            self.store.finish_run(
                run_id=run_id,
                status="FAILED",
                finished_at=self._now().isoformat(),
                error_message=err,
            )
            self.store.update_slot_status(slot_id, "FAILED", run_id, self._now().isoformat())
            raise
        finally:
            self._active_run_id = None
            self._run_lock.release()
