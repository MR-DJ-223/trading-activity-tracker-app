"""App definition, settings keys, permissions, instruments and market constants."""

APP_NAME: str = "QuantPulse India"
APP_SLUG: str = "quantpulse-india"
APP_VERSION: str = "1.0.0"
TABLE_PREFIX: str = "qp_"
SQLITE_FILENAME: str = "quantpulse.db"
MIN_PYTHON = (3, 10)

# --- Environment parameters ---------------------------------------------------
ENV_PARAMETER_HOST: str = "HOST"
ENV_DEFAULT_HOST: str = "127.0.0.1"
ENV_PARAMETER_PORT: str = "PORT"
ENV_DEFAULT_PORT: int = 8600
ENV_PARAMETER_SECRET_KEY: str = "SECRET_KEY"
ENV_PARAMETER_API_KEY: str = "API_KEY"
ENV_PARAMETER_BOOTSTRAP_ADMIN_USERNAME: str = "BOOTSTRAP_ADMIN_USERNAME"
ENV_PARAMETER_BOOTSTRAP_ADMIN_PASSWORD: str = "BOOTSTRAP_ADMIN_PASSWORD"
ENV_PARAMETER_DATABASE_URL: str = "DATABASE_URL"
ENV_PARAMETER_SQLITE_PATH: str = "SQLITE_PATH"
ENV_PARAMETER_DATA_PROVIDER: str = "DATA_PROVIDER"
ENV_DEFAULT_DATA_PROVIDER: str = "free"
ENV_PARAMETER_DHAN_CLIENT_ID: str = "DHAN_CLIENT_ID"
ENV_PARAMETER_DHAN_ACCESS_TOKEN: str = "DHAN_ACCESS_TOKEN"
ENV_PARAMETER_UPSTOX_ACCESS_TOKEN: str = "UPSTOX_ACCESS_TOKEN"
ENV_PARAMETER_ANGEL_API_KEY: str = "ANGEL_API_KEY"
ENV_PARAMETER_ANGEL_CLIENT_CODE: str = "ANGEL_CLIENT_CODE"
ENV_PARAMETER_ANGEL_PIN: str = "ANGEL_PIN"
ENV_PARAMETER_ANGEL_TOTP_SECRET: str = "ANGEL_TOTP_SECRET"
ENV_PARAMETER_POLL_INTERVAL_SEC: str = "POLL_INTERVAL_SEC"
ENV_DEFAULT_POLL_INTERVAL_SEC: int = 15
ENV_PARAMETER_HTTP_TIMEOUT_SEC: str = "HTTP_TIMEOUT_SEC"
ENV_DEFAULT_HTTP_TIMEOUT_SEC: int = 15
ENV_PARAMETER_VERIFY_SSL: str = "VERIFY_SSL"
ENV_PARAMETER_SENSEX_LOT_SIZE: str = "SENSEX_LOT_SIZE"
ENV_PARAMETER_NIFTY_LOT_SIZE: str = "NIFTY_LOT_SIZE"
ENV_PARAMETER_BANKNIFTY_LOT_SIZE: str = "BANKNIFTY_LOT_SIZE"
ENV_PARAMETER_FINNIFTY_LOT_SIZE: str = "FINNIFTY_LOT_SIZE"
ENV_PARAMETER_BROKERAGE_PER_ORDER: str = "BROKERAGE_PER_ORDER"
ENV_PARAMETER_SESSION_COOKIE_SECURE: str = "SESSION_COOKIE_SECURE"

# Outbound endpoints (overridable for proxies / tests)
ENV_PARAMETER_NSE_BASE_URL: str = "NSE_BASE_URL"
ENV_DEFAULT_NSE_BASE_URL: str = "https://www.nseindia.com"
ENV_PARAMETER_NSE_ARCHIVES_URL: str = "NSE_ARCHIVES_URL"
ENV_DEFAULT_NSE_ARCHIVES_URL: str = "https://nsearchives.nseindia.com"
ENV_PARAMETER_BSE_API_URL: str = "BSE_API_URL"
ENV_DEFAULT_BSE_API_URL: str = "https://api.bseindia.com"
ENV_PARAMETER_YAHOO_CHART_URL: str = "YAHOO_CHART_URL"
ENV_DEFAULT_YAHOO_CHART_URL: str = "https://query1.finance.yahoo.com/v8/finance/chart"
ENV_PARAMETER_DHAN_BASE_URL: str = "DHAN_BASE_URL"
ENV_DEFAULT_DHAN_BASE_URL: str = "https://api.dhan.co/v2"
ENV_PARAMETER_UPSTOX_BASE_URL: str = "UPSTOX_BASE_URL"
ENV_DEFAULT_UPSTOX_BASE_URL: str = "https://api.upstox.com"
ENV_PARAMETER_ANGEL_BASE_URL: str = "ANGEL_BASE_URL"
ENV_DEFAULT_ANGEL_BASE_URL: str = "https://apiconnect.angelone.in"

