
Master Build Prompt for Claude Code (Tailored to App_bluprint.md)


Phase 1: Blueprint Alignment & Skeleton Setup

1. Read All Local Instructions First: Read App_bluprint.md (or AGENTS.md) and any files in .github/instructions/ (such as backend.instructions.md and frontend.instructions.md) before writing a single line of code. Use the secondary instruction files as conceptual references without letting them override our trading domain needs.
2. Strict Blueprint Architecture (§2 & §3):
	• Replicate the exact directory structure and dependency rules from App_bluprint.md:
entrypoint.py → agent/agent.py (background thread + Flask WSGI) → controllers/ (Blueprints) → service/ (Quant Engine & Business Logic) → clients/ (Market Data & Dhan API wrappers) & data/ (dao.py → models.py → db.py with SQLite locally / PostgreSQL in pod).
	• Never break the dependency rule: Controllers never talk to the DB or external APIs directly; clients never contain business or math rules; nothing imports from controllers.
	• Frontend Stack (§10): Stick strictly to server-rendered Jinja2 templates extending templates/base.html, static/css/portal.css (dark + light theme support, no inline colors, no external CDNs, no npm/React build step), and modular plain JS IIFEs using window.AAP (api, poll, esc, ago, toast).
3. App Definition (§1):
	• app_name: QuantPulse India (or define in common/constants.py as APP_NAME)
	• table_prefix: qp_ (every SQLAlchemy table must start with qp_)
	• permissions: market.view, market.refresh, paper.trade, paper.manage, config.view, config.manage, admin.users, admin.activity.

Phase 2: Data Sources & Institutional Reference Integration

Build clean, isolated external clients under clients/ (stateless HTTP/SDK wrappers with timeouts, typed CustomClientException, and zero business logic):
1. Dual Market Data Provider (clients/free_market_client.py & clients/dhan_client.py):
	• Free Live Data Source: Fetch real-time/near-live quotes, historical OHLCV candles, and Option Chains for NIFTY 50, SENSEX, BANKNIFTY, India VIX, and top NSE/BSE stocks using reliable public NSE/BSE endpoints and yfinance fallbacks with proper session/cookie headers and rate-limit handling.
	• DhanHQ API Client: Integrate DhanHQ REST & Market Feed APIs for ultra-low-latency tick data, historical intraday candles, and option chain depth.
	• Hot-Swappable Data Source Toggle:
		• Store the active provider (free vs. dhan) in app config/database via service/config_service.py and controllers/config_api.py.
		• Expose a quick-switch selector in the top-right header (templates/base.html) AND a full configuration panel under templates/config.html (where users can enter/update Dhan Client ID & Access Token safely via .env / Vault helper—never hardcoded or logged).
2. Institutional Benchmark & Global Sentiment Sync (clients/global_sentiment_client.py):
	• Research how top Indian institutional desks (e.g., Kotak Institutional Equities, Motilal Oswal, ICICI Direct quant desks) compute pre-market and intraday sentiment.
	• On user refresh (POST /api/v1/market/refresh), fetch and store (with collected_at timestamp so the UI always displays data age via AAP.ago):
		• GIFT NIFTY live premium/discount vs. NIFTY spot
		• India VIX & VIX intraday % change
		• FII / DII Cash & F&O Net Activity
		• Global Overnight Cues (S&P 500, NASDAQ, Nikkei, Hang Seng, USD/INR, Brent Crude)
		• Index Option Chain Metrics (PCR, Total Call OI vs. Put OI, ΔOI).

Phase 3: Quantitative Math & Algorithmic Engine (service/quant_engine.py)

Build a high-precision, deterministic quantitative engine in Python (numpy, scipy, pandas) inside service/—completely decoupled from HTTP request threads:
1. Market Opening Bias & Gap Prediction Model (Positive vs. Negative Open):
	• Calculate a multi-factor weighted probability score (-100% Strong Bearish Gap to +100% Strong Bullish Gap) and expected opening point range (\(\Delta \) points) using:
		• GIFT NIFTY basis spread & overnight drift
		• Overnight global index correlation-weighted returns
		• India VIX volatility regime adjustment (implied daily move \(= \text{Spot} \times \frac{\text{VIX}}{\sqrt{252}}\))
		• FII/DII net index futures positioning & Option PCR skew.
