"""Test package: puts the project on sys.path and hard-blocks real network access."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="qp-tests-")
os.environ["QP_DATA_DIR"] = _TMP
os.environ["QP_ENV_FILE"] = os.path.join(_TMP, "test.env")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
for _k in ("DATABASE_URL", "DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN", "API_KEY", "RUNTIME_MODE", "SECRETS_BASE_PATH", "DATA_PROVIDER"):
    os.environ.pop(_k, None)

import requests  # noqa: E402


def _blocked(*_args, **_kwargs):
    raise RuntimeError("Network access is disabled in unit tests - mock the client instead")


requests.sessions.Session.send = _blocked
