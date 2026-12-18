"""Deterministic position sizing, allocation guardrails, and fail-closed verdict guards."""

from __future__ import annotations

import math
from typing import Optional

from committee.costs import estimate_acquisition_charges
from committee.schemas import (
    AgentProvenance,
    AgentStatus,
    AllocationAudit,
    BossOutput,
    CandidateCalculations,
    DeterministicGuardResult,
    GainOutput,
    HabitsOutput,
    HoldingType,
    PortfolioConfig,
    ResolvedSymbol,
    RiskOutput,
    Verdict,
)


def _is_finite_positive(val: Optional[float]) -> bool:
    return val is not None and math.isfinite(val) and val > 0.0


def _select_proposed_levels(
    gain: Optional[GainOutput],
    habits: Optional[HabitsOutput],
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    if habits is not None and (
        _is_finite_positive(habits.refined_entry)
        and _is_finite_positive(habits.refined_stop)
        and _is_finite_positive(habits.refined_target)
    ):
        return habits.refined_entry, habits.refined_stop, habits.refined_target
    if gain is not None:
        return gain.proposed_entry, gain.proposed_stop, gain.proposed_target
    return None, None, None


def compute_trim_details(holding_qty: int, requested_pct: Optional[float], default_pct: float) -> tuple[int, float]:
    """Compute integer trim quantity and actual trim percentage, rounded to nearest integer and clamped."""
    if holding_qty <= 0:
        return 0, 0.0
    pct = requested_pct if (requested_pct is not None and 0.0 < requested_pct <= 100.0) else default_pct
    raw_qty = holding_qty * (pct / 100.0)
    trim_qty = max(1, min(holding_qty, int(round(raw_qty))))
    actual_pct = round((trim_qty / holding_qty) * 100.0, 2)
    return trim_qty, actual_pct


def compute_candidate_calculations(
    resolved: ResolvedSymbol,
    portfolio: PortfolioConfig,
    gain: Optional[GainOutput],
    habits: Optional[HabitsOutput],
) -> CandidateCalculations:
    """Compute authoritative reward/risk, risk-budget sizing, cash-constrained sizing, and trim math."""
    finances = portfolio.user_finances
    settings = portfolio.analysis_settings
    warnings: list[str] = []

    if resolved.is_holding and resolved.holding is not None:
        holding = resolved.holding
        trim_qty, trim_pct = compute_trim_details(holding.quantity, None, settings.default_trim_pct)
        return CandidateCalculations(
            is_holding=True,
            minimum_reward_risk=settings.minimum_reward_risk,
            risk_budget_inr=round(finances.free_cash_for_trading * finances.risk_tolerance_per_trade_pct / 100.0, 2),
            free_cash_for_trading_inr=finances.free_cash_for_trading,
            eligibility_passed=True,
            trim_quantity=trim_qty,
            trim_actual_pct=trim_pct,
            warnings=[
                "Existing holding evaluated for HOLD/TRIM/EXIT without inventing a new-entry setup.",
                f"Default trim rounding: {trim_qty} of {holding.quantity} shares ({trim_pct}%).",
            ],
        )

    entry, stop, target = _select_proposed_levels(gain, habits)
    errors: list[str] = []

    if not _is_finite_positive(entry):
        errors.append("Proposed entry price must be finite and positive.")
    if not _is_finite_positive(stop):
        errors.append("Proposed stop-loss price must be finite and positive.")
    if not _is_finite_positive(target):
        errors.append("Proposed target price must be finite and positive.")

    risk_per_share: Optional[float] = None
    reward_per_share: Optional[float] = None
    reward_risk: Optional[float] = None

    if not errors and entry is not None and stop is not None and target is not None:
        if entry <= stop:
            errors.append("Invalid scenario levels: entry must be strictly greater than stop.")
        if target <= entry:
            errors.append("Invalid scenario levels: target must be strictly greater than entry.")
        if not errors:
            risk_per_share = round(entry - stop, 4)
            reward_per_share = round(target - entry, 4)
            reward_risk = round(reward_per_share / risk_per_share, 4)
            if reward_risk < settings.minimum_reward_risk:
                errors.append(
                    f"Reward/risk {reward_risk:.2f} is below minimum threshold {settings.minimum_reward_risk:.2f}."
                )

    risk_budget = round(finances.free_cash_for_trading * finances.risk_tolerance_per_trade_pct / 100.0, 2)
    qty_by_risk = 0
    qty_by_cash = 0
    final_qty = 0
    acq_costs: Optional[float] = None
    total_cash_req: Optional[float] = None
    notional = 0.0

    if risk_per_share and risk_per_share > 0 and entry and entry > 0:
        qty_by_risk = max(0, int(math.floor(risk_budget / risk_per_share)))
        qty_by_cash = max(0, int(math.floor(finances.free_cash_for_trading / entry)))
        final_qty = min(qty_by_risk, qty_by_cash)

        # Recheck acquisition costs and reduce quantity safely if total cash exceeds free cash
        while final_qty > 0:
            candidate_notional = round(final_qty * entry, 2)
            est_cost, cost_warnings = estimate_acquisition_charges(
                candidate_notional, portfolio.cost_tax_profile, HoldingType.SWING
            )
            if cost_warnings:
                warnings.extend(cost_warnings)
            cost_val = est_cost if est_cost is not None else 0.0
            if candidate_notional + cost_val <= finances.free_cash_for_trading:
                notional = candidate_notional
                acq_costs = est_cost
                total_cash_req = round(candidate_notional + cost_val, 2)
                break
            final_qty -= 1

        if final_qty <= 0:
            errors.append("Final permitted integer quantity is 0 after risk, cash, and acquisition-cost checks.")
    elif not errors:
        errors.append("Cannot compute position size without valid entry and risk per share.")

    eligibility_passed = len(errors) == 0 and final_qty > 0
    warnings.append(
        "Stop-losses and targets are conditional scenarios, not guaranteed execution prices; gaps and slippage can occur."
    )

    return CandidateCalculations(
        is_holding=False,
        entry_price=round(entry, 2) if entry is not None else None,
        stop_price=round(stop, 2) if stop is not None else None,
        target_price=round(target, 2) if target is not None else None,
        risk_per_share=round(risk_per_share, 2) if risk_per_share is not None else None,
        reward_per_share=round(reward_per_share, 2) if reward_per_share is not None else None,
        reward_risk=round(reward_risk, 2) if reward_risk is not None else None,
        minimum_reward_risk=settings.minimum_reward_risk,
        risk_budget_inr=risk_budget,
        quantity_by_risk=qty_by_risk,
        quantity_by_cash=qty_by_cash,
        final_quantity=final_qty,
        scenario_notional_inr=notional,
        estimated_acquisition_costs_inr=acq_costs,
        total_cash_required_inr=total_cash_req,
        free_cash_for_trading_inr=finances.free_cash_for_trading,
        level_validation_errors=errors,
        eligibility_passed=eligibility_passed,
        warnings=warnings,
    )


def compute_allocation_audit(
    resolved: ResolvedSymbol,
    portfolio: PortfolioConfig,
    candidate_calcs: CandidateCalculations,
    latest_close: Optional[float],
) -> AllocationAudit:
    """Compute sector and single-holding concentration checks against tracked equity + free cash."""
    warnings: list[str] = []
    settings = portfolio.analysis_settings
    free_cash = portfolio.user_finances.free_cash_for_trading

    holdings_total_inr = 0.0
    sector_exposure_inr = 0.0
    target_sector = resolved.sector

    for h in portfolio.current_holdings:
        val = h.buy_price * h.quantity
        holdings_total_inr += val
        if target_sector and h.sector and h.sector.strip().lower() == target_sector.strip().lower():
            sector_exposure_inr += val

    denominator = round(holdings_total_inr + free_cash, 2)
    if denominator <= 0:
        warnings.append("Allocation denominator is 0; cannot evaluate concentration limits.")
        return AllocationAudit(
            sector=target_sector,
            denominator_inr=denominator,
            max_sector_allocation_pct=settings.max_sector_allocation_pct,
            max_single_holding_pct=settings.max_single_holding_pct,
            warnings=warnings,
        )

    if resolved.is_holding and resolved.holding is not None:
        ref_price = latest_close if (latest_close and latest_close > 0) else resolved.holding.buy_price
        position_val = round(ref_price * resolved.holding.quantity, 2)
        proposed_sector_val = round(sector_exposure_inr, 2)
    else:
        position_val = round(candidate_calcs.scenario_notional_inr, 2)
        proposed_sector_val = round(sector_exposure_inr + position_val, 2)

    single_pct = round((position_val / denominator) * 100.0, 2)
    single_ok = single_pct <= settings.max_single_holding_pct
    if not single_ok:
        warnings.append(
            f"Single-holding exposure {single_pct:.2f}% exceeds limit {settings.max_single_holding_pct:.2f}%."
        )

    sector_pct: Optional[float] = None
    sector_ok: Optional[bool] = None
    if not target_sector:
        warnings.append("Sector metadata missing; sector allocation check is N/A (not counted as passed).")
    elif not resolved.equity_assumptions_applicable:
        sector_pct = round((proposed_sector_val / denominator) * 100.0, 2)
        sector_ok = sector_pct <= settings.max_sector_allocation_pct
        warnings.append(
            f"Asset class {resolved.asset_class.value}: equity sector concentration rules reviewed for reference only."
        )
    else:
        sector_pct = round((proposed_sector_val / denominator) * 100.0, 2)
        sector_ok = sector_pct <= settings.max_sector_allocation_pct
        if not sector_ok:
            warnings.append(
                f"Sector '{target_sector}' allocation {sector_pct:.2f}% exceeds {settings.max_sector_allocation_pct:.2f}%."
            )

    return AllocationAudit(
        sector=target_sector,
        current_sector_exposure_inr=round(sector_exposure_inr, 2),
        proposed_sector_exposure_inr=proposed_sector_val,
        denominator_inr=denominator,
        sector_allocation_pct=sector_pct,
        max_sector_allocation_pct=settings.max_sector_allocation_pct,
        sector_check_passed=sector_ok,
        single_holding_pct=single_pct,
        max_single_holding_pct=settings.max_single_holding_pct,
        single_holding_check_passed=single_ok,
        warnings=warnings,
    )


def apply_deterministic_guard(
    resolved: ResolvedSymbol,
    portfolio: PortfolioConfig,
    candidate_calcs: CandidateCalculations,
    allocation_audit: AllocationAudit,
    risk_output: Optional[RiskOutput],
    boss_output: Optional[BossOutput],
    provenance: list[AgentProvenance],
) -> DeterministicGuardResult:
    """Enforce fail-closed verdict rules and override unsafe Boss INVEST recommendations."""
    hard_failures: list[str] = []
    warnings: list[str] = list(candidate_calcs.warnings) + list(allocation_audit.warnings)

    failed_agents = [p.agent_name for p in provenance if p.status != AgentStatus.SUCCESS]
    if failed_agents or boss_output is None or risk_output is None:
        reason = f"Required agent(s) did not succeed: {', '.join(failed_agents) or 'missing output'}."
        hard_failures.append(reason)
        return DeterministicGuardResult(
            requested_verdict=boss_output.requested_verdict if boss_output else Verdict.NO_DECISION,
            final_verdict=Verdict.NO_DECISION,
            overridden=True,
            override_reasons=[reason],
            final_quantity=0,
            hard_failures=hard_failures,
            warnings=warnings,
        )

    requested = boss_output.requested_verdict
    override_reasons: list[str] = []

    if resolved.is_holding and resolved.holding is not None:
        if requested not in {Verdict.HOLD, Verdict.TRIM, Verdict.EXIT}:
            override_reasons.append(
                f"Verdict {requested.value} is invalid for an existing holding; overridden to HOLD."
            )
            final_verdict = Verdict.HOLD
        else:
            final_verdict = requested

        trim_qty: Optional[int] = None
        trim_pct: Optional[float] = None
        if final_verdict == Verdict.TRIM:
            trim_qty, trim_pct = compute_trim_details(
                resolved.holding.quantity,
                boss_output.trim_pct_requested,
                portfolio.analysis_settings.default_trim_pct,
            )

        return DeterministicGuardResult(
            requested_verdict=requested,
            final_verdict=final_verdict,
            overridden=bool(override_reasons),
            override_reasons=override_reasons,
            final_quantity=resolved.holding.quantity,
            trim_quantity=trim_qty,
            trim_actual_pct=trim_pct,
            warnings=warnings,
        )

    # New-entry / target candidate
    if requested not in {Verdict.INVEST, Verdict.AVOID}:
        override_reasons.append(
            f"Verdict {requested.value} is invalid for a non-holding; overridden to AVOID."
        )
        return DeterministicGuardResult(
            requested_verdict=requested,
            final_verdict=Verdict.AVOID,
            overridden=True,
            override_reasons=override_reasons,
            final_quantity=0,
            warnings=warnings,
        )

    if requested == Verdict.INVEST:
        if not candidate_calcs.eligibility_passed:
            override_reasons.extend(candidate_calcs.level_validation_errors or ["Candidate eligibility failed."])
        if not risk_output.approves_trade_risk:
            override_reasons.append("Risk agent did not approve trade risk.")
        if allocation_audit.sector_check_passed is False:
            override_reasons.append("Sector allocation limit exceeded.")
        if allocation_audit.single_holding_check_passed is False:
            override_reasons.append("Single-holding concentration limit exceeded.")

        if override_reasons:
            return DeterministicGuardResult(
                requested_verdict=requested,
                final_verdict=Verdict.AVOID,
                overridden=True,
                override_reasons=override_reasons,
                final_quantity=0,
                hard_failures=override_reasons,
                warnings=warnings,
            )

        return DeterministicGuardResult(
            requested_verdict=requested,
            final_verdict=Verdict.INVEST,
            overridden=False,
            final_quantity=candidate_calcs.final_quantity,
            warnings=warnings,
        )

    return DeterministicGuardResult(
        requested_verdict=requested,
        final_verdict=Verdict.AVOID,
        overridden=False,
        final_quantity=0,
        warnings=warnings,
    )
