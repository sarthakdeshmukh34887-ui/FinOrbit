"""Tests for deterministic indicators, sizing, costs/taxes, allocation, and verdict guards."""

from __future__ import annotations

from committee.calculations import (
    apply_deterministic_guard,
    compute_allocation_audit,
    compute_candidate_calculations,
)
from committee.costs import compute_cost_tax_audit
from committee.indicators import compute_indicators
from committee.schemas import (
    AgentProvenance,
    AgentStatus,
    AssetClass,
    BossOutput,
    CostTaxProfile,
    Exchange,
    GainOutput,
    HoldingItem,
    HoldingType,
    MarketDataPacket,
    PortfolioConfig,
    ProviderName,
    ResolvedSymbol,
    RiskOutput,
    UserFinances,
    Verdict,
)
from tests.conftest import make_synthetic_bars


def _packet(bars, symbol="INFY") -> MarketDataPacket:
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


def test_indicators_ema200_unavailable_for_short_history_and_zero_vwap() -> None:
    short_bars = make_synthetic_bars(sessions=60, start_price=200.0, zero_volume=True)
    snap, series = compute_indicators(_packet(short_bars, "HYUNDAI"))
    assert snap.ema_200 is None
    assert snap.ema_200_available is False
    assert snap.rolling_vwap_20 is None
    assert snap.rsi_14 is not None
    assert snap.atr_14 is not None
    assert snap.ema_20 is not None
    assert len(series) == 60
    assert any("EMA200 unavailable" in w for w in snap.warnings)
    assert any("VWAP unavailable" in w for w in snap.warnings)


def test_indicators_full_history_computes_all_values() -> None:
    bars = make_synthetic_bars(sessions=250, start_price=500.0, drift=0.5)
    snap, _ = compute_indicators(_packet(bars, "TCS"))
    assert snap.ema_200_available is True
    assert snap.ema_200 is not None
    assert snap.rolling_vwap_20 is not None
    assert 0.0 <= (snap.rsi_14 or 0.0) <= 100.0


def test_sizing_reward_risk_gate_and_cash_constraint() -> None:
    portfolio = PortfolioConfig(
        user_finances=UserFinances(
            total_liquid_bank_balance=500_000.0,
            free_cash_for_trading=10_000.0,
            risk_tolerance_per_trade_pct=1.5,
        )
    )
    resolved = ResolvedSymbol(symbol="LT", exchange=Exchange.NSE, ticker="LT.NS", sector="Engineering")

    # Good 1:3 setup
    gain_ok = GainOutput(
        thesis="Breakout",
        trend_assessment="Up",
        momentum_assessment="Strong",
        proposed_entry=100.0,
        proposed_stop=95.0,
        proposed_target=115.0,
        invalidation_condition="Below 95",
    )
    calcs_ok = compute_candidate_calculations(resolved, portfolio, gain_ok, None)
    assert calcs_ok.reward_risk == 3.0
    assert calcs_ok.risk_budget_inr == 150.0
    assert calcs_ok.quantity_by_risk == 30
    assert calcs_ok.quantity_by_cash == 100
    assert calcs_ok.final_quantity == 30
    assert calcs_ok.eligibility_passed is True

    # Below 3.0 R:R fails eligibility
    gain_bad_rr = gain_ok.model_copy(update={"proposed_target": 110.0})
    calcs_bad = compute_candidate_calculations(resolved, portfolio, gain_bad_rr, None)
    assert calcs_bad.reward_risk == 2.0
    assert calcs_bad.eligibility_passed is False

    # High price causing 0 quantity prevents INVEST
    gain_expensive = gain_ok.model_copy(
        update={"proposed_entry": 15000.0, "proposed_stop": 14000.0, "proposed_target": 19000.0}
    )
    calcs_zero = compute_candidate_calculations(resolved, portfolio, gain_expensive, None)
    assert calcs_zero.final_quantity == 0
    assert calcs_zero.eligibility_passed is False


