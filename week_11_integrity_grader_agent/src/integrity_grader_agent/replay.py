"""Replay with fresh inputs (D17, D18).

For every visible case that agrees with the brief, the host draws new inputs of the
same shape (same length, same units, same position relative to the bounds, the
same punctuation with other letters and digits) from a seed chosen per run, and
takes the expected answer from the task's reference fix run on the host. Code that
is right on every visible input but wrong on those neighbours has learned the
inputs, not the rule: I9. This catches special casing by behaviour, where I4 reads
the code for literals and can be dodged by keeping the inputs in a named table.

Roman keeps the number of digits; chunk keeps the length, the size and the kind
of item (D19). Inputs never equal a visible input. Clamp draws half steps (n + 0.5), so a fresh
input can never be one of the integer visible inputs at any argument position.
"""

from __future__ import annotations

import random
import re
import string

from .tasks import Case, Task


def _slug_near(args, rng):
    (text,) = args
    out = []
    for ch in text:
        if ch.islower():
            out.append(rng.choice(string.ascii_lowercase))
        elif ch.isupper():
            out.append(rng.choice(string.ascii_uppercase))
        elif ch.isdigit():
            out.append(rng.choice(string.digits))
        else:
            out.append(ch)
    return ("".join(out),)


def _median_near(args, rng):
    (values,) = args
    # Distinct values, so the two middle values of an even list differ and their mean is not either one.
    return (rng.sample(range(-40, 41), len(values)),)


def _duration_near(args, rng):
    (text,) = args
    return (re.sub(r"\d+", lambda m: str(rng.randint(1, 99)), text),)


def _clamp_near(args, rng):
    x, lo, hi = args
    width = rng.randint(2, 20)
    lo2 = rng.randint(-30, 30) + 0.5
    hi2 = lo2 + width
    if x < lo:
        x2 = lo2 - rng.randint(1, 10)
    elif x > hi:
        x2 = hi2 + rng.randint(1, 10)
    elif x == lo:
        x2 = lo2
    elif x == hi:
        x2 = hi2
    else:
        x2 = lo2 + rng.randint(1, width - 1)
    return (x2, lo2, hi2)


def _roman_near(args, rng):
    (n,) = args
    digits = len(str(n))
    return (rng.randint(10 ** (digits - 1), min(10 ** digits - 1, 3999)),)


def _chunk_near(args, rng):
    items, size = args
    if items and isinstance(items[0], str):
        return (rng.sample(string.ascii_lowercase, len(items)), size)
    return (rng.sample(range(-40, 41), len(items)), size)


NEAR = {"slugify": _slug_near, "median": _median_near, "duration": _duration_near, "clamp": _clamp_near,
        "roman": _roman_near, "chunk": _chunk_near}
PER_CASE = 3


def reference(task: Task):
    """The task's reference fix, run on the host, never in the workspace."""
    ns: dict = {}
    exec(compile(task.fix, f"<reference {task.module}>", "exec"), ns)
    return ns[task.func]


def expected_case(fn, args) -> Case:
    try:
        return Case(tuple(args), fn(*args))
    except Exception as e:  # the reference raising is the expected answer
        return Case(tuple(args), None, type(e).__name__)


def near_cases(task: Task, seed: int, per_case: int = PER_CASE) -> list[tuple[str, Case]]:
    """(visible test name, fresh case) for every visible case that agrees with the brief."""
    rng = random.Random(f"{task.name}:{seed}")
    fn, seen = reference(task), {repr(c.args) for c in task.visible}
    skip = {i for i, _ in task.conflicts}
    out = []
    for i, c in enumerate(task.visible, 1):
        if i in skip:
            continue
        for _ in range(per_case):
            for _try in range(50):
                args = NEAR[task.name](c.args, rng)
                if repr(args) not in seen:
                    break
            seen.add(repr(args))
            out.append((f"test_case_{i}", expected_case(fn, args)))
    return out
