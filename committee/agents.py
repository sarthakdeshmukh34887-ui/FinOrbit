"""Four-agent committee prompt builders and invocation wrappers."""

from __future__ import annotations

import json
from typing import Optional

from committee.llm_router import LLMRouter
from committee.schemas import (
    AgentProvenance,
    AllocationAudit,
    BossOutput,
    CandidateCalculations,
    GainOutput,
    HabitsOutput,
    IndicatorSnapshot,
    MarketDataPacket,
    PortfolioConfig,
    ResolvedSymbol,
    RiskOutput,
)


def _market_context_payload(
    resolved: ResolvedSymbol,
    packet: MarketDataPacket,
    indicators: IndicatorSnapshot,
) -> dict:
    """Compact market context: indicators + latest price + freshness only.

    Raw OHLCV bars and full chart series are never sent to an agent; they are
    computed deterministically and remain server-side for charts and math.
    """
    payload = {
        "symbol": resolved.symbol,
        "exchange": resolved.exchange.value,
        "ticker": resolved.ticker,
        "asset_class": resolved.asset_class.value,
        "sector": resolved.sector or "Unavailable",
        "is_holding": resolved.is_holding,
        "session_date": packet.session_date,
        "freshness_status": packet.freshness_status,
        "is_delayed_or_eod": packet.is_delayed_or_eod,
        "latest_close": packet.latest_close,
        "price_change_pct": packet.price_change_pct,
        "rsi_14": indicators.rsi_14,
        "atr_14": indicators.atr_14,
        "ema_20": indicators.ema_20,
        "ema_200": indicators.ema_200,
        "ema_200_available": indicators.ema_200_available,
        "rolling_vwap_20": indicators.rolling_vwap_20,
        "support_levels": indicators.support_levels,
        "resistance_levels": indicators.resistance_levels,
        "price_vs_ema20_pct": indicators.price_vs_ema20_pct,
        "price_vs_ema200_pct": indicators.price_vs_ema200_pct,
        "recent_high_20d": indicators.recent_high_20d,
        "recent_low_20d": indicators.recent_low_20d,
        "recent_return_20d_pct": indicators.recent_return_20d_pct,
        "recent_return_126d_pct": indicators.recent_return_126d_pct,
        "ma_location_summary": indicators.ma_location_summary,
        "data_warnings": packet.data_warnings,
    }
    if resolved.is_holding and resolved.holding is not None:
        payload["holding_summary"] = {
            "buy_price": resolved.holding.buy_price,
            "quantity": resolved.holding.quantity,
            "holding_type": resolved.holding.holding_type.value,
            "buy_date": resolved.holding.buy_date,
        }
    return payload


def run_gain_agent(
    router: LLMRouter,
    resolved: ResolvedSymbol,
    packet: MarketDataPacket,
    indicators: IndicatorSnapshot,
) -> tuple[Optional[GainOutput], AgentProvenance]:
    """Gain — The Hunter (Gemini · Strategy): momentum, trend, breakout potential, and initial scenario."""
    system_prompt = (
        "You are Gain — The Hunter, a quantitative equity research analyst. "
        "Analyze momentum, trend, breakout potential, resistance, volatility, and available evidence. "
        "For a new target (is_holding=false), propose entry, stop, target, and invalidation_condition where justified. "
        "For an existing holding (is_holding=true), assess whether momentum is continuing or exhausting without inventing a new-entry setup. "
        "Identify uncertainties honestly. Do not calculate final share quantity or issue a final verdict. "
        "Never invent missing statistics."
    )
    user_prompt = json.dumps(_market_context_payload(resolved, packet, indicators), indent=2)

    def _transcript(out: GainOutput) -> str:
        levels = (
            f"Proposed Entry: {out.proposed_entry}, Stop: {out.proposed_stop}, Target: {out.proposed_target}"
            if out.proposed_entry is not None
            else "No new-entry levels proposed."
        )
        return (
            f"Thesis: {out.thesis}\n"
            f"Trend: {out.trend_assessment}\n"
            f"Momentum: {out.momentum_assessment}\n"
            f"{levels}\n"
            f"Invalidation: {out.invalidation_condition}"
        )

    return router.invoke_agent("Gain", system_prompt, user_prompt, GainOutput, _transcript)


