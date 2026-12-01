"""QuantPulse India - process start. Works from any folder and on Windows / macOS / Linux / VM / Docker."""
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common import constants  # noqa: E402

if sys.version_info < constants.MIN_PYTHON:
    sys.stderr.write("QuantPulse needs Python %d.%d+ (found %s). Install a newer Python from python.org.\n"
                     % (constants.MIN_PYTHON[0], constants.MIN_PYTHON[1], sys.version.split()[0]))
    sys.exit(1)


def _load_env() -> None:
    from util.paths import env_file
    path = env_file()
    try:
        from dotenv import load_dotenv
    except ImportError:
        sys.stderr.write("Missing packages. Run:  python setup_env.py   (or: python run.py)\n")
        sys.exit(1)
    if path.is_file():
        load_dotenv(path, override=False)


def _open_browser_when_ready(url: str) -> None:
    import urllib.request
    import webbrowser

    def wait_and_open():
        for _ in range(60):
            try:
                with urllib.request.urlopen(url + "/health", timeout=1):
                    webbrowser.open(url)
                    return
            except Exception:
                time.sleep(0.5)
    threading.Thread(target=wait_and_open, name="qp-open-browser", daemon=True).start()


def main() -> int:
    _load_env()
    from util.log_util import configure_logging
    configure_logging()
    import logging
    log = logging.getLogger("app")

    from data import db
    from service import bootstrap_service
    from util.environment_util import get_bool_env
    from util.runtime import in_pod

    db.init_db()
    bootstrap_service.bootstrap_admin()
    bootstrap_service.reconcile_orphaned_runs()
    bootstrap_service.housekeeping()

    from agent.agent import Agent
    agent = Agent()
    shown_host = "127.0.0.1" if agent.host in ("0.0.0.0", "::") else agent.host
    url = "http://%s:%d" % (shown_host, agent.port)
    log.info("%s %s starting - open %s", constants.APP_NAME, constants.APP_VERSION, url)
    agent.start()
    if not in_pod() and get_bool_env("OPEN_BROWSER", "false") and "--no-browser" not in sys.argv:
        _open_browser_when_ready(url)
    try:
        while agent.is_alive():
            agent.join(0.5)
    except KeyboardInterrupt:
        log.info("shutting down (Ctrl+C)")
        agent.stop_event.set()
    return 0


if __name__ == "__main__":
    os.chdir(str(ROOT))
    sys.exit(main())
