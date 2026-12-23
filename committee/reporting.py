"""Human-readable JSON, Markdown, and HTML report generation."""

from __future__ import annotations

import html
from pathlib import Path

from committee.persistence import safe_json_dumps
from committee.schemas import CommitteeReport


def _fmt(val: object, suffix: str = "") -> str:
    if val is None:
        return "N/A"
    if isinstance(val, float):
        return f"{val:,.2f}{suffix}"
    return f"{val}{suffix}"


def render_markdown(report: CommitteeReport) -> str:
    lines: list[str] = [
        f"# FinOrbit Daily Investment Outlook — {report.report_id}",
        "",
        f"- **Generated At:** {report.generated_at}",
        f"- **Market Session Date:** {report.market_session_date or 'N/A'}",
        f"- **Status:** {report.status}" + (" (Partial)" if report.is_partial else "") + (" (Reused Session)" if report.is_reused_session else ""),
        f"- **Requested / Resolved / Analyzed / No-Data:** "
        f"{report.coverage.requested_count} / {report.coverage.resolved_count} / "
        f"{report.coverage.analyzed_count} / {report.coverage.no_data_count}",
        f"- **Planned / Actual LLM Calls:** {report.planned_llm_calls} / {report.actual_llm_calls}",
        "",
        "> Research and education only — not investment, legal, or tax advice. "
        "Yahoo Finance data is delayed/EOD and not guaranteed real-time.",
        "",
    ]

    if report.warnings:
        lines.append("## Warnings")
        for w in report.warnings:
            lines.append(f"- {w}")
        lines.append("")

    lines.append("## Verdict Summary")
    lines.append("| Symbol | Exchange | Holding | Verdict | Close | RSI(14) | R:R | Qty | Outlook |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for s in report.symbols:
        ind = s.indicators
        calcs = s.candidate_calculations
        lines.append(
            f"| {s.symbol} | {s.exchange.value} | {'Yes' if s.is_holding else 'No'} | "
            f"**{s.verdict.value}** | {_fmt(ind.latest_close if ind else None)} | "
            f"{_fmt(ind.rsi_14 if ind else None)} | {_fmt(calcs.reward_risk if calcs else None)} | "
            f"{calcs.final_quantity if calcs else 'N/A'} | {s.daily_outlook.replace('|', '/')} |"
        )
    lines.append("")

    lines.append("## Symbol Details & Four-Agent Committee")
    for s in report.symbols:
        lines.append(f"### {s.symbol} ({s.ticker}) — {s.verdict.value}")
        lines.append(f"- **Sector:** {s.sector or 'N/A'} | **Asset Class:** {s.asset_class.value}")
        lines.append(f"- **Daily Outlook:** {s.daily_outlook}")
        if s.guard_result and s.guard_result.overridden:
            lines.append(
                f"- **Deterministic Override:** Requested `{s.guard_result.requested_verdict.value}` -> "
                f"Final `{s.guard_result.final_verdict.value}` ({'; '.join(s.guard_result.override_reasons)})"
            )
        for prov in s.provenance:
            lines.append(
                f"- **{prov.agent_name} ({prov.provider.value} / {prov.model})** [{prov.status.value}]: "
                f"{(prov.transcript or prov.error or 'N/A').replace(chr(10), ' ')}"
            )
        if s.warnings:
            lines.append(f"- **Warnings:** {'; '.join(s.warnings)}")
        lines.append("")

    return "\n".join(lines)


def render_html(report: CommitteeReport) -> str:
    """Render an XSS-safe standalone HTML report (all dynamic text escaped)."""
    esc = html.escape
    rows = []
    for s in report.symbols:
        ind = s.indicators
        calcs = s.candidate_calculations
        rows.append(
            "<tr>"
            f"<td>{esc(s.symbol)}</td>"
            f"<td>{esc(s.exchange.value)}</td>"
            f"<td>{'Yes' if s.is_holding else 'No'}</td>"
            f"<td><strong>{esc(s.verdict.value)}</strong></td>"
            f"<td>{esc(_fmt(ind.latest_close if ind else None))}</td>"
            f"<td>{esc(_fmt(ind.rsi_14 if ind else None))}</td>"
            f"<td>{esc(_fmt(calcs.reward_risk if calcs else None))}</td>"
            f"<td>{esc(str(calcs.final_quantity) if calcs else 'N/A')}</td>"
            f"<td>{esc(s.daily_outlook)}</td>"
            "</tr>"
        )

    warnings_html = "".join(f"<li>{esc(w)}</li>" for w in report.warnings)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>FinOrbit Report — {esc(report.report_id)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #0f172a; background: #f8fafc; }}
  h1, h2 {{ color: #0f172a; }}
  .meta {{ background: #e2e8f0; padding: 1rem; border-radius: 8px; margin-bottom: 1.5rem; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 0.5rem 0.75rem; text-align: left; font-size: 0.9rem; }}
  th {{ background: #f1f5f9; }}
</style>
</head>
<body>
  <h1>FinOrbit Daily Investment Outlook — {esc(report.report_id)}</h1>
  <div class="meta">
    <div><strong>Generated At:</strong> {esc(report.generated_at)}</div>
    <div><strong>Market Session Date:</strong> {esc(report.market_session_date or 'N/A')}</div>
    <div><strong>Status:</strong> {esc(report.status)}</div>
    <div><strong>Disclaimer:</strong> Research and education only. Delayed/EOD data; not guaranteed real-time.</div>
  </div>
  {"<h2>Warnings</h2><ul>" + warnings_html + "</ul>" if warnings_html else ""}
  <table>
    <thead>
      <tr><th>Symbol</th><th>Exchange</th><th>Holding</th><th>Verdict</th><th>Close</th><th>RSI(14)</th><th>R:R</th><th>Qty</th><th>Outlook</th></tr>
    </thead>
    <tbody>
      {"".join(rows)}
    </tbody>
  </table>
</body>
</html>"""


def write_report_files(report: CommitteeReport, reports_dir: Path) -> tuple[Path, Path, Path]:
    """Write timestamped JSON, Markdown, and HTML files under reports/."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    safe_id = "".join(ch for ch in report.report_id if ch.isalnum() or ch in {"-", "_"})
    json_path = reports_dir / f"{safe_id}.json"
    md_path = reports_dir / f"{safe_id}.md"
    html_path = reports_dir / f"{safe_id}.html"

    # Keep only the last 2 reports
    all_reports = sorted(reports_dir.glob("rep-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old_report in all_reports[2:]:
        # Remove corresponding .json, .md, .html
        for ext in [".json", ".md", ".html"]:
            old_file = reports_dir / (old_report.stem + ext)
            if old_file.exists():
                old_file.unlink()

    json_path.write_text(safe_json_dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    html_path.write_text(render_html(report), encoding="utf-8")
    return json_path, md_path, html_path
