#!/usr/bin/env python3
"""Cross-platform environment setup for QuantPulse India (Windows / macOS / Linux / VM).

    python setup_env.py            create .venv, install requirements.txt, create .env
    python setup_env.py --dev      also install dev tools (pyflakes)
    python setup_env.py --force    reinstall packages even if requirements did not change
    python setup_env.py --check    only report what is missing

Uses only the Python standard library, so it runs before anything is installed.
Every path is relative to this file - clone/download the repo anywhere."""
import hashlib
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

MIN_PYTHON = (3, 10)
ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
STAMP = VENV / ".qp_requirements.sha256"


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def in_project_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == VENV.resolve()
    except OSError:
        return False


def say(msg: str) -> None:
    print("[setup] " + msg, flush=True)


def check_python() -> None:
    if sys.version_info < MIN_PYTHON:
        say("Python %d.%d+ is required, found %s." % (MIN_PYTHON[0], MIN_PYTHON[1], sys.version.split()[0]))
        say("Install the latest Python 3 from https://www.python.org/downloads/ and run this again.")
        sys.exit(1)


def ensure_venv() -> None:
    if venv_python().exists():
        return
    say("creating virtual environment in %s" % VENV.name)
    try:
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
    except subprocess.CalledProcessError:
        say("could not create the venv. On Debian/Ubuntu install it first:  sudo apt install python3-venv")
        sys.exit(1)


def _requirements_hash(dev: bool) -> str:
    h = hashlib.sha256()
    for name in ["requirements.txt"] + (["requirements-dev.txt"] if dev else []):
        p = ROOT / name
        if p.exists():
            h.update(p.read_bytes())
    h.update(("%d.%d" % sys.version_info[:2]).encode())
    return h.hexdigest()


def install_requirements(dev: bool = False, force: bool = False) -> None:
    want = _requirements_hash(dev)
    if not force and STAMP.exists() and STAMP.read_text().strip() == want:
        say("packages already up to date")
        return
    py = str(venv_python())
    say("upgrading pip")
    subprocess.call([py, "-m", "pip", "install", "--upgrade", "pip", "--disable-pip-version-check", "-q"])
    req = ROOT / ("requirements-dev.txt" if dev else "requirements.txt")
    say("installing %s (first time can take a few minutes)" % req.name)
    rc = subprocess.call([
        py, "-m", "pip", "install", "-r", str(req),
        "--only-binary=bcrypt", "--disable-pip-version-check",
    ])
    if rc != 0:
        say("pip install failed (exit %d). Check your internet connection / proxy. "
            "If pip reports no matching bcrypt distribution, update pip or use a Python/platform "
            "with a compatible bcrypt wheel." % rc)
        sys.exit(rc)
    STAMP.write_text(want)
    say("packages installed")


def ensure_env_file() -> None:
    env, example = ROOT / ".env", ROOT / ".env.example"
    if env.exists():
        return
    if not example.exists():
        say(".env.example missing - skipping .env creation")
        return
    shutil.copyfile(example, env)
    text = env.read_text(encoding="utf-8").replace("SECRET_KEY=\n", "SECRET_KEY=%s\n" % secrets.token_hex(32), 1)
    env.write_text(text, encoding="utf-8")
    try:
        os.chmod(env, 0o600)
    except OSError:
        pass
    say("created .env (git-ignored) with a fresh SECRET_KEY - edit it to add Dhan credentials if you use Dhan")


def ensure(dev: bool = False, force: bool = False) -> Path:
    check_python()
    ensure_venv()
    install_requirements(dev, force)
    ensure_env_file()
    (ROOT / "data").mkdir(exist_ok=True)
    return venv_python()


def main(argv) -> int:
    if "--check" in argv:
        check_python()
        say("python: %s" % sys.version.split()[0])
        say("venv: %s" % ("ok" if venv_python().exists() else "missing"))
        say("packages: %s" % ("ok" if STAMP.exists() else "not installed"))
        say(".env: %s" % ("ok" if (ROOT / ".env").exists() else "missing"))
        return 0
    py = ensure(dev="--dev" in argv, force="--force" in argv)
    say("done. Start the app with:  python run.py")
    say("(or directly: %s entrypoint.py)" % py.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
