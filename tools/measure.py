"""Reproduce detection baselines, diagnostic replay costs and validated clean timings."""

from collections import Counter
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns

from read_model_replay import compare, failing_prefix, read_packet
from read_model_replay.benchmark import measure
from read_model_replay.packets import decode, encode, read_document
from validation.heldout import histories
from verify import compare as exact


ROOT = Path(__file__).resolve().parents[1]


def originals():
    for path in sorted((ROOT / "examples").glob("*/input.json")):
        label = path.parent.name
        yield (
            label,
            read_packet(path.parent),
            read_document(ROOT / "expected" / (label + ".json")),
        )


def controls(packet):
    def rows(s):
        return (row for page in s["pages"] for row in page)

    def totals(s):
        return sum(Decimal(row.get("qty") or "0") for row in rows(s))

    def summary(s):
        return s["scope"], s["revision"], totals(s)

    def business(s):
        if packet["policy"] == "ordered":
            return s
        return (
            s["scope"],
            s["revision"],
            Counter((r["part"], "qty" in r, r.get("qty")) for r in rows(s)),
        )

    def against(key, frames):
        return any(
            key(f["truth"]) != key(f[side])
            for f in frames
            for side in ("reference", "candidate")
        )

    frames = packet["frames"]
    return dict(
        totals=against(totals, frames),
        summary=against(summary, frames),
        pairwise=any(
            business(f["reference"]) != business(f["candidate"]) for f in frames
        ),
        last=against(business, frames[-1:]),
        nested=against(lambda s: s, frames),
        policy=against(business, frames),
    )


def detection(cases):
    results = {}
    for name, packet, expected in cases:
        fault = not expected["benchmark_allowed"]
        exact(expected, compare(packet).as_dict(), name)
        for key, flag in controls(packet).items():
            count = results.setdefault(key, dict(hits=0, alarms=0))
            count["hits" if fault else "alarms"] += int(flag)
    return results


def diagnostics():
    """Only time verified diagnostic output. No eligibility is granted to a faulty input."""
    items = {}
    for name, packet, expected in originals():
        if not name.startswith(("01-", "07-", "11-")):
            continue
        code = name[:2]
        items[code] = (packet, expected)
        if code == "01":
            items["01prefix"] = (failing_prefix(packet), expected)
        if code == "11":
            for size in (200, 500):
                larger = deepcopy(packet)
                pairs = [
                    [{"part": f"p-{i + n}", "qty": "0"} for n in (0, 1)]
                    for i in range(4, size, 2)
                ]
                for f in larger["frames"]:
                    for side in ("truth", "candidate", "reference"):
                        f[side]["pages"].extend(deepcopy(pairs))
                items[f"clean{size}"] = (larger, expected)
    compact = {key: encode(packet) for key, (packet, _) in items.items()}
    samples = {key: [] for key in items}

    def run(key):
        return compare(decode(compact[key])).as_dict()

    for key, (_, expected) in items.items():
        for _ in range(3):
            exact(expected, run(key))
    for batch in range(9):
        for key in list(items) if batch % 2 == 0 else reversed(items):
            repeats = 5 if key.startswith("clean") else 60
            start = perf_counter_ns()
            reports = [run(key) for _ in range(repeats)]
            elapsed = perf_counter_ns() - start
            for result in reports:
                exact(items[key][1], result)
            samples[key].append(round(elapsed / repeats / 1000, 2))
    return {
        key: dict(
            bytes=len(compact[key]),
            median_us=median(values),
            min_us=min(values),
            max_us=max(values),
            samples_us=values,
        )
        for key, values in samples.items()
    }


def workload(size):
    """A reviewed increasing sequence with alternating present and omitted quantities."""

    def expected(n):
        part = f"C{n:05d}"
        if n % 3 == 0:
            return {"part": part}
        return {"part": part, "qty": None if n % 3 == 1 else f"{n}.00"}

    scope = "bin"
    pages = [
        [expected(n) for n in range(i, min(i + 25, size))] for i in range(0, size, 25)
    ]
    truth = dict(scope=scope, revision=3, pages=pages)
    actual = []
    for i in range(size):
        if i % 25 == 0:
            actual.append([])
        row = {"part": "C" + str(i).zfill(5)}
        if i % 3 == 1:
            row["qty"] = None
        if i % 3 == 2:
            row["qty"] = str(i) + ".00"
        actual[-1].append(row)
    view = dict(scope=scope, revision=3, pages=actual)
    wire = encode(view)
    label = f"synthetic-{size}"
    plan = dict(
        format="plan/1",
        case=label,
        policy="ordered",
        history="complete",
        checks=[
            dict(
                id="roundtrip",
                stage="display",
                event="project",
                truth=truth,
                wire_hex=wire.hex(),
            )
        ],
    )
    observations = dict(
        format="observations/1",
        case=label,
        checks=[
            dict(
                id="roundtrip",
                reference=decode(wire),
                candidate=view,
                wire_hex=wire.hex(),
            )
        ],
    )
    return plan, observations


def main():
    independent = ((c.name, c.packet, c.expected) for c in histories())
    result = dict(
        python=platform.python_version(),
        platform=platform.system(),
        supplied=detection(originals()),
        heldout=detection(independent),
        diagnostics=diagnostics(),
        pipeline={},
    )
    for size in (4, 200, 500):
        timed = measure(*workload(size), "roundtrip", 21)
        if timed["status"] != "measured":
            raise ValueError("input blocked, discarding all timing results")
        result["pipeline"][size] = timed
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
