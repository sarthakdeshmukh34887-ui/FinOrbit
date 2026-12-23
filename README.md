# FinOrbit — Autonomous Multi-Agent Investment Committee

FinOrbit is a local research dashboard for selected Indian shares and ETFs. It
automatically analyzes the configured stock universe every morning and presents
technical statistics, conditional trade scenarios, risk calculations, charts,
and a four-agent investment discussion.

FinOrbit does not connect to a broker, execute orders, use Telegram, or manage
money.

> Research and education only—not investment, legal, or tax advice. Prices may
> be delayed, adjusted, incomplete, or unavailable. Agent targets are scenarios,
> not guaranteed predictions. Costs, taxes, and profits are estimates.

## Core behavior

- Automatic analysis at **08:30 Asia/Kolkata** by default
- Startup catch-up when a scheduled run was missed
- No manual Run button
- Read-only dashboard and API
- Four agents, two Google Gemini credential profiles (Strategy & Review)
- Deterministic financial calculations and verdict safeguards
- Saved charts, reports, agent discussions, and historical verdicts
- Partial-report and stale-data handling
- Local SQLite and report storage (automatic cleanup of artifacts older than 2 runs)
- Enhanced market data stability (Yahoo Finance via User-Agent session)

## Agent committee

| Agent | Credential Profile | Purpose |
|---|---|---|
| Gain — The Hunter | Strategy | Momentum, trend, upside thesis, initial scenario |
| Habits — The Historian | Review | Independent critique, entry timing, pattern warnings |
| Risk — The Guardian | Review | Cash, concentration, allocation and risk objections |
| Boss — The Arbiter | Strategy | Synthesis and requested verdict |

Processing sequence:

```text
Market Data and Indicators
        │
        ▼
Gain — Gemini · Strategy
        │
        ▼
Habits — Gemini · Review
        │
        ▼
Deterministic Candidate Math
        │
        ▼
Risk — Gemini · Review
        │
        ▼
Boss — Gemini · Strategy
        │
        ▼
Final Deterministic Guard
        │
        ▼
SQLite Reports → Read-only React Dashboard
```

The agents do not perform authoritative position sizing, cost calculations, or
tax calculations. Credential profiles are never silently substituted when one
fails.

## Prerequisites

- Python 3.10 or newer
- Node.js 20 LTS or newer
- Two Google Gemini API keys (Strategy & Review profiles)
- Internet access for scheduled market-data and model requests

## Installation

### 1. Create the Python environment

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

### 2. Create local configuration

macOS/Linux:

```bash
cp .env.example .env
cp portfolio.example.json portfolio.json
cp stock_universe.example.json stock_universe.json
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
Copy-Item portfolio.example.json portfolio.json
Copy-Item stock_universe.example.json stock_universe.json
```

Edit `.env`:

```dotenv
GEMINI_STRATEGY_API_KEY=your-strategy-key
GEMINI_REVIEW_API_KEY=your-review-key

GEMINI_STRATEGY_MODEL=gemini-2.0-flash
GEMINI_REVIEW_MODEL=gemini-2.0-flash

GEMINI_TEMPERATURE=0.1
GEMINI_TIMEOUT_SECONDS=75
GEMINI_MAX_RETRIES=2
GEMINI_MAX_OUTPUT_TOKENS=1200
GEMINI_STRATEGY_RPM=30
GEMINI_REVIEW_RPM=30

LLM_CONCURRENCY=3

DAILY_ANALYSIS_ENABLED=true
DAILY_ANALYSIS_TIME=08:30
DAILY_ANALYSIS_TIMEZONE=Asia/Kolkata
STARTUP_CATCH_UP=true

DASHBOARD_HOST=127.0.0.1
DASHBOARD_PORT=8000
```

Model availability depends on your API accounts. Do not commit `.env` or paste
keys into agent chats, reports, or frontend source.

### 3. Configure finances and holdings

Edit `portfolio.json`. Example:

