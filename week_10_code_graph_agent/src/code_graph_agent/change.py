"""Change tasks (day 4): the verdict comes from the repository, not from the answer.

A rename passes only if the edited fixture passes its own tests, a fresh index
has no symbol by the old name and the new name is defined, every function that
called the old name calls the new one, and the fresh index has no unresolved
site the original did not have (D18). The tests alone are not enough: no test
calls `Order.total`, so a rename that misses its call still passes them.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .index import build

RUNNER = ("import tests.test_orders as t\n"
          "for n in sorted(dir(t)):\n"
          "    if n.startswith('test_'):\n"
          "        getattr(t, n)()\n")


def run_fixture_tests(files: dict[str, str], timeout: float = 30.0) -> tuple[bool, str]:
    """Write the files to a scratch folder and run every test function of the fixture."""
    with tempfile.TemporaryDirectory() as tmp:
        for path, src in files.items():
            (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / path).write_text(src)
        try:
            res = subprocess.run([sys.executable, "-B", "-c", RUNNER], cwd=tmp, capture_output=True,
                                 text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, f"the fixture tests took longer than {timeout:.0f}s"
        err = (res.stderr.strip().splitlines() or [""])[-1].replace(str(Path(tmp).resolve()), "<repo>").replace(tmp, "<repo>")
    return res.returncode == 0, err


@dataclass(frozen=True)
class Rename:
    old: str          # qualified name, e.g. shop.money.to_cents
    new_name: str     # the new short name, e.g. to_cent_amount

    @property
    def new(self) -> str:
        return f"{self.old.rpartition('.')[0]}.{self.new_name}"

    def _rn(self, q: str) -> str:
        return self.new + q[len(self.old):] if q == self.old or q.startswith(self.old + ".") else q

    def check(self, original: dict[str, str], after: dict[str, str]) -> dict:
        tests_pass, test_error = run_fixture_tests(after)
        before = build(original)
        try:
            g = build(after)
        except SyntaxError as exc:
            return {"passed": False, "tests_pass": tests_pass, "test_error": test_error,
                    "index_error": f"{exc.msg} at {exc.filename}:{exc.lineno}"}
        old_kind = before.nodes[self.old].kind
        new_defined = self.new in g.nodes and g.nodes[self.new].kind == old_kind
        old_gone = self.old not in g.nodes
        want = {self._rn(e.src) for e in before.into(self.old)}
        got = {e.src for e in g.into(self.new)}

        def sites(graph, rename):
            return Counter((rename(u.src), u.kind, u.name) for u in graph.unresolved)
        new_sites = sites(g, lambda q: q) - sites(before, self._rn)
        short = self.old.rsplit(".", 1)[-1]
        leftover = [f"{p}:{i}: {line.strip()}" for p, src in after.items()
                    for i, line in enumerate(src.splitlines(), 1) if re.search(rf"\b{re.escape(short)}\b", line)]
        detail = [{"src": u.src, "kind": u.kind, "at": f"{u.path}:{u.line}", "reason": u.reason}
                  for u in g.unresolved if (u.src, u.kind, u.name) in new_sites]
        return {"passed": tests_pass and new_defined and old_gone and want <= got and not new_sites,
                "tests_pass": tests_pass, "test_error": test_error if not tests_pass else "",
                "old_gone": old_gone, "new_defined": new_defined,
                "lost_callers": sorted(want - got), "new_callers": sorted(got - want),
                "new_sites": detail, "leftover_text": leftover}
