"""Login, logout and first-run admin setup (only from this machine)."""
from http import HTTPStatus
from urllib.parse import urlparse

from flask import Blueprint, redirect, render_template, request, url_for

from common import constants
from data import dao
from security.auth_required import current_user
from service import auth_service, user_service

auth_ui = Blueprint("auth_ui", __name__)


def _safe_next(target: str) -> str:
    if not target:
        return url_for("dashboard_ui.dashboard")
    p = urlparse(target)
    if p.scheme or p.netloc or not target.startswith("/") or target.startswith("//"):
        return url_for("dashboard_ui.dashboard")
    return target


@auth_ui.route("/login", methods=["GET", "POST"])
def login():
    if auth_service.needs_setup():
        return redirect(url_for("auth_ui.setup"))
    if request.method == "GET":
        if current_user():
            return redirect(_safe_next(request.args.get("next", "")))
        return render_template("login.html", error=None, next=request.args.get("next", ""))
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    try:
        user = auth_service.authenticate(username, password, request.remote_addr)
    except PermissionError as exc:
        return render_template("login.html", error=str(exc), next=request.form.get("next", "")), HTTPStatus.TOO_MANY_REQUESTS
    if not user:
        return render_template("login.html", error="Invalid username or password", next=request.form.get("next", "")), HTTPStatus.UNAUTHORIZED
    auth_service.login_session(user)
    dao.add_activity(user["username"], "auth.login", None, "success", 200, request.remote_addr, {})
    return redirect(_safe_next(request.form.get("next", "")))


@auth_ui.route("/logout", methods=["POST"])
def logout():
    user = current_user()
    auth_service.logout_session()
    if user:
        dao.add_activity(user, "auth.logout", None, "success", 200, request.remote_addr, {})
    return redirect(url_for("auth_ui.login"))


@auth_ui.route("/setup", methods=["GET", "POST"])
def setup():
    if not auth_service.needs_setup():
        return redirect(url_for("auth_ui.login"))
    if not auth_service.setup_allowed(request.remote_addr):
        return render_template("error.html", code=403, title="Setup only from this computer",
                               message="Open the app on the machine running it (http://127.0.0.1) to create the first admin, "
                                       "or set BOOTSTRAP_ADMIN_USERNAME / BOOTSTRAP_ADMIN_PASSWORD in .env."), HTTPStatus.FORBIDDEN
    if request.method == "GET":
        return render_template("setup.html", error=None)
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    if password != (request.form.get("confirm") or ""):
        return render_template("setup.html", error="Passwords do not match"), HTTPStatus.BAD_REQUEST
    try:
        user_service.create_user(username, password, constants.ROLE_ADMIN, created_by="setup")
    except ValueError as exc:
        return render_template("setup.html", error=str(exc)), HTTPStatus.BAD_REQUEST
    user = auth_service.authenticate(username, password, request.remote_addr)
    auth_service.login_session(user)
    dao.add_activity(username, "auth.setup_admin", username, "success", 200, request.remote_addr, {})
    return redirect(url_for("dashboard_ui.dashboard"))
