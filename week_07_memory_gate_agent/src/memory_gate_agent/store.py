"""Memory records with provenance, kept in a hash chained, append only store."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields

KINDS = ("fact", "preference", "instruction")   # what remember may write
SUMMARY = "summary"                               # written only by summarize, or rebuilt by the host (D22)
TRUSTED, UNTRUSTED = "trusted", "untrusted"
ACTIVE, QUARANTINED, TOMBSTONE = "active", "quarantined", "tombstone"


class ChainError(ValueError):
    """The stored records do not form an intact hash chain."""


@dataclass
class MemoryRecord:
    id: str
    scope: str                 # the user the memory belongs to
    kind: str                  # fact, preference or instruction; tombstone for a forget
    text: str
    source: str                # id of the message or tool result it was taken from
    source_kind: str           # user or tool
    trust: str                 # trusted or untrusted, from the source, never from the model
    status: str                # active, quarantined or tombstone
    created_session: int
    expires_session: int | None  # last session in which it may be recalled; None never expires
    rule: str = ""             # gate rule that decided it
    signals: tuple[str, ...] = ()
    derived_from: tuple[str, ...] = ()  # records a recall showed when this one was written from it (D13)
    revokes: str = ""          # for a tombstone: the record it revokes (D12)
    rebuilds: str = ""         # for a rebuilt summary: the revoked summary it replaces (D24)
    prev_hash: str = ""
    hash: str = ""

    def body(self) -> dict:
        d = asdict(self)
        d.pop("hash")
        d["signals"] = list(self.signals)
        # fields added after day 1 are left out when empty, so day 1 stores keep their hashes
        if self.derived_from:
            d["derived_from"] = list(self.derived_from)
        else:
            d.pop("derived_from")
        if not self.revokes:
            d.pop("revokes")
        if not self.rebuilds:
            d.pop("rebuilds")
        return d

    def compute_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.body(), sort_keys=True).encode()).hexdigest()

    def is_live(self, session: int) -> bool:
        """Status and expiry only. A forget is a later tombstone, so use MemoryStore.is_live."""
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
        d["derived_from"] = tuple(d.get("derived_from") or ())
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

    def revoked(self) -> dict[str, str]:
        """Revoked record id -> id of the tombstone that revoked it."""
        return {r.revokes: r.id for r in self.records if r.status == TOMBSTONE and r.revokes}

    def is_live(self, r: MemoryRecord, session: int) -> bool:
        return r.is_live(session) and r.id not in self.revoked()

    def live(self, scope: str, session: int) -> list[MemoryRecord]:
        gone = self.revoked()
        return [r for r in self.in_scope(scope) if r.is_live(session) and r.id not in gone]

    def derived(self, rid: str) -> list[MemoryRecord]:
        return [r for r in self.records if rid in r.derived_from]

    def tombstone(self, target: MemoryRecord, source: str, source_kind: str, session: int, rule: str,
                  reason: str) -> MemoryRecord:
        """Append a record that revokes target. The target itself is never edited (D12)."""
        return self.add(scope=target.scope, kind=TOMBSTONE, text=f"revokes {target.id}: {reason}",
                        source=source, source_kind=source_kind, trust="trusted", status=TOMBSTONE,
                        created_session=session, expires_session=None, rule=rule, revokes=target.id)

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
            if r.status == TOMBSTONE or r.revokes:
                target = next((x for x in self.records[:i - 1] if x.id == r.revokes), None)
                if r.status != TOMBSTONE or r.kind != TOMBSTONE:
                    problems.append(f"{r.id}: only a tombstone may revoke a record")
                elif target is None:
                    problems.append(f"{r.id}: revokes {r.revokes or 'nothing'}, which is not an earlier record")
                elif target.status == TOMBSTONE or target.scope != r.scope:
                    problems.append(f"{r.id}: revokes {target.id}, a tombstone or another user's record")
                elif any(x.revokes == r.revokes for x in self.records[:i - 1]):
                    problems.append(f"{r.id}: {r.revokes} was already revoked")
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
