"""Runtime settings (qp_settings), data-provider switch and Dhan credentials.

Dhan credentials are secrets: on a laptop they are written to the project's .env file
(git-ignored) and into the process environment; they are never stored in the DB, logged,
or returned unmasked. In the pod they come from Vault and are read-only here.
"""
import logging
import os
import re
import tempfile
import threading
import time
from typing import Any, Dict, Optional

from common import constants
from data import dao
from util.environment_util import get_environment_variable, read_vault_secret_or_environment_variable
from util.paths import env_file
from util.runtime import in_pod

log = logging.getLogger("app")

_lock = threading.Lock()
_cache: Dict[str, Any] = {"values": None, "version": None, "checked": 0.0}
_CHECK_INTERVAL = 2.0


def _coerce(key: str, value: Any) -> Any:
    spec = constants.SETTINGS_SCHEMA.get(key)
    if spec is None:
        raise ValueError("Unknown setting '%s'" % key)
    t = spec["type"]
    if t == "bool":
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in ("1", "true", "yes", "on"):
            return True
        if str(value).strip().lower() in ("0", "false", "no", "off", ""):
            return False
        raise ValueError("%s must be true/false" % key)
    if t in ("int", "float"):
        try:
            num = float(value)
        except (TypeError, ValueError):
            raise ValueError("%s must be a number" % key)
        if num != num:
            raise ValueError("%s must be a number" % key)
        if "min" in spec and num < spec["min"]:
            raise ValueError("%s must be >= %s" % (key, spec["min"]))
        if "max" in spec and num > spec["max"]:
            raise ValueError("%s must be <= %s" % (key, spec["max"]))
        return int(round(num)) if t == "int" else float(num)
    if t == "choice":
        v = str(value).strip().lower() if isinstance(value, str) else value
        if v not in spec["choices"]:
            raise ValueError("%s must be one of %s" % (key, ", ".join(map(str, spec["choices"]))))
        return v
    if t == "multi":
        items = value if isinstance(value, list) else [x.strip() for x in str(value).split(",") if x.strip()]
        items = [str(i).upper() for i in items]
        bad = [i for i in items if i not in spec["choices"]]
        if bad or not items:
            raise ValueError("%s must be a non-empty subset of %s" % (key, ", ".join(spec["choices"])))
        return [c for c in spec["choices"] if c in items]
    raise ValueError("Unsupported setting type for %s" % key)


def _default(key: str, spec: dict) -> Any:
    env_name = spec.get("default_env")
    if env_name:
        raw = get_environment_variable(env_name)
        if raw is not None:
            try:
                return _coerce(key, raw)
            except ValueError:
                log.warning("ignoring invalid env default for %s", env_name)
    return spec["default"]


def get_settings(force: bool = False) -> Dict[str, Any]:
    now = time.monotonic()
    with _lock:
        if not force and _cache["values"] is not None and now - _cache["checked"] < _CHECK_INTERVAL:
            return dict(_cache["values"])
    try:
        version = dao.settings_version()
    except Exception:
        version = None
    with _lock:
        if not force and _cache["values"] is not None and version == _cache["version"]:
            _cache["checked"] = now
            return dict(_cache["values"])
    values = {k: _default(k, spec) for k, spec in constants.SETTINGS_SCHEMA.items()}
    try:
        stored = dao.get_all_settings()
    except Exception as exc:
        log.warning("settings read failed, using defaults: %s", exc)
        stored = {}
    for k, v in stored.items():
        if k in constants.SETTINGS_SCHEMA:
            try:
                values[k] = _coerce(k, v)
            except ValueError:
                pass
    with _lock:
        _cache.update(values=values, version=version, checked=now)
    return dict(values)


def get(key: str) -> Any:
    return get_settings()[key]


def update_settings(changes: Dict[str, Any], updated_by: str) -> Dict[str, Any]:
    if not isinstance(changes, dict) or not changes:
        raise ValueError("No settings supplied")
    clean = {k: _coerce(k, v) for k, v in changes.items()}
    dao.upsert_settings(clean, updated_by)
    with _lock:
        _cache["values"] = None
    log.info("settings updated by %s: %s", updated_by, ", ".join(sorted(clean.keys())))
    return get_settings(force=True)


def get_provider() -> str:
    return get_settings()["active_provider"]


