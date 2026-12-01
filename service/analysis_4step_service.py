"""4-step quantitative pre-trade pipeline: (1) pivots & structural position, (2) option-chain PCR /
OI sentiment, (3) volatility regime & trend strength, (4) strike, stop, target and exact breakeven."""
from typing import Dict, Optional

import pandas as pd

from common import constants
from service import paper_trading_service
from service.quant import indicators as ind
from service.quant import options_math as om
from service.quant.core import MIN_CANDLES, WARMUP_RATIONALE, finite, safe_div


def step1_pivots(ltp: float, prev: Dict[str, float], pivots: dict) -> dict:
    pp = pivots["classic"]["PP"]
    h3, l3 = pivots["camarilla"]["H3"], pivots["camarilla"]["L3"]
    cpr = pivots["cpr"]
    if ltp > pp and ltp > h3:
        verdict, why = "BULLISH", "LTP above PP and Camarilla H3 - buyers in control"
    elif ltp < pp and ltp < l3:
        verdict, why = "BEARISH", "LTP below PP and Camarilla L3 - sellers in control"
    else:
        verdict, why = "NEUTRAL", "LTP between Camarilla L3 and H3 - range-bound"
    cpr_note = "narrow CPR (%.2f%%) - trending day likely" % cpr["width_pct"] if cpr["width_pct"] < 0.25 else \
        ("wide CPR (%.2f%%) - sideways day likely" % cpr["width_pct"] if cpr["width_pct"] > 0.6 else "normal CPR width (%.2f%%)" % cpr["width_pct"])
    return {"step": 1, "title": "Pivot & Structural Position", "verdict": verdict, "rationale": why + "; " + cpr_note,
            "metrics": {"PP": pp, "R1": pivots["classic"]["R1"], "S1": pivots["classic"]["S1"], "H3": h3, "L3": l3,
                        "H4": pivots["camarilla"]["H4"], "L4": pivots["camarilla"]["L4"], "TC": cpr["tc"], "BC": cpr["bc"],
                        "prev_high": prev["high"], "prev_low": prev["low"], "prev_close": prev["close"], "ltp": ltp}}


def step2_options(chain: dict, intraday: pd.DataFrame) -> dict:
    if chain.get("available"):
        pcr = chain.get("pcr") or 1.0
        if pcr >= 1.15:
            verdict, why = "BULLISH", "PCR(OI) %.2f >= 1.15 - put writers defending" % pcr
        elif pcr <= 0.85:
            verdict, why = "BEARISH", "PCR(OI) %.2f <= 0.85 - call writers capping" % pcr
        else:
            verdict, why = "NEUTRAL", "PCR(OI) %.2f in the neutral band" % pcr
        walls = chain.get("walls") or {}
        res = (walls.get("resistance") or [{}])[0].get("strike")
        sup = (walls.get("support") or [{}])[0].get("strike")
        return {"step": 2, "title": "Option Chain OI & PCR", "verdict": verdict, "rationale": why,
                "metrics": {"pcr_oi": pcr, "pcr_chg_oi": chain.get("pcr_chg_oi"), "pcr_volume": chain.get("pcr_volume"),
                            "max_pain": chain.get("max_pain"), "call_wall": res, "put_wall": sup,
                            "writers_bias": (chain.get("buildup") or {}).get("bias"), "expiry": chain.get("expiry"),
                            "source": chain.get("source")}, "proxy": False}
    if len(intraday) >= 20:
        vw = ind.session_vwap(intraday)
        c = float(intraday["close"].iloc[-1])
        v = finite(vw["vwap"].iloc[-1], c)
        mom = float(intraday["close"].iloc[-1] / intraday["close"].iloc[-20] - 1.0)
        if c > v and mom > 0:
            verdict = "BULLISH"
        elif c < v and mom < 0:
            verdict = "BEARISH"
        else:
            verdict = "NEUTRAL"
        why = "Option chain unavailable (price proxy used): close vs %s %.2f, 20-bar momentum %+.2f%%" % (vw["method"], v, mom * 100)
    else:
        verdict, why = "NEUTRAL", "Option chain unavailable and not enough candles for a proxy"
    return {"step": 2, "title": "Option Chain OI & PCR", "verdict": verdict, "rationale": why, "metrics": {"pcr_oi": 1.0}, "proxy": True}


def step3_volatility(intraday: pd.DataFrame, daily: Optional[pd.DataFrame], ltp: float, vix: Optional[float]) -> dict:
    if len(intraday) < MIN_CANDLES:
        return {"step": 3, "title": "Volatility Regime & Trend Strength", "verdict": "NEUTRAL", "rationale": WARMUP_RATIONALE,
                "metrics": {}, "choppy": False}
    a = ind.atr(intraday, 14)
    dx = ind.adx(intraday, 14)
    atr5 = finite(a.iloc[-1], 0.0)
    adx_v, pdi, mdi = finite(dx["adx"].iloc[-1], 0.0), finite(dx["pdi"].iloc[-1], 0.0), finite(dx["mdi"].iloc[-1], 0.0)
    atr_d = finite(ind.atr(daily, 14).iloc[-1], None) if daily is not None and len(daily) > 20 else None
    if vix is None:
        vix_regime = "unknown"
    elif vix < 12:
        vix_regime = "low (cheap premiums, small ranges)"
    elif vix < 18:
        vix_regime = "normal"
    elif vix < 25:
        vix_regime = "elevated (wider stops)"
    else:
        vix_regime = "high (event / panic risk)"
    choppy = adx_v < 18
    if adx_v >= 22 and pdi > mdi:
        verdict, why = "BULLISH", "ADX %.1f >= 22 with +DI > -DI - trending up" % adx_v
    elif adx_v >= 22 and mdi > pdi:
        verdict, why = "BEARISH", "ADX %.1f >= 22 with -DI > +DI - trending down" % adx_v
    elif choppy:
        verdict, why = "NEUTRAL", "ADX %.1f < 18 - choppy / avoid option buying" % adx_v
    else:
        verdict, why = "NEUTRAL", "ADX %.1f between 18 and 22 - trend not confirmed" % adx_v
    return {"step": 3, "title": "Volatility Regime & Trend Strength", "verdict": verdict, "rationale": why + "; India VIX " + vix_regime,
            "choppy": choppy, "metrics": {"atr14_5m": atr5, "atr_pct": safe_div(atr5, ltp, 0.0) * 100.0, "atr14_daily": atr_d,
                                          "adx": adx_v, "plus_di": pdi, "minus_di": mdi, "vix": vix, "vix_regime": vix_regime}}


