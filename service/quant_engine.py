"""Quant engine facade: builds the complete, deterministic analysis payload for one index.
Pure computation over already-fetched data (runs in the background refresh job, never in a request)."""
import logging
from datetime import datetime
from typing import List, Optional

import numpy as np
import pandas as pd

from common import constants
from service import algo_predictor_service, analysis_4step_service, market_calendar
from service.quant import indicators as ind
from service.quant import levels as lv
from service.quant import options_math as om
from service.quant import probability as prob
from service.quant import regime, risk_and_iv, volatility as vol
from service.quant.core import epoch_seconds, finite, latest_session, rnd, safe_div
from util.time_util import now_ist

log = logging.getLogger("app")


def _trade_session(now: datetime):
    today = now.date()
    close_dt = now.replace(hour=constants.MARKET_CLOSE[0], minute=constants.MARKET_CLOSE[1], second=0, microsecond=0)
    if market_calendar.is_trading_day(today) and now < close_dt:
        return today
    return market_calendar.next_trading_day(today)


def build_chart(df: pd.DataFrame, sessions: int = 3) -> dict:
    if df is None or len(df) == 0:
        return {"candles": []}
    dates = df["timestamp"].dt.date
    keep = sorted(set(dates.tolist()))[-sessions:]
    mask = dates.isin(keep).to_numpy()
    e9, e21 = ind.ema(df["close"], 9), ind.ema(df["close"], 21)
    sub = df[mask].reset_index(drop=True)
    vw = ind.session_vwap(sub)
    t = epoch_seconds(sub["timestamp"])
    r2 = lambda s: [None if not np.isfinite(x) else round(float(x), 2) for x in np.asarray(s, dtype=float)]  # noqa: E731
    v, sd = vw["vwap"], vw["sigma"]
    return {"interval": "5m", "method": vw["method"],
            "candles": [[int(a), round(float(o), 2), round(float(h), 2), round(float(l), 2), round(float(c), 2), float(vv)]
                        for a, o, h, l, c, vv in zip(t, sub["open"], sub["high"], sub["low"], sub["close"], sub["volume"])],
            "vwap": r2(v), "upper1": r2(v + sd), "lower1": r2(v - sd), "upper2": r2(v + 2 * sd), "lower2": r2(v - 2 * sd),
            "ema9": r2(e9[mask]), "ema21": r2(e21[mask])}


def _candidates(pivots: dict, weekly: Optional[dict], monthly: Optional[dict], prev: dict, prof_s: dict, prof_5: dict,
                kde_d: List[dict], kde_i: List[dict], chain: dict, vwap_now: Optional[float]) -> List[dict]:
    c: List[dict] = []
    for k in ("PP", "R1", "R2", "R3", "S1", "S2", "S3"):
        c.append({"price": pivots["classic"][k], "label": "Classic %s" % k, "family": "pivot"})
    for k in ("H3", "H4", "L3", "L4"):
        c.append({"price": pivots["camarilla"][k], "label": "Camarilla %s" % k, "family": "camarilla"})
    for k in ("R1", "R2", "S1", "S2"):
        c.append({"price": pivots["fibonacci"][k], "label": "Fib %s" % k, "family": "fibonacci"})
    c.append({"price": pivots["cpr"]["tc"], "label": "CPR TC", "family": "cpr"})
    c.append({"price": pivots["cpr"]["bc"], "label": "CPR BC", "family": "cpr"})
    if weekly:
        for k in ("PP", "R1", "S1", "R2", "S2"):
            c.append({"price": weekly["classic"][k], "label": "Weekly %s" % k, "family": "weekly"})
    if monthly:
        for k in ("PP", "R1", "S1"):
            c.append({"price": monthly["classic"][k], "label": "Monthly %s" % k, "family": "monthly"})
    for k, lab in (("high", "Prev High"), ("low", "Prev Low"), ("close", "Prev Close")):
        c.append({"price": prev[k], "label": lab, "family": "prev_day"})
    for prof, tag in ((prof_s, "Session"), (prof_5, "5-day")):
        for k in ("poc", "vah", "val"):
            if prof.get(k):
                c.append({"price": prof[k], "label": "%s %s" % (tag, k.upper()), "family": "profile",
                          "weight": 1.3 if k == "poc" else 1.0})
    for lvl in kde_d:
        c.append({"price": lvl["price"], "label": "KDE swing cluster (%d touches)" % lvl["touches"], "family": "kde",
                  "weight": 0.6 + 1.2 * lvl["strength"] / 100.0})
    for lvl in kde_i[:5]:
        c.append({"price": lvl["price"], "label": "Intraday swing cluster", "family": "kde", "weight": 0.4 + 0.6 * lvl["strength"] / 100.0})
    if chain.get("available"):
        walls = chain.get("walls") or {}
        tot = (chain.get("total_ce_oi") or 0) + (chain.get("total_pe_oi") or 0) or 1.0
        for w in walls.get("resistance") or []:
            c.append({"price": w["strike"], "label": "Call OI wall %s" % int(w["strike"]), "family": "options",
                      "weight": 1.0 + 6.0 * w["oi"] / tot})
        for w in walls.get("support") or []:
            c.append({"price": w["strike"], "label": "Put OI wall %s" % int(w["strike"]), "family": "options",
                      "weight": 1.0 + 6.0 * w["oi"] / tot})
        if chain.get("max_pain"):
            c.append({"price": chain["max_pain"], "label": "Max pain", "family": "maxpain"})
        flip = (chain.get("gex") or {}).get("flip")
        if flip:
            c.append({"price": flip, "label": "Gamma flip", "family": "gamma"})
    if vwap_now:
        c.append({"price": vwap_now, "label": "Session VWAP", "family": "vwap"})
    return c