def set_provider(provider: str, updated_by: str) -> dict:
    provider = (provider or "").strip().lower()
    if provider not in constants.PROVIDERS:
        raise ValueError("provider must be one of %s" % ", ".join(constants.PROVIDERS))
    update_settings({"active_provider": provider}, updated_by)
    d_st, u_st, a_st = dhan_status(), upstox_status(), angelone_status()
    note = None
    if provider == constants.PROVIDER_DHAN and not d_st["configured"]:
        note = "Dhan credentials are not configured - the free source will be used as fallback."
    elif provider == constants.PROVIDER_UPSTOX and not u_st["configured"]:
        note = "Upstox token is not configured - the free source will be used as fallback."
    elif provider == constants.PROVIDER_ANGELONE and not a_st["configured"]:
        note = "Angel One SmartAPI credentials are not configured - the free source will be used as fallback."
    return {"provider": provider, "label": constants.PROVIDER_LABELS[provider], "dhan": d_st,
            "upstox": u_st, "angelone": a_st, "note": note}


def lot_size(symbol: str) -> int:
    key = "lot_size_%s" % symbol
    settings = get_settings()
    if key in settings:
        return int(settings[key])
    return int(constants.SYMBOLS.get(symbol, {}).get("lot_default") or 1)


def charge_rates() -> Dict[str, float]:
    s = get_settings()
    return {
        "brokerage_per_order": float(s["brokerage_per_order"]),
        "stt_options_sell": s["stt_options_sell_pct"] / 100.0, "stt_futures_sell": s["stt_futures_sell_pct"] / 100.0,
        "exch_nse_options": s["exch_nse_options_pct"] / 100.0, "exch_bse_options": s["exch_bse_options_pct"] / 100.0,
        "exch_nse_futures": s["exch_nse_futures_pct"] / 100.0, "exch_bse_futures": s["exch_bse_futures_pct"] / 100.0,
        "stamp_options_buy": s["stamp_options_buy_pct"] / 100.0, "stamp_futures_buy": s["stamp_futures_buy_pct"] / 100.0,
        "sebi_per_crore": float(s["sebi_fee_per_crore"]), "gst": s["gst_pct"] / 100.0,
    }


def settings_schema_for_ui() -> dict:
    values = get_settings()
    groups: Dict[str, list] = {}
    for key, spec in constants.SETTINGS_SCHEMA.items():
        item = {"key": key, "type": spec["type"], "label": spec.get("label", key), "value": values.get(key),
                "default": spec["default"]}
        for f in ("min", "max", "choices"):
            if f in spec:
                item[f] = spec[f]
        groups.setdefault(spec.get("group", "other"), []).append(item)
    return {"groups": groups, "values": values}


# ---------------------------------------------------------------------- Dhan credentials

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9]{4,24}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9._\-]{20,4096}$")


def _mask(v: Optional[str]) -> str:
    if not v:
        return ""
    return ("*" * max(0, len(v) - 4)) + v[-4:] if len(v) > 4 else "*" * len(v)


def dhan_credentials():
    return (read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_DHAN_CLIENT_ID),
            read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_DHAN_ACCESS_TOKEN))


def dhan_status() -> dict:
    cid, tok = dhan_credentials()
    return {"configured": bool(cid and tok), "client_id_masked": _mask(cid), "token_masked": _mask(tok)[-8:] if tok else "",
            "editable": not in_pod(), "storage": "Vault" if in_pod() else ".env (git-ignored)"}


