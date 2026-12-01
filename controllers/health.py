from http import HTTPStatus

from flask import Blueprint, jsonify

from common import constants
from data import db

health = Blueprint("health", __name__)


@health.route("/health", methods=["GET"])
def liveness():
    return jsonify({"status": "ok", "app": constants.APP_NAME, "version": constants.APP_VERSION}), HTTPStatus.OK


@health.route("/readyz", methods=["GET"])
def readiness():
    ok = db.ping()
    return jsonify({"status": "ready" if ok else "db-unavailable"}), (HTTPStatus.OK if ok else HTTPStatus.SERVICE_UNAVAILABLE)