def _greeks_table(chain: dict, spot: float, r: float, q: float, n: int = 5) -> List[dict]:
    if not chain.get("available"):
        return []
    T = chain.get("t_years") or om.year_fraction_to_expiry(chain.get("expiry"))
    atm = chain["atm_strike"]
    step = chain.get("strike_step") or 50
    rows = [x for x in chain["strikes"] if abs(x["strike"] - atm) <= n * step + 1e-6]
    atm_iv = (chain.get("atm_iv") or 0) / 100.0
    out = []
    for row in rows:
        entry = {"strike": row["strike"]}
        for side, kind in (("ce", "CE"), ("pe", "PE")):
            leg = row.get(side) or {}
            px = om.leg_price(leg)
            iv = finite(leg.get("iv"), 0.0) / 100.0 if finite(leg.get("iv"), 0.0) > 0.5 else om.implied_vol(px, spot, row["strike"], T, r, q, kind)
            if px > 0 and iv == iv and iv > 0:
                g = om.bsm_greeks(spot, row["strike"], T, r, q, iv, kind)
                theo = float(om.bsm_price(spot, row["strike"], T, r, q, atm_iv, kind)) if atm_iv > 0 else None
                entry[side] = {"price": px, "iv": iv * 100, "delta": g["delta"], "gamma": g["gamma"], "theta": g["theta"],
                               "vega": g["vega"], "theo_atm_iv": theo, "oi": leg.get("oi"), "oi_chg": leg.get("oi_chg")}
        out.append(entry)
    return out


