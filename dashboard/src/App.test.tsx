import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { CommitteeReport } from "./types";

function makeMockReport(overrides: Partial<CommitteeReport> = {}): CommitteeReport {
  return {
    report_id: "rep-20261218-083000-abc123",
    run_id: "run-20261218-083000-abc123",
    slot_id: "2026-12-18@08:30",
    generated_at: "2026-12-18T03:00:00Z",
    market_session_date: "2026-12-17",
    status: "PARTIAL",
    is_partial: true,
    is_reused_session: false,
    reused_from_report_id: null,
    coverage: {
      requested_count: 3,
      resolved_count: 3,
      duplicate_count: 0,
      analyzed_count: 2,
      no_data_count: 1,
      unresolved_count: 0,
      corporate_action_review_count: 0,
      no_data_symbols: ["RUBICON"],
      limitations_notice:
        "Curated group lists are seeds, not guaranteed exhaustive or permanently current group classifications.",
    },
    verdict_distribution: { INVEST: 1, HOLD: 1, NO_DECISION: 1 },
    planned_llm_calls: 8,
    actual_llm_calls: 8,
    warnings: ["1 symbol(s) had no valid market data and were not sent to LLMs."],
    errors: [],
    symbols: [
      {
        symbol: "TCS",
        exchange: "NSE",
        ticker: "TCS.NS",
        asset_class: "EQUITY",
        sector: "Information Technology",
        groups: ["tata"],
        group_names: ["Tata"],
        is_holding: true,
        holding_quantity: 25,
        holding_buy_price: 3850,
        verdict: "HOLD",
        daily_outlook: "Momentum remains constructive above EMA20.",
        market_data_meta: {
          source: "yfinance",
          session_date: "2026-12-17",
          is_delayed_or_eod: true,
          latest_close: 4120,
        },
        indicators: {
          latest_close: 4120,
          rsi_14: 61.5,
          atr_14: 58.2,
          ema_20: 4050,
          ema_200: 3890,
          ema_200_available: true,
          rolling_vwap_20: 4080,
          support_levels: [3980],
          resistance_levels: [4250],
          price_vs_ema20_pct: 1.73,
          price_vs_ema200_pct: 5.91,
          recent_high_20d: 4180,
          recent_low_20d: 3950,
          recent_return_20d_pct: 3.1,
          recent_return_126d_pct: 8.4,
          ma_location_summary: "above EMA20; above EMA200",
          warnings: [],
        },
        candidate_calculations: {
          is_holding: true,
          entry_price: null,
          stop_price: null,
          target_price: null,
          risk_per_share: null,
          reward_per_share: null,
          reward_risk: null,
          minimum_reward_risk: 3.0,
          risk_budget_inr: 1500,
          quantity_by_risk: 0,
          quantity_by_cash: 0,
          final_quantity: 0,
          scenario_notional_inr: 0,
          estimated_acquisition_costs_inr: null,
          total_cash_required_inr: null,
          free_cash_for_trading_inr: 100000,
          level_validation_errors: [],
          eligibility_passed: true,
          trim_quantity: 12,
          trim_actual_pct: 48,
          warnings: [],
        },
        cost_tax_audit: null,
        allocation_audit: null,
        guard_result: null,
        gain_output: null,
        habits_output: null,
        risk_output: null,
        boss_output: {
          synthesis: "Hold existing position.",
          agreement_summary: "All agree trend is intact.",
          disagreement_summary: "None.",
          action_conditions: "Watch 3980 support.",
          key_risks: [],
        },
        provenance: [
          {
            agent_name: "Gain",
            role_title: "The Hunter",
            provider: "gemini",
            credential_profile: "Strategy",
            model: "gemini-2.0-flash",
            status: "SUCCESS",
            attempt_count: 1,
            latency_ms: 420,
            error: null,
            transcript: "Thesis with <script>window.__xss=true</script> escaped safely.",
          },
          {
            agent_name: "Habits",
            role_title: "The Historian",
            provider: "gemini",
            credential_profile: "Review",
            model: "gemini-2.0-flash",
            status: "SUCCESS",
            attempt_count: 1,
            latency_ms: 310,
            error: null,
            transcript: "Timing looks steady.",
          },
          {
            agent_name: "Risk",
            role_title: "The Guardian",
            provider: "gemini",
            credential_profile: "Review",
            model: "gemini-2.0-flash",
            status: "SUCCESS",
            attempt_count: 1,
            latency_ms: 280,
            error: null,
            transcript: "Exposure within limits.",
          },
          {
            agent_name: "Boss",
            role_title: "The Arbiter",
            provider: "gemini",
            credential_profile: "Strategy",
            model: "gemini-2.0-flash",
            status: "SUCCESS",
            attempt_count: 1,
            latency_ms: 390,
            error: null,
            transcript: "Final decision: HOLD.",
          },
        ],
        chart_series: [],
        warnings: [],
        errors: [],
      },
      {
        symbol: "RUBICON",
        exchange: "NSE",
        ticker: "RUBICON.NS",
        asset_class: "EQUITY",
        sector: "Pharmaceuticals",
        groups: ["pharmaceuticals"],
        group_names: ["Pharmaceuticals"],
        is_holding: false,
        holding_quantity: null,
        holding_buy_price: null,
        verdict: "NO_DECISION",
        daily_outlook: "No valid market data available; LLM committee skipped.",
        market_data_meta: { source: "yfinance", freshness_status: "NO_DATA" },
        indicators: null,
        candidate_calculations: null,
        cost_tax_audit: null,
        allocation_audit: null,
        guard_result: null,
        gain_output: null,
        habits_output: null,
        risk_output: null,
        boss_output: null,
        provenance: [],
        chart_series: [],
        warnings: ["Empty market data response from provider."],
        errors: ["Empty market data response from provider."],
      },
    ],
    ...overrides,
  };
}

