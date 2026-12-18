"""Tests for scheduler, catch-up, bootstrap, reuse, checkpoints, and read-only FastAPI endpoints."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from api.app import create_app
from committee.config import AppSettings
from committee.persistence import PersistenceStore
from committee.scheduler import SchedulerManager
from committee.schemas import (
    AgentProvenance,
    AgentStatus,
    AssetClass,
    Exchange,
    MarketDataPacket,
    ProviderName,
    StockUniverseConfig,
    SymbolReport,
    Verdict,
)
from committee.service import CommitteeService
from committee.universe import load_portfolio_config, load_universe_config
from tests.conftest import MockMarketDataProvider, MockStructuredLLMClient


def _write_small_universe(path: Path) -> None:
    universe = StockUniverseConfig(
        groups=[],
        individual_symbols=[
            {"symbol": "LT", "exchange": "NSE", "sector": "Engineering"},  # type: ignore[list-item]
            {"symbol": "RUBICON", "exchange": "NSE", "sector": "Pharmaceuticals"},  # type: ignore[list-item]
        ],
    )
    path.write_text(universe.model_dump_json(indent=2), encoding="utf-8")


def test_service_skips_llm_for_no_data_reuses_session_and_resumes(tmp_env: AppSettings) -> None:
    _write_small_universe(tmp_env.resolved_universe_path())
    no_data_pkt = MarketDataPacket(
        symbol="RUBICON",
        exchange=Exchange.NSE,
        ticker="RUBICON.NS",
        fetched_at="2026-12-18T03:00:00Z",
        freshness_status="NO_DATA",
        valid=False,
        error="Empty market data response from provider.",
    )
    market = MockMarketDataProvider(packets_by_symbol={"RUBICON": no_data_pkt})
    llm = MockStructuredLLMClient()
    store = PersistenceStore(tmp_env.resolved_db_path())
    svc = CommitteeService(tmp_env, store=store, market_provider=market, llm_client=llm)

    report1 = svc.run_committee(trigger_type="BOOTSTRAP", slot_id="2026-12-18@08:30")
    assert report1.status == "PARTIAL"
    assert report1.coverage.no_data_count == 1
    assert "RUBICON" in report1.coverage.no_data_symbols
    # 2 valid symbols (TCS holding + LT) * 4 calls = 8 calls; RUBICON skipped
    assert report1.planned_llm_calls == 8
    assert report1.actual_llm_calls == 8
    assert len(llm.calls) == 8

    # Re-running with same session and unchanged config reuses results without LLM calls
    report2 = svc.run_committee(trigger_type="CLI", allow_reuse=True)
    assert report2.is_reused_session is True
    assert report2.reused_from_report_id == report1.report_id
    assert len(llm.calls) == 8


def test_scheduler_bootstrap_catchup_dedup_and_shutdown(tmp_env: AppSettings) -> None:
    _write_small_universe(tmp_env.resolved_universe_path())
    market = MockMarketDataProvider()
    llm = MockStructuredLLMClient()
    store = PersistenceStore(tmp_env.resolved_db_path())
    ist = ZoneInfo("Asia/Kolkata")

    # 1. First startup with no reports triggers BOOTSTRAP
    sched = SchedulerManager(
        tmp_env,
        CommitteeService(tmp_env, store=store, market_provider=market, llm_client=llm),
        now_fn=lambda: datetime(2026, 12, 18, 9, 0, tzinfo=ist),
    )
    trigger1 = sched.evaluate_startup_triggers(async_run=False)
    assert trigger1 == "BOOTSTRAP"
    assert store.has_any_successful_report()
    assert store.has_slot("2026-12-18@08:30")

    # 2. Same day startup after 08:30 does NOT duplicate slot
    trigger2 = sched.evaluate_startup_triggers(async_run=False)
    assert trigger2 is None

    # 3. Next day after 08:30 triggers CATCH_UP once
    sched_next = SchedulerManager(
        tmp_env,
        CommitteeService(tmp_env, store=store, market_provider=market, llm_client=llm),
        now_fn=lambda: datetime(2026, 12, 19, 9, 15, tzinfo=ist),
    )
    trigger3 = sched_next.evaluate_startup_triggers(async_run=False)
    assert trigger3 == "CATCH_UP"
    assert store.has_slot("2026-12-19@08:30")

    sched_next.start(run_startup_checks=False)
    assert sched_next.get_status()["scheduler_running"] is True
    sched_next.shutdown()
    assert sched_next.get_status()["scheduler_running"] is False


def test_scheduler_recovers_stale_running_run_on_restart(tmp_env: AppSettings) -> None:
    _write_small_universe(tmp_env.resolved_universe_path())
    store = PersistenceStore(tmp_env.resolved_db_path())
    ist = ZoneInfo("Asia/Kolkata")
    slot = "bootstrap-2026-12-18"
    store.claim_slot(slot, "run-stale-1", "2026-12-18T08:00:00+05:30")
    store.create_run("run-stale-1", slot, "BOOTSTRAP", "2026-12-18T08:00:00+05:30", "hash", 2)

    recovered = store.recover_interrupted_runs("2026-12-18T08:05:00+05:30")
    assert recovered == 1
    assert store.has_slot(slot) is False
    latest_run = store.get_latest_run()
    assert latest_run is not None
    assert latest_run["status"] == "FAILED"


def test_resume_skips_failed_run_that_already_produced_a_report(tmp_env: AppSettings) -> None:
    """A FAILED run that saved a report must not be re-used for checkpoint resume."""
    _write_small_universe(tmp_env.resolved_universe_path())
    store = PersistenceStore(tmp_env.resolved_db_path())
    market = MockMarketDataProvider()
    llm = MockStructuredLLMClient()
    svc = CommitteeService(tmp_env, store=store, market_provider=market, llm_client=llm)

    report = svc.run_committee(trigger_type="CLI")
    assert report.status == "SUCCESS"
    config_hash = svc._compute_config_hash(
        load_portfolio_config(tmp_env.resolved_portfolio_path()),
        load_universe_config(tmp_env.resolved_universe_path()),
    )

    # Simulate a later FAILED run that nonetheless stored a report (e.g. partial
    # provider outage after some symbols completed) and has checkpoints.
    store.create_run("run-failed-with-report", None, "SCHEDULED", "2026-12-19T03:00:00Z", config_hash, 2)
    for sym in ("TCS", "LT"):
        store.save_checkpoint("run-failed-with-report", report.symbols[0], "2026-12-19T03:00:00Z")
        store.save_checkpoint("run-failed-with-report", report.symbols[1], "2026-12-19T03:00:00Z")
    store.finish_run("run-failed-with-report", "FAILED", "2026-12-19T03:05:00Z", report_id=report.report_id)

    resumable = store.get_resumable_run(config_hash)
    assert resumable is None


def test_resume_drops_provider_failure_no_decision_checkpoints(tmp_env: AppSettings) -> None:
    """NO_DECISION checkpoints caused by agent failures must not block re-evaluation."""
    _write_small_universe(tmp_env.resolved_universe_path())
    store = PersistenceStore(tmp_env.resolved_db_path())
    config_hash = CommitteeService(tmp_env)._compute_config_hash(
        load_portfolio_config(tmp_env.resolved_portfolio_path()),
        load_universe_config(tmp_env.resolved_universe_path()),
    )

    def _failed_checkpoint(symbol: str) -> SymbolReport:
        return SymbolReport(
            symbol=symbol,
            exchange=Exchange.NSE,
            ticker=f"{symbol}.NS",
            asset_class=AssetClass.EQUITY,
            verdict=Verdict.NO_DECISION,
            daily_outlook="No analytical outlook available due to incomplete committee evaluation.",
            provenance=[
                AgentProvenance(
                    agent_name="Gain",
                    role_title="The Hunter",
                    provider=ProviderName.GEMINI,
                    credential_profile="Strategy",
                    model="gemini-2.0-flash",
                    status=AgentStatus.FAILED,
                    attempt_count=1,
                    error="Error code: 429 - You have no credits remaining.",
                )
            ],
        )

    # Simulate an interrupted run that only has provider-failure NO_DECISION checkpoints.
    store.create_run("run-interrupted-broken", None, "BOOTSTRAP", "2026-12-19T03:00:00Z", config_hash, 2)
    store.save_checkpoint("run-interrupted-broken", _failed_checkpoint("TCS"), "2026-12-19T03:01:00Z")
    store.save_checkpoint("run-interrupted-broken", _failed_checkpoint("LT"), "2026-12-19T03:01:00Z")
    store.finish_run("run-interrupted-broken", "FAILED", "2026-12-19T03:02:00Z")

    good = MockStructuredLLMClient()
    svc = CommitteeService(tmp_env, store=store, market_provider=MockMarketDataProvider(), llm_client=good)
    report = svc.run_committee(trigger_type="CLI")
    assert report.status == "SUCCESS"
    assert all(s.verdict != Verdict.NO_DECISION for s in report.symbols)
    # The two provider-failure checkpoints were dropped and every symbol re-evaluated
    # (4 calls per symbol), i.e. no checkpoint reuse at all.
    assert len(good.calls) == 4 * len(report.symbols)
    for sym in report.symbols:
        assert sum(1 for c in good.calls if f'"symbol": "{sym.symbol}"' in c[3]) == 4


def test_reports_latest_any_returns_failed_report_for_diagnostics(tmp_env: AppSettings) -> None:
    _write_small_universe(tmp_env.resolved_universe_path())
    store = PersistenceStore(tmp_env.resolved_db_path())
    svc = CommitteeService(tmp_env, store=store, market_provider=MockMarketDataProvider(), llm_client=MockStructuredLLMClient())
    svc.run_committee(trigger_type="CLI")

    app = create_app(settings=tmp_env, service=svc, enable_scheduler=False)
    client = TestClient(app)
    # Latest successful endpoint still works
    assert client.get("/api/reports/latest").status_code == 200
    # Any-status endpoint exposes the newest report
    res = client.get("/api/reports/latest-any")
    assert res.status_code == 200
    assert res.json()["report_id"] == client.get("/api/reports/latest").json()["report_id"]


def test_readonly_api_never_triggers_external_calls_and_blocks_mutations(tmp_env: AppSettings) -> None:
    _write_small_universe(tmp_env.resolved_universe_path())
    market = MockMarketDataProvider()
    llm = MockStructuredLLMClient()
    store = PersistenceStore(tmp_env.resolved_db_path())
    svc = CommitteeService(tmp_env, store=store, market_provider=market, llm_client=llm)
    report = svc.run_committee(trigger_type="CLI")

    calls_before_api = (len(market.calls), len(llm.calls))

    app = create_app(settings=tmp_env, service=svc, enable_scheduler=False)
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/scheduler").status_code == 200
    assert client.get("/api/runs/current").status_code == 200
    assert client.get("/api/universe").status_code == 200
    assert client.get("/api/reports").status_code == 200
    assert client.get("/api/reports/latest").status_code == 200
    assert client.get(f"/api/reports/{report.report_id}").status_code == 200
    assert client.get(f"/api/reports/{report.report_id}/symbols/LT").status_code == 200

    chart_res = client.get(f"/api/reports/{report.report_id}/symbols/LT/chart?range=3M")
    assert chart_res.status_code == 200
    assert len(chart_res.json()["series"]) == 63

    md_res = client.get(f"/api/reports/{report.report_id}/export?format=markdown")
    assert md_res.status_code == 200
    assert "FinOrbit Daily Investment Outlook" in md_res.text

    html_res = client.get(f"/api/reports/{report.report_id}/export?format=html")
    assert html_res.status_code == 200
    assert "<html" in html_res.text

    # Public manual-run / portfolio-edit endpoints must NOT exist
    assert client.post("/api/runs").status_code in {404, 405}
    assert client.put("/api/portfolio").status_code in {404, 405}

    # Path traversal / invalid IDs rejected
    assert client.get("/api/reports/..%2F.env").status_code in {400, 404}

    # Zero external market or LLM calls triggered by API
    assert (len(market.calls), len(llm.calls)) == calls_before_api