# --- Roles & permissions ------------------------------------------------------
ROLE_ADMIN: str = "admin"
ROLE_OPERATOR: str = "operator"
ROLE_VIEWER: str = "viewer"
ROLES = [ROLE_ADMIN, ROLE_OPERATOR, ROLE_VIEWER]

PERM_MARKET_VIEW: str = "market.view"
PERM_MARKET_REFRESH: str = "market.refresh"
PERM_PAPER_TRADE: str = "paper.trade"
PERM_PAPER_MANAGE: str = "paper.manage"
PERM_CONFIG_VIEW: str = "config.view"
PERM_CONFIG_MANAGE: str = "config.manage"
PERM_ADMIN_USERS: str = "admin.users"
PERM_ADMIN_ACTIVITY: str = "admin.activity"

ALL_PERMISSIONS = [
    (PERM_MARKET_VIEW, "View market data, analysis, levels and predictions"),
    (PERM_MARKET_REFRESH, "Trigger a market data refresh / analysis run"),
    (PERM_PAPER_TRADE, "Place, modify and cancel paper orders"),
    (PERM_PAPER_MANAGE, "Reset the paper account / manage paper settings"),
    (PERM_CONFIG_VIEW, "View configuration"),
    (PERM_CONFIG_MANAGE, "Change configuration, data provider and Dhan credentials"),
    (PERM_ADMIN_USERS, "Manage users and permissions"),
    (PERM_ADMIN_ACTIVITY, "View the activity (audit) log"),
]
DEFAULT_ROLE_PERMISSIONS = {
    ROLE_ADMIN: [p for p, _ in ALL_PERMISSIONS],
    ROLE_OPERATOR: [PERM_MARKET_VIEW, PERM_MARKET_REFRESH, PERM_PAPER_TRADE, PERM_PAPER_MANAGE, PERM_CONFIG_VIEW],
    ROLE_VIEWER: [PERM_MARKET_VIEW, PERM_CONFIG_VIEW],
}

# --- Data providers -----------------------------------------------------------
PROVIDER_FREE: str = "free"
PROVIDER_UPSTOX: str = "upstox"
PROVIDER_ANGELONE: str = "angelone"
PROVIDER_DHAN: str = "dhan"
PROVIDERS = [PROVIDER_FREE, PROVIDER_UPSTOX, PROVIDER_ANGELONE, PROVIDER_DHAN]
PROVIDER_LABELS = {
    PROVIDER_FREE: "Free Source (Auto)",
    PROVIDER_UPSTOX: "Upstox API (Free Live)",
    PROVIDER_ANGELONE: "Angel One SmartAPI (Free Live)",
    PROVIDER_DHAN: "DhanHQ API (Fast Sync)",
}

