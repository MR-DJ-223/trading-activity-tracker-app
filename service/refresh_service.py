"""User-triggered refresh: fetch everything, run the quant engine, persist results.

Single-flight: rapid clicks attach to the running job instead of starting another. The work runs in
a background thread with bounded parallelism; the HTTP request only starts/polls it. A partial
failure never deletes previous results (scoped writes)."""
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional

from common import constants
from data import dao
from service import (config_service, market_calendar, market_data_service, opening_bias_service,
                     prediction_journal_service, quant_engine, sentiment_service)
from util.time_util import iso_utc, now_ist, utcnow

log = logging.getLogger("app")

STEPS = ["Calendar & institutional data", "Live quotes", "Price history", "Option chains", "Quant analysis",
         "Opening-gap model", "Prediction journal", "Saving results"]

_lock = threading.Lock()
_running: Dict[str, str] = {}
_progress: Dict[str, Dict[str, Any]] = {}
_latest: Dict[str, Any] = {"analysis": {}, "opening": {}, "overview": None}
_MAX_PARALLEL = 4


def start_refresh(triggered_by: str, key: str = "full") -> dict:
    with _lock:
        if _running.get(key):
            return {"job_uuid": _running[key], "status": constants.JOB_STATUS_RUNNING, "attached": True}
        job_uuid = str(uuid.uuid4())
        _running[key] = job_uuid
        _progress[job_uuid] = {"job_uuid": job_uuid, "status": constants.JOB_STATUS_RUNNING, "pct": 0, "step": STEPS[0],
                               "step_index": 0, "steps": STEPS, "messages": [], "started_at": iso_utc(utcnow()),
                               "triggered_by": triggered_by}
    dao.create_job(job_uuid, constants.JOB_REFRESH_FULL, triggered_by, {"key": key})
    threading.Thread(target=_worker, args=(job_uuid, key, triggered_by), daemon=True, name="qp-refresh-%s" % job_uuid[:8]).start()
    return {"job_uuid": job_uuid, "status": constants.JOB_STATUS_RUNNING, "attached": False}


def running_job() -> Optional[str]:
    with _lock:
        return _running.get("full")


def progress(job_uuid: str) -> Optional[dict]:
    with _lock:
        p = _progress.get(job_uuid)
        if p:
            return dict(p, messages=list(p["messages"][-12:]))
    job = dao.get_job(job_uuid)
    if not job:
        return None
    return {"job_uuid": job_uuid, "status": job["status"], "pct": 100 if job["status"] != "RUNNING" else 0,
            "step": "", "steps": STEPS, "messages": [], "summary": job["result_summary"]}


def _set(job_uuid: str, idx: int, msg: Optional[str] = None) -> None:
    with _lock:
        p = _progress.get(job_uuid)
        if p is None:
            return
        p["step_index"] = idx
        p["step"] = STEPS[min(idx, len(STEPS) - 1)]
        p["pct"] = int(100 * idx / len(STEPS))
        if msg:
            p["messages"].append(msg)


def _note(job_uuid: str, msg: str) -> None:
    with _lock:
        p = _progress.get(job_uuid)
        if p is not None:
            p["messages"].append(msg)


def _fetch_symbol(sym: str, quote: Optional[dict], triggered_by: str) -> dict:
    out: Dict[str, Any] = {"symbol": sym, "meta": {}, "errors": []}
    try:
        out["intraday"], out["meta"]["intraday"] = market_data_service.get_intraday(sym, "5m", "5d", force=True)
    except Exception as exc:
        out["errors"].append("intraday: %s" % exc)
    try:
        out["intraday_long"], out["meta"]["intraday_60d"] = market_data_service.get_intraday(sym, "5m", "60d")
    except Exception as exc:
        out["errors"].append("60-day intraday: %s" % exc)
    try:
        out["daily"], out["meta"]["daily"] = market_data_service.get_daily(sym, force=True, quote=quote)
    except Exception as exc:
        out["errors"].append("daily: %s" % exc)
    return out