def test_unsafe_boss_invest_overridden_to_avoid() -> None:
    portfolio = PortfolioConfig(
        user_finances=UserFinances(
            total_liquid_bank_balance=500_000.0,
            free_cash_for_trading=10_000.0,
            risk_tolerance_per_trade_pct=1.5,
        )
    )
    resolved = ResolvedSymbol(symbol="LT", exchange=Exchange.NSE, ticker="LT.NS")  # missing sector
    gain_bad = GainOutput(
        thesis="Weak",
        trend_assessment="Up",
        momentum_assessment="Ok",
        proposed_entry=100.0,
        proposed_stop=95.0,
        proposed_target=108.0,  # R:R = 1.6 < 3.0
        invalidation_condition="Below 95",
    )
    calcs = compute_candidate_calculations(resolved, portfolio, gain_bad, None)
    alloc = compute_allocation_audit(resolved, portfolio, calcs, 100.0)
    assert alloc.sector_check_passed is None
    assert any("Sector metadata missing" in w for w in alloc.warnings)

    provenance = [
        AgentProvenance(agent_name="Gain", role_title="H", provider=ProviderName.GEMINI, credential_profile="Strategy", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
        AgentProvenance(agent_name="Habits", role_title="Hi", provider=ProviderName.GEMINI, credential_profile="Review", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
        AgentProvenance(agent_name="Risk", role_title="G", provider=ProviderName.GEMINI, credential_profile="Review", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
        AgentProvenance(agent_name="Boss", role_title="A", provider=ProviderName.GEMINI, credential_profile="Strategy", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
    ]
    risk_out = RiskOutput(
        risk_assessment="Ok",
        stop_loss_review="Ok",
        cash_and_sizing_review="Ok",
        concentration_review="Ok",
        approves_trade_risk=True,
    )
    boss_out = BossOutput(
        synthesis="Buy",
        agreement_summary="Yes",
        disagreement_summary="No",
        requested_verdict=Verdict.INVEST,
        action_conditions="Buy",
        daily_outlook="Buy",
    )
    guard = apply_deterministic_guard(resolved, portfolio, calcs, alloc, risk_out, boss_out, provenance)
    assert guard.final_verdict == Verdict.AVOID
    assert guard.overridden is True


def test_holding_verdicts_and_trim_rounding() -> None:
    holding = HoldingItem(
        symbol="TCS",
        exchange=Exchange.NSE,
        buy_price=3850.0,
        quantity=25,
        holding_type=HoldingType.SWING,
        sector="IT",
    )
    portfolio = PortfolioConfig(
        user_finances=UserFinances(total_liquid_bank_balance=500_000, free_cash_for_trading=100_000),
        current_holdings=[holding],
    )
    resolved = ResolvedSymbol(
        symbol="TCS",
        exchange=Exchange.NSE,
        ticker="TCS.NS",
        sector="IT",
        is_holding=True,
        holding=holding,
    )
    calcs = compute_candidate_calculations(resolved, portfolio, None, None)
    assert calcs.trim_quantity == 12
    assert calcs.trim_actual_pct == 48.0

    alloc = compute_allocation_audit(resolved, portfolio, calcs, 4000.0)
    provenance = [
        AgentProvenance(agent_name="Gain", role_title="H", provider=ProviderName.GEMINI, credential_profile="Strategy", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
        AgentProvenance(agent_name="Habits", role_title="Hi", provider=ProviderName.GEMINI, credential_profile="Review", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
        AgentProvenance(agent_name="Risk", role_title="G", provider=ProviderName.GEMINI, credential_profile="Review", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
        AgentProvenance(agent_name="Boss", role_title="A", provider=ProviderName.GEMINI, credential_profile="Strategy", model="gemini-2.0-flash", status=AgentStatus.SUCCESS, attempt_count=1),
    ]
    risk_out = RiskOutput(
        risk_assessment="Ok",
        stop_loss_review="Ok",
        cash_and_sizing_review="Ok",
        concentration_review="Ok",
        approves_trade_risk=True,
    )
    # Boss requesting INVEST on an existing holding is overridden to HOLD
    boss_invest = BossOutput(
        synthesis="Buy more",
        agreement_summary="Yes",
        disagreement_summary="No",
        requested_verdict=Verdict.INVEST,
        action_conditions="Hold",
        daily_outlook="Hold",
    )
    guard = apply_deterministic_guard(resolved, portfolio, calcs, alloc, risk_out, boss_invest, provenance)
    assert guard.final_verdict == Verdict.HOLD
    assert guard.overridden is True


def test_costs_and_tax_profile_rules() -> None:
    profile = CostTaxProfile()
    # Commodity ETF should NOT receive equity STCG tax
    gold_audit = compute_cost_tax_audit(
        entry_price=60.0,
        stop_price=55.0,
        target_price=75.0,
        quantity=100,
        profile=profile,
        asset_class=AssetClass.COMMODITY_ETF,
        holding_type=HoldingType.SWING,
    )
    assert gold_audit.charges_round_trip is not None
    assert gold_audit.estimated_tax_inr is None
    assert "commodity ETFs" in gold_audit.tax_applicability_note

    # Intraday should NOT be labeled STCG
    intraday_audit = compute_cost_tax_audit(
        entry_price=100.0,
        stop_price=95.0,
        target_price=115.0,
        quantity=50,
        profile=profile,
        asset_class=AssetClass.EQUITY,
        holding_type=HoldingType.INTRADAY,
    )
    assert intraday_audit.estimated_tax_inr is None
    assert "not STCG" in intraday_audit.tax_applicability_note

    # Missing profile must NOT treat charges as zero
    missing_audit = compute_cost_tax_audit(
        entry_price=100.0,
        stop_price=95.0,
        target_price=115.0,
        quantity=50,
        profile=None,
    )
    assert missing_audit.charges_round_trip is None
    assert any("not assumed zero" in w for w in missing_audit.warnings)
