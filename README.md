# QuantPulse India

Quantitative market analytics for **NIFTY 50, SENSEX, BANK NIFTY and FIN NIFTY**: next-session opening-gap
probabilities, confluence support/resistance with touch probabilities, a 7-algorithm consensus with measured
hit-rates, options analytics (OI walls, max pain, gamma flip, IV smile, Greeks), institutional positioning, and
a paper-trading simulator that charges exact Indian statutory costs.

Runs on **Windows, macOS, Linux, any VM or Docker**. Data comes from free public sources (NSE, BSE, Yahoo
Finance) or your **DhanHQ** API, switchable live from the top-right corner.

> **Not investment advice.** Every forecast is a probability shown next to its own out-of-sample track
> record. The app never places real orders. The Dhan integration is read-only market data.

![Dashboard](docs/screenshots/dashboard.png)

---

## Quick start (any laptop)

You need **Python 3.10 or newer** (3.12 or 3.13 recommended): https://www.python.org/downloads/
On Windows, tick **"Add python.exe to PATH"** in the installer.

```bash
git clone <your-repo-url> quantpulse
cd quantpulse
python run.py          # Windows can also use:  py -3 run.py
```

The first run does everything automatically:

1. creates a private virtual environment in `.venv/`
2. installs `requirements.txt` (takes 1-3 minutes, once)
3. creates `.env` from `.env.example` with a fresh random `SECRET_KEY`
4. starts the server and opens **http://127.0.0.1:8600** in your browser

On the first visit you create the administrator account. This only works from the computer running
the app. Then press **Refresh** (top right). The first refresh downloads 5 years of history and takes
about 20-30 seconds; later refreshes take 5-10 seconds.

Later runs start immediately with the same command. Stop with `Ctrl+C`.

| Platform | Alternative launchers |
|---|---|
| Windows PowerShell | `.\run_local.ps1` |
| macOS / Linux / VM | `./run_local.sh` (`chmod +x run_local.sh` once) |
| Set up only, start later | `python setup_env.py` then `python run.py` |
| Manual | `python -m venv .venv` &rarr; activate &rarr; `pip install -r requirements.txt` &rarr; `python entrypoint.py` |

**Nothing is hardcoded to a path.** Every file (`.env`, database, logs) lives inside the project folder,
so you can clone it anywhere. `.env`, `.venv/` and `data/*.db` are git-ignored, so your Dhan token and
paper trades never reach GitHub.

### VM / server / Docker

```bash
# VM: listen on all interfaces (put it behind a firewall or VPN - it is a single-user analytics app)
HOST=0.0.0.0 python run.py --no-browser

# Docker
docker build -t quantpulse .
docker run -d -p 8600:8600 -v quantpulse-data:/app/data \
  -e BOOTSTRAP_ADMIN_USERNAME=admin -e BOOTSTRAP_ADMIN_PASSWORD='Change-Me-123' quantpulse
```
In Docker or on a remote VM, create the first admin through `BOOTSTRAP_ADMIN_*`, because the browser
setup page only accepts requests from the same machine.

---

## Daily workflow

1. **08:30-09:10 IST**: press **Refresh**. GIFT Nifty, Asian opens and US futures are all live, so the
   opening-gap forecast is at its sharpest. Every pre-open forecast is journaled automatically.
2. **Opening Bias** page: P(gap-up / flat / gap-down), expected open, 68%/95% ranges, what drove the forecast.
3. **After 09:30**: refresh again. The 15-minute opening range has formed and the intraday algorithms have data.
4. **Deep Analysis**: confluence zones with touch probabilities, the 4-step plan with exact breakeven after
   charges, option walls, gamma flip, regime.
5. **Paper Trading**: practise with live-quote fills or journal your real broker fills (manual price),
   then review win rate, profit factor, expectancy and drawdown.

Auto mode (topbar toggle) polls live quotes every 15 s. The full analysis runs only when you press
Refresh, or every N minutes if you enable that on the Configuration page.

---

## What it computes

| Area | Methods |
|---|---|
| Opening gap | Walk-forward ridge regression on timezone-aligned overnight cues (S&P 500, NASDAQ, CBOE VIX, USD/INR, Brent, Nikkei/Hang Seng/KOSPI opens), fused with the **GIFT Nifty vs NSE NIFTY futures (same expiry)** indication by inverse-variance weighting; Birge-ratio widening when the sources disagree; institutional sentiment overlay |
| Support / resistance | Classic, Fibonacci, Camarilla, Woodie, DeMark pivots (daily/weekly/monthly), CPR, volume or TPO profile (POC/VAH/VAL), Gaussian-KDE swing clusters, call/put OI walls, max pain, gamma flip &rarr; confluence zones with strength and reflection-principle touch probabilities |
| Signals | 7 algorithms on 5-min bars (EMA ribbon, VWAP/TWAP sigma bands, Wilder RSI + signal, MACD acceleration, linear-regression slope & R&sup2;, Bollinger bandwidth, 15-min ORB + Z-score), weighted consensus, **measured 30-minute hit-rate per verdict over ~60 sessions**, optional adaptive weights |
| Pre-trade pipeline | 4 steps: pivots/structure &rarr; PCR/OI &rarr; ADX/ATR/VIX regime &rarr; ATM strike, stop, target (1:2), breakeven premium and spot move needed to cover costs |
| Volatility | Close-to-close, Parkinson, Garman-Klass, Rogers-Satchell, Yang-Zhang, GARCH(1,1) by maximum likelihood, VIX-implied move, variance risk premium |
| Regime | Hurst exponent, Lo-MacKinlay variance ratio, Kalman local-linear trend, 3-state Gaussian HMM |
| Options | Black-Scholes-Merton Greeks, Brent IV solver, IV smile, put-call-parity forward, straddle-implied move, OI build-up (writing vs covering), dealer gamma exposure |
| Next session | Walk-forward logistic regression with out-of-sample accuracy/AUC/Brier/p-value; an evidence-weighted ensemble that falls back to "no reliable edge" when the evidence is weak |
| Paper trading | Market/Limit/SL-M/SL orders, fills at bid/ask plus slippage and depth impact, multi-leg averaging, STT/exchange/SEBI/stamp/GST, MTM at the exit side of the book, full ledger, performance analytics |