2. Multi-Method Support & Resistance (S/R) Confluence Engine:
	• Classic, Fibonacci, and Camarilla Pivot Points (Daily & Weekly).
	• Volume Profile (VPOC, VAH, VAL): Compute Point of Control and 70% Value Area from intraday volume-at-price distribution.
	• Options-Derived S/R Walls: Calculate exact Max Pain strike, top 3 Call OI Resistance walls, top 3 Put OI Support walls, and live Change-in-OI (\(\Delta \)OI) shifts to detect trapped writers or short covering.
	• Algorithmic Swing Clustering: Apply Gaussian Kernel Density Estimation (scipy.stats.gaussian_kde) over historical swing highs/lows to cluster overlapping levels into high-confidence S/R zones with strength scores.
3. Intraday Volatility, Trend & Options Analytics:
	• Anchored VWAP + Standard Deviation Bands (\(\pm 1\sigma, \pm 2\sigma\)), ATR (14), RSI, MACD, and Bollinger/Keltner Squeeze regime detection (Trending vs. Mean-Reverting).
	• Black-Scholes-Merton Greeks & IV: Compute Delta, Gamma, Theta, Vega, and Implied Volatility for ATM/OTM strikes.
4. Institutional-Grade Paper Trading Simulator (service/paper_trading_service.py):
	• Even though it is paper trading, enforce zero compromise on realism:
		• Simulate realistic order execution (Market, Limit, SL-M) using live bid/ask/LTP with configurable slippage modeling.
		• Deduct exact Indian statutory charges on every simulated trade: Brokerage, STT (Securities Transaction Tax), Exchange Transaction Charges, SEBI Turnover Fees, Stamp Duty, and 18% GST.
		• Persist every order, position, and trade ledger entry in SQLite/PostgreSQL (qp_paper_orders, qp_paper_positions, qp_paper_trades) with full audit trail (@track_activity).
		• Compute real-time MTM P&L, Net Realized P&L (after taxes/charges), Win Rate, Profit Factor, Expectancy, and Max Drawdown.

Phase 4: Non-Blocking Concurrency & High-Craft UI Animations

1. Non-Blocking Background Execution (§4):
	• Never block Flask HTTP worker threads during heavy quant calculations or external API fetches.
	• Use Agent.run() (agent/agent.py) + threads/custom_threadpool.py with single-flight locking (_running dict) so rapid user clicks on "Refresh" attach to the active job instead of spawning duplicate API calls, and background ticks stream smoothly into SQLite/memory cache.
2. Smooth UI & Hardware-Accelerated Animations (static/css/portal.css & static/js/):
	• Maintain App_bluprint.md's clean class structure (.page-head, .card, .stats-grid, .pill-*, .data-table, .modal), supporting both Dark Mode (default trading terminal theme) and Light Mode.
	• Add GPU-accelerated CSS transitions (transform, opacity), tabular monospace numbers (font-variant-numeric: tabular-nums) with smooth flash-highlight animations on price/level updates, animated probability gauges for Opening Bias, and smooth SVG/Canvas interactive price & S/R zone visualizations—ensuring 60fps performance that never stalls or slows down backend calculations.
	• Include data freshness badges (collected X ago) and a clear Active Source pill (LIVE: DHAN vs LIVE: FREE) in the top-right bar.

Execution & Verification Rules (§11, §13, §16)

1. Plan First: Inspect App_bluprint.md and existing files, then output your proposed file tree, database schema (qp_* tables), and math model summary before coding.
2. Build Step-by-Step:
	• Step 1: Core skeleton (common/constants.py, data/db.py, models.py, dao.py, agent/agent.py, auth/config).
	• Step 2: External clients (free_market_client.py, dhan_client.py, global_sentiment_client.py).
	• Step 3: Quantitative engine (quant_engine.py) & Paper Trading ledger (paper_trading_service.py).
	• Step 4: Blueprints (controllers/market_api.py, controllers/paper_api.py, controllers/dashboard_ui.py) & UI (dashboard.html, market_analysis.html, paper_trading.html, config.html, portal.css, portal.js).
3. Mandatory Verification (§13):
	• Write comprehensive unittest suites under tests/ (with mocked network fixtures—no live network calls in tests) verifying all math formulas (Pivots, KDE S/R clustering, Gap Probability, Black-Scholes, Indian STT/GST/brokerage math) and data source switching.
	• Run all blueprint checks (unittest, check_py39.py, check_js.py, pyflakes) and verify every item in §16 Definition of Done before finishing.