# --- Instruments ----------------------------------------------------------------
# dhan_id: DhanHQ v2 security id in segment IDX_I (verify on the Config page "Test Dhan").
SYMBOLS = {
    "NIFTY": {
        "name": "NIFTY 50", "exchange": "NSE", "yahoo": "^NSEI", "nse_index": "NIFTY 50",
        "nse_oc": "NIFTY", "dhan_id": 13, "upstox_key": "NSE_INDEX|Nifty 50", "angel_exchange": "NSE", "angel_token": "99926000", "strike_step": 50, "lot_env": ENV_PARAMETER_NIFTY_LOT_SIZE,
        "lot_default": 65, "options": True, "fo_exchange": "NSE",
    },
    "SENSEX": {
        "name": "SENSEX", "exchange": "BSE", "yahoo": "^BSESN", "bse_scrip": 1, "dhan_id": 51, "upstox_key": "BSE_INDEX|SENSEX", "angel_exchange": "BSE", "angel_token": "99919000",
        "strike_step": 100, "lot_env": ENV_PARAMETER_SENSEX_LOT_SIZE, "lot_default": 20,
        "options": True, "fo_exchange": "BSE",
    },
    "BANKNIFTY": {
        "name": "NIFTY BANK", "exchange": "NSE", "yahoo": "^NSEBANK", "nse_index": "NIFTY BANK",
        "nse_oc": "BANKNIFTY", "dhan_id": 25, "upstox_key": "NSE_INDEX|Nifty Bank", "angel_exchange": "NSE", "angel_token": "99926009", "strike_step": 100, "lot_env": ENV_PARAMETER_BANKNIFTY_LOT_SIZE,
        "lot_default": 30, "options": True, "fo_exchange": "NSE",
    },
    "FINNIFTY": {
        "name": "NIFTY FIN SERVICE", "exchange": "NSE", "yahoo": "NIFTY_FIN_SERVICE.NS",
        "nse_index": "NIFTY FINANCIAL SERVICES", "nse_oc": "FINNIFTY", "dhan_id": 27, "upstox_key": "NSE_INDEX|Nifty Fin Service", "angel_exchange": "NSE", "angel_token": "99926037", "strike_step": 50,
        "lot_env": ENV_PARAMETER_FINNIFTY_LOT_SIZE, "lot_default": 60, "options": True, "fo_exchange": "NSE",
    },
    "INDIAVIX": {
        "name": "INDIA VIX", "exchange": "NSE", "yahoo": "^INDIAVIX", "nse_index": "INDIA VIX",
        "dhan_id": 21, "upstox_key": "NSE_INDEX|India VIX", "angel_exchange": "NSE", "angel_token": "99926017", "strike_step": 0, "lot_default": 0, "options": False,
    },
}
TRADABLE_SYMBOLS = ["NIFTY", "SENSEX", "BANKNIFTY", "FINNIFTY"]
QUOTE_SYMBOLS = ["NIFTY", "SENSEX", "BANKNIFTY", "FINNIFTY", "INDIAVIX"]
DEFAULT_ANALYSIS_SYMBOLS = ["NIFTY", "SENSEX", "BANKNIFTY"]
VIX_SYMBOL = "INDIAVIX"

# Global overnight cues (Yahoo symbols). kind drives timing alignment in the gap model.
GLOBAL_CUES = [
    {"key": "SPX", "yahoo": "^GSPC", "name": "S&P 500", "region": "US", "kind": "us"},
    {"key": "NDX", "yahoo": "^IXIC", "name": "NASDAQ Comp", "region": "US", "kind": "us"},
    {"key": "DJI", "yahoo": "^DJI", "name": "Dow Jones", "region": "US", "kind": "us"},
    {"key": "ES", "yahoo": "ES=F", "name": "S&P 500 Fut", "region": "US", "kind": "live"},
    {"key": "NQ", "yahoo": "NQ=F", "name": "NASDAQ Fut", "region": "US", "kind": "live"},
    {"key": "VIXUS", "yahoo": "^VIX", "name": "CBOE VIX", "region": "US", "kind": "us"},
    {"key": "N225", "yahoo": "^N225", "name": "Nikkei 225", "region": "Asia", "kind": "asia"},
    {"key": "HSI", "yahoo": "^HSI", "name": "Hang Seng", "region": "Asia", "kind": "asia"},
    {"key": "KOSPI", "yahoo": "^KS11", "name": "KOSPI", "region": "Asia", "kind": "asia"},
    {"key": "USDINR", "yahoo": "USDINR=X", "name": "USD/INR", "region": "FX", "kind": "us"},
    {"key": "BRENT", "yahoo": "BZ=F", "name": "Brent Crude", "region": "Cmdty", "kind": "us"},
    {"key": "GOLD", "yahoo": "GC=F", "name": "Gold", "region": "Cmdty", "kind": "us"},
    {"key": "US10Y", "yahoo": "^TNX", "name": "US 10Y Yield", "region": "Rates", "kind": "us"},
    {"key": "DXY", "yahoo": "DX-Y.NYB", "name": "Dollar Index", "region": "FX", "kind": "us"},
]
# Features used by the walk-forward gap regression (subset of GLOBAL_CUES keys)
GAP_MODEL_FEATURES = ["SPX", "NDX", "VIXUS", "N225", "HSI", "KOSPI", "USDINR", "BRENT"]

