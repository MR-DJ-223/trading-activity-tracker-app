from http import HTTPStatus

from flask import Blueprint, jsonify, request

from common import constants
from data import dao
from security.api_enhanced_logger import api_enhanced_logger, track_activity
from security.auth_required import current_user, permission_required, session_or_api_key_required
from service import market_data_service, paper_trading_service as pts
from util.request_util import float_arg, int_arg

paper_api = Blueprint("paper_api", __name__)
ROOT = "/api/v1/paper"


def _user() -> str:
    return current_user() or "api"


def _err(exc: Exception):
    code = HTTPStatus.NOT_FOUND if isinstance(exc, LookupError) else HTTPStatus.BAD_REQUEST
    return jsonify({"message": str(exc)}), code


@paper_api.route(ROOT + "/portfolio", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def portfolio():
    return jsonify(pts.portfolio(_user(), mark=request.args.get("mark", "1") != "0")), HTTPStatus.OK


@paper_api.route(ROOT + "/performance", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def performance():
    return jsonify(pts.performance(_user())), HTTPStatus.OK


@paper_api.route(ROOT + "/orders", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def orders():
    acct = pts.account(_user())
    statuses = [s for s in (request.args.get("status") or "").upper().split(",") if s] or None
    return jsonify(dao.list_paper_orders(acct["id"], statuses, int_arg(request.args.get("offset"), 0, 0, 10 ** 7),
                                         int_arg(request.args.get("limit"), 100, 1, 500))), HTTPStatus.OK


@paper_api.route(ROOT + "/orders", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_PAPER_TRADE)
@api_enhanced_logger
@track_activity("paper.order", extract_target=lambda k, b: "%s %s %s %s%s x%s" % (b.get("side"), b.get("symbol"), b.get("expiry"),
                                                                                 b.get("strike") or "", b.get("option_type") or "", b.get("lots")))
def place_order():
    try:
        return jsonify(pts.place_order(_user(), request.get_json(silent=True) or {})), HTTPStatus.CREATED
    except (ValueError, LookupError) as exc:
        return _err(exc)


@paper_api.route(ROOT + "/orders/<int:order_id>", methods=["PATCH"])
@session_or_api_key_required
@permission_required(constants.PERM_PAPER_TRADE)
@api_enhanced_logger
@track_activity("paper.order_modify", extract_target=lambda k, b: k.get("order_id"))
def modify_order(order_id: int):
    try:
        return jsonify(pts.modify_order(_user(), order_id, request.get_json(silent=True) or {})), HTTPStatus.OK
    except (ValueError, LookupError) as exc:
        return _err(exc)


@paper_api.route(ROOT + "/orders/<int:order_id>", methods=["DELETE"])
@session_or_api_key_required
@permission_required(constants.PERM_PAPER_TRADE)
@api_enhanced_logger
@track_activity("paper.order_cancel", extract_target=lambda k, b: k.get("order_id"))
def cancel_order(order_id: int):
    try:
        return jsonify(pts.cancel_order(_user(), order_id)), HTTPStatus.OK
    except (ValueError, LookupError) as exc:
        return _err(exc)


@paper_api.route(ROOT + "/positions/<int:position_id>/close", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_PAPER_TRADE)
@api_enhanced_logger
@track_activity("paper.position_close", extract_target=lambda k, b: k.get("position_id"))
def close_position(position_id: int):
    b = request.get_json(silent=True) or {}
    try:
        return jsonify(pts.close_position(_user(), position_id, b.get("price_mode") or "live", float_arg(b.get("manual_price")))), HTTPStatus.OK
    except (ValueError, LookupError) as exc:
        return _err(exc)


@paper_api.route(ROOT + "/trades", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def trades():
    acct = pts.account(_user())
    return jsonify(dao.list_paper_trades(acct["id"], int_arg(request.args.get("offset"), 0, 0, 10 ** 7),
                                         int_arg(request.args.get("limit"), 200, 1, 1000))), HTTPStatus.OK


@paper_api.route(ROOT + "/positions", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def closed_positions():
    acct = pts.account(_user())
    return jsonify({"items": dao.list_paper_positions(acct["id"], (request.args.get("status") or "CLOSED").upper(), 300)}), HTTPStatus.OK


@paper_api.route(ROOT + "/charges", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def charges():
    try:
        return jsonify(pts.charges_preview(request.get_json(silent=True) or {})), HTTPStatus.OK
    except ValueError as exc:
        return _err(exc)


@paper_api.route(ROOT + "/quote", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def contract_quote():
    a = request.args
    sym = (a.get("symbol") or "").upper()
    if sym not in constants.TRADABLE_SYMBOLS:
        return jsonify({"message": "unknown symbol"}), HTTPStatus.BAD_REQUEST
    return jsonify(market_data_service.get_contract_quote(sym, a.get("expiry"), float_arg(a.get("strike")), a.get("option_type"),
                                                          (a.get("segment") or constants.SEGMENT_OPTIONS).upper())), HTTPStatus.OK


@paper_api.route(ROOT + "/reset", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_PAPER_MANAGE)
@api_enhanced_logger
@track_activity("paper.reset")
def reset():
    b = request.get_json(silent=True) or {}
    if b.get("confirm") != "RESET":
        return jsonify({"message": "Type RESET to confirm"}), HTTPStatus.BAD_REQUEST
    try:
        return jsonify(pts.reset_account(_user(), float_arg(b.get("starting_capital")))), HTTPStatus.OK
    except ValueError as exc:
        return _err(exc)


@paper_api.route(ROOT + "/sizing", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def sizing_preview():
    from service import config_service
    from service.quant import risk_and_iv
    b = request.get_json(silent=True) or {}
    sym = str(b.get("symbol") or "NIFTY").upper()
    if sym not in constants.TRADABLE_SYMBOLS:
        return jsonify({"message": "unknown symbol"}), HTTPStatus.BAD_REQUEST
    acct = pts.account(_user())
    capital = float_arg(b.get("capital")) or float(acct["cash"])
    risk_pct = float_arg(b.get("risk_pct")) or float(config_service.get("risk_per_trade_pct"))
    daily_max = float_arg(b.get("daily_max_loss_pct")) or float(config_service.get("daily_max_loss_pct"))
    res = risk_and_iv.position_sizing(
        capital=capital,
        risk_pct=risk_pct,
        entry_premium=float_arg(b.get("entry_premium")) or 0.0,
        stop_premium=float_arg(b.get("stop_premium")) or 0.0,
        lot_size=config_service.lot_size(sym),
        daily_pnl=float_arg(b.get("daily_pnl")) or 0.0,
        daily_max_loss_pct=daily_max,
        max_lots_cap=int(config_service.get("max_order_lots")),
    )
    return jsonify(res), HTTPStatus.OK
