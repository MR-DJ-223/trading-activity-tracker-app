from http import HTTPStatus

from flask import Blueprint, jsonify, request

from common import constants
from security.api_enhanced_logger import api_enhanced_logger, track_activity
from security.auth_required import current_user, permission_required, session_or_api_key_required
from service import (config_service, market_calendar, market_data_service, prediction_journal_service,
                     refresh_service, sentiment_service)
from util.request_util import int_arg
from util.time_util import now_ist

market_api = Blueprint("market_api", __name__)
ROOT = "/api/v1/market"


def _symbol(value: str) -> str:
    sym = (value or "").upper()
    if sym not in constants.TRADABLE_SYMBOLS:
        raise ValueError("symbol must be one of %s" % ", ".join(constants.TRADABLE_SYMBOLS))
    return sym


@market_api.route(ROOT + "/status", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def status():
    return jsonify({"session": market_calendar.session_status(now_ist()), "provider": config_service.get_provider(),
                    "last": market_data_service.last_latency(), "running_job": refresh_service.running_job(),
                    "holidays": market_calendar.holidays(), "holiday_source": market_calendar.holiday_source()}), HTTPStatus.OK


@market_api.route(ROOT + "/live", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def live():
    res = market_data_service.get_quotes(constants.QUOTE_SYMBOLS, fetched_by=current_user() or "api")
    out = dict(res)
    out["session"] = market_calendar.session_status(now_ist())
    out["running_job"] = refresh_service.running_job()
    return jsonify(out), HTTPStatus.OK


@market_api.route(ROOT + "/refresh", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_REFRESH)
@api_enhanced_logger
@track_activity("market.refresh")
def refresh():
    res = refresh_service.start_refresh(current_user() or "api")
    return jsonify(res), (HTTPStatus.OK if res.get("attached") else HTTPStatus.ACCEPTED)


@market_api.route(ROOT + "/jobs/<job_uuid>", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def job_progress(job_uuid: str):
    p = refresh_service.progress(job_uuid)
    if p is None:
        return jsonify({"message": "job not found"}), HTTPStatus.NOT_FOUND
    return jsonify(p), HTTPStatus.OK


@market_api.route(ROOT + "/overview", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def overview():
    ov = refresh_service.latest_overview()
    if ov is None:
        return jsonify({"empty": True, "running_job": refresh_service.running_job()}), HTTPStatus.OK
    return jsonify(dict(ov, empty=False, running_job=refresh_service.running_job())), HTTPStatus.OK


@market_api.route(ROOT + "/analysis/<symbol>", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def analysis(symbol: str):
    try:
        sym = _symbol(symbol)
    except ValueError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.BAD_REQUEST
    a = refresh_service.latest_analysis(sym)
    if a is None:
        return jsonify({"empty": True, "symbol": sym, "running_job": refresh_service.running_job()}), HTTPStatus.OK
    return jsonify(dict(a, empty=False)), HTTPStatus.OK


@market_api.route(ROOT + "/opening", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def opening():
    syms = config_service.get("analysis_symbols")
    items = {s: refresh_service.latest_opening(s) for s in syms}
    ov = refresh_service.latest_overview() or {}
    return jsonify({"items": items, "track_record": {s: prediction_journal_service.track_record(s, 40) for s in syms},
                    "sentiment": ov.get("sentiment"), "generated_at": ov.get("generated_at"),
                    "empty": not any(items.values())}), HTTPStatus.OK


@market_api.route(ROOT + "/sentiment", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def sentiment():
    return jsonify(sentiment_service.latest()), HTTPStatus.OK


@market_api.route(ROOT + "/chain/<symbol>", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def chain(symbol: str):
    try:
        sym = _symbol(symbol)
    except ValueError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.BAD_REQUEST
    q = market_data_service.get_quote(sym) or {}
    c = market_data_service.get_option_chain(sym, request.args.get("expiry") or None, spot_hint=q.get("ltp"),
                                             dividend_yield=(q.get("dy") or 1.2) / 100.0, fetched_by=current_user() or "api")
    keep = int_arg(request.args.get("width"), 15, 1, 50)
    if c.get("available"):
        step = c.get("strike_step") or 50
        c = dict(c, strikes=[x for x in c["strikes"] if abs(x["strike"] - c["atm_strike"]) <= keep * step + 1e-6])
        c.pop("gex", None)
    return jsonify(c), HTTPStatus.OK