def _worker(job_uuid: str, key: str, triggered_by: str) -> None:
    started = time.perf_counter()
    errors: Dict[str, str] = {}
    summary: Dict[str, Any] = {}
    try:
        settings = config_service.get_settings(force=True)
        symbols = list(settings["analysis_symbols"])
        _set(job_uuid, 0, "Fetching GIFT Nifty, FII/DII, participant OI, global cues")
        sent = sentiment_service.refresh_all(force=True, fetched_by=triggered_by)
        for k, v in (sent.get("errors") or {}).items():
            errors["sentiment.%s" % k] = v

        _set(job_uuid, 1, "Quotes via %s" % config_service.get_provider())
        qres = market_data_service.get_quotes(constants.QUOTE_SYMBOLS, force=True, fetched_by=triggered_by)
        quotes = qres["quotes"]
        vix_q = quotes.get(constants.VIX_SYMBOL)
        vix = (vix_q or {}).get("ltp")
        summary["provider"] = qres.get("provider")
        summary["fallback_used"] = qres.get("fallback_used")

        _set(job_uuid, 2, "Candles for %s + India VIX + 5y global history" % ", ".join(symbols))
        data: Dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=_MAX_PARALLEL, thread_name_prefix="qp-hist") as pool:
            futs = {sym: pool.submit(_fetch_symbol, sym, quotes.get(sym), triggered_by) for sym in symbols}
            fut_vix = pool.submit(market_data_service.get_daily, constants.VIX_SYMBOL, False, vix_q)
            fut_glob = pool.submit(sentiment_service.global_history, "5y")
            for sym, f in futs.items():
                data[sym] = f.result()
                for e in data[sym]["errors"]:
                    errors["%s.%s" % (sym, e.split(":")[0])] = e
            try:
                vix_daily = fut_vix.result()[0]
            except Exception as exc:
                vix_daily = None
                errors["vix_daily"] = str(exc)
            try:
                global_hist = fut_glob.result()
            except Exception as exc:
                global_hist = {}
                errors["global_history"] = str(exc)
        nifty_daily = (data.get("NIFTY") or {}).get("daily")
        if nifty_daily is None and "NIFTY" not in symbols:
            try:
                nifty_daily = market_data_service.get_daily("NIFTY", quote=quotes.get("NIFTY"))[0]
            except Exception as exc:
                errors["nifty_daily"] = str(exc)

        _set(job_uuid, 3, "Option chains (weekly + GIFT expiry)")
        gift = sent.get("gift") or {}
        chains: Dict[str, dict] = {}
        for sym in symbols:
            q = quotes.get(sym) or {}
            dy = (q.get("dy") or 1.2) / 100.0
            chains[sym] = market_data_service.get_option_chain(sym, None, force=True, spot_hint=q.get("ltp"), dividend_yield=dy,
                                                               fetched_by=triggered_by)
            if not chains[sym].get("available"):
                _note(job_uuid, "%s chain: %s" % (sym, chains[sym].get("note")))
        monthly = None
        if gift.get("expiry"):
            nq = quotes.get("NIFTY") or {}
            monthly = market_data_service.get_option_chain("NIFTY", gift["expiry"], force=False, spot_hint=nq.get("ltp"),
                                                           dividend_yield=(nq.get("dy") or 1.2) / 100.0, fetched_by=triggered_by)

        _set(job_uuid, 4, "Pivots, profiles, KDE, options analytics, GARCH, HMM, 7 algos")
        analyses: Dict[str, dict] = {}
        for sym in symbols:
            d = data.get(sym) or {}
            if d.get("daily") is None or d.get("intraday") is None or not quotes.get(sym):
                errors["%s.analysis" % sym] = "missing inputs: %s" % "; ".join(d.get("errors") or ["no quote"])
                continue
            try:
                meta = dict(d.get("meta") or {}, quotes={"is_cached": qres.get("is_cached"), "error": qres.get("error"),
                                                          "fallback_used": qres.get("fallback_used"), "provider": qres.get("provider"),
                                                          "fallback_reason": qres.get("fallback_reason")})
                payload = quant_engine.full_analysis(sym, quotes[sym], d["intraday"], d.get("intraday_long"), d["daily"],
                                                     chains[sym], vix, vix_daily, settings, config_service.lot_size(sym), meta)
                payload["data_meta"] = meta
                payload["provider"] = qres.get("provider")
                analyses[sym] = payload
                _note(job_uuid, "%s analysed" % sym)
            except Exception as exc:
                log.exception("analysis failed for %s", sym)
                errors["%s.analysis" % sym] = str(exc)[:300]

        _set(job_uuid, 5, "Global-cue regression + GIFT fusion")
        openings: Dict[str, dict] = {}
        for sym in symbols:
            d = data.get(sym) or {}
            if d.get("daily") is None:
                continue
            try:
                openings[sym] = opening_bias_service.compute(sym, d["daily"], global_hist, gift, monthly, chains.get(sym),
                                                             quotes.get(sym) or {}, vix_q, sent, settings, nifty_daily)
            except Exception as exc:
                log.exception("opening model failed for %s", sym)
                errors["%s.opening" % sym] = str(exc)[:300]

        _set(job_uuid, 6, "Recording forecasts and grading past ones")
        try:
            summary["journal_recorded"] = prediction_journal_service.record_opening(openings)
            summary["journal_resolved"] = prediction_journal_service.resolve({s: (data.get(s) or {}).get("daily") for s in symbols}, quotes)
        except Exception as exc:
            errors["journal"] = str(exc)[:300]

        _set(job_uuid, 7, "Persisting")
        provider = qres.get("provider") or "free"
        for sym, payload in analyses.items():
            dao.save_analysis(sym, "full", payload, provider, job_uuid)
        for sym, payload in openings.items():
            dao.save_analysis(sym, "opening", payload, provider, job_uuid)
        overview = build_overview(qres, analyses, openings, sent)
        dao.save_analysis("MARKET", "overview", overview, provider, job_uuid)
        with _lock:
            _latest["analysis"].update(analyses)
            _latest["opening"].update(openings)
            _latest["overview"] = overview
        summary.update(symbols=list(analyses.keys()), seconds=round(time.perf_counter() - started, 1), errors=errors)
        status = constants.JOB_STATUS_SUCCESS if not errors else (constants.JOB_STATUS_PARTIAL if analyses else constants.JOB_STATUS_FAILED)
        dao.update_job(job_uuid, status, summary)
        with _lock:
            p = _progress.get(job_uuid)
            if p:
                p.update(status=status, pct=100, step="Done", summary=summary, finished_at=iso_utc(utcnow()))
        log.info("refresh %s %s in %.1fs (%d symbols, %d issues)", job_uuid[:8], status, summary["seconds"], len(analyses), len(errors))
    except Exception as exc:
        log.exception("refresh %s failed", job_uuid)
        summary.update(error=str(exc)[:500], errors=errors)
        dao.update_job(job_uuid, constants.JOB_STATUS_FAILED, summary)
        with _lock:
            p = _progress.get(job_uuid)
            if p:
                p.update(status=constants.JOB_STATUS_FAILED, pct=100, step="Failed", summary=summary, error=str(exc)[:300])
    finally:
        with _lock:
            _running.pop(key, None)
            for old in [k for k, v in _progress.items() if v.get("status") != constants.JOB_STATUS_RUNNING][:-20]:
                _progress.pop(old, None)


