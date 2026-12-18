"""LangGraph sequential committee orchestration per valid symbol."""

from __future__ import annotations

from typing import Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from committee.agents import (
    run_boss_agent,
    run_gain_agent,
    run_habits_agent,
    run_risk_agent,
)
from committee.calculations import (
    apply_deterministic_guard,
    compute_allocation_audit,
    compute_candidate_calculations,
)
from committee.costs import compute_cost_tax_audit
from committee.llm_router import AGENT_PROVIDER_MAP, LLMRouter
from committee.schemas import (
    AgentProvenance,
    AgentStatus,
    AllocationAudit,
    BossOutput,
    CandidateCalculations,
    ChartDataPoint,
    CostTaxAudit,
    DeterministicGuardResult,
    GainOutput,
    HabitsOutput,
    HoldingType,
    IndicatorSnapshot,
    MarketDataPacket,
    PortfolioConfig,
    ProviderName,
    ResolvedSymbol,
    RiskOutput,
    SymbolReport,
    Verdict,
)


class CommitteeState(TypedDict, total=False):
    resolved: ResolvedSymbol
    portfolio: PortfolioConfig
    market_packet: MarketDataPacket
    indicators: IndicatorSnapshot
    chart_series: list[ChartDataPoint]
    gain_output: Optional[GainOutput]
    habits_output: Optional[HabitsOutput]
    candidate_calcs: Optional[CandidateCalculations]
    cost_tax_audit: Optional[CostTaxAudit]
    allocation_audit: Optional[AllocationAudit]
    risk_output: Optional[RiskOutput]
    boss_output: Optional[BossOutput]
    guard_result: Optional[DeterministicGuardResult]
    provenance: list[AgentProvenance]
    warnings: list[str]
    errors: list[str]


def _skipped_provenance(
    router: LLMRouter, agent_name: str, reason: str
) -> AgentProvenance:
    profile, model, role_title = router.model_for_agent(agent_name)  # type: ignore[arg-type]
    return AgentProvenance(
        agent_name=agent_name,  # type: ignore[arg-type]
        role_title=role_title,
        provider=ProviderName.GEMINI,
        credential_profile=profile,
        model=model,
        status=AgentStatus.SKIPPED,
        attempt_count=0,
        error=reason,
    )


def build_symbol_graph(router: LLMRouter):
    """Build the sequential LangGraph committee workflow for a single valid symbol."""

    def gain_node(state: CommitteeState) -> dict:
        out, prov = run_gain_agent(
            router,
            state["resolved"],
            state["market_packet"],
            state["indicators"],
        )
        return {"gain_output": out, "provenance": [prov]}

    def habits_node(state: CommitteeState) -> dict:
        gain_out = state.get("gain_output")
        prov_list = list(state.get("provenance", []))
        if gain_out is None:
            prov_list.append(_skipped_provenance(router, "Habits", "Skipped because Gain failed."))
            return {"habits_output": None, "provenance": prov_list}
        out, prov = run_habits_agent(
            router,
            state["resolved"],
            state["market_packet"],
            state["indicators"],
            gain_out,
        )
        prov_list.append(prov)
        return {"habits_output": out, "provenance": prov_list}

    def deterministic_calc_node(state: CommitteeState) -> dict:
        resolved = state["resolved"]
        portfolio = state["portfolio"]
        indicators = state["indicators"]
        calcs = compute_candidate_calculations(
            resolved,
            portfolio,
            state.get("gain_output"),
            state.get("habits_output"),
        )
        alloc = compute_allocation_audit(
            resolved,
            portfolio,
            calcs,
            indicators.latest_close,
        )
        holding_type = (
            resolved.holding.holding_type
            if (resolved.is_holding and resolved.holding is not None)
            else HoldingType.SWING
        )
        cost_audit = compute_cost_tax_audit(
            entry_price=calcs.entry_price,
            stop_price=calcs.stop_price,
            target_price=calcs.target_price,
            quantity=calcs.final_quantity,
            profile=portfolio.cost_tax_profile,
            asset_class=resolved.asset_class,
            holding_type=holding_type,
        )
        return {
            "candidate_calcs": calcs,
            "allocation_audit": alloc,
            "cost_tax_audit": cost_audit,
        }

    def risk_node(state: CommitteeState) -> dict:
        prov_list = list(state.get("provenance", []))
        if state.get("gain_output") is None or state.get("habits_output") is None:
            prov_list.append(_skipped_provenance(router, "Risk", "Skipped due to upstream agent failure."))
            return {"risk_output": None, "provenance": prov_list}
        out, prov = run_risk_agent(
            router,
            state["resolved"],
            state["portfolio"],
            state["indicators"],
            state["candidate_calcs"],  # type: ignore[arg-type]
            state["allocation_audit"],  # type: ignore[arg-type]
            state["market_packet"].data_warnings,
        )
        prov_list.append(prov)
        return {"risk_output": out, "provenance": prov_list}

    def boss_node(state: CommitteeState) -> dict:
        prov_list = list(state.get("provenance", []))
        gain_out = state.get("gain_output")
        habits_out = state.get("habits_output")
        risk_out = state.get("risk_output")
        if gain_out is None or habits_out is None or risk_out is None:
            prov_list.append(_skipped_provenance(router, "Boss", "Skipped due to upstream agent failure."))
            return {"boss_output": None, "provenance": prov_list}
        out, prov = run_boss_agent(
            router,
            state["resolved"],
            gain_out,
            habits_out,
            risk_out,
            state["candidate_calcs"],  # type: ignore[arg-type]
            state["allocation_audit"],  # type: ignore[arg-type]
        )
        prov_list.append(prov)
        return {"boss_output": out, "provenance": prov_list}

    def final_guard_node(state: CommitteeState) -> dict:
        guard = apply_deterministic_guard(
            resolved=state["resolved"],
            portfolio=state["portfolio"],
            candidate_calcs=state["candidate_calcs"],  # type: ignore[arg-type]
            allocation_audit=state["allocation_audit"],  # type: ignore[arg-type]
            risk_output=state.get("risk_output"),
            boss_output=state.get("boss_output"),
            provenance=state.get("provenance", []),
        )
        return {"guard_result": guard}

    builder = StateGraph(CommitteeState)
    builder.add_node("gain", gain_node)
    builder.add_node("habits", habits_node)
    builder.add_node("deterministic_calc", deterministic_calc_node)
    builder.add_node("risk", risk_node)
    builder.add_node("boss", boss_node)
    builder.add_node("final_guard", final_guard_node)

    builder.add_edge(START, "gain")
    builder.add_edge("gain", "habits")
    builder.add_edge("habits", "deterministic_calc")
    builder.add_edge("deterministic_calc", "risk")
    builder.add_edge("risk", "boss")
    builder.add_edge("boss", "final_guard")
    builder.add_edge("final_guard", END)

    return builder.compile()