```json
{
  "user_finances": {
    "total_liquid_bank_balance": 500000.0,
    "free_cash_for_trading": 100000.0,
    "risk_tolerance_per_trade_pct": 1.5
  },
  "analysis_settings": {
    "minimum_reward_risk": 3.0,
    "max_sector_allocation_pct": 25.0,
    "default_trim_pct": 50.0,
    "history_period": "2y",
    "recent_analysis_sessions": 126
  },
  "current_holdings": [],
  "target_watchlist": []
}
```

The automatically tracked universe comes from `stock_universe.json`. Current
holdings are merged into that universe so they are not omitted.

The scheduler reloads both JSON files before each scheduled run. The dashboard
does not edit them.

### 4. Install and build the dashboard

```bash
cd dashboard
npm install
npm run build
cd ..
```

## Start FinOrbit

```bash
python main.py
```

Open:

```text
http://127.0.0.1:8000
```

The production-style local server runs without Uvicorn reload to avoid duplicate
schedulers.

**First-launch notice:** If no successful report exists, FinOrbit automatically
starts an analysis. A full valid universe can require approximately four model
calls per symbol (approximately two per credential profile) and may incur
substantial API usage.

For unattended operation, configure `main.py` as an operating-system startup
service. The computer and application must be running at the scheduled time;
otherwise startup catch-up handles the missed slot when enabled.

## Daily operation

No daily user action is required.

At the scheduled time, FinOrbit:

1. Reloads portfolio and universe configuration.
2. Resolves and deduplicates symbols.
3. Downloads and validates market data.
4. Calculates deterministic indicators.
5. Runs the four-agent committee for valid symbols.
6. Applies risk, allocation, cost, tax, and verdict guards.
7. Saves checkpoints and reports.
8. Makes the new report available to the dashboard automatically.

At 08:30, daily analysis normally uses information through the previous
completed available market session.

If no newer session is available and inputs have not materially changed, FinOrbit
can reuse existing results and skip unnecessary duplicate model calls. A no-data
response is not automatically assumed to be a market holiday.

If a run fails, the previous successful report remains visible with stale-data
and failure warnings.

## Tracked stock universe

The curated seed universe includes selected listings associated with:

- Tata
- Reliance Industries/Mukesh Ambani group scope
- Adani
- Bajaj
- Godrej
- Major public- and private-sector banks

It also includes TVS Motor, Hero MotoCorp, Rubicon Research, Sun Pharma,
SilverBees, GoldBees, BankBees, InterGlobe Aviation, Hyundai Motor India, LG
Electronics India, CEAT, MRF, Gulf Oil Lubricants, Jio Financial, Larsen &
Toubro, JSW Steel, Jindal Steel, and Blue Star.

Important limitations:

- "All" group lists are curated seeds, not guaranteed exhaustive or permanently
  current group classifications.
- Symbols, listings, and corporate actions require validation.
- JIOFIN represents Jio Financial Services, not the unlisted telecom company.
- JINDALSTEL represents Jindal Steel; Jindal Stainless would require JSL.
- New listings may not have enough history for EMA200.
- Tata Motors-related successor symbols require corporate-action-aware handling.
- Unresolved and no-data symbols remain visible rather than being silently
  removed.

## Dashboard

The dashboard provides:

- Executive statistics and verdict distribution
- Group, category, holdings, and warning filters
- Selected-share indicator and scenario statistics
- Candlestick and volume charts
- EMA20, EMA200, VWAP, support/resistance, and scenario overlays
- RSI and ATR panels
- Gemini · Strategy / Gemini · Review labelled four-agent War Room
- Position-sizing and allocation audit
- Itemized cost/tax scenario audit
- Historical reports and verdict changes
- Markdown and HTML export
- Scheduler status and next automatic analysis time

Opening, refreshing, filtering, selecting a share, or exporting a report never
starts a new analysis.

## Verdicts

For new targets:

- `INVEST`: All configured entry gates pass
- `AVOID`: The setup does not qualify

For holdings:

- `HOLD`
- `TRIM`
- `EXIT`

For unreliable failures:

