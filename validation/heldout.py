"""Expand four independent, pre-specified panels. This file imports no product code.

The labels are literal desk-test answers, including precedence and one-based
coordinates. The transformations below create the observations, never infer labels.
"""

from copy import deepcopy
from dataclasses import dataclass

ABSENT = {"absent": True}


@dataclass(frozen=True)
class Case:
    name: str
    packet: dict
    expected: dict
    partial: bool = False


def equal(n):
    return dict(status="equal", checked=n, benchmark_allowed=True)


def fault(n, event, side, field, expected, actual, page=None, row=None):
    return dict(
        status="difference",
        checked=n,
        event=event,
        side=side,
        field=field,
        page=page,
        row=row,
        expected=expected,
        actual=actual,
        benchmark_allowed=False,
    )


def count(n, event, part, before, after):
    # All three independently proposed bag faults involve the absent key.
    return fault(
        n,
        event,
        "candidate",
        "multiplicity",
        {"item": {"part": part}, "count": before},
        {"item": {"part": part}, "count": after},
    )


def frame(event, scope, revision, pages, *, reference=None, candidate=None):
    def snapshot(rows):
        return dict(scope=scope, revision=revision, pages=deepcopy(rows))

    return dict(
        event=event,
        truth=snapshot(pages),
        reference=snapshot(pages if reference is None else reference),
        candidate=snapshot(pages if candidate is None else candidate),
    )


def case(name, frames, expected, *, bag=False, partial=False):
    return Case(
        name, dict(policy="bag" if bag else "ordered", frames=frames), expected, partial
    )


def line(part, qty=...):
    return {"part": part} if qty is ... else {"part": part, "qty": qty}


def jobs(i):
    """One covered job in either schedule can conceal the wrong allocation."""
    scope = f"plant-{i}"

    def key(code):
        return f"{i:02}/{code}"

    def row(part, qty=...):
        return line(key(part), qty)

    def make(family, initial, change, expected, *, bag=False, heal=False):
        frames = [
            frame(f"prior-{j}", scope, 20 - j, initial) for j in range(i - 1, 0, -1)
        ]
        frames.extend([frame("snapshot", scope, 20, initial), change])
        if heal:
            frames.append(frame("recover", scope, 22, change["truth"]["pages"]))
        return case(f"jobs-{family}-{i}", frames, expected, bag=bag)

    zero = "0.000000"
    allocation = f"{i + 2}.000000"
    control = [row("stay", "1")]

    def jobs_at(a, b):
        return [control, [row("J0002", a), row("J0006", b)]]

    yield make(
        1,
        jobs_at(zero, zero),
        frame(
            "update",
            scope,
            21,
            jobs_at(allocation, zero),
            candidate=jobs_at(zero, allocation),
        ),
        fault(i + 1, "update", "candidate", "qty", allocation, zero, 2, 1),
    )
    base = [[row("P010", "4"), row("P011"), row("P012", "2")]]
    bad = [[row("P010", "4"), row("P011", None), row("P012", "2")]]
    yield make(
        2,
        base,
        frame("index", scope, 21, base, reference=bad, candidate=bad),
        fault(i + 1, "index", "reference", "qty", ABSENT, None, 1, 2),
    )
    one, two, three, four = [row(f"P10{n}", str(n)) for n in range(1, 5)]
    base = [[one, two], [three, four]]
    yield make(
        3,
        base,
        frame("page", scope, 21, base, candidate=[[one], [two, three, four]]),
        fault(i + 1, "page", "candidate", "row_count", 2, 1, 1),
        heal=True,
    )
    a, b, c = row("P201"), row("P201", None), row("P201", zero)
    base = [[a, b, b, c]]
    yield make(
        4,
        base,
        frame("update", scope, 21, base, candidate=[[a, a, b, c]]),
        count(i + 1, "update", key("P201"), 1, 2),
        bag=True,
    )
    two = row("P302", "2.000000")
    items = [row("P301"), row("P301", None), two, two, row("P303", zero)]
    yield make(
        5,
        [items],
        frame(
            "index",
            scope,
            21,
            [items],
            reference=[items[::-1]],
            candidate=[items[2:] + items[:2]],
        ),
        equal(i + 1),
        bag=True,
    )


