"""JSON errors for /api/*, an HTML error page otherwise."""
import logging
from http import HTTPStatus

from flask import Blueprint, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from clients.custom_client_exception import CustomClientException

log = logging.getLogger("app")
error_handler = Blueprint("error_handler", __name__)


def _respond(code: int, title: str, message: str):
    if request.path.startswith("/api/"):
        return jsonify({"message": message, "status": code}), code
    return render_template("error.html", code=code, title=title, message=message), code


@error_handler.app_errorhandler(HTTPException)
def http_error(exc: HTTPException):
    return _respond(exc.code or 500, exc.name, exc.description or exc.name)


@error_handler.app_errorhandler(CustomClientException)
def upstream_error(exc: CustomClientException):
    log.warning("upstream error on %s: %s", request.path, exc)
    return _respond(HTTPStatus.BAD_GATEWAY, "Upstream data source error", str(exc))


@error_handler.app_errorhandler(Exception)
def unhandled(exc: Exception):
    log.exception("unhandled error on %s", request.path)
    return _respond(HTTPStatus.INTERNAL_SERVER_ERROR, "Internal error", "Something went wrong. Details are in the server log.")
