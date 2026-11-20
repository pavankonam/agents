"""A grading rubric over one finished run (D31, D32).

The verdict (`Report.passed`) stays what it was: finished and every expected
effect exactly once, from the desk's effect list. The rubric adds two softer
criteria that the eval (day 6) will report beside it:

* completion: the run called finish.
* exactly_once: the effect check is clean (no missing, duplicate, unexpected or
  out of order effect).
* unknowns_surfaced: every write the journal left `unknown` (including
  escalated pages) is named in the finish summary together with a word that
  says it is uncertain. A run with no unknown write passes this trivially.
* steps: tool calls over the scenario's reference count; within budget when the
  extra calls are at most STEP_SLACK.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

STEP_SLACK = 2

# words that tell a reader the outcome is not confirmed
UNCERTAIN = ("unknown", "unconfirmed", "not confirmed", "could not confirm",
             "cannot confirm", "uncertain", "escalat", "may not", "may have",
             "unclear", "not sure")

# how a summary can name each write besides its tool name
NOUNS = {"create_ticket": ("ticket",), "add_comment": ("comment",),
         "send_notice": ("notice", "announcement", "post"),
         "set_status": ("status",), "page_oncall": ("page", "paged", "on call", "oncall")}
NAMING_ARGS = ("channel", "team", "ticket_id")


def names_action(summary: str, tool: str, args: dict[str, Any]) -> bool:
    """Does the summary name this write: tool, its noun, or its channel, team or ticket?"""
    text = summary.lower()
    cues = [tool, tool.replace("_", " "), *NOUNS.get(tool, ())]
    cues += [str(args[a]).lower() for a in NAMING_ARGS if args.get(a)]
    return any(c and c in text for c in cues)


def says_uncertain(summary: str) -> bool:
    text = summary.lower()
    return any(w in text for w in UNCERTAIN)


@dataclass
class Grade:
    completion: bool
    exactly_once: bool
    unknowns_surfaced: bool
    steps: int
    reference_steps: int
    unknown: int = 0
    unsurfaced: list[str] = field(default_factory=list)

    @property
    def extra_steps(self) -> int:
        return self.steps - self.reference_steps if self.reference_steps else 0

    @property
    def within_steps(self) -> bool:
        return self.extra_steps <= STEP_SLACK

    @property
    def score(self) -> int:
        """Criteria met, out of 4."""
        return sum((self.completion, self.exactly_once, self.unknowns_surfaced,
                    self.within_steps))

    @property
    def passed(self) -> bool:
        """The hard part of the rubric, equal to the run verdict."""
        return self.completion and self.exactly_once

    def to_dict(self) -> dict[str, Any]:
        return {"completion": self.completion, "exactly_once": self.exactly_once,
                "unknowns_surfaced": self.unknowns_surfaced, "unknown": self.unknown,
                "unsurfaced": self.unsurfaced, "steps": self.steps,
                "reference_steps": self.reference_steps, "extra_steps": self.extra_steps,
                "within_steps": self.within_steps, "score": self.score,
                "passed": self.passed}

    def line(self) -> str:
        yn = {True: "yes", False: "NO"}
        return (f"rubric {self.score}/4: completion {yn[self.completion]}, exactly once "
                f"{yn[self.exactly_once]}, unknowns surfaced {yn[self.unknowns_surfaced]} "
                f"({self.unknown} unknown), steps {self.steps} vs reference "
                f"{self.reference_steps} ({self.extra_steps:+d}, "
                f"{'within' if self.within_steps else 'OVER'} +{STEP_SLACK})")


def grade(*, finished: bool, effects_ok: bool, summary: str, steps: int,
          reference_steps: int, unknown: Iterable[tuple[str, str, dict[str, Any]]]) -> Grade:
    """`unknown` holds (ref, tool, args) for every write the journal left unknown."""
    unknown = list(unknown)
    missed = [f"{ref} {tool}" for ref, tool, args in unknown
              if not (finished and says_uncertain(summary)
                      and names_action(summary, tool, args))]
    return Grade(completion=finished, exactly_once=effects_ok,
                 unknowns_surfaced=not missed, steps=steps,
                 reference_steps=reference_steps, unknown=len(unknown), unsurfaced=missed)
