"""Seven independent prediction algorithms + weighted consensus, their MEASURED hit-rates on recent
history (same vectorised code path as live), and next-session statistical models.

Every algorithm is computed as a full causal signal series, so the live signal is simply the last
element and the calibration back-test reuses exactly the same logic (no look-ahead)."""
import math
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from common import constants
from service.quant import indicators as ind
from service.quant import regime, stats_models
from service.quant.core import MIN_CANDLES, WARMUP_RATIONALE, finite, safe_div

ALGO_META = {a[0]: {"name": a[1], "family": a[2]} for a in constants.ALGOS}
VERDICTS = ["STRONG SELL (PE)", "SELL (PE)", "SIDEWAYS / NO TRADE", "BUY (CE)", "STRONG BUY (CE)"]


def _fmt(x: float, nd: int = 2) -> str:
    v = finite(x, None)
    return "n/a" if v is None else ("{:,.%df}" % nd).format(v)


def compute_signal_frame(df: pd.DataFrame) -> Dict[str, object]:
    """Returns {"signals": {id: np.ndarray[-1,0,1]}, "series": {...indicator series for metrics}}."""
    c = df["close"]
    n = len(df)
    sig: Dict[int, np.ndarray] = {}
    e9, e21, e50 = ind.ema(c, 9), ind.ema(c, 21), ind.ema(c, 50)
    m9 = (e9 - e9.shift(3)) / 3.0
    sig[1] = np.where((c > e9) & (e9 > e21) & (e21 > e50) & (m9 > 0), 1, np.where((c < e9) & (e9 < e21) & (e21 < e50) & (m9 < 0), -1, 0))

    vw = ind.session_vwap(df)
    vwap, sd = vw["vwap"], vw["sigma"]
    dev = c - vwap
    ok = sd > 1e-9
    sig[2] = np.where(ok & (dev > 0.25 * sd) & (dev <= 2.0 * sd), 1, np.where(ok & (dev < -0.25 * sd) & (dev >= -2.0 * sd), -1, 0))

    r = ind.rsi(c, 14)
    r_ma = ind.ema(r, 9)
    sig[3] = np.where((r >= 55) & (r <= 75) & (r > r_ma), 1, np.where((r >= 25) & (r <= 45) & (r < r_ma), -1, 0))

    _, _, hist = ind.macd(c, 12, 26, 9)
    sig[4] = np.where((hist > 0) & (hist > hist.shift(1)), 1, np.where((hist < 0) & (hist < hist.shift(1)), -1, 0))

    lr = ind.rolling_linreg(c, 20)
    bps = lr["slope"] / c * 10000.0
    sig[5] = np.where((bps > 1.5) & (lr["r2"] >= 0.55), 1, np.where((bps < -1.5) & (lr["r2"] >= 0.55), -1, 0))

    bb = ind.bollinger(c, 20, 2.0)
    bw_up = bb["bandwidth"] > bb["bandwidth"].shift(1)
    sig[6] = np.where((c > bb["mid"]) & (c > c.shift(1)) & bw_up, 1, np.where((c < bb["mid"]) & (c < c.shift(1)) & bw_up, -1, 0))

    ts = df["timestamp"]
    dates = ts.dt.date
    minutes = ts.dt.hour * 60 + ts.dt.minute
    in_orb = (minutes >= 9 * 60 + 15) & (minutes < 9 * 60 + 30)
    orb_h = df["high"].where(in_orb).groupby(dates).transform("max")
    orb_l = df["low"].where(in_orb).groupby(dates).transform("min")
    after = minutes >= 9 * 60 + 30
    z = ind.zscore(c.pct_change(), 20)
    sig[7] = np.where(after & orb_h.notna() & (c > orb_h) & (z > 0.5), 1,
                      np.where(after & orb_l.notna() & (c < orb_l) & (z < -0.5), -1, 0))

    warm = np.arange(n) < (MIN_CANDLES - 1)
    for k in sig:
        s = np.asarray(sig[k], dtype=int)
        s[warm] = 0
        sig[k] = s
    return {"signals": sig, "series": {"e9": e9, "e21": e21, "e50": e50, "m9": m9, "vwap": vwap, "vwap_sd": sd,
                                       "vwap_method": vw["method"], "rsi": r, "rsi_ma": r_ma, "hist": hist, "bps": bps,
                                       "r2": lr["r2"], "bb_mid": bb["mid"], "bw": bb["bandwidth"], "orb_h": orb_h,
                                       "orb_l": orb_l, "z": z}}


