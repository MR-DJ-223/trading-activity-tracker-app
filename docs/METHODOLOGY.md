# QuantPulse India - methodology

Every formula the app uses, where it lives in the code, and how it is validated.

## 1. Data hygiene (`service/quant/core.py`)

* OHLCV is normalised to lowercase `timestamp, open, high, low, close, volume`, IST timestamps, ascending,
  duplicates removed, NaN-OHLC rows dropped, and `high = max(O,H,L,C)`, `low = min(O,H,L,C)` repaired.
* `safe_div(num, den, default)` returns `default` when `|den| < 1e-9` or the result is not finite, so no
  ZeroDivisionError and no NaN.
* Fewer than 35 candles: every algorithm returns signal 0 with the warm-up rationale.
* Index feeds often carry no volume. Volume-weighted formulas switch to a typical-price TWAP, and the
  volume profile switches to a time-at-price (TPO) profile.
* Free daily feeds can lag one session. The last session bar is reconciled with the exchange quote's
  session OHLC (`market_data_service.reconcile_daily`).

## 2. Indicators (`service/quant/indicators.py`)

EMA and Wilder RMA are **seeded with the SMA of the first N values** (the TradingView / Kite convention):
EMA alpha = 2/(N+1), RMA alpha = 1/N.

* True range = max(H-L, |H-C_prev|, |L-C_prev|); ATR(14) = RMA14(TR)
* RSI(14) = 100 - 100/(1 + RMA(gains)/RMA(losses))
* MACD = EMA12 - EMA26, signal = EMA9(MACD), histogram = MACD - signal
* Bollinger(20, 2) with population sigma; bandwidth = (U-L)/mid
* ADX(14) by Wilder: +DM, -DM, DI = 100 * RMA(DM)/ATR, DX = 100 * |DI+ - DI-|/(DI+ + DI-), ADX = RMA(DX)
* Session VWAP = sum(TP*V)/sum(V) per IST day (TWAP when there is no volume); sigma = expanding std of (close - VWAP)
* Rolling OLS slope / R^2 over a window via `sliding_window_view` (exact closed form)

## 3. Seven algorithms (`service/algo_predictor_service.py`)

| # | Long (+1) | Short (-1) |
|---|---|---|
| 1 | C > EMA9 > EMA21 > EMA50 and 3-bar EMA9 slope > 0 | mirror |
| 2 | VWAP + 0.25 sigma < C <= VWAP + 2 sigma | mirror (0 inside the chop band or beyond 2 sigma) |
| 3 | 55 <= RSI <= 75 and RSI > EMA9(RSI) | 25 <= RSI <= 45 and RSI < EMA9(RSI) |
| 4 | hist > 0 and rising | hist < 0 and falling |
| 5 | slope > 1.5 bps/bar and R^2 >= 0.55 (20 bars) | slope < -1.5 bps/bar and R^2 >= 0.55 |
| 6 | C > BB mid, C > C_prev, bandwidth rising | mirror |
| 7 | C > 15-min ORB high and 20-bar return Z > 0.5 | C < ORB low and Z < -0.5 |

Consensus: raw = sum(w_i * s_i), max = sum(w_i) over enabled algorithms, scaled = raw/max * 7.
Scaled >= 4.5 is STRONG BUY; >= (min score - 0.5) is BUY; the mirror applies for SELL; anything else is
SIDEWAYS. With unit weights this is exactly the spec's mapping (>= 5, 2-4, -1..1, -2..-4, <= -5).

**Calibration.** The same vectorised signal code is replayed over ~60 sessions of 5-minute bars. For each
verdict it records how often the price was higher (or lower) six bars later within the same session.
The hit-rate is shown next to every live signal. In adaptive mode each algorithm's weight is set to
`clip(1 + 10 * (hit - 0.5), 0.25, 2)` when it has at least 40 observations.

## 4. Support and resistance (`service/quant/levels.py`)

* Classic: PP = (H+L+C)/3, R1 = 2PP - L, S1 = 2PP - H, R2 = PP + (H-L), S2 = PP - (H-L), R3 = H + 2(PP-L), S3 = L - 2(H-PP)
* Fibonacci: PP +/- 0.382 / 0.618 / 1.000 x (H-L)
* Camarilla: C +/- (H-L) x 1.1/12, /6, /4, /2 (H3/L3 = /4 as in the spec)
* Woodie: PP = (H+L+2C)/4.  DeMark: X depends on C vs O, PP = X/4
* CPR: BC = (H+L)/2, TC = 2PP - BC; width below 0.25% suggests a trending day, above 0.6% a range day
* Volume profile: each bar's weight is spread uniformly over its high-low range; POC is the max bin; the
  value area expands from the POC to 70% of total weight
* KDE: `scipy.stats.gaussian_kde` over fractal swing highs/lows, with kernel sigma about 0.6 x ATR and a
  recency weight exp(-age/90)
