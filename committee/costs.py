"""Configurable Indian brokerage, statutory charges, and scenario tax estimation."""

from __future__ import annotations

from typing import Optional

from committee.schemas import (
    AssetClass,
    CostTaxAudit,
    CostTaxProfile,
    HoldingType,
    ItemizedCharges,
)


def _missing_charge_fields(profile: CostTaxProfile, is_intraday: bool) -> list[str]:
    required = [
        ("brokerage_pct", profile.brokerage_pct),
        ("brokerage_flat_per_order", profile.brokerage_flat_per_order),
        ("stamp_duty_buy_pct", profile.stamp_duty_buy_pct),
        ("exchange_txn_pct", profile.exchange_txn_pct),
        ("sebi_turnover_pct", profile.sebi_turnover_pct),
        ("ipft_pct", profile.ipft_pct),
        ("gst_pct", profile.gst_pct),
    ]
    if is_intraday:
        required.append(("stt_intraday_sell_pct", profile.stt_intraday_sell_pct))
    else:
        required.append(("stt_delivery_pct", profile.stt_delivery_pct))
    return [name for name, val in required if val is None]


def estimate_acquisition_charges(
    buy_notional_inr: float,
    profile: Optional[CostTaxProfile],
    holding_type: HoldingType = HoldingType.SWING,
) -> tuple[Optional[float], list[str]]:
    """Estimate buy-leg charges in INR. Returns None if profile or required rates are missing."""
    if buy_notional_inr <= 0:
        return 0.0, []
    if profile is None:
        return None, ["Cost/tax profile is missing; acquisition charges are N/A (not assumed zero)."]

    is_intraday = holding_type == HoldingType.INTRADAY
    missing = _missing_charge_fields(profile, is_intraday=is_intraday)
    if missing:
        return None, [f"Missing charge assumptions ({', '.join(missing)}); charges marked N/A."]

    brokerage = (buy_notional_inr * (profile.brokerage_pct or 0.0) / 100.0) + (
        profile.brokerage_flat_per_order or 0.0
    )
    stt = 0.0 if is_intraday else (buy_notional_inr * (profile.stt_delivery_pct or 0.0) / 100.0)
    stamp_duty = buy_notional_inr * (profile.stamp_duty_buy_pct or 0.0) / 100.0
    exchange_txn = buy_notional_inr * (profile.exchange_txn_pct or 0.0) / 100.0
    sebi = buy_notional_inr * (profile.sebi_turnover_pct or 0.0) / 100.0
    ipft = buy_notional_inr * (profile.ipft_pct or 0.0) / 100.0

    if profile.gst_base == "brokerage_only":
        gst_base = brokerage
    else:
        gst_base = brokerage + exchange_txn + sebi + ipft
    gst = gst_base * (profile.gst_pct or 0.0) / 100.0

    total = round(brokerage + stt + stamp_duty + exchange_txn + sebi + ipft + gst, 2)
    return total, []


