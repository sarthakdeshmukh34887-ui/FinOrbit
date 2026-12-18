"""Pydantic v2 schemas for configuration, market data, agents, calculations, and reports."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class Exchange(str, Enum):
    NSE = "NSE"
    BSE = "BSE"


class HoldingType(str, Enum):
    SWING = "SWING"
    INTRADAY = "INTRADAY"
    LONG_TERM = "LONG_TERM"


class AssetClass(str, Enum):
    EQUITY = "EQUITY"
    EQUITY_ETF = "EQUITY_ETF"
    COMMODITY_ETF = "COMMODITY_ETF"


class Verdict(str, Enum):
    INVEST = "INVEST"
    AVOID = "AVOID"
    HOLD = "HOLD"
    TRIM = "TRIM"
    EXIT = "EXIT"
    NO_DECISION = "NO_DECISION"


class AgentStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class ProviderName(str, Enum):
    GEMINI = "gemini"


class UserFinances(BaseModel):
    total_liquid_bank_balance: float = Field(gt=0, description="Total liquid bank balance in INR (not total net worth)")
    free_cash_for_trading: float = Field(ge=0, description="Available trading cash in INR")
    risk_tolerance_per_trade_pct: float = Field(gt=0, le=10.0, default=1.5)

    @model_validator(mode="after")
    def check_cash_vs_bank(self) -> "UserFinances":
        if self.free_cash_for_trading > self.total_liquid_bank_balance * 10:
            # Allow user flexibility, but guard against negative/impossible values already handled by ge=0
            pass
        return self


class AnalysisSettings(BaseModel):
    minimum_reward_risk: float = Field(default=3.0, ge=1.0)
    max_sector_allocation_pct: float = Field(default=25.0, gt=0, le=100.0)
    max_single_holding_pct: float = Field(default=20.0, gt=0, le=100.0)
    default_trim_pct: float = Field(default=50.0, gt=0, le=100.0)
    history_period: str = Field(default="2y")
    recent_analysis_sessions: int = Field(default=126, ge=20, le=500)


class CostTaxProfile(BaseModel):
    profile_name: str = Field(default="indian_delivery_equity_example")
    notes: str = Field(default="User-reviewable example assumptions only; not tax or legal advice.")
    brokerage_pct: Optional[float] = Field(default=0.0, ge=0.0)
    brokerage_flat_per_order: Optional[float] = Field(default=20.0, ge=0.0)
    stt_delivery_pct: Optional[float] = Field(default=0.1, ge=0.0)
    stt_intraday_sell_pct: Optional[float] = Field(default=0.025, ge=0.0)
    stamp_duty_buy_pct: Optional[float] = Field(default=0.015, ge=0.0)
    exchange_txn_pct: Optional[float] = Field(default=0.00297, ge=0.0)
    sebi_turnover_pct: Optional[float] = Field(default=0.0001, ge=0.0)
    ipft_pct: Optional[float] = Field(default=0.0001, ge=0.0)
    gst_pct: Optional[float] = Field(default=18.0, ge=0.0)
    gst_base: Literal["brokerage_plus_exchange_sebi", "brokerage_only"] = Field(
        default="brokerage_plus_exchange_sebi"
    )
    equity_stcg_tax_pct: Optional[float] = Field(default=20.0, ge=0.0, le=100.0)
    equity_ltcg_tax_pct: Optional[float] = Field(default=12.5, ge=0.0, le=100.0)
    apply_equity_tax_example: bool = Field(default=True)


class HoldingItem(BaseModel):
    symbol: str = Field(min_length=1)
    exchange: Exchange = Field(default=Exchange.NSE)
    buy_price: float = Field(gt=0)
    quantity: int = Field(gt=0)
    holding_type: HoldingType = Field(default=HoldingType.SWING)
    buy_date: Optional[str] = Field(default=None)
    sector: Optional[str] = Field(default=None)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return value.strip().upper()


class TargetWatchlistItem(BaseModel):
    symbol: str = Field(min_length=1)
    exchange: Exchange = Field(default=Exchange.NSE)
    sector: Optional[str] = Field(default=None)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return value.strip().upper()


class PortfolioConfig(BaseModel):
    user_finances: UserFinances
    analysis_settings: AnalysisSettings = Field(default_factory=AnalysisSettings)
    cost_tax_profile: Optional[CostTaxProfile] = Field(default_factory=CostTaxProfile)
    current_holdings: list[HoldingItem] = Field(default_factory=list)
    target_watchlist: list[TargetWatchlistItem] = Field(default_factory=list)


class CorporateActionAlias(BaseModel):
    status: str
    related_symbols: list[str] = Field(default_factory=list)
    effective_date: Optional[str] = None
    warning: str


class AssetClassification(BaseModel):
    asset_class: AssetClass = AssetClass.EQUITY
    sector: Optional[str] = None
    equity_assumptions_applicable: bool = True


class StockUniverseGroup(BaseModel):
    id: str
    name: str
    enabled: bool = True
    category: Optional[str] = None
    notes: Optional[str] = None
    symbols: list[str] = Field(default_factory=list)


class IndividualSymbolConfig(BaseModel):
    symbol: str
    exchange: Exchange = Exchange.NSE
    sector: Optional[str] = None

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        return value.strip().upper()


class StockUniverseConfig(BaseModel):
    version: str = "1.0.0"
    default_exchange: Exchange = Exchange.NSE
    notes: str = ""
    corporate_action_aliases: dict[str, CorporateActionAlias] = Field(default_factory=dict)
    asset_classifications: dict[str, AssetClassification] = Field(default_factory=dict)
    symbol_notes: dict[str, str] = Field(default_factory=dict)
    groups: list[StockUniverseGroup] = Field(default_factory=list)
    individual_symbols: list[IndividualSymbolConfig] = Field(default_factory=list)


class ResolvedSymbol(BaseModel):
    symbol: str
    exchange: Exchange = Exchange.NSE
    ticker: str
    asset_class: AssetClass = AssetClass.EQUITY
    equity_assumptions_applicable: bool = True
    sector: Optional[str] = None
    groups: list[str] = Field(default_factory=list)
    group_names: list[str] = Field(default_factory=list)
    is_holding: bool = False
    holding: Optional[HoldingItem] = None
    corporate_action_warning: Optional[str] = None
    notes: Optional[str] = None


class UniverseCoverageReport(BaseModel):
    requested_count: int = 0
    resolved_count: int = 0
    duplicate_count: int = 0
    analyzed_count: int = 0
    no_data_count: int = 0
    unresolved_count: int = 0
    corporate_action_review_count: int = 0
    unresolved_symbols: list[str] = Field(default_factory=list)
    no_data_symbols: list[str] = Field(default_factory=list)
    duplicate_notes: list[str] = Field(default_factory=list)
    limitations_notice: str = (
        "Curated group lists are seeds, not guaranteed exhaustive or permanently current group classifications."
    )


class OHLCVBar(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class OptionalMarketFieldStatus(BaseModel):
    available: bool = False
    value: Optional[Any] = None
    source: Optional[str] = None
    note: str = "Unavailable"


class MarketDataPacket(BaseModel):
    symbol: str
    exchange: Exchange
    ticker: str
    source: str = "yfinance"
    auto_adjust: bool = True
    timeframe: str = "1d"
    session_date: Optional[str] = None
    fetched_at: str
    freshness_status: str = "EOD_OR_DELAYED"
    is_delayed_or_eod: bool = True
    session_count: int = 0
    latest_close: Optional[float] = None
    prev_close: Optional[float] = None
    price_change_pct: Optional[float] = None
    volume_latest: Optional[float] = None
    bars: list[OHLCVBar] = Field(default_factory=list)
    optional_fields: dict[str, OptionalMarketFieldStatus] = Field(default_factory=dict)
    data_warnings: list[str] = Field(default_factory=list)
    error: Optional[str] = None
    valid: bool = False


class IndicatorSnapshot(BaseModel):
    latest_close: Optional[float] = None
    rsi_14: Optional[float] = None
    atr_14: Optional[float] = None
    ema_20: Optional[float] = None
    ema_200: Optional[float] = None
    ema_200_available: bool = False
    rolling_vwap_20: Optional[float] = None
    support_levels: list[float] = Field(default_factory=list)
    resistance_levels: list[float] = Field(default_factory=list)
    price_vs_ema20_pct: Optional[float] = None
    price_vs_ema200_pct: Optional[float] = None
    recent_high_20d: Optional[float] = None
    recent_low_20d: Optional[float] = None
    recent_return_20d_pct: Optional[float] = None
    recent_return_126d_pct: Optional[float] = None
    ma_location_summary: str = "Unavailable"
    warnings: list[str] = Field(default_factory=list)


class GainOutput(BaseModel):
    thesis: str
    trend_assessment: str
    momentum_assessment: str
    proposed_entry: Optional[float] = None
    proposed_stop: Optional[float] = None
    proposed_target: Optional[float] = None
    invalidation_condition: str
    uncertainties: list[str] = Field(default_factory=list)
    evidence_notes: list[str] = Field(default_factory=list)


class HabitsOutput(BaseModel):
    critique: str
    agrees_with_gain: bool
    timing_assessment: str
    extension_risk: str
    gap_up_risk: str
    overbought_assessment: str
    false_break_risk: str
    ma_location_assessment: str
    refined_entry: Optional[float] = None
    refined_stop: Optional[float] = None
    refined_target: Optional[float] = None
    refinement_rationale: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)


class RiskOutput(BaseModel):
    risk_assessment: str
    stop_loss_review: str
    cash_and_sizing_review: str
    concentration_review: str
    allocation_warnings: list[str] = Field(default_factory=list)
    data_quality_concerns: list[str] = Field(default_factory=list)
    holding_exposure_review: Optional[str] = None
    approves_trade_risk: bool


class BossOutput(BaseModel):
    synthesis: str
    agreement_summary: str
    disagreement_summary: str
    requested_verdict: Verdict
    action_conditions: str
    daily_outlook: str
    trim_pct_requested: Optional[float] = None
    key_risks: list[str] = Field(default_factory=list)


class AgentProvenance(BaseModel):
    agent_name: Literal["Gain", "Habits", "Risk", "Boss"]
    role_title: str
    provider: ProviderName
    credential_profile: str
    model: str
    status: AgentStatus
    attempt_count: int = 0
    latency_ms: Optional[float] = None
    error: Optional[str] = None
    transcript: Optional[str] = None


class CandidateCalculations(BaseModel):
    is_holding: bool
    entry_price: Optional[float] = None
    stop_price: Optional[float] = None
    target_price: Optional[float] = None
    risk_per_share: Optional[float] = None
    reward_per_share: Optional[float] = None
    reward_risk: Optional[float] = None
    minimum_reward_risk: float = 3.0
    risk_budget_inr: float = 0.0
    quantity_by_risk: int = 0
    quantity_by_cash: int = 0
    final_quantity: int = 0
    scenario_notional_inr: float = 0.0
    estimated_acquisition_costs_inr: Optional[float] = None
    total_cash_required_inr: Optional[float] = None
    free_cash_for_trading_inr: float = 0.0
    level_validation_errors: list[str] = Field(default_factory=list)
    eligibility_passed: bool = False
    trim_quantity: Optional[int] = None
    trim_actual_pct: Optional[float] = None
    warnings: list[str] = Field(default_factory=list)


class ItemizedCharges(BaseModel):
    profile_name: str
    brokerage: Optional[float] = None
    stt: Optional[float] = None
    stamp_duty: Optional[float] = None
    exchange_txn: Optional[float] = None
    sebi_turnover: Optional[float] = None
    ipft: Optional[float] = None
    gst: Optional[float] = None
    gst_base_amount: Optional[float] = None
    total_charges: Optional[float] = None
    assumptions_notes: list[str] = Field(default_factory=list)


class CostTaxAudit(BaseModel):
    scenario_notional_inr: Optional[float] = None
    gross_pnl_target_inr: Optional[float] = None
    gross_pnl_stop_inr: Optional[float] = None
    charges_round_trip: Optional[ItemizedCharges] = None
    pre_tax_net_pnl_target_inr: Optional[float] = None
    pre_tax_net_pnl_stop_inr: Optional[float] = None
    estimated_tax_inr: Optional[float] = None
    tax_rate_applied_pct: Optional[float] = None
    tax_applicability_note: str = "Unavailable"
    post_cost_post_tax_target_inr: Optional[float] = None
    warnings: list[str] = Field(default_factory=list)


class AllocationAudit(BaseModel):
    sector: Optional[str] = None
    current_sector_exposure_inr: float = 0.0
    proposed_sector_exposure_inr: float = 0.0
    denominator_description: str = "Total tracked equity/ETF portfolio value plus free cash for trading (not total net worth)"
    denominator_inr: Optional[float] = None
    sector_allocation_pct: Optional[float] = None
    max_sector_allocation_pct: float = 25.0
    sector_check_passed: Optional[bool] = None
    single_holding_pct: Optional[float] = None
    max_single_holding_pct: float = 20.0
    single_holding_check_passed: Optional[bool] = None
    warnings: list[str] = Field(default_factory=list)


class DeterministicGuardResult(BaseModel):
    requested_verdict: Verdict
    final_verdict: Verdict
    overridden: bool = False
    override_reasons: list[str] = Field(default_factory=list)
    final_quantity: int = 0
    trim_quantity: Optional[int] = None
    trim_actual_pct: Optional[float] = None
    hard_failures: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ChartDataPoint(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    ema_20: Optional[float] = None
    ema_200: Optional[float] = None
    rolling_vwap_20: Optional[float] = None
    rsi_14: Optional[float] = None
    atr_14: Optional[float] = None


class SymbolReport(BaseModel):
    symbol: str
    exchange: Exchange
    ticker: str
    asset_class: AssetClass
    sector: Optional[str] = None
    groups: list[str] = Field(default_factory=list)
    group_names: list[str] = Field(default_factory=list)
    is_holding: bool = False
    holding_quantity: Optional[int] = None
    holding_buy_price: Optional[float] = None
    verdict: Verdict = Verdict.NO_DECISION
    daily_outlook: str = "No outlook available."
    market_data_meta: Optional[dict[str, Any]] = None
    indicators: Optional[IndicatorSnapshot] = None
    candidate_calculations: Optional[CandidateCalculations] = None
    cost_tax_audit: Optional[CostTaxAudit] = None
    allocation_audit: Optional[AllocationAudit] = None
    guard_result: Optional[DeterministicGuardResult] = None
    gain_output: Optional[GainOutput] = None
    habits_output: Optional[HabitsOutput] = None
    risk_output: Optional[RiskOutput] = None
    boss_output: Optional[BossOutput] = None
    provenance: list[AgentProvenance] = Field(default_factory=list)
    chart_series: list[ChartDataPoint] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class CommitteeReport(BaseModel):
    report_id: str
    run_id: str
    slot_id: Optional[str] = None
    generated_at: str
    market_session_date: Optional[str] = None
    status: Literal["SUCCESS", "PARTIAL", "FAILED"] = "SUCCESS"
    is_partial: bool = False
    is_reused_session: bool = False
    reused_from_report_id: Optional[str] = None
    portfolio_summary: dict[str, Any] = Field(default_factory=dict)
    coverage: UniverseCoverageReport = Field(default_factory=UniverseCoverageReport)
    verdict_distribution: dict[str, int] = Field(default_factory=dict)
    planned_llm_calls: int = 0
    actual_llm_calls: int = 0
    symbols: list[SymbolReport] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
