from http import HTTPStatus

from flask import Blueprint, jsonify, request

from common import constants
from security.api_enhanced_logger import api_enhanced_logger, track_activity
from security.auth_required import current_user, permission_required, session_or_api_key_required
from service import user_service

admin_users_api = Blueprint("admin_users_api", __name__)
ROOT = "/api/v1/admin/users"


def _err(exc: Exception):
    code = HTTPStatus.NOT_FOUND if isinstance(exc, LookupError) else HTTPStatus.BAD_REQUEST
    return jsonify({"message": str(exc)}), code


@admin_users_api.route(ROOT, methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_ADMIN_USERS)
@api_enhanced_logger
def list_users():
    return jsonify({"items": user_service.list_users(), "permissions": constants.ALL_PERMISSIONS,
                    "roles": constants.ROLES, "role_defaults": constants.DEFAULT_ROLE_PERMISSIONS}), HTTPStatus.OK


@admin_users_api.route(ROOT, methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_ADMIN_USERS)
@api_enhanced_logger
@track_activity("admin.user_create", extract_target=lambda k, b: b.get("username"))
def create_user():
    b = request.get_json(silent=True) or {}
    try:
        return jsonify(user_service.create_user(b.get("username"), b.get("password"), b.get("role", "viewer"),
                                                b.get("permissions"), current_user() or "api")), HTTPStatus.CREATED
    except (ValueError, LookupError) as exc:
        return _err(exc)


@admin_users_api.route(ROOT + "/<int:user_id>", methods=["PATCH"])
@session_or_api_key_required
@permission_required(constants.PERM_ADMIN_USERS)
@api_enhanced_logger
@track_activity("admin.user_update", extract_target=lambda k, b: k.get("user_id"))
def update_user(user_id: int):
    b = request.get_json(silent=True) or {}
    try:
        return jsonify(user_service.update_user(user_id, b.get("role"), b.get("is_active"), current_user() or "api")), HTTPStatus.OK
    except (ValueError, LookupError) as exc:
        return _err(exc)


@admin_users_api.route(ROOT + "/<int:user_id>/permissions", methods=["PUT"])
@session_or_api_key_required
@permission_required(constants.PERM_ADMIN_USERS)
@api_enhanced_logger
@track_activity("admin.user_permissions", extract_target=lambda k, b: k.get("user_id"))
def set_permissions(user_id: int):
    b = request.get_json(silent=True) or {}
    try:
        return jsonify({"permissions": user_service.set_permissions(user_id, b.get("permissions") or [], current_user() or "api")}), HTTPStatus.OK
    except (ValueError, LookupError) as exc:
        return _err(exc)


@admin_users_api.route(ROOT + "/<int:user_id>/password", methods=["POST"])
@session_or_api_key_required
@permission_required(constants.PERM_ADMIN_USERS)
@api_enhanced_logger
@track_activity("admin.user_password_reset", extract_target=lambda k, b: k.get("user_id"))
def reset_password(user_id: int):
    b = request.get_json(silent=True) or {}
    try:
        user_service.reset_password(user_id, b.get("password") or "", current_user() or "api")
        return jsonify({"message": "Password reset"}), HTTPStatus.OK
    except (ValueError, LookupError) as exc:
        return _err(exc)


@admin_users_api.route(ROOT + "/<int:user_id>", methods=["DELETE"])
@session_or_api_key_required
@permission_required(constants.PERM_ADMIN_USERS)
@api_enhanced_logger
@track_activity("admin.user_delete", extract_target=lambda k, b: k.get("user_id"))
def delete_user(user_id: int):
    try:
        user_service.delete_user(user_id, current_user() or "api")
        return jsonify({"message": "User deleted"}), HTTPStatus.OK
    except (ValueError, LookupError) as exc:
        return _err(exc)


@admin_users_api.route("/api/v1/account/password", methods=["POST"])
@session_or_api_key_required
@api_enhanced_logger
@track_activity("account.password_change")
def change_own_password():
    b = request.get_json(silent=True) or {}
    try:
        user_service.change_own_password(current_user() or "", b.get("current") or "", b.get("new") or "")
        return jsonify({"message": "Password changed"}), HTTPStatus.OK
    except ValueError as exc:
        return _err(exc)