def full_analysis(symbol: str, quote: dict, intraday: pd.DataFrame, intraday_long: Optional[pd.DataFrame],
                  daily: pd.DataFrame, chain: dict, vix: Optional[float], vix_daily: Optional[pd.DataFrame],
                  settings: dict, lot: int, data_meta: Optional[dict] = None, now: Optional[datetime] = None) -> dict:
    now = now or now_ist()
    warnings: List[str] = []
    ltp = finite(quote.get("ltp"), None) or (float(intraday["close"].iloc[-1]) if len(intraday) else None)
    if not ltp:
        raise ValueError("no price for %s" % symbol)
    r = float(settings.get("risk_free_rate_pct", 6.0)) / 100.0
    q_div = (finite(quote.get("dy"), None) or 1.2) / 100.0
    trade_session = _trade_session(now)
    ref = daily[daily["date"] < trade_session] if len(daily) else daily
    if len(ref) == 0:
        raise ValueError("no completed daily bar for %s" % symbol)
    p = ref.iloc[-1]
    prev = {"date": str(p["date"]), "open": float(p["open"]), "high": float(p["high"]), "low": float(p["low"]), "close": float(p["close"])}
    expected_prev = market_calendar.previous_trading_day(trade_session)
    if str(expected_prev) != prev["date"]:
        warnings.append("Previous-session bar is %s (expected %s) - check data freshness" % (prev["date"], expected_prev))
    pivots = lv.all_pivots(prev["open"], prev["high"], prev["low"], prev["close"])
    wk = lv.previous_period_ohlc(ref, "W", trade_session)
    mo = lv.previous_period_ohlc(ref, "M", trade_session)
    weekly = lv.all_pivots(wk["open"], wk["high"], wk["low"], wk["close"]) if wk else None
    monthly = lv.all_pivots(mo["open"], mo["high"], mo["low"], mo["close"]) if mo else None

    atr_d = finite(ind.atr(daily, 14).iloc[-1], 0.0) if len(daily) > 15 else 0.0
    atr5 = finite(ind.atr(intraday, 14).iloc[-1], 0.0) if len(intraday) > 15 else 0.0
    sess = latest_session(intraday)
    prof_s = lv.volume_profile(sess) if len(sess) >= 5 else {"poc": None, "vah": None, "val": None, "kind": "none", "bins": []}
    prof_5 = lv.volume_profile(intraday) if len(intraday) >= 20 else {"poc": None, "vah": None, "val": None, "kind": "none", "bins": []}
    dd = daily.tail(250).reset_index(drop=True)
    sw = lv.swing_points(dd, 3, 3)
    kde_d = lv.kde_levels(np.array([s["price"] for s in sw]), np.exp(-(len(dd) - 1 - np.array([s["pos"] for s in sw], dtype=float)) / 90.0) if sw else None, atr_d)
    swi = lv.swing_points(intraday, 5, 5) if len(intraday) > 20 else []
    kde_i = lv.kde_levels(np.array([s["price"] for s in swi]), np.exp(-(len(intraday) - 1 - np.array([s["pos"] for s in swi], dtype=float)) / 150.0) if swi else None, max(atr5 * 3, atr_d * 0.2))
    vw_now = None
    if len(sess) >= 3:
        vw_now = finite(ind.session_vwap(sess)["vwap"].iloc[-1], None)
    cands = _candidates(pivots, weekly, monthly, prev, prof_s, prof_5, kde_d, kde_i, chain, vw_now)
    zones = lv.confluence_zones(cands, ltp, atr_d * 0.5 if atr_d else ltp * 0.004)

    # ---- volatility & probabilities
    atm_iv = finite(chain.get("atm_iv"), None) if chain.get("available") else None
    rv_intraday = vol.realized_intraday_vol(intraday)
    sigma = (atm_iv / 100.0) if atm_iv else ((vix / 100.0) if (vix and symbol == "NIFTY") else (rv_intraday or (vix / 100.0 if vix else 0.15)))
    sigma_src = "ATM IV" if atm_iv else ("India VIX" if (vix and symbol == "NIFTY") else ("realized intraday" if rv_intraday else "India VIX proxy"))
    mins = market_calendar.minutes_left_in_session(now)
    horizon_label = "rest of today's session"
    if mins <= 0:
        mins = float(constants.SESSION_MINUTES)
        horizon_label = "next full session"
    T = prob.minutes_to_years(mins)
    for z in zones:
        z["touch_prob"] = prob.touch_probability(ltp, z["mid"], sigma, T)
    lo1, hi1 = prob.lognormal_range(ltp, sigma, T, 1.0)
    rets = vol.log_returns(daily["close"]) if len(daily) > 30 else pd.Series(dtype=float)
    garch = vol.garch11(rets.tail(1000), 1) if len(rets) > 120 else vol.ewma_vol(rets)
    rv = {"cc_20d": vol.close_to_close_vol(daily["close"], 20) if len(daily) > 25 else None,
          "parkinson_20d": vol.parkinson_vol(daily, 20), "garman_klass_20d": vol.garman_klass_vol(daily, 20),
          "rogers_satchell_20d": vol.rogers_satchell_vol(daily, 20), "yang_zhang_20d": vol.yang_zhang_vol(daily, 20),
          "intraday_5m": rv_intraday}
    rv_pct = {k: (v * 100 if v is not None else None) for k, v in rv.items()}
    vix_block = None
    if vix:
        vix_block = {"value": vix, "implied_1d_move_pts": vol.vix_implied_move(ltp, vix, 1.0) if symbol == "NIFTY" else None,
                     "vrp": (vix - rv_pct["cc_20d"]) if rv_pct.get("cc_20d") else None}
    garch_range = (ltp * garch["sigma_next_pct"] / 100.0) if garch.get("sigma_next_pct") else None

    # ---- regime
    hurst = regime.hurst_rs(rets.tail(500).to_numpy()) if len(rets) > 100 else None
    vr = regime.variance_ratio(np.log(daily["close"].astype(float).tail(500).to_numpy()), 5) if len(daily) > 80 else {"vr": None, "z": None}
    sq = ind.squeeze(intraday) if len(intraday) > 40 else None
    er = finite(ind.efficiency_ratio(intraday["close"], 10).iloc[-1], None) if len(intraday) > 20 else None

    four = analysis_4step_service.run(symbol, ltp, prev, pivots, chain, intraday, daily, vix, lot, r)
    adx_v = (four["steps"][2].get("metrics") or {}).get("adx")
    squeeze_on = bool(sq["on"].iloc[-1]) if sq is not None else False
    if hurst is not None and hurst > 0.55 and (adx_v or 0) >= 22:
        regime_label = "Trending (persistent)"
    elif squeeze_on:
        regime_label = "Compression - breakout pending"
    elif hurst is not None and hurst < 0.45:
        regime_label = "Mean-reverting"
    elif (adx_v or 0) < 18:
        regime_label = "Choppy / range"
    else:
        regime_label = "Mixed"
    pred = algo_predictor_service.run(intraday, intraday_long, daily, vix_daily, settings)

    if chain.get("available") is False:
        warnings.append(chain.get("note") or "Option chain unavailable")
    if data_meta:
        for k, m in data_meta.items():
            if m and m.get("is_cached"):
                warnings.append("%s served from local cache (%s)" % (k, (m.get("error") or "")[:80]))
            if m and m.get("fallback_used") and m.get("provider") == constants.PROVIDER_FREE and m.get("fallback_reason"):
                warnings.append("%s: Dhan unavailable, free source used" % k)
    if len(intraday) < 35:
        warnings.append("Only %d intraday candles - indicators warming up" % len(intraday))

    supports = [z for z in zones if z["kind"] == "support"]
    resistances = [z for z in zones if z["kind"] == "resistance"]
    pp = pivots["classic"]["PP"]
    options_block = None
    if chain.get("available"):
        step = chain.get("strike_step") or 50
        near = [x for x in chain["strikes"] if abs(x["strike"] - chain["atm_strike"]) <= 12 * step + 1e-6]
        smile = []
        for x in [x for x in chain["strikes"] if abs(x["strike"] - chain["atm_strike"]) <= 15 * step + 1e-6]:
            civ, piv = finite((x.get("ce") or {}).get("iv"), 0.0), finite((x.get("pe") or {}).get("iv"), 0.0)
            smile.append({"strike": x["strike"], "ce_iv": civ if civ > 0.5 else None, "pe_iv": piv if piv > 0.5 else None})
        options_block = {k: chain.get(k) for k in ("expiry", "expiries", "days_to_expiry", "pcr", "pcr_volume", "pcr_chg_oi",
                                                   "total_ce_oi", "total_pe_oi", "ce_oi_change", "pe_oi_change", "max_pain",
                                                   "atm_strike", "atm_ce_ltp", "atm_pe_ltp", "atm_iv", "straddle", "expected_move",
                                                   "forward", "implied_carry_pct", "walls", "buildup", "gex", "source", "timestamp",
                                                   "provider", "is_cached", "collected_at", "lot_size")}
        options_block["oi_profile"] = [{"strike": x["strike"], "ce_oi": finite((x.get("ce") or {}).get("oi"), 0.0),
                                        "pe_oi": finite((x.get("pe") or {}).get("oi"), 0.0),
                                        "ce_chg": finite((x.get("ce") or {}).get("oi_chg"), 0.0),
                                        "pe_chg": finite((x.get("pe") or {}).get("oi_chg"), 0.0)} for x in near]
        options_block["smile"] = smile
        options_block["greeks"] = _greeks_table(chain, chain["spot"], r, chain.get("dividend_yield", q_div))
    # Optional, non-blocking IV regime, 25d skew, and fixed-fractional sizing
    iv_regime = None
    try:
        iv_regime = risk_and_iv.vix_iv_regime(vix, vix_daily)
        if options_block and options_block.get("greeks"):
            iv_regime["skew_25d"] = risk_and_iv.option_skew_25d(options_block["greeks"])
    except Exception as exc:
        log.debug("optional iv_regime skipped: %s", exc)
    try:
        m4 = (four["steps"][3].get("metrics") or {})
        prem4 = finite(m4.get("premium"), None)
        delta4 = finite(m4.get("atm_delta"), 0.5) or 0.5
        risk_pts4 = finite(((m4.get("intraday") or {}).get("risk_pts")), 0.0) or 0.0
        if prem4 and prem4 > 0 and risk_pts4 > 0:
            est_stop_prem = max(0.05, prem4 - risk_pts4 * delta4)
            m4["risk_sizing"] = risk_and_iv.position_sizing(
                capital=float(settings.get("paper_starting_capital", 500000.0)),
                risk_pct=float(settings.get("risk_per_trade_pct", 1.0)),
                entry_premium=prem4,
                stop_premium=est_stop_prem,
                lot_size=lot,
                daily_max_loss_pct=float(settings.get("daily_max_loss_pct", 2.0)),
                max_lots_cap=int(settings.get("max_order_lots", 200)),
            )
    except Exception as exc:
        log.debug("optional risk_sizing skipped: %s", exc)

    return {
        "symbol": symbol, "name": constants.SYMBOLS[symbol]["name"], "computed_at": now.isoformat(), "ltp": ltp,
        "quote": quote, "trade_session": trade_session.isoformat(), "prev_session": prev,
        "levels": {"pivots": {"daily": pivots, "weekly": weekly, "monthly": monthly, "weekly_range": wk, "monthly_range": mo},
                   "profile_session": {k: prof_s.get(k) for k in ("poc", "vah", "val", "kind")}, "profile_session_bins": prof_s.get("bins", [])[::2],
                   "profile_5d": {k: prof_5.get(k) for k in ("poc", "vah", "val", "kind")},
                   "kde_daily": kde_d, "kde_intraday": kde_i, "zones": zones,
                   "nearest_support": max(supports, key=lambda z: z["mid"]) if supports else None,
                   "nearest_resistance": min(resistances, key=lambda z: z["mid"]) if resistances else None},
        "volatility": {"atr14_daily": atr_d, "atr14_5m": atr5, "atr_pct_daily": safe_div(atr_d, ltp, 0.0) * 100,
                       "realized_pct": rv_pct, "garch": garch, "garch_range_pts": garch_range, "vix": vix_block,
                       "sigma_used_pct": sigma * 100, "sigma_source": sigma_src, "iv_regime": iv_regime},
        "probabilities": {"horizon": horizon_label, "minutes": mins, "range_1sigma": [lo1, hi1],
                          "p_close_above_pp": prob.prob_above(ltp, pp, sigma, T),
                          "p_touch_r1": prob.touch_probability(ltp, pivots["classic"]["R1"], sigma, T),
                          "p_touch_s1": prob.touch_probability(ltp, pivots["classic"]["S1"], sigma, T)},
        "regime": {"label": regime_label, "hurst": hurst, "variance_ratio": vr, "efficiency_ratio": er,
                   "squeeze_on": squeeze_on, "squeeze_momentum": finite(sq["momentum"].iloc[-1], None) if sq is not None else None,
                   "adx": adx_v, "hmm": (pred["next_session"] or {}).get("hmm"), "kalman_daily": (pred["next_session"] or {}).get("kalman"),
                   "kalman_intraday": (pred["intraday_view"] or {}).get("kalman")},
        "options": options_block,
        "four_step": four,
        "algos": {k: pred[k] for k in ("items", "consensus", "weights_used", "weight_mode", "calibration", "intraday_view")},
        "next_session": pred["next_session"],
        "chart": build_chart(intraday, 3),
        "warnings": warnings,
        "rounded_ltp": rnd(ltp, 2),
    }

