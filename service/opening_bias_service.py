"""Opening-gap (positive vs negative open) model.

1. Walk-forward ridge regression of the index opening gap on overnight global information that is
   strictly known before 09:15 IST (US close-to-close, Asian opening gaps, FX, crude, CBOE VIX),
   aligned by timezone so there is no look-ahead. Out-of-sample R^2 / hit-rate / Brier are reported.
2. GIFT Nifty implied gap: GIFT futures price vs the fair forward at the last NSE close for the SAME
   expiry (put-call-parity forward from the option chain, or cost-of-carry), carry-adjusted.
3. Bayesian (inverse-variance) fusion of both Gaussian estimates -> P(gap-up / flat / gap-down),
   expected opening range, and a -100..+100 bias score. Institutional positioning is shown as a
   separate, transparent sentiment overlay."""
import logging
import math
from datetime import date, datetime, time as dtime
from typing import Dict, Optional

import numpy as np
import pandas as pd
from scipy.stats import norm

from common import constants
from service import market_calendar
from service.quant import stats_models
from service.quant.core import finite
from util.time_util import IST, now_ist, parse_date

log = logging.getLogger("app")

FEATURE_LABELS = {"SPX": "S&P 500 (overnight)", "NDX": "NASDAQ (overnight)", "VIXUS": "CBOE VIX change",
                  "N225": "Nikkei open gap", "HSI": "Hang Seng open gap", "KOSPI": "KOSPI open gap",
                  "USDINR": "USD/INR change", "BRENT": "Brent crude change", "OWN_RET": "Index prior-day return",
                  "OWN_CLV": "Index prior-day close location"}


def _arr(df: pd.DataFrame):
    d = df.sort_values("date").drop_duplicates(subset=["date"], keep="last")
    return (pd.to_datetime(d["date"]).to_numpy().astype("datetime64[D]"), d["open"].to_numpy(dtype=float),
            d["close"].to_numpy(dtype=float))


def _feed_feature(kind: str, fd, fo, fc, t_dates, prev_dates) -> np.ndarray:
    out = np.full(len(t_dates), np.nan)
    if len(fd) < 3:
        return out
    if kind == "us":
        i1 = np.searchsorted(fd, t_dates, side="left") - 1
        i0 = np.searchsorted(fd, prev_dates, side="left") - 1
        ok = (i0 >= 0) & (i1 >= 0)
        val = np.where(ok & (i1 > i0), fc[np.clip(i1, 0, None)] / fc[np.clip(i0, 0, None)] - 1.0, 0.0)
        out = np.where(ok, val, np.nan)
    else:  # asia: open on t is known before 09:15 IST
        ib = np.searchsorted(fd, prev_dates, side="right") - 1
        it = np.searchsorted(fd, t_dates, side="left")
        has_t = (it < len(fd)) & (fd[np.clip(it, 0, len(fd) - 1)] == t_dates)
        i1 = it - 1
        ok = ib >= 0
        gap_open = fo[np.clip(it, 0, len(fd) - 1)] / fc[np.clip(ib, 0, None)] - 1.0
        drift = np.where(i1 > ib, fc[np.clip(i1, 0, None)] / fc[np.clip(ib, 0, None)] - 1.0, 0.0)
        out = np.where(ok, np.where(has_t, gap_open, drift), np.nan)
    return out