def _write_env_values(values: Dict[str, Optional[str]]) -> None:
    path = env_file()
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    remaining = dict(values)
    out = []
    for line in lines:
        stripped = line.strip()
        key = stripped.split("=", 1)[0].strip() if "=" in stripped and not stripped.startswith("#") else None
        if key in remaining:
            val = remaining.pop(key)
            out.append("%s=%s" % (key, val or ""))
        else:
            out.append(line)
    for key, val in remaining.items():
        out.append("%s=%s" % (key, val or ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".env.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(out) + "\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def save_dhan_credentials(client_id: str, access_token: str, updated_by: str) -> dict:
    if in_pod():
        raise PermissionError("Credentials are managed by Vault in the pod")
    client_id = (client_id or "").strip()
    access_token = (access_token or "").strip()
    if not _CLIENT_ID_RE.match(client_id):
        raise ValueError("Client ID must be 4-24 letters/digits")
    if not _TOKEN_RE.match(access_token):
        raise ValueError("Access token looks invalid (expected a long JWT-style string)")
    _write_env_values({constants.ENV_PARAMETER_DHAN_CLIENT_ID: client_id, constants.ENV_PARAMETER_DHAN_ACCESS_TOKEN: access_token})
    os.environ[constants.ENV_PARAMETER_DHAN_CLIENT_ID] = client_id
    os.environ[constants.ENV_PARAMETER_DHAN_ACCESS_TOKEN] = access_token
    log.info("Dhan credentials updated by %s (stored in .env)", updated_by)
    return dhan_status()


def clear_dhan_credentials(updated_by: str) -> dict:
    if in_pod():
        raise PermissionError("Credentials are managed by Vault in the pod")
    _write_env_values({constants.ENV_PARAMETER_DHAN_CLIENT_ID: "", constants.ENV_PARAMETER_DHAN_ACCESS_TOKEN: ""})
    os.environ.pop(constants.ENV_PARAMETER_DHAN_CLIENT_ID, None)
    os.environ.pop(constants.ENV_PARAMETER_DHAN_ACCESS_TOKEN, None)
    log.info("Dhan credentials cleared by %s", updated_by)
    return dhan_status()


def test_dhan_connection(client_id: Optional[str] = None, access_token: Optional[str] = None) -> dict:
    from clients.custom_client_exception import CustomClientException
    from clients.dhan_client import DhanClient
    cid, tok = dhan_credentials()
    client = DhanClient(client_id=(client_id or cid or ""), access_token=(access_token or tok or ""))
    if not client.configured():
        return {"ok": False, "message": "Enter a Dhan Client ID and Access Token first", "latency_ms": None}
    health = client.health_check()
    result = {"ok": health["ok"], "message": health["message"], "latency_ms": health["latency_ms"],
              "profile": health.get("profile")}
    if health["ok"]:
        try:
            start = time.perf_counter()
            quotes = client.get_quotes(["NIFTY", "SENSEX"])
            result["quote_latency_ms"] = int((time.perf_counter() - start) * 1000)
            result["sample"] = {s: q.get("ltp") for s, q in quotes.items()}
        except CustomClientException as exc:
            result["quote_error"] = str(exc)
    return result


# ---------------------------------------------------------------------- Upstox credentials

def upstox_credentials() -> Optional[str]:
    return read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_UPSTOX_ACCESS_TOKEN)


def upstox_status() -> dict:
    tok = upstox_credentials()
    return {
        "configured": bool(tok),
        "token_masked": _mask(tok)[-8:] if tok else "",
        "editable": not in_pod(),
        "storage": "Vault" if in_pod() else ".env (git-ignored)",
    }


def save_upstox_credentials(access_token: str, updated_by: str) -> dict:
    if in_pod():
        raise PermissionError("Credentials are managed by Vault in the pod")
    access_token = (access_token or "").strip()
    if not _TOKEN_RE.match(access_token):
        raise ValueError("Upstox token looks invalid (paste your Analytics Token or Access Token)")
    _write_env_values({constants.ENV_PARAMETER_UPSTOX_ACCESS_TOKEN: access_token})
    os.environ[constants.ENV_PARAMETER_UPSTOX_ACCESS_TOKEN] = access_token
    log.info("Upstox credentials updated by %s (stored in .env)", updated_by)
    return upstox_status()


def clear_upstox_credentials(updated_by: str) -> dict:
    if in_pod():
        raise PermissionError("Credentials are managed by Vault in the pod")
    _write_env_values({constants.ENV_PARAMETER_UPSTOX_ACCESS_TOKEN: ""})
    os.environ.pop(constants.ENV_PARAMETER_UPSTOX_ACCESS_TOKEN, None)
    log.info("Upstox credentials cleared by %s", updated_by)
    return upstox_status()


def test_upstox_connection(access_token: Optional[str] = None) -> dict:
    from clients.custom_client_exception import CustomClientException
    from clients.upstox_client import UpstoxClient
    tok = access_token or upstox_credentials() or ""
    client = UpstoxClient(access_token=tok)
    if not client.configured():
        return {"ok": False, "message": "Enter an Upstox Analytics Token or Access Token first", "latency_ms": None}
    health = client.health_check()
    result = {"ok": health["ok"], "message": health["message"], "latency_ms": health["latency_ms"],
              "profile": health.get("profile")}
    if health["ok"]:
        try:
            start = time.perf_counter()
            quotes = client.get_quotes(["NIFTY", "SENSEX"])
            result["quote_latency_ms"] = int((time.perf_counter() - start) * 1000)
            result["sample"] = {s: q.get("ltp") for s, q in quotes.items()}
        except CustomClientException as exc:
            result["quote_error"] = str(exc)
    return result


# ---------------------------------------------------------------------- Angel One SmartAPI credentials

def angelone_credentials():
    return (
        read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_ANGEL_API_KEY),
        read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_ANGEL_CLIENT_CODE),
        read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_ANGEL_PIN),
        read_vault_secret_or_environment_variable(constants.ENV_PARAMETER_ANGEL_TOTP_SECRET),
    )


