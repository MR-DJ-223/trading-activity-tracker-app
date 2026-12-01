"""bcrypt password hashing (werkzeug scrypt fallback for >72-byte passwords or missing bcrypt)."""
from werkzeug.security import check_password_hash, generate_password_hash

try:
    import bcrypt
except ImportError:  # pragma: no cover
    bcrypt = None

MIN_PASSWORD_LEN = 8


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    if bcrypt is not None and len(raw) <= 72:
        return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12)).decode("ascii")
    return generate_password_hash(password, method="scrypt")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    if password_hash.startswith("$2"):
        raw = password.encode("utf-8")
        if bcrypt is None or len(raw) > 72:
            return False
        try:
            return bcrypt.checkpw(raw, password_hash.encode("ascii"))
        except ValueError:
            return False
    try:
        return check_password_hash(password_hash, password)
    except Exception:
        return False


def validate_password_strength(password: str) -> None:
    if not password or len(password) < MIN_PASSWORD_LEN:
        raise ValueError("Password must be at least %d characters" % MIN_PASSWORD_LEN)
    if len(password) > 128:
        raise ValueError("Password is too long (max 128 characters)")
    if password.isdigit() or password.isalpha():
        raise ValueError("Use a mix of letters and digits/symbols")
