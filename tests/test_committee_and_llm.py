"""Tests for Gemini-only Strategy/Review profile routing, sequential graph, retries, and secret sanitization."""

from __future__ import annotations

import json

from committee.config import AppSettings, sanitize_secrets
from committee.graph import build_symbol_graph, evaluate_symbol_with_graph
from committee.indicators import compute_indicators
from committee.llm_router import LLMRouter
from committee.schemas import (
    AgentStatus,
    Exchange,
    MarketDataPacket,
    PortfolioConfig,
    ProviderName,
    ResolvedSymbol,
    UserFinances,
    Verdict,
)
from tests.conftest import MockStructuredLLMClient, make_synthetic_bars


def _valid_packet(symbol: str = "LT") -> MarketDataPacket:
    bars = make_synthetic_bars(sessions=240, start_price=100.0, drift=0.2)
    return MarketDataPacket(
        symbol=symbol,
        exchange=Exchange.NSE,
        ticker=f"{symbol}.NS",
        fetched_at="2026-12-18T03:00:00Z",
        session_date=bars[-1].date,
        session_count=len(bars),
        latest_close=bars[-1].close,
        bars=bars,
        valid=True,
    )


def test_four_agents_use_gemini_profiles_and_sequence(tmp_env: AppSettings) -> None:
    client = MockStructuredLLMClient()
    router = LLMRouter(tmp_env, client=client, sleep_fn=lambda _: None)
    graph = build_symbol_graph(router)

    portfolio = PortfolioConfig(
        user_finances=UserFinances(
            total_liquid_bank_balance=500_000.0,
            free_cash_for_trading=100_000.0,
            risk_tolerance_per_trade_pct=1.5,
        )
    )
    resolved = ResolvedSymbol(symbol="LT", exchange=Exchange.NSE, ticker="LT.NS", sector="Engineering")
    pkt = _valid_packet("LT")
    ind, series = compute_indicators(pkt)

    report = evaluate_symbol_with_graph(graph, resolved, portfolio, pkt, ind, series)
    assert report.verdict == Verdict.INVEST
    assert len(client.calls) == 4

    # Exact sequence & Gemini credential profile enforcement: Strategy, Review, Review, Strategy
    assert [(c[0], c[4], c[2]) for c in client.calls] == [
        (ProviderName.GEMINI, "Strategy", "GainOutput"),
        (ProviderName.GEMINI, "Review", "HabitsOutput"),
        (ProviderName.GEMINI, "Review", "RiskOutput"),
        (ProviderName.GEMINI, "Strategy", "BossOutput"),
    ]

    # Privacy minimization: Risk (Review) must NOT receive total_liquid_bank_balance
    risk_prompt = json.loads(client.calls[2][3])
    assert "total_liquid_bank_balance" not in risk_prompt
    assert "free_cash_for_trading_inr" in risk_prompt


def test_malformed_response_retries_and_succeeds(tmp_env: AppSettings) -> None:
    client = MockStructuredLLMClient(malformed_once=True)
    router = LLMRouter(tmp_env, client=client, sleep_fn=lambda _: None)
    graph = build_symbol_graph(router)

    portfolio = PortfolioConfig(
        user_finances=UserFinances(total_liquid_bank_balance=500_000.0, free_cash_for_trading=100_000.0)
    )
    resolved = ResolvedSymbol(symbol="LT", exchange=Exchange.NSE, ticker="LT.NS", sector="Engineering")
    pkt = _valid_packet("LT")
    ind, series = compute_indicators(pkt)

    report = evaluate_symbol_with_graph(graph, resolved, portfolio, pkt, ind, series)
    assert report.verdict == Verdict.INVEST
    assert report.provenance[0].attempt_count == 2


def test_profile_failure_prevents_unsafe_invest_and_sanitizes_secrets(tmp_env: AppSettings) -> None:
    # Fail the Review profile (Habits & Risk)
    client = MockStructuredLLMClient(fail_profile="Review")
    router = LLMRouter(tmp_env, client=client, sleep_fn=lambda _: None)
    graph = build_symbol_graph(router)

    portfolio = PortfolioConfig(
        user_finances=UserFinances(total_liquid_bank_balance=500_000.0, free_cash_for_trading=100_000.0)
    )
    resolved = ResolvedSymbol(symbol="LT", exchange=Exchange.NSE, ticker="LT.NS", sector="Engineering")
    pkt = _valid_packet("LT")
    ind, series = compute_indicators(pkt)

    report = evaluate_symbol_with_graph(graph, resolved, portfolio, pkt, ind, series)
    assert report.verdict == Verdict.NO_DECISION
    # Gain (Strategy) succeeded, Habits (Review) failed, Risk (Review) skipped, Boss (Strategy) skipped
    assert report.provenance[0].status == AgentStatus.SUCCESS
    assert report.provenance[0].credential_profile == "Strategy"
    assert report.provenance[1].status == AgentStatus.FAILED
    assert report.provenance[1].credential_profile == "Review"
    assert report.provenance[2].status == AgentStatus.SKIPPED
    assert report.provenance[3].status == AgentStatus.SKIPPED

    # Secret must be sanitized - mock uses the review key pattern
    assert "AIzaSyTestReviewKey" not in (report.provenance[1].error or "")
    assert "[REDACTED]" in (report.provenance[1].error or "")


def test_sanitize_secrets_helper(tmp_env: AppSettings) -> None:
    raw = f"Failed with {tmp_env.gemini_strategy_api_key.get_secret_value()} and {tmp_env.gemini_review_api_key.get_secret_value()}"
    cleaned = sanitize_secrets(raw, tmp_env)
    assert "AIzaSyTestStrategyKey" not in cleaned
    assert "AIzaSyTestReviewKey" not in cleaned
