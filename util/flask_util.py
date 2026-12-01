"""Flask application factory pieces: sessions, CSRF, security headers, JSON, server choice."""
import hmac
import json
import logging
import mimetypes
import secrets
import time
from datetime import timedelta
from http import HTTPStatus

from flask import Flask, jsonify, render_template, request, session
from flask.json.provider import DefaultJSONProvider

from common import constants
from util.environment_util import get_bool_env, read_vault_secret_or_environment_variable
from util.json_util import to_jsonable
from util.paths import data_dir, project_root
from util.runtime import in_pod

log = logging.getLogger("app")
_CACHE_BUSTER = "%s-%d" % (constants.APP_VERSION, int(time.time()))

# Python's mimetypes reads the Windows registry, where other software often maps .js to text/plain;
# with X-Content-Type-Options: nosniff the browser then refuses to run the scripts. Pin the types.
for _ext, _type in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"),
                    (".svg", "image/svg+xml"), (".json", "application/json"), (".png", "image/png"),
                    (".ico", "image/x-icon"), (".woff2", "font/woff2")):
    mimetypes.add_type(_type, _ext, strict=True)


class QPJSONProvider(DefaultJSONProvider):
    sort_keys = False

    def dumps(self, obj, **kwargs):
        kwargs.setdefault("ensure_ascii", False)
        kwargs.pop("default", None)
        return json.dumps(to_jsonable(obj), allow_nan=False, **kwargs)


def _secret_key() -> str:
    key = read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_SECRET_KEY)
    if key:
        return key
    if in_pod():
        raise RuntimeError("SECRET_KEY must be provided in the pod")
    path = data_dir() / ".flask_secret"
    if path.is_file():
        text = path.read_text(encoding="utf-8").strip()
        if text:
            return text
    key = secrets.token_hex(32)
    path.write_text(key, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    log.info("generated a local session key in the data folder (set SECRET_KEY in .env to pin it)")
    return key


def csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def _csrf_protect():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    if request.path.startswith("/api/") and request.headers.get("api-key"):
        return None  # machine access; validated by the auth decorators
    sent = request.headers.get("X-CSRFToken") or request.form.get("csrf_token") or ""
    expected = session.get("csrf_token") or ""
    if expected and sent and hmac.compare_digest(sent, expected):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"message": "Security token missing or expired - reload the page"}), HTTPStatus.BAD_REQUEST
    return render_template("error.html", code=400, title="Session expired",
                           message="Your form token expired. Go back, reload and try again."), HTTPStatus.BAD_REQUEST


def _security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "connect-src 'self'; font-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    if request.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def initialise_flask(blueprints) -> Flask:
    root = project_root()
    app = Flask("quantpulse", root_path=str(root), template_folder="templates", static_folder="static")
    app.secret_key = _secret_key()
    app.json = QPJSONProvider(app)
    app.config.update(
        SESSION_COOKIE_NAME="qp_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=in_pod() or get_bool_env(constants.ENV_PARAMETER_SESSION_COOKIE_SECURE, "false"),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        SEND_FILE_MAX_AGE_DEFAULT=3600,
        TEMPLATES_AUTO_RELOAD=False,
    )
    for bp in blueprints:
        app.register_blueprint(bp)
    app.before_request(_csrf_protect)
    app.after_request(_security_headers)
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["cache_buster"] = _CACHE_BUSTER
    app.jinja_env.globals["app_name"] = constants.APP_NAME
    app.jinja_env.globals["app_version"] = constants.APP_VERSION
    return app


def serve(app: Flask, host: str, port: int) -> None:
    try:
        from waitress import serve as waitress_serve
        log.info("serving on http://%s:%d (waitress)", host, port)
        waitress_serve(app, host=host, port=port, threads=12, ident=constants.APP_NAME, channel_timeout=120)
    except ImportError:
        log.info("serving on http://%s:%d (werkzeug)", host, port)
        app.run(host=host, port=port, threaded=True, use_reloader=False, debug=False)