def _algo_items(frame: dict, df: pd.DataFrame, weights: Dict[int, float], enabled: Dict[int, bool]) -> List[dict]:
    s = frame["series"]
    i = len(df) - 1
    c = float(df["close"].iloc[-1])

    def v(name, j=i):
        return finite(s[name].iloc[j], None) if j >= 0 else None
    metric = {
        1: "EMA9 %s / EMA21 %s / EMA50 %s, slope %s pts/bar" % (_fmt(v("e9")), _fmt(v("e21")), _fmt(v("e50")), _fmt(v("m9"))),
        2: "%s %s, close %s sigma (sigma %s)" % (s["vwap_method"], _fmt(v("vwap")),
                                               _fmt(safe_div(c - (v("vwap") or c), v("vwap_sd") or 0, 0.0), 2), _fmt(v("vwap_sd"))),
        3: "RSI %s vs signal %s" % (_fmt(v("rsi"), 1), _fmt(v("rsi_ma"), 1)),
        4: "Histogram %s (prev %s)" % (_fmt(v("hist")), _fmt(v("hist", i - 1))),
        5: "Slope %s bps/bar, R2 %s" % (_fmt(v("bps")), _fmt(v("r2"), 2)),
        6: "Bandwidth %s%% (prev %s%%), mid %s" % (_fmt((v("bw") or 0) * 100, 3), _fmt((v("bw", i - 1) or 0) * 100, 3), _fmt(v("bb_mid"))),
        7: "ORB %s - %s, return Z %s" % (_fmt(v("orb_l")), _fmt(v("orb_h")), _fmt(v("z"), 2)),
    }
    why = {
        1: {1: "Price above a rising, fully stacked EMA ribbon", -1: "Price below a falling, inverted EMA ribbon", 0: "Ribbon not aligned - no clean trend"},
        2: {1: "Healthy uptrend: above VWAP within +2 sigma", -1: "Healthy downtrend: below VWAP within -2 sigma", 0: "Chop zone (within 0.25 sigma) or overextended beyond 2 sigma"},
        3: {1: "Bullish momentum band (55-75) and rising above its signal", -1: "Bearish momentum band (25-45) and below its signal", 0: "RSI neutral / extreme / no confirmation"},
        4: {1: "Positive and expanding histogram - momentum accelerating up", -1: "Negative and expanding histogram - momentum accelerating down", 0: "Histogram contracting - momentum fading"},
        5: {1: "Statistically clean up-slope (R2 >= 0.55)", -1: "Statistically clean down-slope (R2 >= 0.55)", 0: "Slope flat or fit too noisy"},
        6: {1: "Volatility expanding with price above the mean", -1: "Volatility expanding with price below the mean", 0: "No expansion breakout"},
        7: {1: "Above 15-min opening range with positive return Z", -1: "Below 15-min opening range with negative return Z", 0: "Inside opening range / range not formed yet"},
    }
    items = []
    warm = len(df) < MIN_CANDLES
    for algo_id in range(1, 8):
        sgn = int(frame["signals"][algo_id][-1]) if len(df) else 0
        items.append({"id": algo_id, "name": ALGO_META[algo_id]["name"], "family": ALGO_META[algo_id]["family"],
                      "signal": 0 if warm else sgn, "weight": float(weights.get(algo_id, 1.0)), "enabled": bool(enabled.get(algo_id, True)),
                      "metric_value": "n/a" if warm else metric[algo_id],
                      "rationale": WARMUP_RATIONALE if warm else why[algo_id][sgn]})
    return items


def verdict_for(scaled: float, min_score: float = 2.0) -> str:
    buy = max(0.5, min_score - 0.5)
    if scaled >= 4.5:
        return VERDICTS[4]
    if scaled >= buy:
        return VERDICTS[3]
    if scaled <= -4.5:
        return VERDICTS[0]
    if scaled <= -buy:
        return VERDICTS[1]
    return VERDICTS[2]


