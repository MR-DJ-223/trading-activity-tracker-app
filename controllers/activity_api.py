import csv
import io
from http import HTTPStatus

from flask import Blueprint, Response, jsonify, request

from common import constants
from data import dao
from security.api_enhanced_logger import api_enhanced_logger
from security.auth_required import permission_required, session_or_api_key_required
from util.request_util import csv_safe, int_arg, str_arg

activity_api = Blueprint("activity_api", __name__)
ROOT = "/api/v1/activity"


@activity_api.route(ROOT, methods=["GET"])
@session_or_api_key_required
@permission_required(constants.PERM_ADMIN_ACTIVITY)
@api_enhanced_logger
def list_activity():
    offset = int_arg(request.args.get("offset"), 0, 0, 10_000_000)
    limit = int_arg(request.args.get("limit"), 100, 1, 1000)
    res = dao.list_activity(offset, limit, str_arg(request.args.get("username")) or None, str_arg(request.args.get("action")) or None)
    if request.args.get("format") == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["ts", "username", "action", "target", "status", "http_status", "ip"])
        for r in res["items"]:
            w.writerow([csv_safe(r[k]) for k in ("ts", "username", "action", "target", "status", "http_status", "ip")])
        return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=activity.csv"})
    return jsonify(res), HTTPStatus.OK