def evaluate_symbol_with_graph(
    compiled_graph,
    resolved: ResolvedSymbol,
    portfolio: PortfolioConfig,
    packet: MarketDataPacket,
    indicators: IndicatorSnapshot,
    chart_series: list[ChartDataPoint],
) -> SymbolReport:
    """Execute the compiled LangGraph committee for a validated symbol and build SymbolReport."""
    initial_state: CommitteeState = {
        "resolved": resolved,
        "portfolio": portfolio,
        "market_packet": packet,
        "indicators": indicators,
        "chart_series": chart_series,
        "provenance": [],
        "warnings": list(packet.data_warnings) + list(indicators.warnings),
        "errors": [],
    }
    final_state = compiled_graph.invoke(initial_state)

    guard: Optional[DeterministicGuardResult] = final_state.get("guard_result")
    boss_out: Optional[BossOutput] = final_state.get("boss_output")
    provenance: list[AgentProvenance] = final_state.get("provenance", [])

    verdict = guard.final_verdict if guard else Verdict.NO_DECISION
    outlook = (
        boss_out.daily_outlook
        if boss_out is not None
        else "No analytical outlook available due to incomplete committee evaluation."
    )
    all_warnings = list(dict.fromkeys(initial_state["warnings"] + (guard.warnings if guard else [])))
    all_errors = [p.error for p in provenance if p.status == AgentStatus.FAILED and p.error]

    return SymbolReport(
        symbol=resolved.symbol,
        exchange=resolved.exchange,
        ticker=resolved.ticker,
        asset_class=resolved.asset_class,
        sector=resolved.sector,
        groups=resolved.groups,
        group_names=resolved.group_names,
        is_holding=resolved.is_holding,
        holding_quantity=resolved.holding.quantity if resolved.holding else None,
        holding_buy_price=resolved.holding.buy_price if resolved.holding else None,
        verdict=verdict,
        daily_outlook=outlook,
        market_data_meta={
            "source": packet.source,
            "auto_adjust": packet.auto_adjust,
            "timeframe": packet.timeframe,
            "session_date": packet.session_date,
            "fetched_at": packet.fetched_at,
            "freshness_status": packet.freshness_status,
            "is_delayed_or_eod": packet.is_delayed_or_eod,
            "session_count": packet.session_count,
            "latest_close": packet.latest_close,
            "prev_close": packet.prev_close,
            "price_change_pct": packet.price_change_pct,
            "volume_latest": packet.volume_latest,
            "optional_fields": {k: v.model_dump() for k, v in packet.optional_fields.items()},
        },
        indicators=indicators,
        candidate_calculations=final_state.get("candidate_calcs"),
        cost_tax_audit=final_state.get("cost_tax_audit"),
        allocation_audit=final_state.get("allocation_audit"),
        guard_result=guard,
        gain_output=final_state.get("gain_output"),
        habits_output=final_state.get("habits_output"),
        risk_output=final_state.get("risk_output"),
        boss_output=boss_out,
        provenance=provenance,
        chart_series=chart_series,
        warnings=all_warnings,
        errors=all_errors,
    )
