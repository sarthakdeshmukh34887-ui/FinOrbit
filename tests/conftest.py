"""Shared fixtures and offline mocks for FinOrbit tests."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Type, TypeVar

import pytest
from pydantic import BaseModel, SecretStr

from committee.config import BASE_DIR, AppSettings
from committee.market_data import MarketDataProvider
from committee.schemas import (
    AgentStatus,
    AssetClass,
    BossOutput,
    Exchange,
    GainOutput,
    HabitsOutput,
    MarketDataPacket,
    OHLCVBar,
    ProviderName,
    ResolvedSymbol,
    RiskOutput,
    Verdict,
)

TModel = TypeVar("TModel", bound=BaseModel)


def make_synthetic_bars(
    sessions: int = 240,
    start_price: float = 100.0,
    drift: float = 0.2,
    zero_volume: bool = False,
    last_date: str = "2026-12-17",
) -> list[OHLCVBar]:
    end_dt = datetime.strptime(last_date, "%Y-%m-%d")
    bars: list[OHLCVBar] = []
    price = start_price
    for i in range(sessions):
        day = end_dt - timedelta(days=(sessions - 1 - i))
        op = round(price, 2)
        cl = round(price + drift, 2)
        hi = round(max(op, cl) + 1.5, 2)
        lo = round(max(0.5, min(op, cl) - 1.2), 2)
        vol = 0.0 if zero_volume else float(100_000 + (i % 10) * 5_000)
        bars.append(
            OHLCVBar(
                date=day.strftime("%Y-%m-%d"),
                open=op,
                high=hi,
                low=lo,
                close=cl,
                volume=vol,
            )
        )
        price = cl
    return bars


class MockMarketDataProvider:
    """Offline mock market-data provider."""

    def __init__(self, packets_by_symbol: dict[str, MarketDataPacket] | None = None) -> None:
        self.packets_by_symbol = packets_by_symbol or {}
        self.calls: list[str] = []

    def fetch_daily_history(self, resolved: ResolvedSymbol, period: str = "2y") -> MarketDataPacket:
        self.calls.append(resolved.symbol)
        if resolved.symbol in self.packets_by_symbol:
            return self.packets_by_symbol[resolved.symbol]
        bars = make_synthetic_bars(sessions=240, start_price=100.0, drift=0.2)
        return MarketDataPacket(
            symbol=resolved.symbol,
            exchange=resolved.exchange,
            ticker=resolved.ticker,
            source="yfinance",
            auto_adjust=True,
            timeframe="1d",
            session_date=bars[-1].date,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            freshness_status="EOD_OR_DELAYED",
            is_delayed_or_eod=True,
            session_count=len(bars),
            latest_close=bars[-1].close,
            prev_close=bars[-2].close,
            price_change_pct=0.2,
            volume_latest=bars[-1].volume,
            bars=bars,
            valid=True,
        )


class MockStructuredLLMClient:
    """Offline mock Gemini client recording call sequence, profiles, and prompts."""

    def __init__(
        self,
        fail_agent: str | None = None,
        fail_profile: str | None = None,
        fail_provider: Optional[ProviderName] = None, # for compat
        requested_verdict: Verdict = Verdict.INVEST,
        holding_verdict: Verdict = Verdict.HOLD,
        proposed_entry: float = 148.0,
        proposed_stop: float = 135.0,
        proposed_target: float = 190.0,
        approves_risk: bool = True,
        malformed_once: bool = False,
    ) -> None:
        self.calls: list[tuple[ProviderName, str, str, str, str]] = [] # added profile
        self.fail_agent = fail_agent
        self.fail_profile = fail_profile
        self.fail_provider = fail_provider
        self.requested_verdict = requested_verdict
        self.holding_verdict = holding_verdict
        self.proposed_entry = proposed_entry
        self.proposed_stop = proposed_stop
        self.proposed_target = proposed_target
        self.approves_risk = approves_risk
        self.malformed_once = malformed_once
        self._malformed_triggered = False

    def invoke_structured(
        self,
        provider: ProviderName,
        model: str,
        system_prompt: str,
        user_prompt: str,
        schema: Type[TModel],
        temperature: float,
        timeout_seconds: int,
        credential_profile: str = "Strategy",
    ) -> TModel:
        self.calls.append((provider, model, schema.__name__, user_prompt, credential_profile))

        if self.fail_profile == credential_profile:
            # Use the same key format as the real settings for sanitization
            if credential_profile == "Strategy":
                key = "AIzaSyTestStrategyKey1234567890"
            else:
                key = "AIzaSyTestReviewKey1234567890"
            raise RuntimeError(f"Profile {credential_profile} unavailable (key={key})")

        if self.fail_agent == schema.__name__.replace("Output", ""):
             raise RuntimeError(f"Agent {schema.__name__} failed")

        if self.malformed_once and not self._malformed_triggered:
            self._malformed_triggered = True
            raise ValueError("Malformed structured output from model")

        if schema is GainOutput:
            payload = json.loads(user_prompt)
            is_holding = payload.get("is_holding", False)
            return GainOutput(
                thesis="Constructive trend.",
                trend_assessment="Uptrend above EMA20.",
                momentum_assessment="Steady RSI.",
                proposed_entry=None if is_holding else self.proposed_entry,
                proposed_stop=None if is_holding else self.proposed_stop,
                proposed_target=None if is_holding else self.proposed_target,
                invalidation_condition="Close below support.",
                uncertainties=["EOD data only"],
            )  # type: ignore[return-value]

        if schema is HabitsOutput:
            return HabitsOutput(
                critique="Entry near support.",
                agrees_with_gain=True,
                timing_assessment="Reasonable.",
                extension_risk="Low",
                gap_up_risk="Moderate",
                overbought_assessment="Not overbought",
                false_break_risk="Moderate",
                ma_location_assessment="Above EMA20",
            )  # type: ignore[return-value]

        if schema is RiskOutput:
            return RiskOutput(
                risk_assessment="Risk checked.",
                stop_loss_review="Stop valid.",
                cash_and_sizing_review="Within cash.",
                concentration_review="Within limits.",
                approves_trade_risk=self.approves_risk,
            )  # type: ignore[return-value]

        if schema is BossOutput:
            payload = json.loads(user_prompt)
            is_holding = payload.get("is_holding", False)
            verdict = self.holding_verdict if is_holding else self.requested_verdict
            return BossOutput(
                synthesis="Committee consensus.",
                agreement_summary="Aligned on trend.",
                disagreement_summary="None.",
                requested_verdict=verdict,
                action_conditions="Follow stop.",
                daily_outlook="Actionable outlook.",
            )  # type: ignore[return-value]

        raise ValueError(f"Unexpected schema {schema}")


@pytest.fixture
def tmp_env(tmp_path: Path) -> AppSettings:
    portfolio_dst = tmp_path / "portfolio.json"
    universe_dst = tmp_path / "stock_universe.json"
    shutil.copy(BASE_DIR / "portfolio.example.json", portfolio_dst)
    shutil.copy(BASE_DIR / "stock_universe.example.json", universe_dst)

    return AppSettings(
        gemini_strategy_api_key=SecretStr("AIzaSyTestStrategyKey1234567890"),
        gemini_review_api_key=SecretStr("AIzaSyTestReviewKey1234567890"),
        gemini_strategy_model="gemini-2.0-flash",
        gemini_review_model="gemini-2.0-flash",
        gemini_strategy_rpm=600,
        gemini_review_rpm=600,
        llm_concurrency=2,
        base_dir=tmp_path,
        portfolio_path=portfolio_dst,
        universe_path=universe_dst,
        db_path=tmp_path / "data" / "finorbit.db",
        reports_dir=tmp_path / "reports",
        dashboard_dist_dir=tmp_path / "dashboard" / "dist",
    )
