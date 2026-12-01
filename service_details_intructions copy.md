
# TRADING APP FEATURE & QUANTITATIVE SPECIFICATION
*(Companion to `App_bluprint.md` — Follow all §0–§16 architectural, layer, security, and verification rules)*

---

## §1 App Definition (Market Pulse & Algo Predictor)

app_name: Market Pulse & Algo Predictor
app_slug: market-pulse-predictor
table_prefix: mpp_
port: 8600
purpose: Real-time BSE Sensex & NSE Nifty 50 analysis, 4-step pre-trade filtering, 7-algo quantitative movement prediction, and net-P&L paper trade tracking with runtime data-provider switching.
python: 3.9 compatible
services:
  - name: market_data
    purpose: Fetch live/delayed index quotes, intraday OHLCV candles, and option chains via swappable providers (Free Sources default, DhanHQ API fast-sync) with TTL caching and automatic fallback.
    writes_external: no
  - name: analysis_4step
    purpose: Execute the 4-Step Quantitative Pre-Trade Analysis pipeline (Pivot/Trend, Option Chain/PCR, Momentum/Volatility, Risk/Breakeven) on Sensex and Nifty.
    writes_external: no
  - name: algo_predictor_7
    purpose: Execute 7 independent mathematical/statistical prediction algorithms and compute a weighted consensus confidence score.
    writes_external: no
  - name: paper_trade
    purpose: Log simulated F&O/equity trades (including multi-leg averaging) and compute exact net P&L after Indian statutory taxes and brokerage.
    writes_external: no
integrations:
  - FreeMarketData (yfinance + NSE/BSE public JSON endpoints with browser session headers)
  - DhanHQ API v2 (optional fast-sync live ticks, intraday candles, and option chain)
permissions:
  - market.view, predictor.run, papertrade.view, papertrade.manage, config.view, config.manage, admin.users, admin.activity
roles: admin (all), operator (view + run + manage), viewer (view)
runtime: laptop (.env + SQLite) | EKS pod (Vault agent + PostgreSQL)
database: SQLite locally, PostgreSQL in the pod

---

## §11 Feature & Mathematical Specification (Zero-Error Implementation Guide)

### 0. Strict Data Normalization & Edge-Case Guards (Mandatory for AI Agent)
Before running any formula in `analysis_4step_service.py` or `algo_predictor_service.py`, normalize all market data and enforce these mathematical guards so `ZeroDivisionError`, `NaN`, or `IndexError` can NEVER occur:
1. **Standardized OHLCV DataFrame Schema:** Columns MUST be lowercase `["timestamp", "open", "high", "low", "close", "volume"]`, sorted ascending by `timestamp`, with `NaN` rows dropped via `.dropna(subset=["open", "high", "low", "close"])`.
2. **Minimum Candle Guard:** If `len(df) < 35`, do not crash; return `signal = 0` with `"rationale": "Insufficient intraday candles (<35) — warming up"`.
3. **Zero-Volume Index Guard:** Cash index tickers (`^BSESN`, `^NSEI`) often report `volume = 0` on free feeds. Any volume-weighted formula (e.g., VWAP) MUST check `if df["volume"].sum() <= 0:` and automatically substitute **Typical Price TWAP** (`cumulative_mean((High + Low + Close) / 3)`).
4. **Safe Division Helper:** Define `safe_div(num, den, default=0.0)` across all services (`return default if den is None or abs(den) < 1e-9 else num / den`).
5. **No External TA Library Dependency:** Compute all indicators (EMA, RSI, ATR, Bollinger Bands, MACD, Linear Regression Slope, Z-Score) using pure `numpy` / `pandas` so builds never fail on `TA-Lib` C-compiler errors.

---

