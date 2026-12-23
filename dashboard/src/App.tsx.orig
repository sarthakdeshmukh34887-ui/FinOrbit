import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AuditPanel } from "./components/AuditPanel";
import { StockChart } from "./components/StockChart";
import { WarRoom } from "./components/WarRoom";
import { formatDateTime, formatINR, formatNumber } from "./formatters";
import {
  ChartDataPoint,
  ChartRange,
  CommitteeReport,
  ReportSummaryItem,
  RunStatus,
  SchedulerStatus,
  SymbolHistoryRow,
  SymbolReport,
} from "./types";

const FILTER_OPTIONS = [
  { id: "all", label: "All shares" },
  { id: "holdings", label: "Holdings only" },
  { id: "tata", label: "Tata" },
  { id: "reliance", label: "Reliance" },
  { id: "adani", label: "Adani" },
  { id: "bajaj", label: "Bajaj" },
  { id: "godrej", label: "Godrej" },
  { id: "major_banks", label: "Major banks" },
  { id: "automobiles", label: "Automobiles" },
  { id: "pharmaceuticals", label: "Pharmaceuticals" },
  { id: "steel", label: "Steel" },
  { id: "tyres", label: "Tyres" },
  { id: "etfs", label: "ETFs" },
  { id: "warnings", label: "Warnings / no data" },
] as const;

type FilterId = (typeof FILTER_OPTIONS)[number]["id"];

