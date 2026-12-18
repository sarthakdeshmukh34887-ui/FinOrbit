"""Tests for portfolio validation, universe resolution, and market-data normalization."""

from __future__ import annotations

import pandas as pd
import pytest
from pydantic import ValidationError

from committee.config import BASE_DIR
from committee.market_data import _normalize_ohlcv_dataframe
from committee.schemas import AssetClass, Exchange, PortfolioConfig
from committee.universe import (
    load_portfolio_config,
    load_universe_config,
    normalize_symbol_and_ticker,
    resolve_universe,
)


def test_portfolio_validation_rejects_invalid_values() -> None:
    with pytest.raises(ValidationError):
        PortfolioConfig.model_validate(
            {
                "user_finances": {
                    "total_liquid_bank_balance": -100,
                    "free_cash_for_trading": 5000,
                    "risk_tolerance_per_trade_pct": 1.5,
                }
            }
        )


def test_nse_bse_suffix_normalization() -> None:
    assert normalize_symbol_and_ticker("tcs", Exchange.NSE) == ("TCS", "TCS.NS")
    assert normalize_symbol_and_ticker("TCS.NS", Exchange.NSE) == ("TCS", "TCS.NS")
    assert normalize_symbol_and_ticker("bom500", Exchange.BSE) == ("BOM500", "BOM500.BO")


def test_universe_resolution_deduplicates_jiofin_and_preserves_aliases() -> None:
    portfolio = load_portfolio_config(BASE_DIR / "portfolio.example.json")
    universe = load_universe_config(BASE_DIR / "stock_universe.example.json")

    resolved, coverage = resolve_universe(portfolio, universe)
    by_sym = {r.symbol: r for r in resolved}

    # JIOFIN appears in Reliance group and individual_symbols -> deduplicated
    assert coverage.duplicate_count > 0
    assert any("JIOFIN" in note for note in coverage.duplicate_notes)
    assert "JIOFIN" in by_sym
    assert "reliance" in by_sym["JIOFIN"].groups

    # Holdings are never omitted
    assert by_sym["TCS"].is_holding is True

    # Corporate action aliases on TATAMOTORS/TMPV/TMCV
    assert by_sym["TMPV"].corporate_action_warning is not None
    assert by_sym["TMCV"].corporate_action_warning is not None
    assert coverage.corporate_action_review_count >= 2

    # ETF classifications
    assert by_sym["SILVERBEES"].asset_class == AssetClass.COMMODITY_ETF
    assert by_sym["SILVERBEES"].equity_assumptions_applicable is False
    assert by_sym["GOLDBEES"].asset_class == AssetClass.COMMODITY_ETF
    assert by_sym["BANKBEES"].asset_class == AssetClass.EQUITY_ETF


def test_market_data_handles_multiindex_duplicates_and_bad_latest_close() -> None:
    idx = pd.to_datetime(["2026-12-15", "2026-12-15", "2026-12-16", "2026-12-17"])
    cols = pd.MultiIndex.from_tuples(
        [
            ("Open", "TCS.NS"),
            ("High", "TCS.NS"),
            ("Low", "TCS.NS"),
            ("Close", "TCS.NS"),
            ("Volume", "TCS.NS"),
        ]
    )
    df = pd.DataFrame(
        [
            [100.0, 102.0, 99.0, 101.0, 1000.0],
            [100.0, 103.0, 99.5, 102.0, 1200.0],
            [-5.0, 104.0, 100.0, 103.0, 1100.0],  # nonpositive open dropped
            [103.0, 105.0, 102.0, 104.5, 1500.0],
        ],
        index=idx,
        columns=cols,
    )
    clean, warnings = _normalize_ohlcv_dataframe(df, "TCS.NS")
    assert len(clean) == 2
    assert float(clean["Close"].iloc[-1]) == 104.5
    assert any("MultiIndex" in w for w in warnings)
    assert any("duplicate" in w for w in warnings)

    # Missing latest close must NOT be forward-filled
    df_bad_last = pd.DataFrame(
        {
            "Open": [100.0, 101.0],
            "High": [102.0, 103.0],
            "Low": [99.0, 100.0],
            "Close": [101.0, float("nan")],
            "Volume": [1000.0, 1000.0],
        },
        index=pd.to_datetime(["2026-12-16", "2026-12-17"]),
    )
    empty_clean, err_warnings = _normalize_ohlcv_dataframe(df_bad_last, "TCS.NS")
    assert empty_clean.empty
    assert any("not forward-filled" in w for w in err_warnings)