### 1. Constants & Runtime Settings (`common/constants.py` & `.env.example`)
* `ENV_PARAMETER_DATA_PROVIDER = "DATA_PROVIDER"` (Default: `"free"`, Allowed: `"free" | "dhan"`)
* `ENV_PARAMETER_DHAN_CLIENT_ID = "DHAN_CLIENT_ID"` (Read via `read_vault_secret_or_environment_variable`)
* `ENV_PARAMETER_DHAN_ACCESS_TOKEN = "DHAN_ACCESS_TOKEN"` (Read via `read_vault_secret_or_environment_variable`)
* `ENV_PARAMETER_POLL_INTERVAL_SEC = "POLL_INTERVAL_SEC"` (Default: `"15"`)
* `ENV_PARAMETER_SENSEX_LOT_SIZE = "SENSEX_LOT_SIZE"` (Default: `"20"`)
* `ENV_PARAMETER_NIFTY_LOT_SIZE = "NIFTY_LOT_SIZE"` (Default: `"65"`)
* `ENV_PARAMETER_BROKERAGE_PER_ORDER = "BROKERAGE_PER_ORDER"` (Default: `"20.0"`)
* Store active UI overrides (`active_provider`, `sensex_lot_size`, `nifty_lot_size`, `brokerage_per_order`, `min_consensus_score`) in `mpp_settings` (`data/models.py`) so changes from the topbar or Config UI persist across restarts.

---

### 2. External Clients (`clients/`)
Both clients implement the exact same 4 methods:
* `get_quote(symbol: str) -> dict`: Returns `{"symbol", "ltp", "open", "high", "low", "prev_close", "change", "pct_change", "vix", "timestamp", "provider"}`.
* `get_intraday_candles(symbol: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame`
* `get_option_chain(symbol: str) -> dict`: Returns `{"spot", "expiry", "pcr", "total_ce_oi", "total_pe_oi", "ce_oi_change", "pe_oi_change", "max_pain", "atm_strike", "atm_ce_ltp", "atm_pe_ltp", "available": bool}`.
* `health_check() -> dict`: Returns `{"ok": bool, "latency_ms": int, "message": str}`.

**Client Rules:**
* **`clients/free_market_client.py`:** Fetches `^BSESN` (Sensex), `^NSEI` (Nifty 50), and `^INDIAVIX` via `yfinance`. Fetches Nifty/Sensex option chain via `requests.Session()` with browser headers + homepage cookie warm-up. If option chain endpoint blocks/times out, return `{"available": False, "pcr": 1.0, ...}` instead of raising an unhandled crash.
* **`clients/dhan_client.py`:** Connects to DhanHQ v2 (`IDX_I`: Sensex=`51`, Nifty=`13`) using `dhanhq` / REST with 10s timeout. Never log `DHAN_ACCESS_TOKEN`.

---

### 3. Service 1: `service/market_data_service.py` (Zero-Failure Orchestrator)
* **Failover Chain:**
  1. If `active_provider == "dhan"`, call `dhan_client`. If credentials are missing or an exception occurs, catch it, log a warning, and transparently fall back to `free_market_client` with `"fallback_used": True`.
  2. Save every valid snapshot to `mpp_market_snapshots` (`collected_at` UTC).
  3. If both live sources fail, load the latest row from `mpp_market_snapshots` with `"is_cached": True`.
* **Thread-Safe TTL Cache:** Protect upstream calls with `threading.Lock()` and a 10-second TTL cache keyed by `(provider, symbol, interval)`.

---

### 4. Service 2: `service/analysis_4step_service.py` (4-Step Pre-Trade Pipeline)
Must execute all 4 mathematical steps and return a list of 4 step objects + overall readiness verdict:

1. **Step 1: Multi-Tier Pivot & Structural Price Position**
   * **Math:** Using previous completed trading day's $H_{prev}, L_{prev}, C_{prev}$:
     * $\text{PP} = \frac{H_{prev} + L_{prev} + C_{prev}}{3}$
     * $R_1 = 2\text{PP} - L_{prev}$, $S_1 = 2\text{PP} - H_{prev}$
     * $R_2 = \text{PP} + (H_{prev} - L_{prev})$, $S_2 = \text{PP} - (H_{prev} - L_{prev})$
     * Camarilla Inner Levels: $H_3 = C_{prev} + (H_{prev} - L_{prev}) \times \frac{1.1}{4}$, $L_3 = C_{prev} - (H_{prev} - L_{prev}) \times \frac{1.1}{4}$
   * **Rule:** $\text{LTP} > \text{PP}$ and $\text{LTP} > H_3 \implies \text{BULLISH}$; $\text{LTP} < \text{PP}$ and $\text{LTP} < L_3 \implies \text{BEARISH}$; between $L_3$ and $H_3 \implies \text{NEUTRAL (Range-Bound)}$.