# --- Market session (IST) -------------------------------------------------------
MARKET_PREOPEN_START = (9, 0)
MARKET_OPEN = (9, 15)
MARKET_CLOSE = (15, 30)
SESSION_MINUTES = 375
# Fallback NSE trading holidays (official list is fetched live from NSE holiday-master)
FALLBACK_HOLIDAYS = [
    "2026-01-15", "2026-01-26", "2026-02-15", "2026-03-03", "2026-03-21", "2026-03-26", "2026-03-31",
    "2026-04-03", "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-08-15", "2026-09-14",
    "2026-10-02", "2026-10-20", "2026-11-08", "2026-11-10", "2026-11-24", "2026-12-25",
]

# --- Algorithms -----------------------------------------------------------------
ALGOS = [
    (1, "Triple-EMA Ribbon & Slope", "trend"),
    (2, "VWAP/TWAP Sigma-Band Position", "mean"),
    (3, "Wilder RSI(14) + Signal", "momentum"),
    (4, "MACD Histogram Acceleration", "momentum"),
    (5, "Linear-Regression Slope & R2", "trend"),
    (6, "Bollinger Bandwidth Expansion", "volatility"),
    (7, "15-min ORB + Z-Score", "breakout"),
]

# --- Settings (persisted in qp_settings; defaults may come from env) -----------
def _algo_settings():
    out = {}
    for algo_id, name, _ in ALGOS:
        out["algo_w_%d" % algo_id] = {"type": "float", "min": 0.0, "max": 5.0, "default": 1.0, "group": "algos", "label": "Weight - %s" % name}
        out["algo_on_%d" % algo_id] = {"type": "bool", "default": True, "group": "algos", "label": "Enable - %s" % name}
    return out