def _zone_brief(z: Optional[dict]) -> Optional[dict]:
    if not z:
        return None
    return {k: z.get(k) for k in ("low", "high", "mid", "strength", "kind", "touch_prob", "distance_pts", "distance_pct", "sources")}


def build_overview(qres: dict, analyses: Dict[str, dict], openings: Dict[str, dict], sent: dict) -> dict:
    cards = {}
    for sym, a in analyses.items():
        o = openings.get(sym) or {}
        zones = (a.get("levels") or {}).get("zones") or []
        cons = (a.get("algos") or {}).get("consensus") or {}
        candles = (a.get("chart") or {}).get("candles") or []
        last_day = None
        spark = []
        for row in reversed(candles):
            day = int(row[0] + 19800) // 86400
            if last_day is None:
                last_day = day
            if day != last_day:
                break
            spark.append(row[4])
        spark.reverse()
        step = max(1, len(spark) // 80)
        cards[sym] = {
            "spark": spark[::step],
            "algo_signals": [i.get("signal") for i in ((a.get("algos") or {}).get("items") or [])],
            "symbol": sym, "name": a["name"], "ltp": a["ltp"], "trade_session": a["trade_session"],
            "consensus": {k: cons.get(k) for k in ("verdict", "scaled_score", "confidence", "bulls", "bears", "neutral")},
            "measured": (a.get("algos") or {}).get("intraday_view", {}).get("p_up_measured"),
            "four_step": {k: (a.get("four_step") or {}).get(k) for k in ("verdict", "score", "tone")},
            "regime": (a.get("regime") or {}).get("label"),
            "next_session": ((a.get("next_session") or {}).get("ensemble") or {}),
            "support": _zone_brief((a.get("levels") or {}).get("nearest_support")),
            "resistance": _zone_brief((a.get("levels") or {}).get("nearest_resistance")),
            "zones": [_zone_brief(z) for z in zones],
            "pivots": ((a.get("levels") or {}).get("pivots") or {}).get("daily", {}).get("classic"),
            "cpr": ((a.get("levels") or {}).get("pivots") or {}).get("daily", {}).get("cpr"),
            "pcr": (a.get("options") or {}).get("pcr") if a.get("options") else None,
            "max_pain": (a.get("options") or {}).get("max_pain") if a.get("options") else None,
            "atm_iv": (a.get("options") or {}).get("atm_iv") if a.get("options") else None,
            "expected_move": (a.get("options") or {}).get("expected_move") if a.get("options") else None,
            "range_1sigma": (a.get("probabilities") or {}).get("range_1sigma"),
            "opening": {k: o.get(k) for k in ("available", "target_session", "label", "overall_score", "direction", "provisional",
                                              "status_note", "reason")} if o else None,
            "opening_combined": o.get("combined") if o else None,
            "warnings": (a.get("warnings") or [])[:6],
        }
    return {"generated_at": iso_utc(utcnow()), "provider": qres.get("provider"), "fallback_used": qres.get("fallback_used"),
            "quotes": qres.get("quotes"), "cards": cards, "sentiment": {k: sent.get(k) for k in ("global", "gift", "fii_dii", "participant")},
            "session": market_calendar.session_status(now_ist())}


def latest_overview() -> Optional[dict]:
    with _lock:
        if _latest["overview"] is not None:
            return _latest["overview"]
    row = dao.latest_analysis("MARKET", "overview")
    if row:
        with _lock:
            _latest["overview"] = row["payload"]
        return row["payload"]
    return None


def latest_analysis(symbol: str) -> Optional[dict]:
    with _lock:
        a = _latest["analysis"].get(symbol)
        if a is not None:
            return a
    row = dao.latest_analysis(symbol, "full")
    if row:
        with _lock:
            _latest["analysis"][symbol] = row["payload"]
        return row["payload"]
    return None


def latest_opening(symbol: str) -> Optional[dict]:
    with _lock:
        o = _latest["opening"].get(symbol)
        if o is not None:
            return o
    row = dao.latest_analysis(symbol, "opening")
    if row:
        with _lock:
            _latest["opening"][symbol] = row["payload"]
        return row["payload"]
    return None