def display(i):
    """Derive the visible selection from its owner even on an ABA switch or remount."""
    west, east = f"west-{i}", f"east-{i}"
    part = f"P-{i}"
    revision = 10 + i
    current, old = str(40 + i), str(20 + i)
    latest = [[line(part, current)]]
    a = frame("select-A1", west, revision, [])
    b = frame("select-B2", east, revision, [])
    now = frame("commit-A3", west, revision, latest)
    yield case(
        f"display-1-{i}",
        [
            a,
            b,
            now,
            frame("late-A1-ok", west, revision, latest, candidate=[[line(part, old)]]),
        ],
        fault(4, "late-A1-ok", "candidate", "qty", current, old, 1, 1),
    )
    yield case(
        f"display-2-{i}",
        [
            a,
            frame("commit-B2", east, revision, latest),
            frame(
                "late-A1-error", east, revision, latest, candidate=[[line(part, None)]]
            ),
        ],
        fault(3, "late-A1-error", "candidate", "qty", current, None, 1, 1),
    )
    w, e = f"W-{i}", f"E-{i}"
    previous = [[line(part, current), line(w, old)]]
    fresh = [[line(part, current), line(e, current)]]
    yield case(
        f"display-3-{i}",
        [
            frame("commit-west", west, revision, previous),
            frame("decode-east", east, revision, fresh),
            frame("first-commit-east", east, revision, fresh, candidate=previous),
            frame("corrected-east", east, revision, fresh),
        ],
        fault(3, "first-commit-east", "candidate", "part", e, w, 1, 2),
    )
    base = [[line("constant", "1")], [line(part)]]
    wrong = [[line("constant", "1")], [line(part, "0")]]
    yield case(
        f"display-4-{i}",
        [
            frame("mount-old-g1", west, revision, []),
            frame("remount-new-g1", west, revision, []),
            frame("commit-new", west, revision, base),
            frame("retired-ok", west, revision, base, reference=wrong, candidate=wrong),
        ],
        fault(4, "retired-ok", "reference", "qty", ABSENT, "0", 2, 1),
    )
    items = [line(part, current), line(part, current), line(part, None), line(part)]
    frames = [a, b]
    for j, event in enumerate(("commit-A3", "late-A1-ok", "late-B2-error"), 1):
        frames.append(
            frame(
                event,
                west,
                revision,
                [items],
                reference=[items[::-1]],
                candidate=[items[j:] + items[:j]],
            )
        )
    yield case(f"display-5-{i}", frames, equal(5), bag=True)


def movements(i):
    """Two families start after unobserved history. Never fill that interval in."""
    k = i - 1
    scope = f"WH-{k}"
    r = 40 + k
    q = str(6 + k)
    first = [line("0001", "1")]
    one, two = line("0010", q), line("0011", "2")
    base = [first, [one, two]]
    yield case(
        f"movements-1-{i}",
        [
            frame("load", scope, r, base),
            frame("transfer", scope, r + 1, base, candidate=[first, [two, one]]),
            frame("refresh", scope, r + 2, base),
        ],
        fault(2, "transfer", "candidate", "part", "0010", "0011", 2, 1),
    )

    def stock(qty):
        return [first + [line("0007", qty)]]

    yield case(
        f"movements-2-{i}",
        [
            frame(
                "resume", scope, r, stock(q), reference=stock("0"), candidate=stock("1")
            ),
            frame("verify", scope, r + 1, stock(q)),
        ],
        fault(1, "resume", "reference", "qty", q, "0", 1, 2),
        partial=True,
    )
    reopened = frame("reopen", scope, r + 3, stock(q), candidate=stock(str(5 + k)))
    reopened["candidate"]["revision"] = r + 2
    yield case(
        f"movements-3-{i}",
        [frame("capture", scope, r, stock(str(4 + k))), reopened],
        fault(2, "reopen", "candidate", "revision", r + 3, r + 2),
        partial=True,
    )
    a, b, c = line("0007"), line("0007", None), line("0007", q)
    items = [[a, a, b, c]]
    yield case(
        f"movements-4-{i}",
        [
            frame("load", scope, r, [[a, b, c]]),
            frame("allocate", scope, r + 1, items),
            frame("restart", scope, r + 2, items, candidate=[[a, b, b, c]]),
        ],
        count(3, "restart", "0007", 2, 1),
        bag=True,
    )
    frames = []
    for j, event in enumerate(("load", "receipt", "restart")):
        values = [c, c, a, b, line("0007", "0")] + ([line("0010", "2")] if j else [])
        frames.append(
            frame(
                event,
                scope,
                r + j,
                [values],
                reference=[values[::-1]],
                candidate=[values[j + 1 :], values[: j + 1]],
            )
        )
    yield case(f"movements-5-{i}", frames, equal(3), bag=True)


def precedence(i):
    """Reference has priority even if candidate scope fails and reference only fails row two."""
    scope, part, qty = f"S{i}", f"P{i}", str(i)

    def change(
        family,
        truth,
        expected,
        *,
        reference=None,
        candidate=None,
        bag=False,
        wrong_scope=False,
    ):
        event = frame(
            "replace", scope, 2, truth, reference=reference, candidate=candidate
        )
        if wrong_scope:
            event["candidate"]["scope"] = f"T{i}"
        return case(
            f"precedence-{family}-{i}",
            [frame("load", scope, 1, truth), event, frame("heal", scope, 3, truth)],
            expected,
            bag=bag,
        )

    a, b, c = line(part), line(part, None), line(part, qty)
    yield change(
        1,
        [[c]],
        fault(2, "replace", "reference", "qty", qty, ABSENT, 1, 1),
        reference=[[a]],
        candidate=[[a]],
    )
    good, bad = f"Q{i}", f"Z{i}"
    yield change(
        2,
        [[c, line(good, qty)]],
        fault(2, "replace", "reference", "part", good, bad, 1, 2),
        reference=[[c, line(bad, qty)]],
        wrong_scope=True,
    )
    yield change(
        3,
        [[a]],
        fault(2, "replace", "candidate", "qty", ABSENT, None, 1, 1),
        candidate=[[b]],
    )
    yield change(
        4, [[a, a, b]], count(2, "replace", part, 2, 1), candidate=[[a, b, b]], bag=True
    )
    yield change(5, [[a, a, b]], equal(3), candidate=[[b, a, a]], bag=True)


def histories():
    for panel in (jobs, display, movements, precedence):
        for i in range(1, 6):
            yield from panel(i)