2. **Step 2: Option Chain OI & Put-Call Ratio (PCR) Sentiment**
   * **Math:**
     * $\text{PCR}_{OI} = \text{safe\_div}(\text{Total PE OI}, \text{Total CE OI}, 1.0)$
     * $\text{PCR}_{\Delta OI} = \text{safe\_div}(\Delta\text{PE OI}, \Delta\text{CE OI}, 1.0)$
     * $\text{Max Pain}$ = Strike $K$ minimizing $\sum \max(0, K - S_i)\cdot \text{OI}_{CE}(S_i) + \sum \max(0, S_i - K)\cdot \text{OI}_{PE}(S_i)$.
   * **Rule:** If `available == True`: $\text{PCR}_{OI} \ge 1.15 \implies \text{BULLISH}$; $\text{PCR}_{OI} \le 0.85 \implies \text{BEARISH}$; else $\text{NEUTRAL}$. If `available == False`, compute synthetic price-volume sentiment proxy and flag `"Option Chain Unavailable (Price Proxy Used)"`.

3. **Step 3: Volatility Regime & Trend Strength (ATR + ADX + India VIX)**
   * **Math:**
     * $\text{ATR}_{14} = \text{EMA}_{14}\big(\max(H-L, |H-C_{prev}|, |L-C_{prev}|)\big)$
     * $\text{Normalized ATR \%} = \frac{\text{ATR}_{14}}{\text{LTP}} \times 100$
     * $\text{ADX}_{14}$ (Wilder's Directional Movement Index).
   * **Rule:** $\text{ADX}_{14} \ge 22$ confirms a trending market (aligned with $+DI > -DI$ for Bullish or $-DI > +DI$ for Bearish); $\text{ADX}_{14} < 18$ flags `"Choppy / Avoid Option Buying"`.

4. **Step 4: Strike Selection, Stop-Loss, Target & Exact Breakeven**
   * **Math:**
     * Round $\text{LTP}$ to nearest strike step (`100` for Sensex, `50` for Nifty) $\to \text{ATM Strike}$.
     * Suggested Spot Stop-Loss = $\text{LTP} \mp 1.2 \times \text{ATR}_{14}$; Target = $\text{LTP} \pm 2.4 \times \text{ATR}_{14}$ (`1:2` Risk-Reward).
     * Calls `paper_trade_service.calculate_charges()` for 1 lot at ATM premium to display **Exact Breakeven Points Needed** to cover brokerage + STT + GST.

---

### 5. Service 3: `service/algo_predictor_service.py` (7 Mathematical Prediction Algos)
Must run all **7 algorithms** independently on 5-minute intraday candles + option metrics. Each returns `{"id", "name", "signal": -1 | 0 | 1, "weight": float, "metric_value": str, "rationale": str}`:

1. **Algo 1: Triple-EMA Ribbon & Slope Velocity**
   * **Formula:** Compute $\text{EMA}_9, \text{EMA}_{21}, \text{EMA}_{50}$ on `close`, plus 3-bar slope $m_9 = \frac{\text{EMA}_9[t] - \text{EMA}_9[t-3]}{3}$.
   * **Signal:** `+1` if $\text{Close} > \text{EMA}_9 > \text{EMA}_{21} > \text{EMA}_{50}$ and $m_9 > 0$; `-1` if $\text{Close} < \text{EMA}_9 < \text{EMA}_{21} < \text{EMA}_{50}$ and $m_9 < 0$; else `0`.

2. **Algo 2: VWAP / TWAP Standard Deviation Band Breakout**
   * **Formula:** $\text{TP}_t = \frac{H_t + L_t + C_t}{3}$. $\text{VWAP}_t = \frac{\sum_{i=1}^t \text{TP}_i \cdot V_i}{\sum_{i=1}^t V_i}$ (falls back to cumulative mean $\text{TP}$ if $\sum V_i = 0$). Rolling session std dev $\sigma_{\text{vwap}} = \text{std}(\text{Close} - \text{VWAP})$.
   * **Signal:** `+1` if $\text{VWAP} < \text{Close} \le \text{VWAP} + 2\sigma_{\text{vwap}}$ (healthy uptrend); `-1` if $\text{VWAP} - 2\sigma_{\text{vwap}} \le \text{Close} < \text{VWAP}$; `0` if inside $\pm 0.25\sigma$ chop zone or overextended beyond $\pm 2.5\sigma$.

3. **Algo 3: Wilder RSI (14) + EMA(9) Signal Crossover**
   * **Formula:** Standard Wilder $\text{RSI}_{14} = 100 - \frac{100}{1 + \text{RS}}$, smoothed by $\text{RSI\_MA} = \text{EMA}_9(\text{RSI}_{14})$.
   * **Signal:** `+1` if $55 \le \text{RSI}_{14} \le 75$ and $\text{RSI}_{14} > \text{RSI\_MA}$; `-1` if $25 \le \text{RSI}_{14} \le 45$ and $\text{RSI}_{14} < \text{RSI\_MA}$; else `0`.

4. **Algo 4: MACD (12, 26, 9) Histogram Acceleration**
   * **Formula:** $\text{MACD} = \text{EMA}_{12}(C) - \text{EMA}_{26}(C)$, $\text{Signal} = \text{EMA}_9(\text{MACD})$, $\text{Hist}_t = \text{MACD}_t - \text{Signal}_t$.
   * **Signal:** `+1` if $\text{Hist}_t > 0$ and $\text{Hist}_t > \text{Hist}_{t-1}$ (expanding bullish momentum); `-1` if $\text{Hist}_t < 0$ and $\text{Hist}_t < \text{Hist}_{t-1}$; else `0`.

5. **Algo 5: Linear Regression Slope & $R^2$ Trend Fit (20-Period)**
   * **Formula:** Fit OLS linear regression $y = \beta_0 + \beta_1 x$ over last $N=20$ closes ($x \in [0..19]$). Compute normalized slope $\hat{\beta}_1 = \frac{\beta_1}{\text{Close}_t} \times 10000$ (bps/bar) and coefficient of determination $R^2 \in [0, 1]$.
   * **Signal:** `+1` if $\hat{\beta}_1 > 1.5$ and $R^2 \ge 0.55$; `-1` if $\hat{\beta}_1 < -1.5$ and $R^2 \ge 0.55$; else `0` (filters out noisy non-linear chop).

6. **Algo 6: Bollinger Band Squeeze & Keltner Volatility Breakout**
   * **Formula:** $\text{BB}_{\text{mid}} = \text{SMA}_{20}(C)$, $\text{BB}_{\text{upper/lower}} = \text{BB}_{\text{mid}} \pm 2\sigma_{20}$. Bandwidth $\text{BW} = \frac{\text{BB}_{\text{upper}} - \text{BB}_{\text{lower}}}{\text{BB}_{\text{mid}}}$.
   * **Signal:** `+1` if $\text{Close} > \text{BB}_{\text{mid}}$ and $\text{Close} > \text{Close}_{t-1}$ with rising $\text{BW}$; `-1` if $\text{Close} < \text{BB}_{\text{mid}}$ and $\text{Close} < \text{Close}_{t-1}$ with rising $\text{BW}$; else `0`.

7. **Algo 7: Opening Range Breakout (15-Min ORB) + Z-Score Momentum**
   * **Formula:** Extract first 15 minutes of current IST session (`09:15–09:30 IST`) to define $\text{ORB}_{\text{High}}$ and $\text{ORB}_{\text{Low}}$. Compute 20-bar return Z-Score $Z_t = \frac{r_t - \mu_{20}(r)}{\sigma_{20}(r)}$.
   * **Signal:** `+1` if $\text{Close} > \text{ORB}_{\text{High}}$ and $Z_t > 0.5$; `-1` if $\text{Close} < \text{ORB}_{\text{Low}}$ and $Z_t < -0.5$; else `0`.

**Weighted Consensus & Action Mapping:**
* $\text{Raw Score} = \sum_{i=1}^7 w_i \cdot s_i$, $\text{Max Score} = \sum_{i=1}^7 w_i$ (default $w_i = 1.0$).
* $\text{Confidence \%} = \frac{|\text{Raw Score}|}{\text{Max Score}} \times 100$.
* **Verdict Mapping:**
  * Score $\ge +5$: `STRONG BUY (CE)`
  * Score $+2$ to $+4$: `BUY (CE)`
  * Score $-1$ to $+1$: `SIDEWAYS / NO TRADE`
  * Score $-2$ to $-4$: `SELL (PE)`
  * Score $\le -5$: `STRONG SELL (PE)`

---

### 6. Service 4: `service/paper_trade_service.py` (Multi-Leg Paper Execution & Exact Charges)
* **Supports Multi-Leg Averaging:** Users can add multiple buy legs to an open position (e.g., `15 lots @ 268` + `5 lots @ 230` $\to$ `20 lots @ 258.50 avg`) and close at exit price (`300`).
* **Exact Indian F&O Charge Calculator (`calculate_charges`):**
  * `buy_value = sum(leg_qty * leg_price)`
  * `sell_value = total_qty * exit_price`
  * `turnover = buy_value + sell_value`
  * `brokerage = brokerage_per_order * total_executed_orders` (e.g., 2 buys + 1 sell = 3 orders $\times ₹20 = ₹60$)
  * `stt = round(sell_value * 0.0015)` (0.15% on sell side for Options)
  * `exchange_txn = turnover * (0.000325 if exchange == "BSE" else 0.0003503)`
  * `stamp_duty = round(buy_value * 0.00003)` (0.003% on buy side)
  * `sebi_fee = turnover * 0.000001`
  * `gst = 0.18 * (brokerage + exchange_txn + sebi_fee)`
  * `total_charges = brokerage + stt + exchange_txn + stamp_duty + sebi_fee + gst`
  * `net_pnl = (sell_value - buy_value) - total_charges`

---

### 7. UI & Top-Right Provider Switcher (`templates/base.html`, `templates/dashboard.html`, `templates/config.html`)
* **Top-Right Persistent Header Controls (`templates/base.html`):**
  1. **IST Live Clock & Market Badge:** `MARKET OPEN` (`09:15–15:30 IST`, Mon–Fri) or `MARKET CLOSED`.
  2. **Instant Data Provider Switcher Pill:** Dropdown right in the top-right bar:
     * `Free Source (Auto)`
     * `DhanHQ API (Fast Sync)`
     * Calls `window.AAP.api('/api/v1/config/provider', {method: 'POST', body: {provider}})` and immediately updates the active latency badge (`e.g., 142 ms`) and dashboard numbers without page reload.
  3. **Auto-Refresh Control:** Uses `window.AAP.poll` (default `15s`) + manual **Refresh Now** button.
* **Config Page (`templates/config.html`):** Masked inputs for `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`, **Test Dhan Connection** button, lot size inputs (`Sensex=20`, `Nifty=65`), brokerage rate (`₹20`), and individual Algo enable/weight controls.

---

### 8. Mandatory Unit Tests (`tests/test_predictor_and_charges.py`)
In addition to your blueprint's §13 verification checks (`check_py39.py`, `check_js.py`, `pyflakes`), the AI agent MUST write and pass unit tests verifying:
1. All 4 analysis steps and all 7 algos run cleanly on synthetic OHLCV data AND on zero-volume index data (`volume = 0`) without `ZeroDivisionError` or `NaN`.
2. Automatic failover from `DhanClient` (mocked error) to `FreeMarketClient` succeeds with `fallback_used=True`.
3. `calculate_charges` matches exact benchmark math (`15 lots @ 268 + 5 lots @ 230`, Sensex lot `20`, exit `300`, `₹20` brokerage $\to$ Gross `₹16,600.00`, Charges `₹339.74`, Net `₹16,260.26`).
