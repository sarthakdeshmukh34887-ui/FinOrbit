export type Verdict = "INVEST" | "AVOID" | "HOLD" | "TRIM" | "EXIT" | "NO_DECISION";
export type AgentStatus = "SUCCESS" | "FAILED" | "SKIPPED";
export type ProviderName = "openai" | "gemini";
export type ChartRange = "1M" | "3M" | "6M" | "1Y";

export interface SchedulerStatus {
  enabled: boolean;
  scheduler_running: boolean;
  analysis_in_progress: boolean;
  daily_analysis_time: string;
  timezone: string;
  startup_catch_up: boolean;
  next_scheduled_run: string | null;
}

export interface RunStatus {
  analysis_in_progress: boolean;
  latest_run: {
    run_id: string;
    slot_id: string | null;
    trigger_type: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    market_session_date: string | null;
    planned_llm_calls: number;
    actual_llm_calls: number;
    total_symbols: number;
    completed_symbols: number;
    error_message: string | null;
    report_id: string | null;
  } | null;
}

export interface ReportSummaryItem {
  report_id: string;
  run_id: string;
  slot_id: string | null;
  generated_at: string;
  market_session_date: string | null;
  status: string;
  is_partial: number | boolean;
  is_reused_session: number | boolean;
  reused_from_report_id: string | null;
}

export interface IndicatorSnapshot {
  latest_close: number | null;
  rsi_14: number | null;
  atr_14: number | null;
  ema_20: number | null;
  ema_200: number | null;
  ema_200_available: boolean;
  rolling_vwap_20: number | null;
  support_levels: number[];
  resistance_levels: number[];
  price_vs_ema20_pct: number | null;
  price_vs_ema200_pct: number | null;
  recent_high_20d: number | null;
  recent_low_20d: number | null;
  recent_return_20d_pct: number | null;
  recent_return_126d_pct: number | null;
  ma_location_summary: string;
  warnings: string[];
}

export interface CandidateCalculations {
  is_holding: boolean;
  entry_price: number | null;
  stop_price: number | null;
  target_price: number | null;
  risk_per_share: number | null;
  reward_per_share: number | null;
  reward_risk: number | null;
  minimum_reward_risk: number;
  risk_budget_inr: number;
  quantity_by_risk: number;
  quantity_by_cash: number;
  final_quantity: number;
  scenario_notional_inr: number;
  estimated_acquisition_costs_inr: number | null;
  total_cash_required_inr: number | null;
  free_cash_for_trading_inr: number;
  level_validation_errors: string[];
  eligibility_passed: boolean;
  trim_quantity: number | null;
  trim_actual_pct: number | null;
  warnings: string[];
}

export interface ItemizedCharges {
  profile_name: string;
  brokerage: number | null;
  stt: number | null;
  stamp_duty: number | null;
  exchange_txn: number | null;
  sebi_turnover: number | null;
  ipft: number | null;
  gst: number | null;
  gst_base_amount: number | null;
  total_charges: number | null;
  assumptions_notes: string[];
}

export interface CostTaxAudit {
  scenario_notional_inr: number | null;
  gross_pnl_target_inr: number | null;
  gross_pnl_stop_inr: number | null;
  charges_round_trip: ItemizedCharges | null;
  pre_tax_net_pnl_target_inr: number | null;
  pre_tax_net_pnl_stop_inr: number | null;
  estimated_tax_inr: number | null;
  tax_rate_applied_pct: number | null;
  tax_applicability_note: string;
  post_cost_post_tax_target_inr: number | null;
  warnings: string[];
}

export interface AllocationAudit {
  sector: string | null;
  current_sector_exposure_inr: number;
  proposed_sector_exposure_inr: number;
  denominator_description: string;
  denominator_inr: number | null;
  sector_allocation_pct: number | null;
  max_sector_allocation_pct: number;
  sector_check_passed: boolean | null;
  single_holding_pct: number | null;
  max_single_holding_pct: number;
  single_holding_check_passed: boolean | null;
  warnings: string[];
}

export interface DeterministicGuardResult {
  requested_verdict: Verdict;
  final_verdict: Verdict;
  overridden: boolean;
  override_reasons: string[];
  final_quantity: number;
  trim_quantity: number | null;
  trim_actual_pct: number | null;
  hard_failures: string[];
  warnings: string[];
}

export interface AgentProvenance {
  agent_name: "Gain" | "Habits" | "Risk" | "Boss";
  role_title: string;
  provider: ProviderName;
  credential_profile: string;
  model: string;
  status: AgentStatus;
  attempt_count: number;
  latency_ms: number | null;
  error: string | null;
  transcript: string | null;
}

export interface ChartDataPoint {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  ema_20: number | null;
  ema_200: number | null;
  rolling_vwap_20: number | null;
  rsi_14: number | null;
  atr_14: number | null;
}

export interface SymbolReport {
  symbol: string;
  exchange: string;
  ticker: string;
  asset_class: string;
  sector: string | null;
  groups: string[];
  group_names: string[];
  is_holding: boolean;
  holding_quantity: number | null;
  holding_buy_price: number | null;
  verdict: Verdict;
  daily_outlook: string;
  market_data_meta: {
    source?: string;
    session_date?: string | null;
    fetched_at?: string;
    freshness_status?: string;
    is_delayed_or_eod?: boolean;
    session_count?: number;
    latest_close?: number | null;
    price_change_pct?: number | null;
  } | null;
  indicators: IndicatorSnapshot | null;
  candidate_calculations: CandidateCalculations | null;
  cost_tax_audit: CostTaxAudit | null;
  allocation_audit: AllocationAudit | null;
  guard_result: DeterministicGuardResult | null;
  gain_output: {
    thesis: string;
    uncertainties: string[];
  } | null;
  habits_output: {
    critique: string;
    agrees_with_gain: boolean;
    warnings: string[];
  } | null;
  risk_output: {
    risk_assessment: string;
    allocation_warnings: string[];
    approves_trade_risk: boolean;
  } | null;
  boss_output: {
    synthesis: string;
    agreement_summary: string;
    disagreement_summary: string;
    action_conditions: string;
    key_risks: string[];
  } | null;
  provenance: AgentProvenance[];
  chart_series: ChartDataPoint[];
  warnings: string[];
  errors: string[];
}

export interface CommitteeReport {
  report_id: string;
  run_id: string;
  slot_id: string | null;
  generated_at: string;
  market_session_date: string | null;
  status: "SUCCESS" | "PARTIAL" | "FAILED";
  is_partial: boolean;
  is_reused_session: boolean;
  reused_from_report_id: string | null;
  coverage: {
    requested_count: number;
    resolved_count: number;
    duplicate_count: number;
    analyzed_count: number;
    no_data_count: number;
    unresolved_count: number;
    corporate_action_review_count: number;
    no_data_symbols: string[];
    limitations_notice: string;
  };
  verdict_distribution: Record<string, number>;
  planned_llm_calls: number;
  actual_llm_calls: number;
  symbols: SymbolReport[];
  warnings: string[];
  errors: string[];
}

export interface SymbolHistoryRow {
  report_id: string;
  verdict: Verdict;
  latest_close: number | null;
  rsi_14: number | null;
  market_session_date: string | null;
  generated_at: string;
}