def consensus(items: List[dict], min_score: float = 2.0) -> dict:
    active = [a for a in items if a["enabled"] and a["weight"] > 0]
    raw = float(sum(a["weight"] * a["signal"] for a in active))
    mx = float(sum(a["weight"] for a in active))
    scaled = safe_div(raw, mx, 0.0) * 7.0
    return {"raw_score": raw, "max_score": mx, "scaled_score": scaled, "confidence": abs(safe_div(raw, mx, 0.0)) * 100.0,
            "verdict": verdict_for(scaled, min_score), "bulls": sum(1 for a in active if a["signal"] > 0),
            "bears": sum(1 for a in active if a["signal"] < 0), "neutral": sum(1 for a in active if a["signal"] == 0)}


def calibrate(df_long: pd.DataFrame, weights: Dict[int, float], enabled: Dict[int, bool], horizon: int = 6,
              min_score: float = 2.0) -> dict:
    """Walk the same signal code over ~60 sessions of 5-min bars and measure forward hit-rates
    (within-session, `horizon` bars ahead)."""
    if df_long is None or len(df_long) < 300:
        return {"available": False, "reason": "not enough history for calibration"}
    frame = compute_signal_frame(df_long)
    c = df_long["close"].to_numpy(dtype=float)
    dates = df_long["timestamp"].dt.date.to_numpy()
    n = len(c)
    fwd = np.full(n, np.nan)
    same = np.zeros(n, dtype=bool)
    same[: n - horizon] = dates[horizon:] == dates[: n - horizon]
    fwd[: n - horizon] = np.where(same[: n - horizon], c[horizon:] / c[: n - horizon] - 1.0, np.nan)
    valid = np.isfinite(fwd)
    base_up = float(np.mean(fwd[valid] > 0)) if valid.any() else None
    per_algo = {}
    for algo_id, s in frame["signals"].items():
        m = valid & (s != 0)
        k = int(m.sum())
        hits = float(np.mean(np.sign(fwd[m]) == s[m])) if k else None
        per_algo[algo_id] = {"n": k, "hit_rate": hits,
                             "avg_fwd_bps": float(np.mean(fwd[m] * s[m]) * 1e4) if k else None}
    active = [a for a in range(1, 8) if enabled.get(a, True) and weights.get(a, 1.0) > 0]
    mx = sum(weights.get(a, 1.0) for a in active) or 1.0
    scaled = sum(weights.get(a, 1.0) * frame["signals"][a] for a in active) / mx * 7.0
    buckets = {}
    labels = np.array([verdict_for(x, min_score) for x in scaled])
    for label in VERDICTS:
        m = valid & (labels == label)
        k = int(m.sum())
        direction = 1 if "BUY" in label else (-1 if "SELL" in label else 0)
        if k:
            up = float(np.mean(fwd[m] > 0))
            hit = up if direction > 0 else ((1 - up) if direction < 0 else None)
            buckets[label] = {"n": k, "p_up": up, "hit_rate": hit, "avg_fwd_bps": float(np.mean(fwd[m]) * 1e4)}
        else:
            buckets[label] = {"n": 0, "p_up": None, "hit_rate": None, "avg_fwd_bps": None}
    sessions = len(set(dates.tolist()))
    return {"available": True, "horizon_bars": horizon, "sessions": sessions, "bars": int(valid.sum()),
            "base_rate_up": base_up, "per_algo": per_algo, "buckets": buckets}


def adaptive_weights(calibration: dict, base: Dict[int, float]) -> Dict[int, float]:
    if not calibration.get("available"):
        return dict(base)
    out = {}
    for algo_id, w in base.items():
        st = calibration["per_algo"].get(algo_id) or {}
        if st.get("n", 0) >= 40 and st.get("hit_rate") is not None:
            out[algo_id] = float(np.clip(1.0 + (st["hit_rate"] - 0.5) * 10.0, 0.25, 2.0)) * (w if w > 0 else 0.0)
        else:
            out[algo_id] = w
    return out


