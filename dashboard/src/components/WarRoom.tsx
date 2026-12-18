import React from "react";
import { AgentProvenance, SymbolReport } from "../types";

interface WarRoomProps {
  symbolReport: SymbolReport;
}

const ORDERED_AGENTS: Array<AgentProvenance["agent_name"]> = [
  "Gain",
  "Habits",
  "Risk",
  "Boss",
];

export const WarRoom: React.FC<WarRoomProps> = ({ symbolReport }) => {
  const byName = new Map(symbolReport.provenance.map((p) => [p.agent_name, p]));

  return (
    <section className="panel" aria-label="Four-Agent Investment Committee War Room">
      <div className="panel-header">
        <div>
          <h3>Four-Agent War Room — {symbolReport.symbol}</h3>
          <p className="muted-text">
            Sequential committee provenance: Gain (Gemini · Strategy) → Habits (Gemini · Review) → Risk (Gemini · Review) → Boss (Gemini · Strategy)
          </p>
        </div>
      </div>

      {symbolReport.guard_result?.overridden && (
        <div className="alert-banner warning" role="alert">
          <strong>Deterministic Guard Override:</strong> Requested{" "}
          <code>{symbolReport.guard_result.requested_verdict}</code> → Final{" "}
          <code>{symbolReport.guard_result.final_verdict}</code>.{" "}
          {symbolReport.guard_result.override_reasons.join(" ")}
        </div>
      )}

      {symbolReport.boss_output && (
        <div className="synthesis-grid">
          <div className="stat-card">
            <div className="stat-label">Committee Agreement</div>
            <p className="plain-text">{symbolReport.boss_output.agreement_summary}</p>
          </div>
          <div className="stat-card">
            <div className="stat-label">Material Disagreement</div>
            <p className="plain-text">{symbolReport.boss_output.disagreement_summary}</p>
          </div>
        </div>
      )}

      <div className="war-room-grid">
        {ORDERED_AGENTS.map((name, idx) => {
          const prov = byName.get(name);
          if (!prov) {
            return (
              <article key={name} className="agent-card">
                <div className="agent-card-header">
                  <strong>
                    {idx + 1}. {name}
                  </strong>
                  <span className="badge muted">NOT RUN</span>
                </div>
                <p className="muted-text">No transcript recorded.</p>
              </article>
            );
          }

          const providerLabel = "Gemini";
          return (
            <article key={name} className="agent-card" data-testid={`agent-card-${name.toLowerCase()}`}>
              <div className="agent-card-header">
                <div>
                  <strong>
                    {idx + 1}. {prov.agent_name} — {prov.role_title}
                  </strong>
                  <div className="agent-meta">
                    <span className={`badge provider-${prov.provider}`}>{providerLabel}</span>
                    <span className="profile-tag">{prov.credential_profile}</span>
                    <span className="model-tag">{prov.model}</span>
                    <span className={`badge status-${prov.status.toLowerCase()}`}>{prov.status}</span>
                  </div>
                </div>
                <div className="muted-text small">
                  Attempts: {prov.attempt_count} | Latency:{" "}
                  {prov.latency_ms !== null ? `${prov.latency_ms.toFixed(0)} ms` : "N/A"}
                </div>
              </div>

              {prov.error && (
                <div className="alert-banner error" role="alert">
                  {prov.error}
                </div>
              )}

              {/* Render transcripts strictly as plain text, never innerHTML */}
              <pre className="transcript-box">{prov.transcript || "No transcript available."}</pre>
            </article>
          );
        })}
      </div>
    </section>
  );
};
