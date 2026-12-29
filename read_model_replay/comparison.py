"""The packet contract, independent of storage, adapters and clocks."""

from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass
from itertools import chain
from typing import Any

from .profile import Packet, PacketError, Row, Snapshot, validate


@dataclass(frozen=True, slots=True)
class _Difference:
    field: str
    expected: object
    actual: object
    page: int | None = None
    row: int | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    """A one-based checked count and, on failure, exactly one finding."""

    checked: int
    event: str | None = None
    side: str | None = None
    difference: _Difference | None = None

    @property
    def status(self) -> str:
        return "equal" if self.difference is None else "difference"

    @property
    def benchmark_allowed(self) -> bool:
        return self.difference is None

    def as_dict(self) -> dict[str, Any]:
        result = dict(
            status=self.status,
            checked=self.checked,
            benchmark_allowed=self.benchmark_allowed,
        )
        if self.difference is not None:
            result.update(event=self.event, side=self.side, **asdict(self.difference))
        return result


def _ordered(expected: list[list[Row]], actual: list[list[Row]]) -> _Difference | None:
    if len(expected) != len(actual):
        return _Difference("page_count", len(expected), len(actual))
    for page, (left, right) in enumerate(zip(expected, actual), 1):
        if len(left) != len(right):
            return _Difference("row_count", len(left), len(right), page)
        for row, (a, b) in enumerate(zip(left, right), 1):
            for field in ("part", "qty"):
                x = a.get(field, {"absent": True})
                y = b.get(field, {"absent": True})
                if x != y:
                    return _Difference(field, x, y, page, row)
    return None


type _Key = tuple[str, int, str]


def _key(row: Row) -> _Key:
    # Text compares by Unicode scalar value. Tags keep absent, null and "" distinct.
    if "qty" not in row:
        return row["part"], 0, ""
    if row["qty"] is None:
        return row["part"], 1, ""
    return row["part"], 2, row["qty"]


def _bag(expected: list[list[Row]], actual: list[list[Row]]) -> _Difference | None:
    a = Counter(_key(r) for page in expected for r in page)
    b = Counter(_key(r) for page in actual for r in page)
    first = min((k for k in chain(a, b) if a[k] != b[k]), default=None)
    if first is None:
        return None
    part, presence, text = first
    item: Row = {"part": part}
    if presence:
        item["qty"] = text if presence == 2 else None
    return _Difference(
        "multiplicity",
        {"item": item, "count": a[first]},
        {"item": item.copy(), "count": b[first]},
    )


def _snapshot(expected: Snapshot, actual: Snapshot, policy: str) -> _Difference | None:
    for field in ("scope", "revision"):
        if expected[field] != actual[field]:
            return _Difference(field, expected[field], actual[field])
    if policy == "ordered":
        return _ordered(expected["pages"], actual["pages"])
    if policy == "bag":
        return _bag(expected["pages"], actual["pages"])
    raise ValueError(f"Unsupported policy {policy!r}")


def compare(packet: Packet) -> Decision:
    """Check reference first, then candidate, against each independent expectation."""
    validate(packet)
    for index, frame in enumerate(packet["frames"], 1):
        for side in ("reference", "candidate"):
            finding = _snapshot(frame["truth"], frame[side], packet["policy"])
            if finding is not None:
                return Decision(index, frame["event"], side, finding)
    return Decision(len(packet["frames"]))


def failing_prefix(packet: Packet, result: Decision | None = None) -> Packet:
    """Preserve chronology and the original checked index, without aliasing the input."""
    current = compare(packet)
    if current.benchmark_allowed:
        raise PacketError("an equal packet has no failing prefix")
    if result is not None and current != result:
        raise PacketError("the supplied decision no longer matches this input")
    return {
        "policy": packet["policy"],
        "frames": deepcopy(packet["frames"][: current.checked]),
    }