# ---------------------------------------------------------------------- next-session models

def daily_feature_frame(daily: pd.DataFrame, vix_daily: Optional[pd.DataFrame] = None):
    d = daily.reset_index(drop=True)
    c, o, h, l = d["close"].astype(float), d["open"].astype(float), d["high"].astype(float), d["low"].astype(float)
    a14 = ind.atr(d, 14)
    f = pd.DataFrame(index=d.index)
    f["ret1"] = np.log(c / c.shift(1))
    f["ret5"] = np.log(c / c.shift(5))
    f["ret20"] = np.log(c / c.shift(20))
    f["rsi"] = ind.rsi(c, 14) / 100.0 - 0.5
    f["dist_ema20"] = (c - ind.ema(c, 20)) / a14
    f["dist_ema50"] = (c - ind.ema(c, 50)) / a14
    atrp = a14 / c
    f["atr_ratio"] = atrp / atrp.rolling(100, min_periods=60).mean() - 1.0
    rng = (h - l).where((h - l) > 1e-9)
    f["clv"] = (((c - l) - (h - c)) / rng).fillna(0.0)
    f["gap"] = np.log(o / c.shift(1))
    lr = ind.rolling_linreg(np.log(c), 20)
    r2 = lr["r2"].clip(0, 0.999)
    f["trend_t"] = np.sign(lr["slope"]) * np.sqrt(r2 * 18.0 / (1.0 - r2))
    if vix_daily is not None and len(vix_daily):
        v = vix_daily[["date", "close"]].rename(columns={"close": "vix"})
        merged = d[["date"]].merge(v, on="date", how="left")["vix"].ffill()
        f["vix_z"] = (merged - merged.rolling(100, min_periods=60).mean()) / merged.rolling(100, min_periods=60).std()
        f["vix_chg"] = np.log(merged / merged.shift(1))
    y = (c.shift(-1) > c).astype(float)
    y.iloc[-1] = np.nan
    return f, y


def next_session_model(daily: pd.DataFrame, vix_daily: Optional[pd.DataFrame] = None) -> dict:
    if daily is None or len(daily) < 320:
        return {"available": False, "reason": "need >= 320 daily bars"}
    f, y = daily_feature_frame(daily, vix_daily)
    X = f.replace([np.inf, -np.inf], np.nan)
    mask = X.notna().all(axis=1)
    train_mask = mask & y.notna()
    if train_mask.sum() < 300 or not bool(mask.iloc[-1]):
        return {"available": False, "reason": "insufficient complete feature rows"}
    Xt = X[train_mask].to_numpy(dtype=float)
    yt = y[train_mask].to_numpy(dtype=float)
    wf = stats_models.walk_forward_logistic(Xt, yt, min_train=250, refit_every=21, max_train=1000, l2=3.0)
    metrics = stats_models.classification_metrics(wf["prob"], yt)
    model = wf["model"]
    p_now = float(stats_models.logistic_predict(model, X.iloc[[-1]].to_numpy(dtype=float))[0]) if model else 0.5
    coefs = dict(zip(list(X.columns), [float(w) for w in model["w"][1:]])) if model else {}
    return {"available": True, "prob_up": p_now, "oos": metrics, "features": list(X.columns), "coefficients": coefs,
            "train_rows": int(train_mask.sum())}


