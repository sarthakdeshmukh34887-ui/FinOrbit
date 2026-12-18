"""Local SQLite persistence and safe JSON serialization for FinOrbit."""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from committee.schemas import CommitteeReport, SymbolReport


def _sanitize_json_value(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, Decimal):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(obj, np.ndarray):
        return [_sanitize_json_value(x) for x in obj.tolist()]
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _sanitize_json_value(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_sanitize_json_value(x) for x in obj]
    if hasattr(obj, "model_dump"):
        return _sanitize_json_value(obj.model_dump(mode="python"))
    return str(obj)


def safe_json_dumps(obj: Any, indent: Optional[int] = None) -> str:
    """Serialize any Python/Pydantic/NumPy/pandas object to strict RFC-compliant JSON (NaN/Inf -> null)."""
    sanitized = _sanitize_json_value(obj)
    return json.dumps(sanitized, indent=indent, allow_nan=False)


class PersistenceStore:
    """SQLite repository for runs, schedule slots, checkpoints, reports, and verdict history."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    slot_id TEXT,
                    trigger_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    market_session_date TEXT,
                    config_hash TEXT,
                    planned_llm_calls INTEGER DEFAULT 0,
                    actual_llm_calls INTEGER DEFAULT 0,
                    total_symbols INTEGER DEFAULT 0,
                    completed_symbols INTEGER DEFAULT 0,
                    error_message TEXT,
                    report_id TEXT
                );

                CREATE TABLE IF NOT EXISTS schedule_slots (
                    slot_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    run_id TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS run_checkpoints (
                    run_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    symbol_report_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, symbol)
                );

                CREATE TABLE IF NOT EXISTS reports (
                    report_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    slot_id TEXT,
                    generated_at TEXT NOT NULL,
                    market_session_date TEXT,
                    status TEXT NOT NULL,
                    is_partial INTEGER NOT NULL DEFAULT 0,
                    is_reused_session INTEGER NOT NULL DEFAULT 0,
                    reused_from_report_id TEXT,
                    config_hash TEXT,
                    report_json TEXT NOT NULL,
                    json_path TEXT,
                    markdown_path TEXT,
                    html_path TEXT
                );

                CREATE TABLE IF NOT EXISTS symbol_verdicts (
                    report_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    latest_close REAL,
                    rsi_14 REAL,
                    ema_20 REAL,
                    ema_200 REAL,
                    reward_risk REAL,
                    final_quantity INTEGER,
                    market_session_date TEXT,
                    generated_at TEXT NOT NULL,
                    PRIMARY KEY (report_id, symbol)
                );
                """
            )

    def has_slot(self, slot_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status FROM schedule_slots WHERE slot_id = ?", (slot_id,)
            ).fetchone()
            return row is not None and row["status"] in {"RUNNING", "SUCCESS", "PARTIAL", "REUSED"}

    def claim_slot(self, slot_id: str, run_id: str, updated_at: str) -> bool:
        """Atomically claim a schedule slot if not already claimed by a non-failed run."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status FROM schedule_slots WHERE slot_id = ?", (slot_id,)
            ).fetchone()
            if row is not None and row["status"] in {"RUNNING", "SUCCESS", "PARTIAL", "REUSED"}:
                return False
            conn.execute(
                """
                INSERT INTO schedule_slots (slot_id, status, run_id, updated_at)
                VALUES (?, 'RUNNING', ?, ?)
                ON CONFLICT(slot_id) DO UPDATE SET
                    status = excluded.status,
                    run_id = excluded.run_id,
                    updated_at = excluded.updated_at
                """,
                (slot_id, run_id, updated_at),
            )
            return True

    def update_slot_status(self, slot_id: Optional[str], status: str, run_id: str, updated_at: str) -> None:
        if not slot_id:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_slots (slot_id, status, run_id, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(slot_id) DO UPDATE SET
                    status = excluded.status,
                    run_id = excluded.run_id,
                    updated_at = excluded.updated_at
                """,
                (slot_id, status, run_id, updated_at),
            )

    def create_run(
        self,
        run_id: str,
        slot_id: Optional[str],
        trigger_type: str,
        started_at: str,
        config_hash: str,
        total_symbols: int = 0,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, slot_id, trigger_type, status, started_at, config_hash, total_symbols
                ) VALUES (?, ?, ?, 'RUNNING', ?, ?, ?)
                """,
                (run_id, slot_id, trigger_type, started_at, config_hash, total_symbols),
            )

    def update_run_progress(
        self,
        run_id: str,
        completed_symbols: int,
        planned_llm_calls: Optional[int] = None,
        actual_llm_calls: Optional[int] = None,
        total_symbols: Optional[int] = None,
    ) -> None:
        with self._connect() as conn:
            fields = ["completed_symbols = ?"]
            params: list[Any] = [completed_symbols]
            if planned_llm_calls is not None:
                fields.append("planned_llm_calls = ?")
                params.append(planned_llm_calls)
            if actual_llm_calls is not None:
                fields.append("actual_llm_calls = ?")
                params.append(actual_llm_calls)
            if total_symbols is not None:
                fields.append("total_symbols = ?")
                params.append(total_symbols)
            params.append(run_id)
            conn.execute(f"UPDATE runs SET {', '.join(fields)} WHERE run_id = ?", params)

    def finish_run(
        self,
        run_id: str,
        status: str,
        finished_at: str,
        market_session_date: Optional[str] = None,
        planned_llm_calls: int = 0,
        actual_llm_calls: int = 0,
        completed_symbols: int = 0,
        error_message: Optional[str] = None,
        report_id: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runs SET
                    status = ?,
                    finished_at = ?,
                    market_session_date = ?,
                    planned_llm_calls = ?,
                    actual_llm_calls = ?,
                    completed_symbols = ?,
                    error_message = ?,
                    report_id = ?
                WHERE run_id = ?
                """,
                (
                    status,
                    finished_at,
                    market_session_date,
                    planned_llm_calls,
                    actual_llm_calls,
                    completed_symbols,
                    error_message,
                    report_id,
                    run_id,
                ),
            )

    def save_checkpoint(self, run_id: str, symbol_report: SymbolReport, updated_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO run_checkpoints (run_id, symbol, symbol_report_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(run_id, symbol) DO UPDATE SET
                    symbol_report_json = excluded.symbol_report_json,
                    updated_at = excluded.updated_at
                """,
                (run_id, symbol_report.symbol, safe_json_dumps(symbol_report), updated_at),
            )

    def load_checkpoints(self, run_id: str) -> dict[str, SymbolReport]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT symbol, symbol_report_json FROM run_checkpoints WHERE run_id = ?",
                (run_id,),
            ).fetchall()
        result: dict[str, SymbolReport] = {}
        for row in rows:
            result[row["symbol"]] = SymbolReport.model_validate_json(row["symbol_report_json"])
        return result

    def get_latest_run(self) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    def recover_interrupted_runs(self, finished_at: str) -> int:
        """Mark any leftover RUNNING runs/slots from a crashed/killed process as FAILED so startup can resume."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE runs
                SET status = 'FAILED',
                    finished_at = ?,
                    error_message = COALESCE(error_message, 'Interrupted by process restart.')
                WHERE status = 'RUNNING'
                """,
                (finished_at,),
            )
            conn.execute(
                """
                UPDATE schedule_slots
                SET status = 'FAILED',
                    updated_at = ?
                WHERE status = 'RUNNING'
                """,
                (finished_at,),
            )
            return cur.rowcount

    def get_resumable_run(self, config_hash: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM runs
                WHERE status IN ('RUNNING', 'FAILED')
                  AND report_id IS NULL
                  AND config_hash = ?
                ORDER BY started_at DESC LIMIT 1
                """,
                (config_hash,),
            ).fetchone()
            return dict(row) if row else None

    def save_report(
        self,
        report: CommitteeReport,
        config_hash: str,
        json_path: Optional[Path] = None,
        markdown_path: Optional[Path] = None,
        html_path: Optional[Path] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reports (
                    report_id, run_id, slot_id, generated_at, market_session_date,
                    status, is_partial, is_reused_session, reused_from_report_id,
                    config_hash, report_json, json_path, markdown_path, html_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.report_id,
                    report.run_id,
                    report.slot_id,
                    report.generated_at,
                    report.market_session_date,
                    report.status,
                    int(report.is_partial),
                    int(report.is_reused_session),
                    report.reused_from_report_id,
                    config_hash,
                    safe_json_dumps(report),
                    str(json_path) if json_path else None,
                    str(markdown_path) if markdown_path else None,
                    str(html_path) if html_path else None,
                ),
            )
            for sym in report.symbols:
                ind = sym.indicators
                calcs = sym.candidate_calculations
                conn.execute(
                    """
                    INSERT OR REPLACE INTO symbol_verdicts (
                        report_id, symbol, verdict, latest_close, rsi_14, ema_20, ema_200,
                        reward_risk, final_quantity, market_session_date, generated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.report_id,
                        sym.symbol,
                        sym.verdict.value,
                        ind.latest_close if ind else None,
                        ind.rsi_14 if ind else None,
                        ind.ema_20 if ind else None,
                        ind.ema_200 if ind else None,
                        calcs.reward_risk if calcs else None,
                        calcs.final_quantity if calcs else None,
                        report.market_session_date,
                        report.generated_at,
                    ),
                )

    def has_any_successful_report(self) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM reports WHERE status IN ('SUCCESS', 'PARTIAL') LIMIT 1"
            ).fetchone()
            return row is not None

    def get_latest_successful_report(self) -> Optional[tuple[CommitteeReport, str]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT report_json, config_hash FROM reports
                WHERE status IN ('SUCCESS', 'PARTIAL')
                ORDER BY generated_at DESC LIMIT 1
                """
            ).fetchone()
            if not row:
                return None
            return CommitteeReport.model_validate_json(row["report_json"]), row["config_hash"] or ""

    def get_latest_report_any(self) -> Optional[tuple[CommitteeReport, str]]:
        """Most recent report regardless of status (for display/diagnostics)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT report_json, config_hash FROM reports ORDER BY generated_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            return CommitteeReport.model_validate_json(row["report_json"]), row["config_hash"] or ""

    def get_report(self, report_id: str) -> Optional[CommitteeReport]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM reports WHERE report_id = ?", (report_id,)
            ).fetchone()
            if not row:
                return None
            return CommitteeReport.model_validate_json(row["report_json"])

    def list_reports(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT report_id, run_id, slot_id, generated_at, market_session_date,
                       status, is_partial, is_reused_session, reused_from_report_id
                FROM reports
                ORDER BY generated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_symbol_history(self, symbol: str, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT report_id, verdict, latest_close, rsi_14, ema_20, ema_200,
                       reward_risk, final_quantity, market_session_date, generated_at
                FROM symbol_verdicts
                WHERE symbol = ?
                ORDER BY generated_at DESC
                LIMIT ?
                """,
                (symbol.upper(), limit),
            ).fetchall()
            return [dict(r) for r in rows]