def step4_plan(symbol: str, ltp: float, direction: int, chain: dict, atr5: float, atr_d: Optional[float],
               vix: Optional[float], lot: int, r: float) -> dict:
    step = constants.SYMBOLS[symbol]["strike_step"]
    atm = om.atm_strike(ltp, step)
    opt = "CE" if direction >= 0 else "PE"
    premium, prem_src = None, None
    if chain.get("available"):
        for row in chain["strikes"]:
            if abs(row["strike"] - atm) < 1e-6:
                premium = om.leg_price(row.get(opt.lower())) or None
                prem_src = "live chain"
                break
    if premium is None and vix and chain.get("expiry"):
        T = om.year_fraction_to_expiry(chain["expiry"])
        premium = float(om.bsm_price(ltp, atm, T, r, 0.012, vix / 100.0, opt))
        prem_src = "BSM estimate (VIX)"
    sgn = 1 if direction >= 0 else -1
    plan = {"atm_strike": atm, "option": opt, "premium": premium, "premium_source": prem_src, "lot_size": lot,
            "intraday": {"stop": ltp - sgn * 1.2 * atr5, "target": ltp + sgn * 2.4 * atr5, "risk_pts": 1.2 * atr5, "reward_pts": 2.4 * atr5},
            "swing": ({"stop": ltp - sgn * 1.2 * atr_d, "target": ltp + sgn * 2.4 * atr_d} if atr_d else None)}
    if premium and premium > 0:
        be = paper_trading_service.breakeven_exit(premium, lot, constants.SYMBOLS[symbol].get("fo_exchange", "NSE"))
        delta = 0.5
        if chain.get("available") and chain.get("atm_iv"):
            T = chain.get("t_years") or om.year_fraction_to_expiry(chain["expiry"])
            delta = abs(om.bsm_greeks(ltp, atm, T, r, chain.get("dividend_yield", 0.012), chain["atm_iv"] / 100.0, opt)["delta"]) or 0.5
        plan.update(breakeven_premium=be["breakeven"], breakeven_points=be["points"],
                    round_trip_charges=be["charges"]["total_charges"] if be["charges"] else None,
                    spot_move_to_breakeven=safe_div(be["points"], delta, 0.0), atm_delta=delta,
                    capital_per_lot=premium * lot)
    rationale = "%s %s @ %s; intraday stop %.1f / target %.1f (1:2 R:R on 5-min ATR %.1f)" % (
        atm, opt, ("%.2f" % premium) if premium else "n/a", plan["intraday"]["stop"], plan["intraday"]["target"], atr5)
    if plan.get("breakeven_points") is not None:
        rationale += "; costs need +%.2f premium points (~%.1f spot pts) to break even" % (plan["breakeven_points"], plan["spot_move_to_breakeven"])
    return {"step": 4, "title": "Strike, Stop-Loss, Target & Breakeven", "verdict": "PLAN", "rationale": rationale, "metrics": plan}


def run(symbol: str, ltp: float, prev: Dict[str, float], pivots: dict, chain: dict, intraday: pd.DataFrame,
        daily: Optional[pd.DataFrame], vix: Optional[float], lot: int, r: float) -> dict:
    s1 = step1_pivots(ltp, prev, pivots)
    s2 = step2_options(chain, intraday)
    s3 = step3_volatility(intraday, daily, ltp, vix)
    score = sum({"BULLISH": 1, "BEARISH": -1}.get(s["verdict"], 0) for s in (s1, s2, s3))
    atr5 = finite((s3.get("metrics") or {}).get("atr14_5m"), 0.0) or (ltp * 0.001)
    atr_d = (s3.get("metrics") or {}).get("atr14_daily")
    s4 = step4_plan(symbol, ltp, 1 if score >= 0 else -1, chain, atr5, atr_d, vix, lot, r)
    if s3.get("choppy"):
        verdict, tone = "AVOID - choppy market (ADX < 18): no option buying", "warn"
    elif score >= 2:
        verdict, tone = "READY - LONG bias (buy CE / avoid shorts)", "up"
    elif score <= -2:
        verdict, tone = "READY - SHORT bias (buy PE / avoid longs)", "down"
    else:
        verdict, tone = "WAIT - signals not aligned", "neutral"
    return {"steps": [s1, s2, s3, s4], "score": score, "verdict": verdict, "tone": tone}

