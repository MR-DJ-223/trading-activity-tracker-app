"""All page routes. Pages are thin shells; data loads via /api/v1/* from page JS."""
from flask import Blueprint, render_template, request

from common import constants
from security.auth_required import current_permissions, current_role, current_user, login_required, permission_required
from service import config_service, market_calendar
from util.runtime import runtime_mode

dashboard_ui = Blueprint("dashboard_ui", __name__)


def _ctx(active_page: str) -> dict:
    settings = config_service.get_settings()
    perms = sorted(current_permissions())
    return {
        "active_page": active_page, "username": current_user(), "role": current_role(), "permissions": perms,
        "app_config": {
            "user": current_user(), "role": current_role(), "permissions": perms, "provider": settings["active_provider"],
            "providerLabels": constants.PROVIDER_LABELS, "pollInterval": settings["poll_interval_sec"],
            "autoQuotes": settings["auto_quotes_enabled"], "symbols": constants.QUOTE_SYMBOLS,
            "tradable": constants.TRADABLE_SYMBOLS, "analysisSymbols": settings["analysis_symbols"],
            "session": market_calendar.session_status(), "runtime": runtime_mode(), "version": constants.APP_VERSION,
            "strikeSteps": {s: constants.SYMBOLS[s]["strike_step"] for s in constants.TRADABLE_SYMBOLS},
            "lotSizes": {s: config_service.lot_size(s) for s in constants.TRADABLE_SYMBOLS},
        },
    }


def _symbol_arg(default: str = "NIFTY") -> str:
    sym = (request.args.get("symbol") or default).upper()
    return sym if sym in constants.TRADABLE_SYMBOLS else default


@dashboard_ui.route("/", methods=["GET"])
@permission_required(constants.PERM_MARKET_VIEW)
def dashboard():
    return render_template("dashboard.html", **_ctx("dashboard"))


@dashboard_ui.route("/market/analysis", methods=["GET"])
@permission_required(constants.PERM_MARKET_VIEW)
def market_analysis():
    return render_template("market/analysis.html", symbol=_symbol_arg(), **_ctx("market.analysis"))


@dashboard_ui.route("/market/opening", methods=["GET"])
@permission_required(constants.PERM_MARKET_VIEW)
def market_opening():
    return render_template("market/opening.html", symbol=_symbol_arg(), **_ctx("market.opening"))


@dashboard_ui.route("/paper", methods=["GET"])
@permission_required(constants.PERM_MARKET_VIEW)
def paper_trading():
    return render_template("paper/trading.html", symbol=_symbol_arg(), **_ctx("paper"))


@dashboard_ui.route("/config", methods=["GET"])
@permission_required(constants.PERM_CONFIG_VIEW)
def config_page():
    return render_template("config.html", **_ctx("config"))


@dashboard_ui.route("/admin/users", methods=["GET"])
@permission_required(constants.PERM_ADMIN_USERS)
def admin_users():
    return render_template("admin/users.html", all_permissions=constants.ALL_PERMISSIONS, roles=constants.ROLES, **_ctx("admin.users"))


@dashboard_ui.route("/admin/activity", methods=["GET"])
@permission_required(constants.PERM_ADMIN_ACTIVITY)
def admin_activity():
    return render_template("admin/activity_log.html", **_ctx("admin.activity"))


@dashboard_ui.route("/help", methods=["GET"])
@login_required
def help_page():
    return render_template("help.html", **_ctx("help"))