def build_gap_dataset(target: pd.DataFrame, feeds: Dict[str, pd.DataFrame], kinds: Dict[str, str],
                      live_target: Optional[date] = None) -> dict:
    t = target.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
    td = pd.to_datetime(t["date"]).to_numpy().astype("datetime64[D]")
    to, tc = t["open"].to_numpy(dtype=float), t["close"].to_numpy(dtype=float)
    th, tl = t["high"].to_numpy(dtype=float), t["low"].to_numpy(dtype=float)
    n = len(t)
    if n < 30:
        return {"X": np.zeros((0, 0)), "y": np.zeros(0), "names": [], "x_live": None, "dates": []}
    t_dates = td[1:]
    prev_dates = td[:-1]
    y = to[1:] / tc[:-1] - 1.0
    live = live_target is not None and np.datetime64(live_target, "D") > td[-1]
    if live:
        t_dates = np.append(t_dates, np.datetime64(live_target, "D"))
        prev_dates = np.append(prev_dates, td[-1])
        y = np.append(y, np.nan)
    cols, names = [], []
    for key, df in feeds.items():
        if df is None or len(df) < 30:
            continue
        fd, fo, fc = _arr(df)
        col = _feed_feature(kinds.get(key, "us"), fd, fo, fc, t_dates, prev_dates)
        if np.isfinite(col).sum() < 100:
            continue
        cols.append(col)
        names.append(key)
    prev_close = tc[:-1]
    prev_prev = np.concatenate([[np.nan], tc[:-2]])
    own_ret = prev_close / prev_prev - 1.0
    rng = np.where((th - tl) > 1e-9, th - tl, np.nan)
    clv = (((tc - tl) - (th - tc)) / rng)[:-1]
    if live:
        own_ret = np.append(own_ret, tc[-1] / tc[-2] - 1.0)
        clv = np.append(clv, ((tc[-1] - tl[-1]) - (th[-1] - tc[-1])) / rng[-1] if np.isfinite(rng[-1]) else 0.0)
    cols += [own_ret, np.nan_to_num(clv)]
    names += ["OWN_RET", "OWN_CLV"]
    X = np.column_stack(cols) if cols else np.zeros((len(y), 0))
    x_live = X[-1] if live else None
    Xh, yh, dates_h = (X[:-1], y[:-1], t_dates[:-1]) if live else (X, y, t_dates)
    ok = np.isfinite(Xh).all(axis=1) & np.isfinite(yh)
    Xh, yh, dates_h = Xh[ok], yh[ok], dates_h[ok]
    # robust winsorisation (6 x MAD) so crashes do not dominate the fit
    if len(yh) > 50:
        med = np.median(Xh, axis=0)
        mad = np.median(np.abs(Xh - med), axis=0) * 1.4826
        mad = np.where(mad > 1e-12, mad, np.std(Xh, axis=0) + 1e-12)
        lo, hi = med - 6 * mad, med + 6 * mad
        Xh = np.clip(Xh, lo, hi)
        if x_live is not None:
            x_live = np.clip(np.nan_to_num(x_live), lo, hi)
        ym, ys = np.median(yh), np.median(np.abs(yh - np.median(yh))) * 1.4826
        if ys > 0:
            yh = np.clip(yh, ym - 6 * ys, ym + 6 * ys)
    return {"X": Xh, "y": yh, "names": names, "x_live": x_live, "dates": [str(d) for d in dates_h]}


def regression_component(target_daily: pd.DataFrame, global_hist: Dict[str, dict], live_target: date,
                         flat_threshold: float) -> dict:
    kinds = {c["key"]: c["kind"] for c in constants.GLOBAL_CUES}
    feeds = {}
    for key in constants.GAP_MODEL_FEATURES:
        res = global_hist.get(key) or {}
        df = res.get("df")
        if df is not None and len(df):
            feeds[key] = df[["date", "open", "close"]]
    ds = build_gap_dataset(target_daily, feeds, kinds, live_target)
    if len(ds["y"]) < 300 or ds["x_live"] is None:
        return {"available": False, "reason": "not enough aligned history (%d rows)" % len(ds["y"])}
    wf = stats_models.walk_forward_ridge(ds["X"], ds["y"], min_train=250, refit_every=21, max_train=1000)
    metrics = stats_models.regression_metrics(wf["pred"], ds["y"], wf["sigma"], flat=flat_threshold)
    model = wf["model"]
    mu = float(stats_models.ridge_predict(model, ds["x_live"][None, :])[0])
    sigma = max(metrics.get("rmse") or model["resid_sd"], 1e-4)
    z = (ds["x_live"] - model["mu"]) / model["sd"]
    contrib = [{"key": k, "label": FEATURE_LABELS.get(k, k), "value_pct": float(v * 100.0), "coef": float(c),
                "unit": "ratio" if k == "OWN_CLV" else "pct", "contribution_pct": float(c * zz * 100.0)}
               for k, v, c, zz in zip(ds["names"], ds["x_live"], model["coef"], z)]
    contrib.sort(key=lambda x: abs(x["contribution_pct"]), reverse=True)
    return {"available": True, "mu": mu, "sigma": sigma, "oos": metrics, "features": contrib,
            "intercept_pct": float(model["intercept"] * 100.0), "train_rows": int(len(ds["y"])), "lambda": model["lam"],
            "since": ds["dates"][0] if ds["dates"] else None}