SETTINGS_SCHEMA = {
    "active_provider": {"type": "choice", "choices": PROVIDERS, "default_env": ENV_PARAMETER_DATA_PROVIDER, "default": "free", "group": "data", "label": "Active data provider"},
    "poll_interval_sec": {"type": "int", "min": 5, "max": 300, "default_env": ENV_PARAMETER_POLL_INTERVAL_SEC, "default": 15, "group": "data", "label": "Live quote poll interval (s)"},
    "auto_quotes_enabled": {"type": "bool", "default": True, "group": "data", "label": "Auto-refresh live quotes"},
    "auto_full_refresh_min": {"type": "int", "min": 0, "max": 120, "default": 0, "group": "data", "label": "Auto full analysis every N min during market hours (0 = manual only)"},
    "analysis_symbols": {"type": "multi", "choices": TRADABLE_SYMBOLS, "default": DEFAULT_ANALYSIS_SYMBOLS, "group": "data", "label": "Symbols analysed on refresh"},
    "lot_size_NIFTY": {"type": "int", "min": 1, "max": 10000, "default_env": ENV_PARAMETER_NIFTY_LOT_SIZE, "default": 65, "group": "contracts", "label": "NIFTY lot size"},
    "lot_size_SENSEX": {"type": "int", "min": 1, "max": 10000, "default_env": ENV_PARAMETER_SENSEX_LOT_SIZE, "default": 20, "group": "contracts", "label": "SENSEX lot size"},
    "lot_size_BANKNIFTY": {"type": "int", "min": 1, "max": 10000, "default_env": ENV_PARAMETER_BANKNIFTY_LOT_SIZE, "default": 30, "group": "contracts", "label": "BANKNIFTY lot size"},
    "lot_size_FINNIFTY": {"type": "int", "min": 1, "max": 10000, "default_env": ENV_PARAMETER_FINNIFTY_LOT_SIZE, "default": 60, "group": "contracts", "label": "FINNIFTY lot size"},
    "brokerage_per_order": {"type": "float", "min": 0.0, "max": 1000.0, "default_env": ENV_PARAMETER_BROKERAGE_PER_ORDER, "default": 20.0, "group": "costs", "label": "Brokerage per executed order (Rs)"},
    "stt_options_sell_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.15, "group": "costs", "label": "STT options - sell premium (%)"},
    "stt_futures_sell_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.05, "group": "costs", "label": "STT futures - sell value (%)"},
    "exch_nse_options_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.03503, "group": "costs", "label": "NSE exchange txn - options premium (%)"},
    "exch_bse_options_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.0325, "group": "costs", "label": "BSE exchange txn - options premium (%)"},
    "exch_nse_futures_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.00173, "group": "costs", "label": "NSE exchange txn - futures (%)"},
    "exch_bse_futures_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.0, "group": "costs", "label": "BSE exchange txn - futures (%)"},
    "stamp_options_buy_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.003, "group": "costs", "label": "Stamp duty options - buy (%)"},
    "stamp_futures_buy_pct": {"type": "float", "min": 0.0, "max": 1.0, "default": 0.002, "group": "costs", "label": "Stamp duty futures - buy (%)"},
    "sebi_fee_per_crore": {"type": "float", "min": 0.0, "max": 1000.0, "default": 10.0, "group": "costs", "label": "SEBI turnover fee (Rs per crore)"},
    "gst_pct": {"type": "float", "min": 0.0, "max": 50.0, "default": 18.0, "group": "costs", "label": "GST on brokerage + exchange + SEBI (%)"},
    "slippage_ticks": {"type": "int", "min": 0, "max": 50, "default": 1, "group": "paper", "label": "Slippage (ticks of Rs 0.05)"},
    "slippage_bps": {"type": "float", "min": 0.0, "max": 200.0, "default": 2.0, "group": "paper", "label": "Extra slippage (bps of price)"},
    "paper_starting_capital": {"type": "float", "min": 10000.0, "max": 1000000000.0, "default": 500000.0, "group": "paper", "label": "Paper account starting capital (Rs)"},
    "max_order_lots": {"type": "int", "min": 1, "max": 5000, "default": 200, "group": "paper", "label": "Max lots per paper order (typo guard)"},
    "auto_square_off": {"type": "bool", "default": False, "group": "paper", "label": "Auto square-off open positions at 15:20 IST"},
    "risk_per_trade_pct": {"type": "float", "min": 0.1, "max": 10.0, "default": 1.0, "group": "paper", "label": "Optional risk per trade (% of capital for sizing guide)"},
    "daily_max_loss_pct": {"type": "float", "min": 0.5, "max": 20.0, "default": 2.0, "group": "paper", "label": "Optional daily max-loss guardrail (% of capital)"},
    "min_consensus_score": {"type": "int", "min": 0, "max": 7, "default": 2, "group": "models", "label": "Min |consensus score| to call a trade"},
    "algo_weight_mode": {"type": "choice", "choices": ["manual", "adaptive"], "default": "manual", "group": "models", "label": "Algo weights: manual or adaptive (from measured hit-rate)"},
    "risk_free_rate_pct": {"type": "float", "min": 0.0, "max": 20.0, "default": 6.0, "group": "models", "label": "Risk-free rate for option math (%)"},
    "gift_sigma_pct": {"type": "float", "min": 0.02, "max": 2.0, "default": 0.20, "group": "models", "label": "GIFT-Nifty gap estimate error, 1 sigma (%)"},
    "flat_open_threshold_pct": {"type": "float", "min": 0.01, "max": 1.0, "default": 0.10, "group": "models", "label": "|gap| below this is a flat open (%)"},
    "big_gap_threshold_pct": {"type": "float", "min": 0.1, "max": 3.0, "default": 0.50, "group": "models", "label": "|gap| above this is a big gap (%)"},
}
SETTINGS_SCHEMA.update(_algo_settings())

# --- Charges / contract defaults -------------------------------------------------
TICK_SIZE: float = 0.05
SEGMENT_OPTIONS: str = "OPTIDX"
SEGMENT_FUTURES: str = "FUTIDX"
SEGMENTS = [SEGMENT_OPTIONS, SEGMENT_FUTURES]
ORDER_TYPES = ["MARKET", "LIMIT", "SL-M", "SL"]
SIDES = ["BUY", "SELL"]

# --- Jobs -------------------------------------------------------------------------
JOB_REFRESH_FULL: str = "market.refresh"
JOB_STATUS_RUNNING: str = "RUNNING"
JOB_STATUS_SUCCESS: str = "SUCCESS"
JOB_STATUS_PARTIAL: str = "PARTIAL"
JOB_STATUS_FAILED: str = "FAILED"
JOB_STATUS_INTERRUPTED: str = "INTERRUPTED"