describe("FinOrbit Read-Only Dashboard", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders saved report without any manual Run/Analyze buttons and escapes transcript HTML", async () => {
    const report = makeMockReport();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/scheduler")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            scheduler_running: true,
            analysis_in_progress: false,
            daily_analysis_time: "08:30",
            timezone: "Asia/Kolkata",
            startup_catch_up: true,
            next_scheduled_run: "2026-12-19T08:30:00+05:30",
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/runs/current")) {
        return new Response(
          JSON.stringify({ analysis_in_progress: false, latest_run: null }),
          { status: 200 }
        );
      }
      if (url.includes("/api/reports/latest")) {
        return new Response(JSON.stringify(report), { status: 200 });
      }
      if (url.includes("/api/reports/rep-") && url.includes("/chart")) {
        return new Response(JSON.stringify({ series: [] }), { status: 200 });
      }
      if (url.includes("/api/reports/rep-") && url.includes("/symbols/")) {
        return new Response(JSON.stringify({ history: [] }), { status: 200 });
      }
      if (url.includes("/api/reports")) {
        return new Response(JSON.stringify({ reports: [] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("FinOrbit Daily Investment Outlook")).toBeInTheDocument();
    });

    // No manual analysis buttons anywhere
    const forbiddenButtons = screen
      .queryAllByRole("button")
      .filter((btn) =>
        /run analysis|analyze now|retry analysis|refresh market data/i.test(
          btn.textContent || ""
        )
      );
    expect(forbiddenButtons).toHaveLength(0);

    // Partial report warning visible
    expect(screen.getByText(/had no valid market data/i)).toBeInTheDocument();

    // Transcript rendered as plain text without HTML injection
    const gainCard = screen.getByTestId("agent-card-gain");
    expect(gainCard.textContent).toContain("<script>window.__xss=true</script>");
    expect((window as unknown as Record<string, unknown>).__xss).toBeUndefined();

    // Filter to Warnings / no data shows RUBICON with N/A fields
    fireEvent.click(screen.getByRole("button", { name: "Warnings / no data" }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 2, name: /RUBICON/i })).toBeInTheDocument();
    });
    expect(screen.getAllByText("N/A").length).toBeGreaterThan(0);
  });

  it("automatically fetches new report when scheduled run finishes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const firstReport = makeMockReport({ report_id: "rep-1" });
    const secondReport = makeMockReport({
      report_id: "rep-2",
      market_session_date: "2026-12-18",
    });

    let runFinished = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/scheduler")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            scheduler_running: true,
            analysis_in_progress: !runFinished,
            daily_analysis_time: "08:30",
            timezone: "Asia/Kolkata",
            startup_catch_up: true,
            next_scheduled_run: null,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/runs/current")) {
        return new Response(
          JSON.stringify({
            analysis_in_progress: !runFinished,
            latest_run: {
              run_id: "run-2",
              status: runFinished ? "SUCCESS" : "RUNNING",
              report_id: runFinished ? "rep-2" : null,
              completed_symbols: 1,
              total_symbols: 2,
            },
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/reports/latest")) {
        return new Response(
          JSON.stringify(runFinished ? secondReport : firstReport),
          { status: 200 }
        );
      }
      if (url.includes("/api/reports")) {
        return new Response(JSON.stringify({ reports: [] }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });

    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/ID: rep-1/)).toBeInTheDocument();
    });

    runFinished = true;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3100);
    });

    await waitFor(() => {
      expect(screen.getByText(/ID: rep-2/)).toBeInTheDocument();
    });
  });

  it("surfaces report errors, symbol errors, and failed runs without previous report", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/scheduler")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            scheduler_running: true,
            analysis_in_progress: false,
            daily_analysis_time: "08:30",
            timezone: "Asia/Kolkata",
            startup_catch_up: true,
            next_scheduled_run: null,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/runs/current")) {
        return new Response(
          JSON.stringify({
            analysis_in_progress: false,
            latest_run: {
              run_id: "run-failed-1",
              slot_id: "2026-12-18@08:30",
              trigger_type: "scheduled",
              status: "FAILED",
              started_at: "2026-12-18T03:00:00Z",
              finished_at: "2026-12-18T03:01:00Z",
              market_session_date: null,
              planned_llm_calls: 10,
              actual_llm_calls: 1,
              total_symbols: 10,
              completed_symbols: 0,
              error_message: "Gemini quota exhausted (429)",
              report_id: null,
            },
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/reports/latest")) {
        return new Response(JSON.stringify({ detail: "No successful report" }), {
          status: 404,
        });
      }
      if (url.includes("/api/reports")) {
        return new Response(JSON.stringify({ reports: [] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /Gemini quota exhausted \(429\).*No previous successful report is available/i
      );
    });
    expect(screen.getByRole("main")).toBeInTheDocument();
  });

  it("displays report-level errors, symbol-level errors, and historical fetch errors", async () => {
    const report = makeMockReport({
      report_id: "rep-err-1",
      is_partial: true,
      warnings: [],
      errors: ["Gemini billing/quota exhausted; remaining symbols halted."],
      verdict_distribution: {},
    });
    report.symbols[0].errors = ["Gain agent failed: 429 insufficient_quota"];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/scheduler")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            scheduler_running: true,
            analysis_in_progress: false,
            daily_analysis_time: "08:30",
            timezone: "Asia/Kolkata",
            startup_catch_up: true,
            next_scheduled_run: null,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/runs/current")) {
        return new Response(
          JSON.stringify({ analysis_in_progress: false, latest_run: null }),
          { status: 200 }
        );
      }
      if (url.includes("/api/reports/latest")) {
        return new Response(JSON.stringify(report), { status: 200 });
      }
      if (url.includes("/api/reports/rep-old")) {
        return new Response("Server Error", { status: 500 });
      }
      if (url.includes("/api/reports/rep-") && url.includes("/chart")) {
        return new Response(JSON.stringify({ series: [] }), { status: 200 });
      }
      if (url.includes("/api/reports/rep-") && url.includes("/symbols/")) {
        return new Response(JSON.stringify({ history: [] }), { status: 200 });
      }
      if (url.includes("/api/reports")) {
        return new Response(
          JSON.stringify({
            reports: [
              {
                report_id: "rep-err-1",
                run_id: "run-1",
                slot_id: null,
                generated_at: "2026-12-18T03:00:00Z",
                market_session_date: "2026-12-17",
                status: "PARTIAL",
                is_partial: true,
                is_reused_session: false,
                reused_from_report_id: null,
              },
              {
                report_id: "rep-old",
                run_id: "run-0",
                slot_id: null,
                generated_at: "2026-12-17T03:00:00Z",
                market_session_date: "2026-12-16",
                status: "SUCCESS",
                is_partial: false,
                is_reused_session: false,
                reused_from_report_id: null,
              },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(<App />);

    await waitFor(() => {
      expect(
        screen.getByText(/Gemini billing\/quota exhausted; remaining symbols halted/i)
      ).toBeInTheDocument();
    });

    expect(
      screen.getByText(/Gain agent failed: 429 insufficient_quota/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Partial Report:/i)).toBeInTheDocument();
    expect(screen.getByText(/No verdicts recorded/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Report History"), {
      target: { value: "rep-old" },
    });

    await waitFor(() => {
      expect(
        screen.getByText(/Failed to load historical report rep-old \(HTTP 500\)/i)
      ).toBeInTheDocument();
    });
  });
});