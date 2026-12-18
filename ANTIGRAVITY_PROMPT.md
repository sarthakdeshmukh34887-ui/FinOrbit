# FinOrbit Build Specification

This workspace implements **FinOrbit — Autonomous Multi-Agent Investment Committee** according to the architectural specification:

- **Scheduled, Read-Only Architecture**: Automatic morning runs at `08:30 Asia/Kolkata` via APScheduler 3.x with startup catch-up, first-run bootstrap, and no manual analysis triggers in the UI or public API.
- **Gemini-Only 4-Agent Committee with Two Credential Profiles**:
  1. `Gain — The Hunter` (Gemini · Strategy, `GEMINI_STRATEGY_MODEL`)
  2. `Habits — The Historian` (Gemini · Review, `GEMINI_REVIEW_MODEL`)
  3. `Risk — The Guardian` (Gemini · Review, `GEMINI_REVIEW_MODEL`)
  4. `Boss — The Arbiter` (Gemini · Strategy, `GEMINI_STRATEGY_MODEL`)
- **Deterministic Financial Engine**: All RSI(14), ATR(14), EMA20, EMA200, rolling 20-session VWAP, support/resistance, reward/risk (>= 3.0 default), position sizing, itemized Indian charges/tax estimates, and fail-closed `INVEST` verdict guards are computed in Python.
- **Persistence & Read-Only Dashboard**: SQLite (`data/finorbit.db`), timestamped JSON/Markdown/HTML reports (`reports/`), FastAPI read-only endpoints, and a React + TypeScript + Vite + TradingView Lightweight Charts dashboard.
- **Two Gemini Credential Profiles**: Strategy (Gain & Boss) and Review (Habits & Risk). Separate API keys, models, rate limits, and circuit breakers. Never cross-profiles on failure.
