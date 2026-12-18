import React from "react";
import { formatINR, formatNumber } from "../formatters";
import { SymbolReport } from "../types";

interface AuditPanelProps {
  symbolReport: SymbolReport;
}

export const AuditPanel: React.FC<AuditPanelProps> = ({ symbolReport }) => {
  const calcs = symbolReport.candidate_calculations;
  const cost = symbolReport.cost_tax_audit;
  const alloc = symbolReport.allocation_audit;
  const charges = cost?.charges_round_trip;

  return (
    <section className="panel" aria-label="Scenario Sizing, Cost, Tax, and Allocation Audit">
      <div className="panel-header">
        <div>
          <h3>Scenario, Cost/Tax &amp; Allocation Audit</h3>
          <p className="muted-text">
            Deterministic Python sizing and itemized Indian charge/tax estimates (not personal tax advice)
          </p>
        </div>
      </div>

      <div className="audit-grid">
        <div className="stat-card">
          <h4>Position Sizing &amp; Risk</h4>
          <dl className="kv-list">
            <div><dt>Entry / Stop / Target</dt><dd>{formatINR(calcs?.entry_price)} / {formatINR(calcs?.stop_price)} / {formatINR(calcs?.target_price)}</dd></div>
            <div><dt>Risk / Reward per Share</dt><dd>{formatINR(calcs?.risk_per_share)} / {formatINR(calcs?.reward_per_share)}</dd></div>
            <div><dt>Reward : Risk</dt><dd>{formatNumber(calcs?.reward_risk)} (Min {formatNumber(calcs?.minimum_reward_risk)})</dd></div>
            <div><dt>Risk Budget</dt><dd>{formatINR(calcs?.risk_budget_inr)}</dd></div>
            <div><dt>Qty by Risk / Cash</dt><dd>{calcs ? `${calcs.quantity_by_risk} / ${calcs.quantity_by_cash}` : "N/A"}</dd></div>
            <div><dt>Final Quantity</dt><dd>{calcs ? calcs.final_quantity : "N/A"}</dd></div>
            {calcs?.is_holding && (
              <div><dt>TRIM Suggestion</dt><dd>{calcs.trim_quantity ?? "N/A"} shares ({formatNumber(calcs.trim_actual_pct, "%")})</dd></div>
            )}
            <div><dt>Scenario Notional</dt><dd>{formatINR(calcs?.scenario_notional_inr)}</dd></div>
            <div><dt>Est. Acquisition Costs</dt><dd>{formatINR(calcs?.estimated_acquisition_costs_inr)}</dd></div>
          </dl>
        </div>

        <div className="stat-card">
          <h4>Itemized Charges &amp; Scenario Tax</h4>
          <dl className="kv-list">
            <div><dt>Gross Target P&amp;L</dt><dd>{formatINR(cost?.gross_pnl_target_inr)}</dd></div>
            <div><dt>Gross Stop P&amp;L</dt><dd>{formatINR(cost?.gross_pnl_stop_inr)}</dd></div>
            <div><dt>Brokerage (Round-trip)</dt><dd>{formatINR(charges?.brokerage)}</dd></div>
            <div><dt>STT</dt><dd>{formatINR(charges?.stt)}</dd></div>
            <div><dt>Stamp Duty</dt><dd>{formatINR(charges?.stamp_duty)}</dd></div>
            <div><dt>Exchange / SEBI / IPFT</dt><dd>{charges ? `${formatINR(charges.exchange_txn)} / ${formatINR(charges.sebi_turnover)} / ${formatINR(charges.ipft)}` : "N/A"}</dd></div>
            <div><dt>GST (on applicable charges)</dt><dd>{formatINR(charges?.gst)}</dd></div>
            <div><dt>Total Round-Trip Charges</dt><dd>{formatINR(charges?.total_charges)}</dd></div>
            <div><dt>Pre-Tax Net Target P&amp;L</dt><dd>{formatINR(cost?.pre_tax_net_pnl_target_inr)}</dd></div>
            <div><dt>Estimated Scenario Tax</dt><dd>{formatINR(cost?.estimated_tax_inr)}</dd></div>
            <div><dt>Post-Cost / Post-Tax Target</dt><dd>{formatINR(cost?.post_cost_post_tax_target_inr)}</dd></div>
          </dl>
          {cost?.tax_applicability_note && (
            <p className="muted-text small">{cost.tax_applicability_note}</p>
          )}
        </div>

        <div className="stat-card">
          <h4>Allocation &amp; Concentration</h4>
          <dl className="kv-list">
            <div><dt>Sector</dt><dd>{alloc?.sector || "N/A"}</dd></div>
            <div><dt>Sector Allocation</dt><dd>{formatNumber(alloc?.sector_allocation_pct, "%")} (Max {formatNumber(alloc?.max_sector_allocation_pct, "%")})</dd></div>
            <div><dt>Single-Holding Share</dt><dd>{formatNumber(alloc?.single_holding_pct, "%")} (Max {formatNumber(alloc?.max_single_holding_pct, "%")})</dd></div>
            <div><dt>Denominator</dt><dd>{formatINR(alloc?.denominator_inr)}</dd></div>
          </dl>
          {alloc?.denominator_description && (
            <p className="muted-text small">{alloc.denominator_description}</p>
          )}
          {alloc?.warnings && alloc.warnings.length > 0 && (
            <ul className="warning-list">
              {alloc.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
};