def _parse_gift_ts(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    for fmt in ("%d-%b-%Y %H:%M", "%d-%b-%Y %H:%M:%S"):
        try:
            return datetime.strptime(ts.strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def gift_component(gift: dict, base_close: float, base_date: date, monthly_chain: Optional[dict], r: float, q: float,
                   live_target: date, now: datetime) -> dict:
    if not gift or not gift.get("available") or not finite(gift.get("last"), None):
        return {"available": False, "reason": (gift or {}).get("error") or "GIFT Nifty quote unavailable"}
    if market_calendar.session_status(now)["is_open"]:
        return {"available": False, "reason": "market is open - GIFT gap applies to the next session only after the close"}
    ts = _parse_gift_ts(gift.get("timestamp"))
    base_close_dt = datetime.combine(base_date, dtime(15, 30), tzinfo=IST)
    if ts is not None and ts < base_close_dt:
        return {"available": False, "reason": "GIFT price is older than the last NSE close"}
    exp = parse_date(gift.get("expiry") or "")
    fwd, method = None, None
    for fut in gift.get("nse_futures") or []:
        if exp and parse_date(fut.get("expiry") or "") == exp and finite(fut.get("last"), None):
            fwd, method = float(fut["last"]), "NSE NIFTY futures last price (same expiry)"
            break
    if fwd is None and monthly_chain and monthly_chain.get("available") and monthly_chain.get("forward") and exp \
            and parse_date(monthly_chain.get("expiry") or "") == exp:
        fwd, method = float(monthly_chain["forward"]), "put-call parity forward (same expiry)"
    if fwd is None:
        if exp is None:
            return {"available": False, "reason": "GIFT expiry unknown"}
        T = max(0.0, (datetime.combine(exp, dtime(15, 30), tzinfo=IST) - base_close_dt).total_seconds() / (365 * 86400.0))
        fwd, method = base_close * math.exp((r - q) * T), "cost-of-carry fair value (r=%.2f%%, q=%.2f%%)" % (r * 100, q * 100)
    open_dt = datetime.combine(live_target, dtime(9, 15), tzinfo=IST)
    delta_years = max(0.0, (open_dt - base_close_dt).total_seconds() / (365 * 86400.0))
    gap = float(gift["last"]) / fwd * math.exp((r - q) * delta_years) - 1.0
    return {"available": True, "last": float(gift["last"]), "timestamp": gift.get("timestamp"), "expiry": gift.get("expiry"),
            "age_min": int((now - ts).total_seconds() // 60) if ts else None, "forward_ref": fwd, "method": method,
            "premium_pts": float(gift["last"]) - fwd, "implied_gap": gap, "implied_open": base_close * (1 + gap)}


def gap_beta(sym_daily: pd.DataFrame, nifty_daily: pd.DataFrame, lookback: int = 500) -> Dict[str, float]:
    a = sym_daily.sort_values("date").drop_duplicates("date")
    b = nifty_daily.sort_values("date").drop_duplicates("date")
    ga = pd.Series(a["open"].to_numpy() / a["close"].shift(1).to_numpy() - 1.0, index=a["date"].to_numpy())
    gb = pd.Series(b["open"].to_numpy() / b["close"].shift(1).to_numpy() - 1.0, index=b["date"].to_numpy())
    j = pd.concat([ga, gb], axis=1, join="inner").dropna().tail(lookback)
    if len(j) < 60:
        return {"beta": 1.0, "resid_sd": 0.002}
    x, y = j.iloc[:, 1].to_numpy(), j.iloc[:, 0].to_numpy()
    beta = float(np.dot(x - x.mean(), y - y.mean()) / max(np.dot(x - x.mean(), x - x.mean()), 1e-12))
    resid = y - (y.mean() + beta * (x - x.mean()))
    return {"beta": beta, "resid_sd": float(np.std(resid))}


def sentiment_overlay(sent: dict, chain: Optional[dict], quote: Optional[dict], vix_quote: Optional[dict]) -> dict:
    factors = []

    def add(name, value, signal, weight, note):
        if signal is None or not np.isfinite(signal):
            return
        factors.append({"name": name, "value": value, "signal": float(np.clip(signal, -1, 1)), "weight": weight, "note": note})
    part = (sent or {}).get("participant") or {}
    fii = (part.get("positions") or {}).get("FII") if part.get("available") else None
    if fii:
        add("FII index-futures long ratio", fii["fut_long_ratio"], (fii["fut_long_ratio"] - 0.5) / 0.25, 1.0,
            "%.0f%% long (%s)" % (fii["fut_long_ratio"] * 100, part.get("date")))
        if fii.get("fut_net_change") is not None:
            add("FII index-futures net change", fii["fut_net_change"], math.tanh(fii["fut_net_change"] / 15000.0), 0.8,
                "{:+,.0f} contracts d/d".format(fii["fut_net_change"]))
    fd = (sent or {}).get("fii_dii") or {}
    if fd.get("available"):
        if fd.get("fii") and fd["fii"].get("net") is not None:
            add("FII cash (Rs cr)", fd["fii"]["net"], math.tanh(fd["fii"]["net"] / 3000.0), 0.8, "%s" % fd.get("date"))
        if fd.get("dii") and fd["dii"].get("net") is not None:
            add("DII cash (Rs cr)", fd["dii"]["net"], math.tanh(fd["dii"]["net"] / 3000.0), 0.4, "%s" % fd.get("date"))
    if chain and chain.get("available"):
        add("PCR (OI)", chain["pcr"], (chain["pcr"] - 1.0) / 0.3, 0.8, "expiry %s" % chain.get("expiry"))
        if chain.get("max_pain") and chain.get("spot"):
            mp = (chain["max_pain"] - chain["spot"]) / chain["spot"]
            add("Max pain vs spot", chain["max_pain"], mp / 0.01, 0.3, "%+.2f%%" % (mp * 100))
    if vix_quote and vix_quote.get("pct_change") is not None:
        add("India VIX change", vix_quote["pct_change"], -math.tanh(vix_quote["pct_change"] / 5.0), 0.6, "%+.2f%%" % vix_quote["pct_change"])
    if quote and quote.get("advances") is not None and quote.get("declines") is not None:
        a, d = quote["advances"] or 0, quote["declines"] or 0
        if a + d > 0:
            add("Breadth (A/D)", "%d/%d" % (a, d), (a - d) / (a + d), 0.5, "constituents")
    tw = sum(f["weight"] for f in factors)
    score = 100.0 * sum(f["weight"] * f["signal"] for f in factors) / tw if tw else 0.0
    return {"score": score, "factors": factors}


def _label(score: float) -> str:
    if score >= 40:
        return "Strong gap-up bias"
    if score >= 15:
        return "Positive open likely"
    if score > -15:
        return "Flat / indecisive open"
    if score > -40:
        return "Negative open likely"
    return "Strong gap-down bias"


def compute(symbol: str, target_daily: pd.DataFrame, global_hist: Dict[str, dict], gift: dict, monthly_chain: Optional[dict],
            weekly_chain: Optional[dict], quote: dict, vix_quote: Optional[dict], sentiment: dict, settings: dict,
            nifty_daily: Optional[pd.DataFrame] = None, now: Optional[datetime] = None) -> dict:
    now = now or now_ist()
    flat = float(settings.get("flat_open_threshold_pct", 0.10)) / 100.0
    big = float(settings.get("big_gap_threshold_pct", 0.50)) / 100.0
    r = float(settings.get("risk_free_rate_pct", 6.0)) / 100.0
    q = (finite(quote.get("dy"), None) or 1.2) / 100.0
    live_target = market_calendar.opening_target_session(now)
    d = target_daily.sort_values("date").reset_index(drop=True)
    hist = d[d["date"] < live_target]
    if len(hist) < 30:
        return {"symbol": symbol, "available": False, "reason": "not enough daily history"}
    base = hist.iloc[-1]
    base_close, base_date = float(base["close"]), base["date"]
    status = market_calendar.session_status(now)
    provisional = bool(status["is_open"])
    reg = regression_component(hist, global_hist, live_target, flat)
    gift_c = {"available": False, "reason": "GIFT Nifty applies to NIFTY; mapped via gap beta"}
    nifty_gift = gift_component(gift, base_close if symbol == "NIFTY" else 0.0, base_date, monthly_chain, r, q, live_target, now) \
        if symbol == "NIFTY" else None
    if symbol == "NIFTY":
        gift_c = nifty_gift
    elif gift and gift.get("available") and nifty_daily is not None and len(nifty_daily):
        nd = nifty_daily[nifty_daily["date"] < live_target]
        if len(nd):
            g_n = gift_component(gift, float(nd.iloc[-1]["close"]), nd.iloc[-1]["date"], monthly_chain, r, q, live_target, now)
            if g_n.get("available"):
                b = gap_beta(hist, nd)
                gift_c = dict(g_n, implied_gap=b["beta"] * g_n["implied_gap"], implied_open=base_close * (1 + b["beta"] * g_n["implied_gap"]),
                              beta=b["beta"], beta_resid_sd=b["resid_sd"], method="NIFTY GIFT x gap beta %.2f" % b["beta"])
            else:
                gift_c = g_n
    gift_sigma = float(settings.get("gift_sigma_pct", 0.20)) / 100.0
    if gift_c.get("beta_resid_sd"):
        gift_sigma = math.sqrt((gift_c["beta"] * gift_sigma) ** 2 + gift_c["beta_resid_sd"] ** 2)
    parts = []
    if reg.get("available"):
        parts.append((reg["mu"], reg["sigma"], "Global-cue regression"))
    if gift_c.get("available"):
        parts.append((gift_c["implied_gap"], gift_sigma, "GIFT Nifty"))
    if not parts:
        return {"symbol": symbol, "available": False, "reason": "no model inputs (global history and GIFT unavailable)",
                "regression": reg, "gift": gift_c, "target_session": live_target.isoformat()}
    prec = sum(1.0 / (s * s) for _, s, _ in parts)
    mu = sum(m / (s * s) for m, s, _ in parts) / prec
    sigma = math.sqrt(1.0 / prec)
    # Birge ratio: when the sources disagree more than their stated errors allow, widen the fused sigma
    birge = 1.0
    if len(parts) > 1:
        q_stat = sum(((m - mu) / s) ** 2 for m, s, _ in parts)
        birge = max(1.0, math.sqrt(q_stat / (len(parts) - 1)))
        sigma *= birge
    weights = [{"source": name, "weight": (1.0 / (s * s)) / prec, "mu_pct": m * 100, "sigma_pct": s * 100} for m, s, name in parts]
    p_up = float(1.0 - norm.cdf((flat - mu) / sigma))
    p_down = float(norm.cdf((-flat - mu) / sigma))
    p_flat = max(0.0, 1.0 - p_up - p_down)
    p_big_up = float(1.0 - norm.cdf((big - mu) / sigma))
    p_big_down = float(norm.cdf((-big - mu) / sigma))
    bias = 100.0 * (p_up - p_down)
    sent = sentiment_overlay(sentiment, weekly_chain, quote, vix_quote)
    overall = 0.8 * bias + 0.2 * sent["score"]
    exp_open = base_close * (1 + mu)
    return {
        "symbol": symbol, "available": True, "target_session": live_target.isoformat(), "provisional": provisional,
        "status_note": ("Market is open: this is a provisional forecast for the next session; it will sharpen after the "
                        "close and overnight as US/Asia/GIFT update.") if provisional else None,
        "base": {"close": base_close, "date": str(base_date)},
        "regression": reg, "gift": gift_c, "fusion_weights": weights, "disagreement_inflation": birge,
        "combined": {"mu_pct": mu * 100, "sigma_pct": sigma * 100, "expected_open": exp_open, "expected_gap_pts": exp_open - base_close,
                     "range68": [base_close * (1 + mu - sigma), base_close * (1 + mu + sigma)],
                     "range95": [base_close * (1 + mu - 1.96 * sigma), base_close * (1 + mu + 1.96 * sigma)],
                     "p_up": p_up, "p_flat": p_flat, "p_down": p_down, "p_big_up": p_big_up, "p_big_down": p_big_down,
                     "flat_threshold_pct": flat * 100, "big_threshold_pct": big * 100, "bias_score": bias},
        "sentiment": sent, "overall_score": overall, "label": _label(overall),
        "direction": "UP" if mu > flat else ("DOWN" if mu < -flat else "FLAT"),
    }
