#!/usr/bin/env python3
"""JavaScript sanity check for static/js/*.js.

Uses `node --check` when Node.js is installed (full parse). Always also runs a dependency-free
tokenizer that verifies bracket / string / template-literal / comment balance."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAIRS = {")": "(", "]": "[", "}": "{"}
REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^")


def balance_check(src: str):
    stack = []
    i, n, line = 0, len(src), 1
    tmpl_depth = []          # brace depth at which each open template literal resumes
    last_sig = ""
    while i < n:
        ch = src[i]
        if ch == "\n":
            line += 1
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            end = src.find("*/", i + 2)
            if end < 0:
                return "unterminated block comment at line %d" % line
            line += src.count("\n", i, end)
            i = end + 2
            continue
        if ch in "'\"":
            q = ch
            i += 1
            while i < n and src[i] != q:
                if src[i] == "\\":
                    i += 1
                elif src[i] == "\n":
                    return "unterminated string at line %d" % line
                i += 1
            i += 1
            last_sig = q
            continue
        if ch == "/" and (last_sig in REGEX_PREV or last_sig == "" or src[max(0, i - 7):i].rstrip().endswith(("return", "typeof"))):
            j = i + 1
            in_class = False
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "[":
                    in_class = True
                elif src[j] == "]":
                    in_class = False
                elif src[j] == "/" and not in_class:
                    break
                j += 1
            if j < n and src[j] == "/":
                i = j + 1
                last_sig = "/"
                continue
        if ch == "`" or (ch == "}" and tmpl_depth and tmpl_depth[-1] == len(stack)):
            if ch == "}":
                tmpl_depth.pop()
            i += 1
            while i < n:
                c = src[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "\n":
                    line += 1
                if c == "`":
                    break
                if c == "$" and i + 1 < n and src[i + 1] == "{":
                    tmpl_depth.append(len(stack))
                    i += 1
                    break
                i += 1
            else:
                return "unterminated template literal at line %d" % line
            i += 1
            last_sig = "`"
            continue
        if ch in "([{":
            stack.append((ch, line))
        elif ch in ")]}":
            if not stack or stack[-1][0] != PAIRS[ch]:
                return "unbalanced '%s' at line %d" % (ch, line)
            stack.pop()
        if not ch.isspace():
            last_sig = ch
        i += 1
    if stack:
        return "unclosed '%s' opened at line %d" % stack[-1]
    return None


def main() -> int:
    files = sorted((ROOT / "static" / "js").glob("*.js"))
    node = shutil.which("node")
    failures = 0
    for f in files:
        err = balance_check(f.read_text(encoding="utf-8"))
        if err:
            failures += 1
            print("FAIL %s: %s" % (f.relative_to(ROOT), err))
        if node:
            r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
            if r.returncode != 0:
                failures += 1
                print("FAIL %s (node --check):\n%s" % (f.relative_to(ROOT), r.stderr.strip()[:800]))
    print("checked %d JS files (%s): %s" % (len(files), "node + tokenizer" if node else "tokenizer only",
                                             "OK" if not failures else "%d failure(s)" % failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