* Confluence: candidates are sorted and linked within tol = max(0.25 x ATR', 0.08% x price), with zone
  width capped at 2 x tol. Strength = 100 x (1 - exp(-raw/6)), where raw = sum(weights) x (1 + 0.35 x
  (distinct methods - 1))
* Touch probability (reflection principle, X = log price with drift v = mu - sigma^2/2):
  P(max >= b) = N((-b + vT)/(sigma sqrt T)) + exp(2vb/sigma^2) N((-b - vT)/(sigma sqrt T)).
  Sigma is the ATM IV when the chain is available, otherwise India VIX (NIFTY) or realised volatility.

## 5. Options (`service/quant/options_math.py`)

* BSM with continuous dividend yield (q = live NSE dividend yield). Greeks: theta per calendar day, vega per 1 vol point
* IV by Brent's method on [0.01%, 500%]; NaN when the price violates no-arbitrage bounds
* Time to expiry = ACT/365 to 15:30 IST on expiry day, floored at one minute
* Max pain = argmin_K sum max(0, K - S_i) OI_CE(S_i) + sum max(0, S_i - K) OI_PE(S_i)
* Parity forward F = K + e^{rT}(C - P), median of the three strikes nearest spot (mid prices)
* Straddle: E|move| ~ straddle; 1 sigma = straddle x sqrt(pi/2)
* GEX (dealer convention, +calls -puts): Gamma x OI x lot x S^2 x 1% in Rs crore. The flip is the zero
  crossing of total GEX over spot +/- 6%

## 6. Volatility and regime (`volatility.py`, `regime.py`)

* Parkinson, Garman-Klass, Rogers-Satchell, Yang-Zhang (k = 0.34/(1.34 + (n+1)/(n-1))), annualised by sqrt(252)
* GARCH(1,1) Gaussian MLE (L-BFGS-B, four starting points, variance recursion via `lfilter`). Falls back
  to RiskMetrics EWMA (lambda 0.94) below 120 observations or when the MLE fails
* Hurst by rescaled range; Lo-MacKinlay VR(5) with heteroskedasticity-robust z*
* Kalman local-linear trend; noise ratios chosen by maximum likelihood over a small grid
* Gaussian HMM, 3 states, scaled Baum-Welch with two seeds. Uses **filtered** (causal) probabilities for
  the last day, so there is no look-ahead

## 7. Opening-gap model (`service/opening_bias_service.py`)

Target: gap_t = Open_t / Close_{t-1} - 1 for the index.

Features, all known before 09:15 IST on day t (prev = the previous Indian session):

* US-type feeds (S&P 500, NASDAQ, CBOE VIX, USD/INR, Brent): Close(last date < t) / Close(last date < prev) - 1.
  These are the sessions that traded after the previous Indian close. A day with no such session gives 0.
* Asian opens (Nikkei, Hang Seng, KOSPI open before India): Open_t / Close(last date <= prev) - 1, so the
  close of day t is never used
* Index prior-day return and close-location value

Model: ridge regression on standardised features. Lambda is chosen on a time-ordered validation split,
the model is refit every 21 sessions on a rolling 1,000-session window, and features are winsorised at
6 x MAD. The walk-forward predictions give out-of-sample R^2, direction hit-rate (|gap| > flat
threshold), MAE, RMSE and Brier score. Sigma_reg = out-of-sample RMSE.

GIFT Nifty: gap = GIFT / Ref x e^{(r-q) Delta} - 1. Ref is the NSE NIFTY futures price for the same
expiry, else the parity forward for that expiry, else S x e^{(r-q)T}. Delta = time from the last close to
the next open. Sigma_gift = 0.20% (configurable). Other indices use the NIFTY implied gap x their
historical gap beta, with residual error added in quadrature.

Fusion: mu = sum(mu_i / sigma_i^2) / sum(1/sigma_i^2), sigma = sqrt(1/sum(1/sigma_i^2)) x max(1,
sqrt(Q/(k-1))), where Q = sum((mu_i - mu)/sigma_i)^2 (the Birge ratio).
Then P(up) = 1 - N((f - mu)/sigma), P(down) = N((-f - mu)/sigma) with f = flat threshold (0.10%).
Bias = 100 (P(up) - P(down)). The overall gauge is 80% bias plus 20% sentiment overlay (FII index-futures
long ratio and day-on-day change, FII/DII cash, PCR, max pain vs spot, India VIX change, breadth).

**Live track record.** Pre-open forecasts are stored (`qp_predictions`) and graded against the actual
09:15 open: 3-class hit-rate, MAE, RMSE, Brier, and the share of opens that land inside 1 sigma.

## 8. Next-session direction (`algo_predictor_service.next_session_model`)

L2 logistic regression (IRLS) on daily features: returns over 1/5/20 days, RSI, distance from EMA20/50 in
ATRs, ATR regime, CLV, gap, 20-day trend t-stat, VIX z-score and change. It is refit walk-forward. The
ensemble weights the logistic model by its out-of-sample AUC, halved if it does not beat the
majority-class rate and halved again if p > 0.2. The HMM and Kalman components are descriptive, so their
weights are small and the Kalman contribution is capped at +/-10 points. When the total evidence is weak
the output stays near 50% and the label says "No reliable edge".

## 9. Charges (`paper_trading_service.calculate_charges`)

buy_value = sum(q x p); sell_value = sum(q x p); turnover = buy + sell; brokerage = Rs per order x
executed orders; STT = round(sell x 0.15%) for options or round(sell x 0.05%) for futures; exchange
transaction = turnover x 0.03503% (NSE) or 0.0325% (BSE) for options; SEBI = turnover x Rs 10 per crore;
stamp = round(buy x 0.003%); GST = 18% x (brokerage + exchange + SEBI). Rounding is half-up to the rupee.
Position charges are recomputed on the cumulative lifecycle at every fill. The increment is booked to that
fill, so the per-fill charges sum exactly to the round-trip total.

Benchmark (unit-tested): SENSEX lot 20, buy 15 lots @ 268 and 5 lots @ 230, sell 20 lots @ 300 on BSE,
Rs 20 per order: gross Rs 16,600.00, charges Rs 339.74, net Rs 16,260.26.