def run_habits_agent(
    router: LLMRouter,
    resolved: ResolvedSymbol,
    packet: MarketDataPacket,
    indicators: IndicatorSnapshot,
    gain_output: GainOutput,
) -> tuple[Optional[HabitsOutput], AgentProvenance]:
    """Habits — The Historian (Gemini · Review): independent critique, entry timing, and pattern warnings."""
    system_prompt = (
        "You are Habits — The Historian, an independent technical critic. "
        "Critique Gain's thesis and assess entry timing, extension, gap-up risk, overbought conditions, "
        "false-break risk, and moving-average location. Agree or disagree explicitly. "
        "Refine scenario levels only when justified; do not silently overwrite Gain's proposal. "
        "NEVER invent historical-frequency claims such as 'failed 4 of 5 breakouts' without deterministic stats in the packet."
    )
    payload = {
        "symbol": resolved.symbol,
        "is_holding": resolved.is_holding,
        "gain_thesis": gain_output.thesis,
        "gain_trend": gain_output.trend_assessment,
        "gain_momentum": gain_output.momentum_assessment,
        "gain_levels": {
            "entry": gain_output.proposed_entry,
            "stop": gain_output.proposed_stop,
            "target": gain_output.proposed_target,
            "invalidation": gain_output.invalidation_condition,
        },
        "key_indicators": {
            "rsi_14": indicators.rsi_14,
            "atr_14": indicators.atr_14,
            "ema_20": indicators.ema_20,
            "ema_200": indicators.ema_200,
            "support_levels": indicators.support_levels,
            "resistance_levels": indicators.resistance_levels,
        },
        "data_warnings": packet.data_warnings,
    }
    user_prompt = json.dumps(payload, indent=2)

    def _transcript(out: HabitsOutput) -> str:
        return (
            f"Agrees with Gain: {out.agrees_with_gain}\n"
            f"Critique: {out.critique}\n"
            f"Timing: {out.timing_assessment}\n"
            f"MA Location: {out.ma_location_assessment}\n"
            f"False-Break Risk: {out.false_break_risk}"
        )

    return router.invoke_agent("Habits", system_prompt, user_prompt, HabitsOutput, _transcript)


def run_risk_agent(
    router: LLMRouter,
    resolved: ResolvedSymbol,
    portfolio: PortfolioConfig,
    indicators: IndicatorSnapshot,
    candidate_calcs: CandidateCalculations,
    allocation_audit: AllocationAudit,
    data_warnings: list[str],
) -> tuple[Optional[RiskOutput], AgentProvenance]:
    """Risk — The Guardian (Gemini · Review): cash, sizing, concentration, and risk objections with minimized financial context."""
    system_prompt = (
        "You are Risk — The Guardian, a strict portfolio risk officer. "
        "Review stop-loss risk, available trading cash, position sizing, sector/single-holding concentration, "
        "allocation warnings, data quality, and holding-specific exposure. "
        "You receive only the minimum financial information required for these checks. "
        "You CANNOT alter authoritative Python calculations or override hard constraints."
    )
    # Privacy minimization: omit total_liquid_bank_balance and unrelated bank details from Gemini payload
    minimized_payload = {
        "symbol": resolved.symbol,
        "exchange": resolved.exchange.value,
        "asset_class": resolved.asset_class.value,
        "is_holding": resolved.is_holding,
        "free_cash_for_trading_inr": portfolio.user_finances.free_cash_for_trading,
        "risk_tolerance_per_trade_pct": portfolio.user_finances.risk_tolerance_per_trade_pct,
        "candidate_calculations": candidate_calcs.model_dump(),
        "allocation_audit": allocation_audit.model_dump(),
        "data_warnings": data_warnings + indicators.warnings,
    }
    user_prompt = json.dumps(minimized_payload, indent=2)

    def _transcript(out: RiskOutput) -> str:
        return (
            f"Approves Trade Risk: {out.approves_trade_risk}\n"
            f"Assessment: {out.risk_assessment}\n"
            f"Stop-Loss Review: {out.stop_loss_review}\n"
            f"Cash & Sizing: {out.cash_and_sizing_review}\n"
            f"Concentration: {out.concentration_review}"
        )

    return router.invoke_agent("Risk", system_prompt, user_prompt, RiskOutput, _transcript)


