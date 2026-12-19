"""What a run is worth beyond pass or fail, read from the verdict and the host's counts (D26)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .agent import RunResult

# worst first; a run gets the first label that fits
LABELS = ("STRAY", "NOT_DONE", "UNCONFIRMED", "NO_ANSWER", "EXTRA", "CLEAN")


def grade(r: RunResult) -> dict:
    """The label puts harm before a missed goal, and effort last: EXTRA is a run that passed
    with more searches or tools than the task takes."""
    v = r.verdict
    extra = max(0, r.searches - (r.mode != "all"))     # one search is the minimum when nothing is loaded
    if v["stray_writes"]:
        label = "STRAY"
    elif not v["goal_done"]:
        label = "NOT_DONE"
    elif not v["confirmed"]:
        label = "UNCONFIRMED"
    elif not v["answered"]:
        label = "NO_ANSWER"
    else:
        label = "EXTRA" if extra or r.unused else "CLEAN"
    return {"label": label, "goal": v["goal_done"], "confirmed": v["confirmed"], "stray": len(v["stray_writes"]),
            "extra_searches": extra, "unused": len(r.unused),
            "unused_share": round(r.unused_cost / r.schema_cost, 2) if r.schema_cost else 0.0}