- `NO_DECISION`

INVEST is fail-closed. The Boss cannot override invalid scenario levels,
insufficient cash, zero quantity, failed allocation checks, or reward/risk below
the configured threshold.

## Reward/risk and sizing

The default new-entry minimum is 1:3.

```text
risk_per_share = entry - stop
reward_per_share = target - entry
reward_risk = reward_per_share / risk_per_share

risk_budget =
    free_cash_for_trading × risk_tolerance_per_trade_pct / 100

quantity_by_risk =
    floor(risk_budget / risk_per_share)
```

Final quantity is constrained by both risk budget and free cash, including
estimated acquisition costs.

TRIM recommendations display both quantity and actual percentage. Stops and
targets are conditional scenarios; gaps and slippage can prevent execution at
those prices.

## Market data

The default provider is Yahoo Finance through yfinance. It supplies latest
available/EOD and historical data, not a guaranteed real-time broker feed.
Market data fetching uses a custom browser User-Agent session to enhance
connection stability and bypass 401 Unauthorized errors.

Indicators include:

- RSI(14), Wilder smoothing
- ATR(14), Wilder smoothing
- EMA20
- EMA200
- Rolling 20-session VWAP
- Deterministic support/resistance
- Recent price and trend-location statistics

Optional India VIX, delivery, promoter, sector, or intraday information is shown
as unavailable when its source fails. Agents cannot invent missing statistics.

There is no active broker API in the default system.

## Costs and taxes

Charge and tax profiles are configurable. Delivery/swing and intraday activity
may require different treatment.

FinOrbit does not automatically:

- Apply GST to full trade notional
- Treat missing charges as zero
- Label intraday equity income as STCG
- Apply equity tax assumptions automatically to GoldBees or SilverBees
- Calculate your complete personal tax liability

Review all generated charge/tax assumptions before interpreting estimated net
profit.

## Privacy and security

- API keys remain in the backend `.env`.
- The server binds to `127.0.0.1` by default.
- The browser cannot choose arbitrary report or configuration file paths.
- Reports and SQLite data may contain sensitive financial information.
- Risk analysis uses the Review Gemini profile, so minimize the financial context
  sent to that agent.
- Do not expose the local server publicly without adding appropriate security
  controls.

## Read-only API

```text
GET /api/health
GET /api/scheduler
GET /api/runs/current
GET /api/universe
GET /api/reports/latest
GET /api/reports
GET /api/reports/{report_id}
GET /api/reports/{report_id}/symbols/{symbol}
GET /api/reports/{report_id}/symbols/{symbol}/chart?range=6M
GET /api/reports/{report_id}/export?format=markdown
GET /api/reports/{report_id}/export?format=html
```

These endpoints return saved data only. They do not trigger market-data or LLM
requests.

## Diagnostic CLI

Normal dashboard use does not require the CLI. For diagnostics:

```bash
python firm.py --help
python firm.py --config portfolio.json
```

## Testing

Backend:

```bash
pytest -q
```

Frontend:

```bash
cd dashboard
npm test
npm run build
```

Offline tests use synthetic market data and mocked Gemini clients. They
do not require paid API calls.

## Troubleshooting

### Dashboard shows an old report

Check scheduler status and the latest run error. FinOrbit deliberately preserves
the previous successful report after failures.

### A symbol shows NO_DATA or NO_DECISION

Check symbol mapping, listing status, corporate actions, provider availability,
and data history. Requested symbols are not silently removed.

### EMA200 is N/A

The listing may have fewer than 200 valid sessions. FinOrbit does not infer a
200-day trend from shorter history.

### A credential profile fails

FinOrbit does not silently switch between the Strategy and Review credential
profiles. Check the relevant API key, model availability, quotas, and provider
status. The circuit breaker isolates the failed profile.

### Scheduled analysis did not run

Confirm the application was running, automatic analysis is enabled, the timezone
is `Asia/Kolkata`, and startup catch-up is configured. Avoid running multiple
scheduler-enabled server instances.
