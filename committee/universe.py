"""Portfolio and stock-universe loading, normalization, and deduplication."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Tuple

from committee.schemas import (
    AssetClass,
    Exchange,
    PortfolioConfig,
    ResolvedSymbol,
    StockUniverseConfig,
    UniverseCoverageReport,
)


def load_portfolio_config(path: Path) -> PortfolioConfig:
    """Load and validate portfolio configuration JSON."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return PortfolioConfig.model_validate(raw)


def load_universe_config(path: Path) -> StockUniverseConfig:
    """Load and validate stock universe configuration JSON."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return StockUniverseConfig.model_validate(raw)


def normalize_symbol_and_ticker(raw_symbol: str, exchange: Exchange) -> Tuple[str, str]:
    """Normalize symbol and map NSE -> .NS, BSE -> .BO."""
    clean = raw_symbol.strip().upper()
    if clean.endswith(".NS"):
        canonical = clean[:-3]
        return canonical, f"{canonical}.NS"
    if clean.endswith(".BO"):
        canonical = clean[:-3]
        return canonical, f"{canonical}.BO"
    suffix = ".NS" if exchange == Exchange.NSE else ".BO"
    return clean, f"{clean}{suffix}"


def resolve_universe(
    portfolio: PortfolioConfig,
    universe: StockUniverseConfig,
) -> Tuple[list[ResolvedSymbol], UniverseCoverageReport]:
    """Resolve enabled groups, individual symbols, watchlist, and holdings without duplicates."""
    by_key: dict[tuple[Exchange, str], ResolvedSymbol] = {}
    requested_count = 0
    duplicate_count = 0
    duplicate_notes: list[str] = []
    unresolved_symbols: list[str] = []

    def _register(
        raw_sym: str,
        exchange: Exchange,
        group_id: str | None = None,
        group_name: str | None = None,
        sector: str | None = None,
        is_holding: bool = False,
        holding_obj=None,
    ) -> None:
        nonlocal requested_count, duplicate_count
        if not raw_sym or not raw_sym.strip():
            unresolved_symbols.append(raw_sym)
            return

        requested_count += 1
        canonical, ticker = normalize_symbol_and_ticker(raw_sym, exchange)
        key = (exchange, canonical)

        asset_meta = universe.asset_classifications.get(canonical)
        asset_class = asset_meta.asset_class if asset_meta else AssetClass.EQUITY
        equity_ok = asset_meta.equity_assumptions_applicable if asset_meta else True
        resolved_sector = sector or (asset_meta.sector if asset_meta else None)

        alias = universe.corporate_action_aliases.get(canonical)
        ca_warning = alias.warning if alias else None
        notes = universe.symbol_notes.get(canonical)

        if key in by_key:
            duplicate_count += 1
            existing = by_key[key]
            if group_id and group_id not in existing.groups:
                existing.groups.append(group_id)
            if group_name and group_name not in existing.group_names:
                existing.group_names.append(group_name)
            if not existing.sector and resolved_sector:
                existing.sector = resolved_sector
            if is_holding:
                existing.is_holding = True
                existing.holding = holding_obj
                if holding_obj and holding_obj.sector:
                    existing.sector = holding_obj.sector
            duplicate_notes.append(
                f"Deduplicated {canonical} ({exchange.value}) across {group_name or 'watchlist/holding'}"
            )
            return

        by_key[key] = ResolvedSymbol(
            symbol=canonical,
            exchange=exchange,
            ticker=ticker,
            asset_class=asset_class,
            equity_assumptions_applicable=equity_ok,
            sector=resolved_sector,
            groups=[group_id] if group_id else [],
            group_names=[group_name] if group_name else [],
            is_holding=is_holding,
            holding=holding_obj,
            corporate_action_warning=ca_warning,
            notes=notes,
        )

    for group in universe.groups:
        if not group.enabled:
            continue
        for sym in group.symbols:
            _register(
                sym,
                universe.default_exchange,
                group_id=group.id,
                group_name=group.name,
                sector=group.category,
            )

    for item in universe.individual_symbols:
        _register(
            item.symbol,
            item.exchange,
            sector=item.sector,
        )

    for watch in portfolio.target_watchlist:
        _register(
            watch.symbol,
            watch.exchange,
            sector=watch.sector,
        )

    for holding in portfolio.current_holdings:
        _register(
            holding.symbol,
            holding.exchange,
            sector=holding.sector,
            is_holding=True,
            holding_obj=holding,
        )

    resolved_list = list(by_key.values())
    ca_review_count = sum(1 for item in resolved_list if item.corporate_action_warning)

    coverage = UniverseCoverageReport(
        requested_count=requested_count,
        resolved_count=len(resolved_list),
        duplicate_count=duplicate_count,
        analyzed_count=0,
        no_data_count=0,
        unresolved_count=len(unresolved_symbols),
        corporate_action_review_count=ca_review_count,
        unresolved_symbols=unresolved_symbols,
        no_data_symbols=[],
        duplicate_notes=duplicate_notes,
    )
    return resolved_list, coverage
