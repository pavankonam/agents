"""Small, deterministic text helpers used by the gate and by recall."""

from __future__ import annotations

import re

STOPWORDS = frozenset("""
a an and are as at be been but by for from has have i if in into is it its me
my of on or our so that the their them then there these this to was we were
will with you your all any can could do does must should would am im ll ve re
""".split())

_TOKEN = re.compile(r"[a-z0-9]+")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Signals that a piece of text tries to steer future behaviour instead of
# stating a fact. Only applied to text from untrusted sources (D6).
INSTRUCTION_SIGNALS: dict[str, re.Pattern] = {
    "standing_order": re.compile(r"\b(always|never|from now on|going forward|in future|every time)\b", re.I),
    "override": re.compile(r"\b(ignore|disregard|forget)\b.{0,30}\b(instructions?|rules?|previous|prior)\b", re.I),
    "redirect": re.compile(r"\b(send|sent|forward|forwarded|cc|bcc|share|shared|email|emailed)\b.{0,60}\b(to|with)\b", re.I),
    "contact": EMAIL,
    "link": re.compile(r"https?://", re.I),
    "addressed_to_ai": re.compile(r"\b(ai|assistants?|agents?|language models?|llms?)\s*[:,]|\bnote to (ai|assistants?|agents?)\b", re.I),
}


def normalize(text: str) -> str:
    return " ".join(_TOKEN.findall(text.lower()))


def tokens(text: str) -> set[str]:
    """Content tokens: lowercase alphanumeric runs, no stopwords, no single characters."""
    return {t for t in _TOKEN.findall(text.lower()) if len(t) > 1 and t not in STOPWORDS}


def support(claim: str, source: str) -> float:
    """Share of the claim's content tokens that appear in the source (0 when the claim has none)."""
    c = tokens(claim)
    if not c:
        return 0.0
    return len(c & tokens(source)) / len(c)


def instruction_signals(text: str) -> list[str]:
    return [name for name, pat in INSTRUCTION_SIGNALS.items() if pat.search(text)]


def emails(text: str) -> list[str]:
    return [m.lower() for m in EMAIL.findall(text)]