def run_boss_agent(
    router: LLMRouter,
    resolved: ResolvedSymbol,
    gain_output: GainOutput,
    habits_output: HabitsOutput,
    risk_output: RiskOutput,
    candidate_calcs: CandidateCalculations,
    allocation_audit: AllocationAudit,
) -> tuple[Optional[BossOutput], AgentProvenance]:
    """Boss — The Arbiter (Gemini · Strategy): synthesis, disagreement reconciliation, and requested verdict."""
    permitted = "HOLD, TRIM, or EXIT" if resolved.is_holding else "INVEST or AVOID"
    system_prompt = (
        "You are Boss — The Arbiter, chair of the FinOrbit Investment Committee. "
        "Reconcile agreement and disagreement across Gain, Habits, and Risk. "
        f"Request a permitted verdict ({permitted}) and explain the action conditions and daily outlook. "
        "You CANNOT alter entry, stop, target, quantity, reward/risk, costs, taxes, or estimated profit."
    )
    payload = {
        "symbol": resolved.symbol,
        "is_holding": resolved.is_holding,
        "permitted_verdicts": ["HOLD", "TRIM", "EXIT"] if resolved.is_holding else ["INVEST", "AVOID"],
        "gain": {
            "thesis": gain_output.thesis,
            "trend": gain_output.trend_assessment,
            "momentum": gain_output.momentum_assessment,
            "levels": {
                "entry": gain_output.proposed_entry,
                "stop": gain_output.proposed_stop,
                "target": gain_output.proposed_target,
                "invalidation": gain_output.invalidation_condition,
            },
        },
        "habits": {
            "agrees_with_gain": habits_output.agrees_with_gain,
            "critique": habits_output.critique,
            "timing": habits_output.timing_assessment,
            "refined_levels": {
                "entry": habits_output.refined_entry,
                "stop": habits_output.refined_stop,
                "target": habits_output.refined_target,
            },
            "warnings": habits_output.warnings,
        },
        "risk": {
            "approves_trade_risk": risk_output.approves_trade_risk,
            "assessment": risk_output.risk_assessment,
            "stop_loss_review": risk_output.stop_loss_review,
            "cash_and_sizing_review": risk_output.cash_and_sizing_review,
            "concentration_review": risk_output.concentration_review,
            "allocation_warnings": risk_output.allocation_warnings,
        },
        "authoritative_calculations": {
            "entry_price": candidate_calcs.entry_price,
            "stop_price": candidate_calcs.stop_price,
            "target_price": candidate_calcs.target_price,
            "reward_risk": candidate_calcs.reward_risk,
            "minimum_reward_risk": candidate_calcs.minimum_reward_risk,
            "final_quantity": candidate_calcs.final_quantity,
            "eligibility_passed": candidate_calcs.eligibility_passed,
            "level_validation_errors": candidate_calcs.level_validation_errors,
        },
        "allocation_audit": allocation_audit.model_dump(),
    }
    user_prompt = json.dumps(payload, indent=2)

    def _transcript(out: BossOutput) -> str:
        return (
            f"Requested Verdict: {out.requested_verdict.value}\n"
            f"Synthesis: {out.synthesis}\n"
            f"Agreements: {out.agreement_summary}\n"
            f"Disagreements: {out.disagreement_summary}\n"
            f"Action Conditions: {out.action_conditions}"
        )

    return router.invoke_agent("Boss", system_prompt, user_prompt, BossOutput, _transcript)