The full maths is in [docs/METHODOLOGY.md](docs/METHODOLOGY.md) and on the in-app **Help & Method** page.

## Data sources

| Data | Free provider | DhanHQ provider |
|---|---|---|
| Index quotes, breadth, P/E, dividend yield | NSE `allIndices`, BSE SENSEX | Dhan market quote |
| Candles (5-min, daily) | Yahoo Finance (+ yfinance fallback) | Dhan intraday / historical |
| Option chains | NSE option-chain v3; BSE (best effort, BSE throttles bots) | Dhan option chain with greeks |
| GIFT Nifty, NIFTY futures, FII/DII, participant OI, holidays | NSE | NSE (always) |
| Global cues | Yahoo Finance | Yahoo Finance |

Failover: **Dhan &rarr; free sources &rarr; last stored snapshot**, marked `CACHED` with its age. The UI
always shows the data source, latency and how old each dataset is. Daily bars are reconciled with the
exchange's own session OHLC, because free daily feeds often lag a session.

## DhanHQ setup (optional)

1. On web.dhan.co go to **Profile &rarr; Access DhanHQ APIs** (needs the Data API subscription) and generate an access token.
2. In the app, open **Configuration &rarr; DhanHQ credentials**, paste the Client ID and token, press **Save**, then **Test connection**.
3. Switch the top-right selector to **DhanHQ API (Fast Sync)**.

Credentials are written only to `.env` (git-ignored). They never go to the database or logs. Dhan tokens
expire, and the Test button shows the validity date. If Dhan fails, the app silently uses free data and
labels the source as a fallback.

## Configuration

Edit `.env`, or use the **Configuration** page (stored in the database and live without a restart).

| Setting | Default | Meaning |
|---|---|---|
| `HOST` / `PORT` | `127.0.0.1` / `8600` | Where the server listens |
| `OPEN_BROWSER` | `true` | Open a browser tab on start (`run.py`) |
| `DATA_PROVIDER` | `free` | `free` or `dhan` (also switchable in the UI) |
| `DHAN_CLIENT_ID`, `DHAN_ACCESS_TOKEN` | empty | DhanHQ credentials (Config page writes these) |
| `DATABASE_URL` | empty (SQLite in `data/`) | e.g. `postgresql+psycopg://...` (install `psycopg[binary]`) |
| `NIFTY_LOT_SIZE` / `SENSEX_LOT_SIZE` | `65` / `20` | Contract lot sizes (verify after exchange revisions) |
| `BROKERAGE_PER_ORDER` | `20` | Rs per executed order |
| `API_KEY` | empty | Enables machine access with header `api-key` |

Cost defaults reflect the STT rates in force from 1 April 2026 (options 0.15% of sell premium,
futures 0.05%). Every rate can be edited on the Configuration page.

## Development & verification

```bash
python setup_env.py --dev                    # adds pyflakes
.venv/bin/python -B -m unittest discover -s tests     # Windows: .venv\Scripts\python ...
.venv/bin/python scripts/check_py_compat.py  # syntax valid on Python 3.10+
.venv/bin/python scripts/check_js.py         # JS parse/balance (uses node --check if installed)
.venv/bin/python -m pyflakes agent clients common controllers data security service threads util tests
.venv/bin/python scripts/smoke_live.py       # optional: are NSE/BSE/Yahoo reachable from this network?
```
128 unit tests run offline (network access is blocked inside tests). They cover every formula, the
charges benchmark (Rs 16,600.00 gross, Rs 339.74 charges, Rs 16,260.26 net), Dhan&rarr;free failover,
timezone alignment of the gap model, paper fills, auth, CSRF and permissions.

Architecture follows [app_blueprint.md](app_blueprint.md): `entrypoint.py` &rarr; `agent/` (background
loop + WSGI) &rarr; `controllers/` (HTTP only) &rarr; `service/` (rules, quant engine in `service/quant/`)
&rarr; `clients/` (NSE, BSE, Yahoo, Dhan) and `data/` (SQLAlchemy, `qp_` tables). See [AGENTS.md](AGENTS.md).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `python` not found | Install Python 3.10+; on Windows use `py -3 run.py` |
| `pip install` fails | Check internet / corporate proxy (`set HTTPS_PROXY=...`), then `python setup_env.py --force` |
| No matching `bcrypt` distribution | Update pip and use Python 3.12 or 3.13 on a platform with a published bcrypt wheel; setup avoids compiling bcrypt from source |
| Port 8600 busy | `PORT=8700 python run.py` (Windows PowerShell: `$env:PORT=8700; python run.py`) |
| SENSEX options "unavailable" | BSE blocks automated access at times; use Dhan for SENSEX options. Everything else still works |
| Data marked CACHED | All live sources failed. Check `python scripts/smoke_live.py` |
| Forgot admin password | Stop the app, delete `data/quantpulse.db` (this also clears paper trades), start again |

## Disclaimer

For education, research and paper trading only. Markets carry risk. Past model accuracy does not
guarantee future results. Verify lot sizes, expiries and charges with your broker before trading real money.
