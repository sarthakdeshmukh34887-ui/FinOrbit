"""Read-only FastAPI dashboard API and static build server."""

from __future__ import annotations

import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from committee.config import AppSettings, load_settings
from committee.persistence import PersistenceStore
from committee.reporting import render_html, render_markdown
from committee.scheduler import SchedulerManager
from committee.service import CommitteeService
from committee.universe import load_portfolio_config, load_universe_config, resolve_universe

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_SAFE_SYMBOL_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")

_RANGE_SESSIONS = {
    "1M": 22,
    "3M": 63,
    "6M": 126,
    "1Y": 252,
    "ALL": 10000,
}


def _validate_report_id(report_id: str) -> str:
    if not _SAFE_ID_RE.fullmatch(report_id):
        raise HTTPException(status_code=400, detail="Invalid report_id format.")
    return report_id


def _validate_symbol(symbol: str) -> str:
    clean = symbol.strip().upper()
    if not _SAFE_SYMBOL_RE.fullmatch(clean):
        raise HTTPException(status_code=400, detail="Invalid symbol format.")
    return clean


def create_app(
    settings: Optional[AppSettings] = None,
    service: Optional[CommitteeService] = None,
    scheduler: Optional[SchedulerManager] = None,
    enable_scheduler: bool = True,
) -> FastAPI:
    """Create the read-only FinOrbit FastAPI application."""
    cfg = settings or load_settings()
    store = service.store if service else PersistenceStore(cfg.resolved_db_path())
    svc = service or CommitteeService(cfg, store=store)
    sched = scheduler or SchedulerManager(cfg, svc)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if enable_scheduler:
            sched.start(run_startup_checks=True)
        try:
            yield
        finally:
            if enable_scheduler:
                sched.shutdown()

    app = FastAPI(
        title="FinOrbit Read-Only API",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.get("/api/health")
    def get_health():
        return {
            "status": "ok",
            "mode": "read_only",
            "scheduler_running": sched.get_status()["scheduler_running"],
        }

    @app.get("/api/scheduler")
    def get_scheduler():
        return sched.get_status()

    @app.get("/api/runs/current")
    def get_current_run():
        latest_run = store.get_latest_run()
        return {
            "analysis_in_progress": svc.is_running(),
            "latest_run": latest_run,
        }

    @app.get("/api/universe")
    def get_universe():
        portfolio = load_portfolio_config(cfg.resolved_portfolio_path())
        universe = load_universe_config(cfg.resolved_universe_path())
        resolved, coverage = resolve_universe(portfolio, universe)
        return {
            "coverage": coverage.model_dump(mode="json"),
            "groups": [
                {"id": g.id, "name": g.name, "enabled": g.enabled, "category": g.category}
                for g in universe.groups
            ],
            "symbols": [
                {
                    "symbol": r.symbol,
                    "exchange": r.exchange.value,
                    "ticker": r.ticker,
                    "asset_class": r.asset_class.value,
                    "sector": r.sector,
                    "groups": r.groups,
                    "group_names": r.group_names,
                    "is_holding": r.is_holding,
                    "corporate_action_warning": r.corporate_action_warning,
                    "notes": r.notes,
                }
                for r in resolved
            ],
        }

    @app.get("/api/reports/latest")
    def get_latest_report():
        latest = store.get_latest_successful_report()
        if latest is None:
            raise HTTPException(status_code=404, detail="No successful report available yet.")
        report, _ = latest
        return report.model_dump(mode="json")

    @app.get("/api/reports/latest-any")
    def get_latest_report_any():
        """Most recent report of any status, for diagnostics when no report succeeded."""
        latest = store.get_latest_report_any()
        if latest is None:
            raise HTTPException(status_code=404, detail="No report available yet.")
        report, _ = latest
        return report.model_dump(mode="json")

    @app.get("/api/reports")
    def list_reports(limit: int = Query(default=30, ge=1, le=100)):
        return {"reports": store.list_reports(limit=limit)}

    @app.get("/api/reports/{report_id}")
    def get_report(report_id: str):
        safe_id = _validate_report_id(report_id)
        report = store.get_report(safe_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        return report.model_dump(mode="json")

    @app.get("/api/reports/{report_id}/symbols/{symbol}")
    def get_report_symbol(report_id: str, symbol: str):
        safe_id = _validate_report_id(report_id)
        safe_sym = _validate_symbol(symbol)
        report = store.get_report(safe_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        match = next((s for s in report.symbols if s.symbol == safe_sym), None)
        if match is None:
            raise HTTPException(status_code=404, detail="Symbol not found in report.")
        history = store.get_symbol_history(safe_sym, limit=30)
        return {
            "report_id": report.report_id,
            "market_session_date": report.market_session_date,
            "symbol_report": match.model_dump(mode="json"),
            "history": history,
        }

    @app.get("/api/reports/{report_id}/symbols/{symbol}/chart")
    def get_symbol_chart(
        report_id: str,
        symbol: str,
        range: Literal["1M", "3M", "6M", "1Y", "ALL"] = Query(default="6M"),
    ):
        safe_id = _validate_report_id(report_id)
        safe_sym = _validate_symbol(symbol)
        report = store.get_report(safe_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        match = next((s for s in report.symbols if s.symbol == safe_sym), None)
        if match is None:
            raise HTTPException(status_code=404, detail="Symbol not found in report.")
        limit = _RANGE_SESSIONS[range]
        series = match.chart_series[-limit:] if len(match.chart_series) > limit else match.chart_series
        return {
            "symbol": match.symbol,
            "ticker": match.ticker,
            "range": range,
            "session_date": report.market_session_date,
            "indicators": match.indicators.model_dump(mode="json") if match.indicators else None,
            "candidate_calculations": (
                match.candidate_calculations.model_dump(mode="json")
                if match.candidate_calculations
                else None
            ),
            "series": [pt.model_dump(mode="json") for pt in series],
        }

    @app.get("/api/reports/{report_id}/export")
    def export_report(
        report_id: str,
        format: Literal["markdown", "html"] = Query(default="markdown"),
    ):
        safe_id = _validate_report_id(report_id)
        report = store.get_report(safe_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        if format == "markdown":
            return PlainTextResponse(
                content=render_markdown(report),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{safe_id}.md"'},
            )
        return HTMLResponse(
            content=render_html(report),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe_id}.html"'},
        )

    # Serve ONLY the built dashboard directory if it exists
    dist_dir = cfg.resolved_dashboard_dist_dir()
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="dashboard_assets")

        @app.get("/", include_in_schema=False)
        def serve_index():
            return FileResponse(str(dist_dir / "index.html"))

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found.")
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_file() and str(candidate).startswith(str(dist_dir.resolve())):
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app