export function App() {
  const [scheduler, setScheduler] = useState<SchedulerStatus | null>(null);
  const [runStatus, setRunStatus] = useState<RunStatus | null>(null);
  const [report, setReport] = useState<CommitteeReport | null>(null);
  const [historyList, setHistoryList] = useState<ReportSummaryItem[]>([]);
  const [selectedFilter, setSelectedFilter] = useState<FilterId>("all");
  const [selectedSymbol, setSelectedSymbol] = useState<string>("");
  const [chartRange, setChartRange] = useState<ChartRange>("6M");
  const [chartSeries, setChartSeries] = useState<ChartDataPoint[]>([]);
  const [symbolHistory, setSymbolHistory] = useState<SymbolHistoryRow[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [degradedReport, setDegradedReport] = useState<boolean>(false);
  const lastSeenLatestReportIdRef = useRef<string | null>(null);

  // Prefer the latest successful report; if none exists, fall back to the most
  // recent report (even FAILED) so the dashboard never shows a false empty state.
  const loadBestReport = useCallback(async (): Promise<{ report: CommitteeReport | null; degraded: boolean }> => {
    const latestRes = await fetch("/api/reports/latest");
    if (latestRes.ok) {
      return { report: await latestRes.json(), degraded: false };
    }
    if (latestRes.status === 404) {
      const anyRes = await fetch("/api/reports/latest-any");
      if (anyRes.ok) {
        return { report: await anyRes.json(), degraded: true };
      }
    }
    return { report: null, degraded: false };
  }, []);

  const loadInitialData = useCallback(async () => {
    try {
      const [schedRes, runRes, listRes] = await Promise.all([
        fetch("/api/scheduler"),
        fetch("/api/runs/current"),
        fetch("/api/reports"),
      ]);

      const apiErrors: string[] = [];
      if (schedRes.ok) {
        setScheduler(await schedRes.json());
      } else {
        apiErrors.push(`scheduler (${schedRes.status})`);
      }

      if (runRes.ok) {
        const runJson: RunStatus = await runRes.json();
        setRunStatus(runJson);
        if (runJson.latest_run?.report_id) {
          lastSeenLatestReportIdRef.current = runJson.latest_run.report_id;
        }
      } else {
        apiErrors.push(`run status (${runRes.status})`);
      }

      if (listRes.ok) {
        const listJson = await listRes.json();
        setHistoryList(listJson.reports || []);
      } else {
        apiErrors.push(`report history (${listRes.status})`);
      }

      const { report: latest, degraded } = await loadBestReport();
      setReport(latest);
      setDegradedReport(degraded);
      if (latest) {
        if (!lastSeenLatestReportIdRef.current) {
          lastSeenLatestReportIdRef.current = latest.report_id;
        }
        if (latest.symbols.length > 0) {
          setSelectedSymbol((prev) =>
            prev && latest.symbols.some((s) => s.symbol === prev)
              ? prev
              : latest.symbols[0].symbol
          );
        }
      }
      setErrorMsg(
        apiErrors.length > 0
          ? `Some API endpoints failed: ${apiErrors.join(", ")}.`
          : degraded
            ? "No successful report is available yet. Showing the most recent failed run for diagnostics; it contains NO_DECISION for every symbol."
            : null
      );
    } catch {
      setErrorMsg("Unable to reach local FinOrbit read-only API.");
    } finally {
      setLoading(false);
    }
  }, [loadBestReport]);

  useEffect(() => {
    loadInitialData();
  }, [loadInitialData]);

  // Automatic background polling for scheduled completion (never triggers analysis)
  const isRunning = Boolean(
    runStatus?.analysis_in_progress || scheduler?.analysis_in_progress
  );

  useEffect(() => {
    const intervalMs = isRunning ? 3000 : 30000;
    const timer = window.setInterval(async () => {
      try {
        const [schedRes, runRes] = await Promise.all([
          fetch("/api/scheduler"),
          fetch("/api/runs/current"),
        ]);
        if (schedRes.ok) setScheduler(await schedRes.json());
        if (runRes.ok) {
          const nextRun: RunStatus = await runRes.json();
          setRunStatus(nextRun);
          const finishedReportId = nextRun.latest_run?.report_id ?? null;
          if (
            !nextRun.analysis_in_progress &&
            finishedReportId &&
            finishedReportId !== lastSeenLatestReportIdRef.current
          ) {
            lastSeenLatestReportIdRef.current = finishedReportId;
            const { report: latest, degraded } = await loadBestReport();
            if (latest) {
              setReport(latest);
              setDegradedReport(degraded);
            }
            const listRes = await fetch("/api/reports");
            if (listRes.ok) {
              const listJson = await listRes.json();
              setHistoryList(listJson.reports || []);
            }
          }
        }
      } catch {
        // Keep previous report visible on transient poll errors
      }
    }, intervalMs);

    return () => window.clearInterval(timer);
  }, [isRunning]);

  const filteredSymbols = useMemo(() => {
    if (!report) return [];
    return report.symbols.filter((s) => {
      if (selectedFilter === "all") return true;
      if (selectedFilter === "holdings") return s.is_holding;
      if (selectedFilter === "warnings") {
        return s.verdict === "NO_DECISION" || s.warnings.length > 0 || s.errors.length > 0;
      }
      return s.groups.includes(selectedFilter);
    });
  }, [report, selectedFilter]);

  useEffect(() => {
    if (
      filteredSymbols.length > 0 &&
      !filteredSymbols.some((s) => s.symbol === selectedSymbol)
    ) {
      setSelectedSymbol(filteredSymbols[0].symbol);
    }
  }, [filteredSymbols, selectedSymbol]);

  const activeSymbol: SymbolReport | null = useMemo(() => {
    if (!report) return null;
    return (
      filteredSymbols.find((s) => s.symbol === selectedSymbol) ||
      filteredSymbols[0] ||
      null
    );
  }, [report, filteredSymbols, selectedSymbol]);

  // Load saved chart range and verdict history when report/symbol/range changes
  useEffect(() => {
    if (!report || !activeSymbol) return;
    let cancelled = false;

    async function loadSymbolExtras() {
      if (!report || !activeSymbol) return;
      try {
        const [chartRes, symRes] = await Promise.all([
          fetch(
            `/api/reports/${encodeURIComponent(report.report_id)}/symbols/${encodeURIComponent(
              activeSymbol.symbol
            )}/chart?range=${chartRange}`
          ),
          fetch(
            `/api/reports/${encodeURIComponent(report.report_id)}/symbols/${encodeURIComponent(
              activeSymbol.symbol
            )}`
          ),
        ]);
        if (!cancelled && chartRes.ok) {
          const chartJson = await chartRes.json();
          setChartSeries(chartJson.series || []);
        } else if (!cancelled) {
          setChartSeries(activeSymbol.chart_series || []);
        }
        if (!cancelled && symRes.ok) {
          const symJson = await symRes.json();
          setSymbolHistory(symJson.history || []);
        } else if (!cancelled) {
          setSymbolHistory([]);
        }
      } catch {
        if (!cancelled) {
          setChartSeries(activeSymbol.chart_series || []);
          setSymbolHistory([]);
        }
      }
    }

    loadSymbolExtras();
    return () => {
      cancelled = true;
    };
  }, [report, activeSymbol, chartRange]);

  const handleSelectHistoricalReport = async (reportId: string) => {
    try {
      const res = await fetch(`/api/reports/${encodeURIComponent(reportId)}`);
      if (res.ok) {
        const loaded: CommitteeReport = await res.json();
        setReport(loaded);
        setErrorMsg(null);
      } else {
        setErrorMsg(`Failed to load historical report ${reportId} (HTTP ${res.status}).`);
      }
    } catch {
      setErrorMsg("Unable to load selected historical report.");
    }
  };

  return (
    <div className="app-shell">
      <header className="top-header">
        <div>
          <h1>FinOrbit Daily Investment Outlook</h1>
          <p className="subtitle">
            Read-only autonomous multi-agent research dashboard — Yahoo Finance EOD/delayed data (not guaranteed real-time)
          </p>
        </div>
        <div className="header-meta">
          <div className="meta-pill">
            <span>Scheduler:</span>{" "}
            <strong>
              {scheduler
                ? scheduler.enabled
                  ? `Active (${scheduler.daily_analysis_time} ${scheduler.timezone})`
                  : "Disabled"
                : "N/A"}
            </strong>
          </div>
          <div className="meta-pill">
            <span>Next Scheduled Run:</span>{" "}
            <strong>{formatDateTime(scheduler?.next_scheduled_run)}</strong>
          </div>
          <div className="meta-pill">
            <span>Run Status:</span>{" "}
            <strong>
              {isRunning
                ? "Automatic run in progress..."
                : runStatus?.latest_run?.status || "Idle"}
            </strong>
          </div>
        </div>
      </header>

      {isRunning && (
        <div className="alert-banner info" role="status">
          Automatic committee analysis is currently running in the background (
          {runStatus?.latest_run?.completed_symbols ?? 0} /{" "}
          {runStatus?.latest_run?.total_symbols ?? 0} symbols). Displaying the
          previous saved report until completion.
        </div>
      )}

      {runStatus?.latest_run?.status === "FAILED" && (
        <div className="alert-banner error" role="alert">
          Latest scheduled run failed:{" "}
          {runStatus.latest_run.error_message || "Unknown error"}.{" "}
          {degradedReport
            ? "Showing the most recent failed run for diagnostics; every symbol is NO_DECISION and no actionable report is available."
            : report
              ? "Previous successful report remains visible (may be stale)."
              : "No previous successful report is available."}
        </div>
      )}

      {degradedReport && report && report.status === "FAILED" && (
        <div className="alert-banner warning" role="status">
          <strong>No successful report:</strong> the most recent run failed after
          analyzing {report.coverage.analyzed_count} of {report.coverage.resolved_count}{" "}
          symbols. Historical diagnostics are shown below; fix the provider/billing
          issue and restart to re-run.
        </div>
      )}

      {runStatus?.latest_run?.status === "PARTIAL" &&
        runStatus.latest_run.error_message && (
          <div className="alert-banner warning" role="status">
            Latest scheduled run completed partially:{" "}
            {runStatus.latest_run.error_message}
          </div>
        )}

      {errorMsg && (
        <div className="alert-banner error" role="alert">
          {errorMsg}
        </div>
      )}

      <main>
        {loading ? (
          <div className="panel empty-state" role="status">
            Loading saved FinOrbit reports...
          </div>
        ) : !report ? (
          <div className="panel empty-state">
            <h2>No saved report available yet</h2>
            <p>
              FinOrbit runs automatically on schedule and on first-run bootstrap.
              This read-only dashboard does not provide a manual Run button.
            </p>
          </div>
        ) : (
          <>
            <section className="overview-grid" aria-label="Report Overview">
              <div className="stat-card">
                <div className="stat-label">Latest Report</div>
                <div className="stat-value">{formatDateTime(report.generated_at)}</div>
                <div className="muted-text small">
                  ID: {report.report_id}{" "}
                  <span className={`badge status-${report.status.toLowerCase()}`}>
                    {report.status}
                  </span>
                </div>
              </div>
              <div className="stat-card">
                <div className="stat-label">Market Session Date</div>
                <div className="stat-value">{report.market_session_date || "N/A"}</div>
                <div className="muted-text small">
                  {report.is_reused_session ? "Reused session (no new bars)" : "Delayed / EOD"}
                </div>
              </div>
              <div className="stat-card">
                <div className="stat-label">Universe Coverage</div>
                <div className="stat-value">
                  {report.coverage.analyzed_count} / {report.coverage.resolved_count}
                </div>
                <div className="muted-text small">
                  Req: {report.coverage.requested_count} | No-Data: {report.coverage.no_data_count} | Dups:{" "}
                  {report.coverage.duplicate_count}
                </div>
              </div>
              <div className="stat-card">
                <div className="stat-label">Verdict Distribution</div>
                <div className="verdict-pills">
                  {Object.keys(report.verdict_distribution).length === 0 ? (
                    <span className="muted-text small">No verdicts recorded</span>
                  ) : (
                    Object.entries(report.verdict_distribution).map(([v, count]) => (
                      <span key={v} className={`badge verdict-${v.toLowerCase()}`}>
                        {v}: {count}
                      </span>
                    ))
                  )}
                </div>
              </div>
            </section>

            {report.errors.length > 0 && (
              <div className="alert-banner error" role="alert">
                <strong>Report Errors:</strong> {report.errors.join(" | ")}
              </div>
            )}

            {(report.is_partial || report.warnings.length > 0) && (
              <div className="alert-banner warning" role="status">
                <strong>{report.is_partial ? "Partial Report:" : "Report Warnings:"}</strong>{" "}
                {report.warnings.length > 0
                  ? report.warnings.join(" | ")
                  : "Some symbols in the universe could not be fully analyzed."}
              </div>
            )}

          <div className="notice-bar">{report.coverage.limitations_notice}</div>

          <section className="panel" aria-label="Navigation, Filters, and History">
            <div className="controls-row">
              <div className="filter-pills" role="group" aria-label="Universe group filters">
                {FILTER_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    className={`chip-btn ${selectedFilter === opt.id ? "active" : ""}`}
                    onClick={() => setSelectedFilter(opt.id)}
                    aria-pressed={selectedFilter === opt.id}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <div className="select-group">
                <label htmlFor="symbol-select">Symbol</label>
                <select
                  id="symbol-select"
                  value={activeSymbol?.symbol || ""}
                  onChange={(e) => setSelectedSymbol(e.target.value)}
                >
                  {filteredSymbols.map((s) => (
                    <option key={s.symbol} value={s.symbol}>
                      {s.symbol} ({s.exchange}) — {s.verdict}
                    </option>
                  ))}
                </select>

                <label htmlFor="report-history-select">Report History</label>
                <select
                  id="report-history-select"
                  value={report.report_id}
                  onChange={(e) => handleSelectHistoricalReport(e.target.value)}
                >
                  {!historyList.some((item) => item.report_id === report.report_id) && (
                    <option value={report.report_id}>
                      {report.market_session_date || "N/A"} — {report.report_id} ({report.status})
                    </option>
                  )}
                  {historyList.map((item) => (
                    <option key={item.report_id} value={item.report_id}>
                      {item.market_session_date || "N/A"} — {item.report_id} ({item.status})
                    </option>
                  ))}
                </select>

                <a
                  className="export-link"
                  href={`/api/reports/${encodeURIComponent(report.report_id)}/export?format=markdown`}
                  download
                >
                  Export Markdown
                </a>
                <a
                  className="export-link"
                  href={`/api/reports/${encodeURIComponent(report.report_id)}/export?format=html`}
                  download
                >
                  Export HTML
                </a>
              </div>
            </div>
          </section>

          {!activeSymbol ? (
            <div className="panel empty-state">No symbols match the selected filter.</div>
          ) : (
            <div className="symbol-workspace">
              <section className="panel" aria-label="Selected Share Statistics">
                <div className="panel-header">
                  <div>
                    <h2>
                      {activeSymbol.symbol}{" "}
                      <span className="muted-text">({activeSymbol.ticker})</span>
                    </h2>
                    <p className="muted-text">
                      {activeSymbol.asset_class} | Sector: {activeSymbol.sector || "N/A"} |{" "}
                      {activeSymbol.is_holding
                        ? `Holding: ${activeSymbol.holding_quantity} @ ${formatINR(
                            activeSymbol.holding_buy_price
                          )}`
                        : "Target Watchlist / Universe"}
                    </p>
                  </div>
                  <div className={`verdict-hero verdict-${activeSymbol.verdict.toLowerCase()}`}>
                    {activeSymbol.verdict}
                  </div>
                </div>

                <p className="outlook-box">{activeSymbol.daily_outlook}</p>

                {activeSymbol.errors.length > 0 && (
                  <div className="alert-banner error" role="alert">
                    <strong>Symbol Errors:</strong>{" "}
                    {activeSymbol.errors.join(" | ")}
                  </div>
                )}

                {activeSymbol.warnings.length > 0 && (
                  <div className="alert-banner warning" role="status">
                    <strong>Data &amp; Policy Warnings:</strong>{" "}
                    {activeSymbol.warnings.join(" | ")}
                  </div>
                )}

                <div className="stats-grid">
                  <div className="stat-card">
                    <div className="stat-label">Latest Close</div>
                    <div className="stat-value">
                      {formatINR(activeSymbol.indicators?.latest_close)}
                    </div>
                    <div className="muted-text small">
                      Session: {activeSymbol.market_data_meta?.session_date || "N/A"}
                    </div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">RSI(14) / ATR(14)</div>
                    <div className="stat-value">
                      {formatNumber(activeSymbol.indicators?.rsi_14)} /{" "}
                      {formatINR(activeSymbol.indicators?.atr_14)}
                    </div>
                    <div className="muted-text small">Wilder smoothing</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">EMA20 / EMA200</div>
                    <div className="stat-value">
                      {formatINR(activeSymbol.indicators?.ema_20)} /{" "}
                      {formatINR(activeSymbol.indicators?.ema_200)}
                    </div>
                    <div className="muted-text small">
                      {activeSymbol.indicators?.ma_location_summary || "N/A"}
                    </div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Reward : Risk / Qty</div>
                    <div className="stat-value">
                      {formatNumber(activeSymbol.candidate_calculations?.reward_risk)} /{" "}
                      {activeSymbol.candidate_calculations?.final_quantity ?? "N/A"}
                    </div>
                    <div className="muted-text small">
                      Capital: {formatINR(activeSymbol.candidate_calculations?.scenario_notional_inr)}
                    </div>
                  </div>
                </div>
              </section>

              <StockChart
                symbol={activeSymbol.symbol}
                range={chartRange}
                onRangeChange={setChartRange}
                series={chartSeries}
                indicators={activeSymbol.indicators}
                calculations={activeSymbol.candidate_calculations}
              />

              <WarRoom symbolReport={activeSymbol} />

              <AuditPanel symbolReport={activeSymbol} />

              {symbolHistory.length > 0 && (
                <section className="panel" aria-label="Symbol Verdict History">
                  <h3>{activeSymbol.symbol} Verdict History</h3>
                  <div className="table-scroll">
                    <table className="compact-table">
                      <thead>
                        <tr>
                          <th>Report ID</th>
                          <th>Session Date</th>
                          <th>Verdict</th>
                          <th>Close</th>
                          <th>RSI(14)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {symbolHistory.map((row) => (
                          <tr key={row.report_id}>
                            <td>{row.report_id}</td>
                            <td>{row.market_session_date || "N/A"}</td>
                            <td>{row.verdict}</td>
                            <td>{formatINR(row.latest_close)}</td>
                            <td>{formatNumber(row.rsi_14)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
            </div>
          )}
        </>
      )}
      </main>
    </div>
  );
}

export default App;
