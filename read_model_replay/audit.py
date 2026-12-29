"""Evaluate observations against a separate, ordered checkpoint plan.

A supported difference survives missing history. Only a complete plan with
successful independent checks authorizes a benchmark for that capture.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys

from .comparison import compare
from .packets import encode, output_path, read_document, write_new
from .profile import PacketError, fields, snapshot, text


def fingerprint(document: object) -> str:
    """Stable label for evidence, never a substitute for checking its contents."""
    canonical = json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _wire(row: dict) -> bytes:
    value = row["wire_hex"]
    text(value, "wire_hex")
    raw = bytes.fromhex(value)
    if len(value) != 2 * len(raw):
        raise PacketError("wire_hex requires two hex digits per byte")
    return raw


def _index(document: dict, *, planned: bool) -> dict[str, dict]:
    kind = "plan" if planned else "observations"
    keys = {"format", "case", "checks"}
    if planned:
        keys.update(("policy", "history"))
    fields(document, keys, kind)
    if document["format"] != kind + "/1":
        raise PacketError(f"expected {kind}/1")
    text(document["case"], "case")
    if not document["case"].strip():
        raise PacketError("case must identify the workload")
    if planned and (
        document["policy"] not in ("ordered", "bag")
        or document["history"] not in ("complete", "snapshot_only")
    ):
        raise PacketError("unknown policy or history")
    rows = document["checks"]
    if not isinstance(rows, list) or (planned and not rows):
        raise PacketError(f"invalid {kind} checks")
    indexed = {}
    for index, row in enumerate(rows, 1):
        at = f"{kind} check {index}"
        required = (
            {"id", "event", "stage", "truth"}
            if planned
            else {"id", "reference", "candidate"}
        )
        if isinstance(row, dict) and "wire_hex" in row:
            required.add("wire_hex")
            _wire(row)
        fields(row, required, at)
        key = row["id"]
        text(key, f"{at}.id")
        if not key.strip() or key in indexed:
            raise PacketError(f"{at} has an empty or duplicate ID")
        if planned:
            text(row["stage"], f"{at}.stage")
            text(row["event"], f"{at}.event")
            snapshot(row["truth"], f"{at}.truth")
        else:
            for side in ("reference", "candidate"):
                snapshot(row[side], f"{at}.{side}")
        indexed[key] = row
    return indexed


def _byte_difference(expected: bytes, actual: bytes) -> dict | None:
    if expected == actual:
        return None
    common = min(len(expected), len(actual))
    offset = next((i for i in range(common) if expected[i] != actual[i]), common)
    return {
        "side": "candidate",
        "field": "wire_bytes",
        "page": None,
        "row": None,
        "offset": offset,
        "expected": expected[offset] if offset < len(expected) else None,
        "actual": actual[offset] if offset < len(actual) else None,
    }


def audit(plan: dict, observations: dict) -> dict:
    """Compare aligned checkpoints, retaining the independent coverage verdict."""
    expected = _index(plan, planned=True)
    observed = _index(observations, planned=False)
    if plan["case"] != observations["case"]:
        raise PacketError("capture belongs to a different case")
    if list(observed) != [key for key in expected if key in observed]:
        raise PacketError("unknown or reordered observations")
    missing, missing_wire = [], []
    first = earliest = None
    for index, (key, entry) in enumerate(expected.items(), 1):
        if key not in observed:
            missing.append(key)
            continue
        actual = observed[key]
        # A known business difference fixes this checkpoint even when its own
        # byte capture is absent. Only a gap before it can hide an earlier one.
        prior_complete = (
            plan["history"] == "complete" and not missing and not missing_wire
        )
        wire = None
        if "wire_hex" in entry:
            if "wire_hex" in actual:
                wire = _byte_difference(_wire(entry), _wire(actual))
            else:
                missing_wire.append(key)
        elif "wire_hex" in actual:
            raise PacketError(f"{key} has no independent byte expectation")
        if first is not None:
            continue
        frame = {
            "event": entry["event"],
            "truth": entry["truth"],
            "reference": actual["reference"],
            "candidate": actual["candidate"],
        }
        business = compare({"policy": plan["policy"], "frames": [frame]})
        if business.difference is not None:
            finding = business.as_dict()
            for field in ("checked", "status", "benchmark_allowed", "event"):
                del finding[field]
        else:
            finding = wire
        if finding is not None:
            first = {
                "id": key,
                "event": entry["event"],
                "stage": entry["stage"],
                "plan_index": index,
                **finding,
            }
            if prior_complete:
                earliest = key
    complete = plan["history"] == "complete" and not missing and not missing_wire
    return {
        "case": plan["case"],
        "plan_sha256": fingerprint(plan),
        "observations_sha256": fingerprint(observations),
        "status": "difference" if first else "equal" if complete else "incomplete",
        "history": plan["history"],
        "complete": complete,
        "required": len(expected),
        "observed": len(observed),
        "missing": missing,
        "missing_wire": missing_wire,
        "first_observed": first,
        "earliest_divergence": earliest,
        "benchmark_allowed": complete and first is None,
    }


def inspect_evidence(directory: str | Path) -> dict:
    root = Path(directory)
    return audit(
        read_document(root / "plan.json"), read_document(root / "observations.json")
    )


def export_evidence(source: str | Path, destination: str | Path) -> dict:
    """Export both streams through the first supported mismatch, preserving gaps."""
    root = Path(source).resolve(strict=True)
    out = output_path(destination, root)
    plan = read_document(root / "plan.json")
    observations = read_document(root / "observations.json")
    original = audit(plan, observations)
    finding = original["first_observed"]
    if finding is None:
        raise PacketError("no observed difference to reproduce")
    plan["checks"] = plan["checks"][: finding["plan_index"]]
    keep = {row["id"] for row in plan["checks"]}
    observations["checks"] = [
        row for row in observations["checks"] if row["id"] in keep
    ]
    write_new(out, {"plan.json": plan, "observations.json": observations})
    rerun = inspect_evidence(out)
    if (
        rerun["first_observed"] != finding
        or rerun["earliest_divergence"] != original["earliest_divergence"]
    ):
        raise PacketError("export did not reproduce the original finding")
    return rerun


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Check coverage and first observed divergence."
    )
    parser.add_argument(
        "directory", type=Path, help="folder with plan.json and observations.json"
    )
    parser.add_argument(
        "--export",
        type=Path,
        metavar="NEW_DIRECTORY",
        help="write and verify evidence through the first supported difference",
    )
    args = parser.parse_args(argv)
    try:
        result = (
            export_evidence(args.directory, args.export)
            if args.export is not None
            else inspect_evidence(args.directory)
        )
        sys.stdout.buffer.write(encode(result) + b"\n")
    except (OSError, ValueError, RecursionError, OverflowError) as error:
        print(f"read-model-audit: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
