from http import HTTPStatus

from flask import Blueprint, jsonify, request

from common import constants
from security.api_enhanced_logger import api_enhanced_logger, track_activity
from security.auth_required import current_user, permission_required, session_or_api_key_required
from service import config_service, market_data_service

config_api = Blueprint("config_api", __name__)
ROOT = "/api/v1/config"


@config_api.route(ROOT, methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_VIEW)
@api_enhanced_logger
def get_config():
    out = config_service.settings_schema_for_ui()
    out["dhan"] = config_service.dhan_status()
    out["upstox"] = config_service.upstox_status()
    out["angelone"] = config_service.angelone_status()
    out["provider_labels"] = constants.PROVIDER_LABELS
    out["symbols"] = {s: {"name": v["name"], "dhan_id": v.get("dhan_id"), "strike_step": v.get("strike_step")}
                      for s, v in constants.SYMBOLS.items()}
    return jsonify(out), HTTPStatus.OK


@config_api.route(ROOT, methods=["PUT"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.update", extract_target=lambda k, b: ",".join(sorted((b.get("settings") or {}).keys()))[:200])
def update_config():
    b = request.get_json(silent=True) or {}
    try:
        values = config_service.update_settings(b.get("settings") or {}, current_user() or "api")
        market_data_service.clear_cache()
        return jsonify({"values": values}), HTTPStatus.OK
    except ValueError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.BAD_REQUEST


@config_api.route(ROOT + "/provider", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_MARKET_VIEW)
@api_enhanced_logger
def provider_status():
    return jsonify({"provider": config_service.get_provider(), "labels": constants.PROVIDER_LABELS,
                    "dhan": config_service.dhan_status(), "upstox": config_service.upstox_status(),
                    "angelone": config_service.angelone_status(), "last": market_data_service.last_latency()}), HTTPStatus.OK


@config_api.route(ROOT + "/provider", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.provider", extract_target=lambda k, b: b.get("provider"))
def set_provider():
    b = request.get_json(silent=True) or {}
    try:
        res = config_service.set_provider(b.get("provider"), current_user() or "api")
    except ValueError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.BAD_REQUEST
    market_data_service.clear_cache()
    try:
        q = market_data_service.get_quotes(force=True, fetched_by=current_user() or "api")
        res["quotes"] = q["quotes"]
        res["latency_ms"] = q.get("latency_ms")
        res["active_source"] = q.get("provider")
        res["fallback_used"] = q.get("fallback_used")
        res["fallback_reason"] = q.get("fallback_reason")
    except Exception as exc:
        res["quote_error"] = str(exc)[:200]
    return jsonify(res), HTTPStatus.OK


@config_api.route(ROOT + "/dhan", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.dhan_credentials")
def save_dhan():
    b = request.get_json(silent=True) or {}
    try:
        status = config_service.save_dhan_credentials(b.get("client_id"), b.get("access_token"), current_user() or "api")
        market_data_service.clear_cache()
        return jsonify(status), HTTPStatus.OK
    except PermissionError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.FORBIDDEN
    except ValueError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.BAD_REQUEST


@config_api.route(ROOT + "/dhan", methods=["DELETE"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.dhan_clear")
def clear_dhan():
    try:
        status = config_service.clear_dhan_credentials(current_user() or "api")
        market_data_service.clear_cache()
        return jsonify(status), HTTPStatus.OK
    except PermissionError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.FORBIDDEN


@config_api.route(ROOT + "/dhan/test", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.dhan_test")
def test_dhan():
    b = request.get_json(silent=True) or {}
    return jsonify(config_service.test_dhan_connection(b.get("client_id") or None, b.get("access_token") or None)), HTTPStatus.OK


@config_api.route(ROOT + "/health", methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_VIEW)
@api_enhanced_logger
def sources_health():
    return jsonify(market_data_service.provider_health()), HTTPStatus.OK


@config_api.route(ROOT + "/upstox", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.upstox_credentials")
def save_upstox():
    b = request.get_json(silent=True) or {}
    try:
        status = config_service.save_upstox_credentials(b.get("access_token"), current_user() or "api")
        market_data_service.clear_cache()
        return jsonify(status), HTTPStatus.OK
    except PermissionError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.FORBIDDEN
    except ValueError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.BAD_REQUEST


@config_api.route(ROOT + "/upstox", methods=["DELETE"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.upstox_clear")
def clear_upstox():
    try:
        status = config_service.clear_upstox_credentials(current_user() or "api")
        market_data_service.clear_cache()
        return jsonify(status), HTTPStatus.OK
    except PermissionError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.FORBIDDEN


@config_api.route(ROOT + "/upstox/test", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.upstox_test")
def test_upstox():
    b = request.get_json(silent=True) or {}
    return jsonify(config_service.test_upstox_connection(b.get("access_token") or None)), HTTPStatus.OK


@config_api.route(ROOT + "/angelone", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.angelone_credentials")
def save_angelone():
    b = request.get_json(silent=True) or {}
    try:
        status = config_service.save_angelone_credentials(
            b.get("api_key"), b.get("client_code"), b.get("pin"), b.get("totp_secret"), current_user() or "api")
        market_data_service.clear_cache()
        return jsonify(status), HTTPStatus.OK
    except PermissionError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.FORBIDDEN
    except ValueError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.BAD_REQUEST


@config_api.route(ROOT + "/angelone", methods=["DELETE"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.angelone_clear")
def clear_angelone():
    try:
        status = config_service.clear_angelone_credentials(current_user() or "api")
        market_data_service.clear_cache()
        return jsonify(status), HTTPStatus.OK
    except PermissionError as exc:
        return jsonify({"message": str(exc)}), HTTPStatus.FORBIDDEN


@config_api.route(ROOT + "/angelone/test", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_CONFIG_MANAGE)
@api_enhanced_logger
@track_activity("config.angelone_test")
def test_angelone():
    b = request.get_json(silent=True) or {}
    return jsonify(config_service.test_angelone_connection(
        b.get("api_key") or None, b.get("client_code") or None,
        b.get("pin") or None, b.get("totp_secret") or None)), HTTPStatus.OK
