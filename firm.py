"""Diagnostic CLI for FinOrbit (not required for normal daily scheduled use)."""

from __future__ import annotations

import argparse
from pathlib import Path

from tabulate import tabulate

from committee.config import load_settings
from committee.service import CommitteeService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="firm.py",
        description="FinOrbit diagnostic CLI for running or resuming a committee evaluation.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to portfolio JSON file (defaults to portfolio.json or portfolio.example.json).",
    )
    parser.add_argument(
        "--universe",
        type=Path,
        default=None,
        help="Path to stock universe JSON file (defaults to stock_universe.json or stock_universe.example.json).",
    )
    parser.add_argument(
        "--no-reuse",
        action="store_true",
        help="Disable no-new-session result reuse and force fresh committee evaluation.",
    )
    parser.add_argument(
        "--resume",
        type=str,
        default=None,
        help="Resume an interrupted run_id using saved per-symbol checkpoints.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.config is not None:
        settings.portfolio_path = args.config
    if args.universe is not None:
        settings.universe_path = args.universe

    service = CommitteeService(settings)
    report = service.run_committee(
        trigger_type="CLI",
        allow_reuse=not args.no_reuse,
        resume_run_id=args.resume,
    )

    rows = []
    for sym in report.symbols:
        close_val = sym.indicators.latest_close if sym.indicators else None
        rr_val = sym.candidate_calculations.reward_risk if sym.candidate_calculations else None
        qty_val = sym.candidate_calculations.final_quantity if sym.candidate_calculations else None
        rows.append([
            sym.symbol,
            sym.exchange.value,
            sym.verdict.value,
            f"{close_val:.2f}" if close_val is not None else "N/A",
            f"{rr_val:.2f}" if rr_val is not None else "N/A",
            qty_val if qty_val is not None else "N/A",
        ])

    print(f"\nFinOrbit Report: {report.report_id} | Status: {report.status} | Session: {report.market_session_date or 'N/A'}")
    print(tabulate(rows, headers=["Symbol", "Exchange", "Verdict", "Close", "R:R", "Qty"], tablefmt="github"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