def compute_cost_tax_audit(
    entry_price: Optional[float],
    stop_price: Optional[float],
    target_price: Optional[float],
    quantity: int,
    profile: Optional[CostTaxProfile],
    asset_class: AssetClass = AssetClass.EQUITY,
    holding_type: HoldingType = HoldingType.SWING,
) -> CostTaxAudit:
    """Compute itemized round-trip charges, pre-tax net P&L, and scenario tax estimate."""
    warnings: list[str] = []
    if entry_price is None or quantity <= 0:
        return CostTaxAudit(
            tax_applicability_note="No active position quantity for scenario cost/tax audit.",
            warnings=["Scenario cost/tax audit skipped because quantity is 0 or entry is unavailable."],
        )

    buy_notional = round(entry_price * quantity, 2)
    sell_notional_target = round((target_price or entry_price) * quantity, 2)
    gross_target = round((target_price - entry_price) * quantity, 2) if target_price is not None else None
    gross_stop = round((stop_price - entry_price) * quantity, 2) if stop_price is not None else None

    if profile is None:
        warnings.append("Cost/tax profile unavailable; charges and post-cost P&L are N/A (not assumed zero).")
        return CostTaxAudit(
            scenario_notional_inr=buy_notional,
            gross_pnl_target_inr=gross_target,
            gross_pnl_stop_inr=gross_stop,
            tax_applicability_note="Unavailable: no cost/tax profile configured.",
            warnings=warnings,
        )

    is_intraday = holding_type == HoldingType.INTRADAY
    missing = _missing_charge_fields(profile, is_intraday=is_intraday)
    if missing:
        warnings.append(
            f"Incomplete charge profile ({', '.join(missing)}); charges marked N/A instead of zero."
        )
        return CostTaxAudit(
            scenario_notional_inr=buy_notional,
            gross_pnl_target_inr=gross_target,
            gross_pnl_stop_inr=gross_stop,
            tax_applicability_note="Unavailable due to missing charge parameters.",
            warnings=warnings,
        )

    total_turnover = buy_notional + sell_notional_target
    brokerage = round(
        (total_turnover * (profile.brokerage_pct or 0.0) / 100.0) + (2.0 * (profile.brokerage_flat_per_order or 0.0)),
        2,
    )
    if is_intraday:
        stt = round(sell_notional_target * (profile.stt_intraday_sell_pct or 0.0) / 100.0, 2)
    else:
        stt = round(total_turnover * (profile.stt_delivery_pct or 0.0) / 100.0, 2)
    stamp_duty = round(buy_notional * (profile.stamp_duty_buy_pct or 0.0) / 100.0, 2)
    exchange_txn = round(total_turnover * (profile.exchange_txn_pct or 0.0) / 100.0, 2)
    sebi_turnover = round(total_turnover * (profile.sebi_turnover_pct or 0.0) / 100.0, 2)
    ipft = round(total_turnover * (profile.ipft_pct or 0.0) / 100.0, 2)

    if profile.gst_base == "brokerage_only":
        gst_base = round(brokerage, 2)
    else:
        gst_base = round(brokerage + exchange_txn + sebi_turnover + ipft, 2)
    gst = round(gst_base * (profile.gst_pct or 0.0) / 100.0, 2)
    total_charges = round(brokerage + stt + stamp_duty + exchange_txn + sebi_turnover + ipft + gst, 2)

    charges = ItemizedCharges(
        profile_name=profile.profile_name,
        brokerage=brokerage,
        stt=stt,
        stamp_duty=stamp_duty,
        exchange_txn=exchange_txn,
        sebi_turnover=sebi_turnover,
        ipft=ipft,
        gst=gst,
        gst_base_amount=gst_base,
        total_charges=total_charges,
        assumptions_notes=[
            profile.notes,
            f"GST ({profile.gst_pct}%) applied to {profile.gst_base}, never to full trade notional.",
        ],
    )

    pre_tax_target = round(gross_target - total_charges, 2) if gross_target is not None else None
    pre_tax_stop = round(gross_stop - total_charges, 2) if gross_stop is not None else None

    estimated_tax: Optional[float] = None
    tax_rate: Optional[float] = None
    post_tax_target: Optional[float] = None

    if asset_class == AssetClass.COMMODITY_ETF:
        tax_note = (
            "N/A: Equity STCG/LTCG assumptions are not automatically applied to commodity ETFs "
            "(GoldBees/SilverBees); review applicable capital gains rules."
        )
        warnings.append(tax_note)
    elif is_intraday:
        tax_note = (
            "N/A: Intraday equity income is speculative business income, not STCG; "
            "FinOrbit does not label intraday income as STCG."
        )
        warnings.append(tax_note)
    elif not profile.apply_equity_tax_example or profile.equity_stcg_tax_pct is None:
        tax_note = "N/A: Equity tax example disabled or STCG rate not configured."
        warnings.append(tax_note)
    else:
        tax_rate = profile.equity_stcg_tax_pct
        tax_note = (
            f"User-reviewable example STCG rate ({tax_rate}%) applied to positive pre-tax target gain only; "
            "not personal tax advice."
        )
        if pre_tax_target is not None:
            estimated_tax = round(max(0.0, pre_tax_target) * tax_rate / 100.0, 2)
            post_tax_target = round(pre_tax_target - estimated_tax, 2)

    return CostTaxAudit(
        scenario_notional_inr=buy_notional,
        gross_pnl_target_inr=gross_target,
        gross_pnl_stop_inr=gross_stop,
        charges_round_trip=charges,
        pre_tax_net_pnl_target_inr=pre_tax_target,
        pre_tax_net_pnl_stop_inr=pre_tax_stop,
        estimated_tax_inr=estimated_tax,
        tax_rate_applied_pct=tax_rate,
        tax_applicability_note=tax_note,
        post_cost_post_tax_target_inr=post_tax_target,
        warnings=warnings,
    )