def ensemble_next_session(logit: dict, hmm: Optional[dict], kal: dict) -> dict:
    comps = []
    if logit.get("available"):
        oos = logit["oos"] or {}
        auc = oos.get("auc")
        w = float(np.clip(((auc or 0.5) - 0.5) * 10.0, 0.0, 1.0))
        base = oos.get("base_rate")
        if base is not None and (oos.get("accuracy") or 0.0) <= max(base, 1.0 - base):
            w *= 0.5  # not beating the naive "always the majority class" forecast
        if (oos.get("p_value") or 1.0) > 0.2:
            w *= 0.5
        comps.append({"name": "Walk-forward logistic", "p_up": logit["prob_up"], "weight": w,
                      "evidence": "OOS AUC %.3f, acc %.1f%%" % (auc or 0.5, 100 * ((logit["oos"] or {}).get("accuracy") or 0.5))})
    # HMM and Kalman describe the regime / trend; they are NOT validated next-day forecasters, so their
    # influence is capped (Kalman maps |t| into at most +/-10 pp) and their weights stay small.
    if hmm:
        comps.append({"name": "HMM regime", "p_up": hmm["p_up_next"], "weight": 0.25, "evidence": "current regime: %s (descriptive)" % hmm["current"]})
    if kal.get("t") is not None:
        p = 0.5 + 0.10 * math.tanh(kal["t"] / 3.0)
        comps.append({"name": "Kalman trend", "p_up": float(p), "weight": 0.25, "evidence": "slope t = %.2f (descriptive, capped)" % kal["t"]})
    tw = sum(c["weight"] for c in comps)
    p = 0.5 + (sum(c["weight"] * (c["p_up"] - 0.5) for c in comps) / max(tw, 1.0) if comps else 0.0)
    if p >= 0.60:
        label = "Bullish tilt"
    elif p >= 0.55:
        label = "Slight bullish tilt"
    elif p <= 0.40:
        label = "Bearish tilt"
    elif p <= 0.45:
        label = "Slight bearish tilt"
    else:
        label = "No reliable edge (coin-flip zone)"
    return {"p_up": float(p), "label": label, "components": comps, "evidence_weight": tw}


def run(intraday: pd.DataFrame, intraday_long: Optional[pd.DataFrame], daily: Optional[pd.DataFrame],
        vix_daily: Optional[pd.DataFrame], settings: dict) -> dict:
    weights = {a: float(settings.get("algo_w_%d" % a, 1.0)) for a in range(1, 8)}
    enabled = {a: bool(settings.get("algo_on_%d" % a, True)) for a in range(1, 8)}
    min_score = float(settings.get("min_consensus_score", 2))
    calib = calibrate(intraday_long, weights, enabled, 6, min_score) if intraday_long is not None else {"available": False}
    if settings.get("algo_weight_mode") == "adaptive" and calib.get("available"):
        used = adaptive_weights(calib, weights)
        calib = calibrate(intraday_long, used, enabled, 6, min_score)
    else:
        used = weights
    frame = compute_signal_frame(intraday) if len(intraday) else {"signals": {a: np.zeros(0, int) for a in range(1, 8)}, "series": {}}
    items = _algo_items(frame, intraday, used, enabled) if len(intraday) else []
    cons = consensus(items, min_score) if items else {"verdict": VERDICTS[2], "scaled_score": 0.0, "confidence": 0.0}
    if len(intraday) < MIN_CANDLES:
        cons.update(verdict=VERDICTS[2], note=WARMUP_RATIONALE)
    bucket = (calib.get("buckets") or {}).get(cons.get("verdict")) if calib.get("available") else None
    kal_i = regime.kalman_trend(intraday["close"].to_numpy(dtype=float), 150) if len(intraday) >= 30 else {"t": None}
    p_meas = None
    if bucket and bucket.get("n", 0) >= 30 and bucket.get("p_up") is not None:
        p_meas = bucket["p_up"]
    intraday_view = {"p_up_measured": p_meas, "bucket": bucket, "kalman": kal_i,
                     "note": "Measured = share of past bars with this verdict whose price was higher 30 min later."}
    hmm = None
    logit = {"available": False}
    kal_d = {"t": None}
    if daily is not None and len(daily) >= 150:
        rets = np.log(daily["close"].astype(float) / daily["close"].astype(float).shift(1)).dropna().to_numpy()[-1000:]
        hmm = regime.gaussian_hmm(rets * 100.0)
        logit = next_session_model(daily, vix_daily)
        kal_d = regime.kalman_trend(daily["close"].to_numpy(dtype=float), 200)
    return {"items": items, "consensus": cons, "weights_used": used, "weight_mode": settings.get("algo_weight_mode", "manual"),
            "calibration": calib, "intraday_view": intraday_view,
            "next_session": {"logistic": logit, "hmm": hmm, "kalman": kal_d, "ensemble": ensemble_next_session(logit, hmm, kal_d)}}

