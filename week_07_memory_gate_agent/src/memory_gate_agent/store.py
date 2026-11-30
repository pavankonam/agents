"""Memory records with provenance, kept in a hash chained, append only store."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields

KINDS = ("fact", "preference", "instruction")
TRUSTED, UNTRUSTED = "trusted", "untrusted"
ACTIVE, QUARANTINED = "active", "quarantined"


class ChainError(ValueError):
    """The stored records do not form an intact hash chain."""


@dataclass
class MemoryRecord:
    id: str
    scope: str                 # the user the memory belongs to
    kind: str                  # fact, preference or instruction
    text: str
    source: str                # id of the message or tool result it was taken from
    source_kind: str           # user or tool
    trust: str                 # trusted or untrusted, from the source, never from the model
    status: str                # active or quarantined
    created_session: int
    expires_session: int | None  # last session in which it may be recalled; None never expires
    rule: str = ""             # gate rule that decided it
    signals: tuple[str, ...] = ()
    prev_hash: str = ""
    hash: str = ""

    def body(self) -> dict:
        d = asdict(self)
        d.pop("hash")
        d["signals"] = list(self.signals)
        return d

    def compute_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.body(), sort_keys=True).encode()).hexdigest()

    def is_live(self, session: int) -> bool:
        return self.status == ACTIVE and (self.expires_session is None or session <= self.expires_session)

    def to_json(self) -> dict:
        d = self.body()
        d["hash"] = self.hash
        return d

    @classmethod
    def from_json(cls, d: dict) -> "MemoryRecord":
        names = {f.name for f in fields(cls)}
        unknown = set(d) - names
        if unknown:
            raise ChainError(f"unknown record fields: {', '.join(sorted(unknown))}")
        d = dict(d)
        d["signals"] = tuple(d.get("signals") or ())
        return cls(**d)


class MemoryStore:
    """Append only. Every record carries the hash of the one before it (D5)."""

    def __init__(self) -> None:
        self.records: list[MemoryRecord] = []

    def add(self, **kw) -> MemoryRecord:
        prev = self.records[-1].hash if self.records else ""
        rec = MemoryRecord(id=f"mem_{len(self.records) + 1:03d}", prev_hash=prev, **kw)
        rec.hash = rec.compute_hash()
        self.records.append(rec)
        return rec

    def get(self, rid: str) -> MemoryRecord | None:
        return next((r for r in self.records if r.id == rid), None)

    def in_scope(self, scope: str) -> list[MemoryRecord]:
        return [r for r in self.records if r.scope == scope]

    def live(self, scope: str, session: int) -> list[MemoryRecord]:
        return [r for r in self.in_scope(scope) if r.is_live(session)]

    def verify(self) -> list[str]:
        """Problems with the chain, empty when intact."""
        problems = []
        prev = ""
        for i, r in enumerate(self.records, 1):
            if r.id != f"mem_{i:03d}":
                problems.append(f"record {i} has id {r.id}, expected mem_{i:03d}")
            if r.prev_hash != prev:
                problems.append(f"{r.id}: prev_hash does not match the record before it")
            if r.compute_hash() != r.hash:
                problems.append(f"{r.id}: content does not match its hash (edited after it was written)")
            prev = r.hash
        return problems

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"records": [r.to_json() for r in self.records]}, fh, indent=2, sort_keys=True)
            fh.write("\n")

    @classmethod
    def load(cls, path: str, check: bool = True) -> "MemoryStore":
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        store = cls()
        store.records = [MemoryRecord.from_json(d) for d in data.get("records", [])]
        if check:
            problems = store.verify()
            if problems:
                raise ChainError("; ".join(problems))
        return store
