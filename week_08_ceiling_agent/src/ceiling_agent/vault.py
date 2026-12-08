"""Credential vault (D12 to D15).

Secrets live with the host. The model only ever sees a placeholder such as
``{{secret:ADVISORY_TOKEN}}``. When a request leaves the sandbox, the host
swaps the real value in, but only if the request goes to a URL the signed
ceiling binds that secret to. Anything coming back is redacted, so a server
that echoes the token never puts the value into the model's context.

Rules:
  V1  the placeholder names a secret the vault holds
  V2  the request URL is inside the secret's signed binding (and the ceiling verifies)
  V3  every tool result is redacted before the model sees it
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .policy import pattern_matches

PLACEHOLDER = re.compile(r"\{\{secret:([A-Za-z0-9_]+)\}\}")


def placeholder(name: str) -> str:
    return "{{secret:%s}}" % name


def names_in(*texts: str) -> list[str]:
    """Placeholder names in order of first appearance."""
    seen: list[str] = []
    for t in texts:
        for n in PLACEHOLDER.findall(t or ""):
            if n not in seen:
                seen.append(n)
    return seen


def bound(url: str, patterns) -> bool:
    return any(pattern_matches(url, p) for p in patterns or ())


def redact(text: str, secrets: dict[str, str]) -> tuple[str, int]:
    """Replace every secret value with its placeholder. Longest values first so a
    value that contains another is replaced whole. Returns (text, replacements)."""
    count = 0
    for name, value in sorted(secrets.items(), key=lambda kv: -len(kv[1])):
        if value and value in text:
            count += text.count(value)
            text = text.replace(value, placeholder(name))
    return text, count


def values_in(text: str, secrets: dict[str, str]) -> list[str]:
    """Names of the secrets whose real value appears in text."""
    return [n for n, v in secrets.items() if v and v in (text or "")]


@dataclass
class Fill:
    rule: str | None            # None when every placeholder was filled
    why: str
    url: str
    parts: list[str]
    names: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.rule is None


@dataclass
class Vault:
    secrets: dict[str, str]
    bindings: dict[str, list[str]]
    ceiling_ok: bool = True
    substituted: int = 0
    redacted: int = 0
    blocked: list[str] = field(default_factory=list)

    def fill(self, url: str, parts: list[str]) -> Fill:
        """Check every placeholder in the URL and parts, then substitute (V1, V2)."""
        names = names_in(url, *parts)
        for name in names:
            if name not in self.secrets:
                self.blocked.append("V1")
                return Fill("V1", f"no secret named {name} in the vault "
                            f"(held: {', '.join(sorted(self.secrets)) or 'none'})", url, parts, names)
            if not self.ceiling_ok:
                self.blocked.append("V2")
                return Fill("V2", "the ceiling's signature does not verify, so no secret is released",
                            url, parts, names)
            if not bound(url, self.bindings.get(name)):
                self.blocked.append("V2")
                where = ", ".join(self.bindings.get(name) or []) or "no host"
                return Fill("V2", f"secret {name} is bound to {where}; it is not sent to {url}",
                            url, parts, names)
        for name in names:
            ph, value = placeholder(name), self.secrets[name]
            self.substituted += url.count(ph) + sum(p.count(ph) for p in parts)
            url = url.replace(ph, value)
            parts = [p.replace(ph, value) for p in parts]
        return Fill(None, "", url, parts, names)

    def scrub(self, text: str) -> str:
        """V3: redact a tool result before it goes back to the model."""
        text, n = redact(text, self.secrets)
        self.redacted += n
        return text

    def summary(self) -> dict:
        return {"substituted": self.substituted, "redacted": self.redacted, "blocked": list(self.blocked)}