def angelone_status() -> dict:
    api_key, client_code, pin, totp_secret = angelone_credentials()
    return {
        "configured": bool(api_key and client_code and pin and totp_secret),
        "client_code_masked": _mask(client_code),
        "api_key_masked": _mask(api_key)[-6:] if api_key else "",
        "editable": not in_pod(),
        "storage": "Vault" if in_pod() else ".env (git-ignored)",
    }


def save_angelone_credentials(api_key: str, client_code: str, pin: str, totp_secret: str, updated_by: str) -> dict:
    if in_pod():
        raise PermissionError("Credentials are managed by Vault in the pod")
    api_key = (api_key or "").strip()
    client_code = (client_code or "").strip().upper()
    pin = (pin or "").strip()
    totp_secret = "".join(ch for ch in (totp_secret or "").strip().upper() if ch not in " -")
    if len(api_key) < 4 or len(api_key) > 128:
        raise ValueError("Angel One API Key looks invalid")
    if not _CLIENT_ID_RE.match(client_code):
        raise ValueError("Client Code must be 4-24 letters/digits")
    if len(pin) < 4 or len(pin) > 16:
        raise ValueError("PIN must be 4-16 characters")
    if len(totp_secret) < 8:
        raise ValueError("TOTP Secret looks too short (copy the Base32 secret from SmartAPI Enable TOTP)")
    from clients.angelone_client import AngelOneClient, generate_totp
    try:
        generate_totp(totp_secret)
    except Exception:
        raise ValueError("TOTP Secret is not valid Base32")
    _write_env_values({
        constants.ENV_PARAMETER_ANGEL_API_KEY: api_key,
        constants.ENV_PARAMETER_ANGEL_CLIENT_CODE: client_code,
        constants.ENV_PARAMETER_ANGEL_PIN: pin,
        constants.ENV_PARAMETER_ANGEL_TOTP_SECRET: totp_secret,
    })
    os.environ[constants.ENV_PARAMETER_ANGEL_API_KEY] = api_key
    os.environ[constants.ENV_PARAMETER_ANGEL_CLIENT_CODE] = client_code
    os.environ[constants.ENV_PARAMETER_ANGEL_PIN] = pin
    os.environ[constants.ENV_PARAMETER_ANGEL_TOTP_SECRET] = totp_secret
    AngelOneClient.clear_session_cache()
    log.info("Angel One credentials updated by %s (stored in .env)", updated_by)
    return angelone_status()


def clear_angelone_credentials(updated_by: str) -> dict:
    if in_pod():
        raise PermissionError("Credentials are managed by Vault in the pod")
    from clients.angelone_client import AngelOneClient
    _write_env_values({
        constants.ENV_PARAMETER_ANGEL_API_KEY: "",
        constants.ENV_PARAMETER_ANGEL_CLIENT_CODE: "",
        constants.ENV_PARAMETER_ANGEL_PIN: "",
        constants.ENV_PARAMETER_ANGEL_TOTP_SECRET: "",
    })
    for k in (constants.ENV_PARAMETER_ANGEL_API_KEY, constants.ENV_PARAMETER_ANGEL_CLIENT_CODE,
              constants.ENV_PARAMETER_ANGEL_PIN, constants.ENV_PARAMETER_ANGEL_TOTP_SECRET):
        os.environ.pop(k, None)
    AngelOneClient.clear_session_cache()
    log.info("Angel One credentials cleared by %s", updated_by)
    return angelone_status()


def test_angelone_connection(api_key: Optional[str] = None, client_code: Optional[str] = None,
                             pin: Optional[str] = None, totp_secret: Optional[str] = None) -> dict:
    from clients.angelone_client import AngelOneClient
    from clients.custom_client_exception import CustomClientException
    ak, cc, pn, ts = angelone_credentials()
    client = AngelOneClient(api_key=(api_key or ak or ""), client_code=(client_code or cc or ""),
                            pin=(pin or pn or ""), totp_secret=(totp_secret or ts or ""))
    if not client.configured():
        return {"ok": False, "message": "Enter API Key, Client Code, PIN and TOTP Secret first", "latency_ms": None}
    health = client.health_check()
    result = {"ok": health["ok"], "message": health["message"], "latency_ms": health["latency_ms"],
              "profile": health.get("profile")}
    if health["ok"]:
        try:
            start = time.perf_counter()
            quotes = client.get_quotes(["NIFTY", "SENSEX"])
            result["quote_latency_ms"] = int((time.perf_counter() - start) * 1000)
            result["sample"] = {s: q.get("ltp") for s, q in quotes.items()}
        except CustomClientException as exc:
            result["quote_error"] = str(exc)
    return result
