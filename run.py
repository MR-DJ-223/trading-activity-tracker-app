#!/usr/bin/env python3
"""One-command launcher for any laptop / VM:

    python run.py               set up (first run only) and start the app
    python run.py --no-browser  start without opening a browser tab

First run creates .venv, installs requirements.txt and writes .env; later runs start immediately."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import setup_env  # noqa: E402


def main() -> int:
    if setup_env.in_project_venv():
        import entrypoint
        return entrypoint.main()
    py = setup_env.ensure(dev=False, force=False)
    try:
        return subprocess.call([str(py), str(ROOT / "entrypoint.py")] + sys.argv[1:], cwd=str(ROOT))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
