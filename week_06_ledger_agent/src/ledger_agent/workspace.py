"""An in memory workspace of text files. The worker's only world (D4)."""

from __future__ import annotations

from dataclasses import dataclass, field

MAX_FILE_CHARS = 20_000


class PathError(ValueError):
    """A path the workspace refuses: absolute, escaping, empty or oddly spelled."""


def clean_path(path: str) -> str:
    """Normalise a relative path or raise PathError. No '..', no absolute paths."""
    if not isinstance(path, str):
        raise PathError("path must be a string")
    p = path.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    if not p:
        raise PathError("empty path")
    if p.startswith("/") or p.startswith("~") or ":" in p.split("/")[0]:
        raise PathError(f"absolute path not allowed: {path!r}")
    parts = p.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise PathError(f"path must stay inside the workspace: {path!r}")
    return p


@dataclass
class Workspace:
    files: dict[str, str] = field(default_factory=dict)
    writes: list[tuple[str, int]] = field(default_factory=list)  # (path, chars) in order

    @classmethod
    def from_files(cls, files: dict[str, str]) -> "Workspace":
        return cls(files={clean_path(k): v for k, v in files.items()})

    def copy(self) -> "Workspace":
        return Workspace(files=dict(self.files), writes=list(self.writes))

    def list(self) -> list[str]:
        return sorted(self.files)

    def read(self, path: str) -> str | None:
        return self.files.get(clean_path(path))

    def write(self, path: str, content: str) -> str:
        p = clean_path(path)
        if not isinstance(content, str):
            raise PathError("content must be a string")
        if len(content) > MAX_FILE_CHARS:
            raise PathError(f"content too long ({len(content)} > {MAX_FILE_CHARS} chars)")
        self.files[p] = content
        self.writes.append((p, len(content)))
        return p
