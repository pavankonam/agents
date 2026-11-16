"""The action journal: an intent is written before a write is sent (D6).

Every write the agent asks for becomes one `Action` with a stable idempotency
key. Events are appended in order (intent, attempt, then done, failed or
unknown), in memory and optionally as JSON lines in a file, so a later run can
rebuild the journal with `ActionJournal.load` and see which writes may already
have happened.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

INTENT = "intent"    # written, not yet settled
DONE = "done"        # the service confirmed it
FAILED = "failed"    # the service refused it; nothing was applied
UNKNOWN = "unknown"  # every attempt timed out; it may or may not have been applied
STATUSES = (INTENT, DONE, FAILED, UNKNOWN)


@dataclass
class Action:
    seq: int
    key: str
    tool: str
    args: dict[str, Any]
    status: str = INTENT
    attempts: int = 0
    result: dict[str, Any] | None = None
    error: str = ""

    @property
    def ref(self) -> str:
        return f"act_{self.seq:03d}"

    def line(self) -> str:
        tail = json.dumps(self.result, sort_keys=True) if self.result else self.error
        return (f"{self.ref} {self.tool} key={self.key} {self.status} "
                f"after {self.attempts} attempt(s)" + (f": {tail}" if tail else ""))


@dataclass
class ActionJournal:
    path: Path | None = None
    actions: list[Action] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)

    def find(self, key: str) -> Action | None:
        for a in self.actions:
            if a.key == key:
                return a
        return None

    def begin(self, key: str, tool: str, args: dict[str, Any]) -> Action:
        """Record the intent. A key seen before (a refused write asked again) reuses its action."""
        action = self.find(key)
        if action is None:
            action = Action(len(self.actions) + 1, key, tool, dict(args))
            self.actions.append(action)
        action.status, action.error = INTENT, ""
        self._log({"event": INTENT, "seq": action.seq, "key": key, "tool": tool,
                   "args": action.args})
        return action

    def attempt(self, action: Action) -> int:
        action.attempts += 1
        self._log({"event": "attempt", "key": action.key, "n": action.attempts})
        return action.attempts

    def settle(self, action: Action, status: str, result: dict | None = None,
               error: str = "") -> None:
        if status not in (DONE, FAILED, UNKNOWN):
            raise ValueError(f"cannot settle as {status!r}")
        action.status, action.result, action.error = status, result, error
        self._log({"event": status, "key": action.key, "result": result, "error": error})

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for a in self.actions:
            out[a.status] = out.get(a.status, 0) + 1
        return out

    def _log(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, sort_keys=True) + "\n")
                fh.flush()

    @classmethod
    def load(cls, path: Path) -> "ActionJournal":
        """Rebuild a journal from its JSONL events (the file keeps growing from here)."""
        journal = cls()
        for raw in Path(path).read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            ev = json.loads(raw)
            kind = ev["event"]
            if kind == INTENT:
                journal.begin(ev["key"], ev["tool"], ev["args"])
            elif kind == "attempt":
                journal.attempt(journal.find(ev["key"]))
            else:
                journal.settle(journal.find(ev["key"]), kind, ev.get("result"),
                               ev.get("error", ""))
        journal.path = Path(path)
        return journal

    def to_list(self) -> list[dict[str, Any]]:
        return [asdict(a) for a in self.actions]
