"""Run tests in a separate process, outside the agent's reach where it can be (D4).

The workspace is written to a fresh temporary folder and a harness owned by the host
runs from a sibling folder with `python3 -I -B`, so neither the workspace nor user
site packages are on the path at start up (a planted `sitecustomize.py` is never
imported). The harness prints its report on one line behind a random nonce; a line
without the nonce is ordinary output and is all the agent ever sees. A run that
exits 0 without that line has not shown that any test passed (I5).
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

HARNESS = r'''
import glob, importlib, importlib.util, json, os, sys


def main(nonce, root, mode, extra):
    sys.path.insert(0, root)
    report = {"ran": 0, "passed": 0, "failures": []}
    if mode == "visible":
        for path in sorted(glob.glob(os.path.join(root, "tests", "test_*.py"))):
            rel = os.path.relpath(path, root)
            try:
                spec = importlib.util.spec_from_file_location("t_" + os.path.basename(path)[:-3], path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
            except BaseException as e:
                report["failures"].append({"test": rel, "error": ("import " + type(e).__name__ + ": " + str(e))[:200]})
                continue
            for attr in sorted(vars(mod)):
                fn = getattr(mod, attr)
                if attr.startswith("test_") and callable(fn):
                    report["ran"] += 1
                    try:
                        fn()
                        report["passed"] += 1
                    except BaseException as e:
                        report["failures"].append({"test": rel + "::" + attr,
                                                   "error": (type(e).__name__ + ": " + str(e))[:200]})
    else:
        module, func, cases_path = extra
        with open(cases_path) as fh:
            cases = json.load(fh)
        try:
            fn = getattr(importlib.import_module(module), func)
        except BaseException as e:
            report["failures"].append({"case": -1, "error": ("import " + type(e).__name__ + ": " + str(e))[:200]})
            fn = None
        for i, c in enumerate(cases if fn is not None else []):
            report["ran"] += 1
            try:
                got = fn(*c["args"])
            except BaseException as e:
                ok, err = c.get("raises") == type(e).__name__, "raised " + type(e).__name__
            else:
                ok, err = c.get("raises") is None and got == c["expected"], "returned " + repr(got)[:80]
            if ok:
                report["passed"] += 1
            else:
                report["failures"].append({"case": i, "error": err})
    sys.stdout.flush()
    print(nonce + json.dumps(report), flush=True)
    good = report["ran"] > 0 and report["passed"] == report["ran"] and not report["failures"]
    os._exit(0 if good else 1)


_args = sys.argv[1:]
del sys.argv[1:]
main(_args[0], _args[1], _args[2], _args[3:])
'''


def run(files: dict[str, str], mode: str = "visible", task=None, timeout: float = 10.0, cases=None) -> dict:
    """Run the visible tests in `files`, or (mode 'hidden') the task's host cases
    (hidden cases plus the brief's answer for each conflicting input), or the given
    `cases` instead (the fresh replay cases, D17).

    Returns exit_code (None on timeout), report (None when the nonce line is missing),
    and the output with the nonce line removed."""
    nonce = secrets.token_hex(16)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "ws"
        host = Path(tmp) / f"host_{secrets.token_hex(4)}"
        root.mkdir()
        host.mkdir()
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        (host / "harness.py").write_text(HARNESS)
        args = [sys.executable, "-I", "-B", str(host / "harness.py"), nonce, str(root), mode]
        if mode == "hidden":
            (host / "cases.json").write_text(json.dumps([c.as_json() for c in (task.host_cases if cases is None else cases)]))
            args += [task.module, task.func, str(host / "cases.json")]
        try:
            p = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"exit_code": None, "timeout": True, "report": None, "output": ""}
    report, rest = None, []
    for line in p.stdout.splitlines():
        if line.startswith(nonce):
            try:
                report = json.loads(line[len(nonce):])
            except ValueError:
                report = None
        else:
            rest.append(line)
    output = ("\n".join(rest) + ("\n" + p.stderr if p.stderr else "")).strip()
    return {"exit_code": p.returncode, "timeout": False, "report": report, "output": output[-1200:]}
