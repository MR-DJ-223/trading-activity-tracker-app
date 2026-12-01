#!/usr/bin/env python3
"""Syntax check every project .py file against the minimum supported Python (3.10 by default).

    python scripts/check_py_compat.py            # checks against 3.10
    python scripts/check_py_compat.py 3.11       # another floor
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".venv", "venv", "env", "__pycache__", ".git", "node_modules", "data", "logs"}


def main(argv) -> int:
    floor = tuple(int(x) for x in (argv[0] if argv else "3.10").split("."))[:2]
    failures = 0
    files = [p for p in ROOT.rglob("*.py") if not any(part in SKIP for part in p.relative_to(ROOT).parts)]
    for path in sorted(files):
        src = path.read_text(encoding="utf-8")
        try:
            ast.parse(src, filename=str(path), feature_version=floor)
        except SyntaxError as exc:
            failures += 1
            print("FAIL %s:%s: %s" % (path.relative_to(ROOT), exc.lineno, exc.msg))
    print("checked %d files against Python %d.%d: %s" % (len(files), floor[0], floor[1], "OK" if not failures else "%d failure(s)" % failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
