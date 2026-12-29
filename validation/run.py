"""Verify the independent desk tests in-process or via a fresh CLI for each observation."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from read_model_replay import compare, export_prefix, read_packet
from read_model_replay.audit import audit, export_evidence
from read_model_replay.packets import decode, encode, write_new
from verify import compare as exact

from .heldout import equal, histories


def _partial(case, root):
    plan = dict(
        format="plan/1",
        case=case.name,
        policy=case.packet["policy"],
        history="snapshot_only",
        checks=[],
    )
    observed = dict(format="observations/1", case=case.name, checks=[])
    for entry in case.packet["frames"]:
        key = entry["event"]
        plan["checks"].append(
            dict(id=key, event=key, stage="reconciliation", truth=entry["truth"])
        )
        observed["checks"].append(
            dict(id=key, reference=entry["reference"], candidate=entry["candidate"])
        )
    write_new(root / "partial", {"plan.json": plan, "observations.json": observed})
    replay = export_evidence(root / "partial", root / "partial prefix")
    for diagnosis in (audit(plan, observed), replay):
        exact(None, diagnosis["earliest_divergence"])
        exact(False, diagnosis["benchmark_allowed"])
        exact(False, diagnosis["complete"])
        first = diagnosis["first_observed"]
        exact(case.expected["checked"], first["plan_index"])
        for field in ("event", "side", "field", "expected", "actual", "page", "row"):
            exact(case.expected[field], first[field])
    # Repair the visible rows. Evidence for the missing interval is still missing.
    for row, truth in zip(observed["checks"], plan["checks"], strict=True):
        row["reference"] = row["candidate"] = truth["truth"]
    fixed = audit(plan, observed)
    exact("incomplete", fixed["status"])
    exact(False, fixed["benchmark_allowed"])


def _run(source, out, command):
    if command:
        result = subprocess.run(
            [*command, source, *(["--export", out] if out else [])],
            capture_output=True,
            timeout=30,
        )
        if result.returncode or result.stderr:
            raise ValueError(result.stderr.decode("utf-8", "replace")[:500])
        return decode(result.stdout)
    if out is not None:
        return export_prefix(source, out).as_dict()
    return compare(read_packet(source)).as_dict()


def check_cases(command=None):
    report = dict(
        correct=0,
        blocked=0,
        clean=0,
        partial=0,
        reproduced=0,
        false_approvals=0,
        false_alarms=0,
    )
    with TemporaryDirectory(prefix="observed cases ") as temp:
        for case in histories():
            root = Path(temp) / case.name
            source = root / "packet"
            out = root / "minimal prefix"
            expected = case.expected
            clean = expected["benchmark_allowed"]
            try:
                raw = encode(case.packet)
                write_new(source, {"input.json": case.packet})
                actual = _run(source, None if clean else out, command)
                if clean and not actual["benchmark_allowed"]:
                    report["false_alarms"] += 1
                if not clean and actual["benchmark_allowed"]:
                    report["false_approvals"] += 1
                exact(expected, actual)
                exact(["input.json"], [p.name for p in source.iterdir()])
                exact(raw + b"\n", (source / "input.json").read_bytes())
                if not clean:
                    index = expected["checked"]
                    prefix = read_packet(out)
                    exact(case.packet["frames"][:index], prefix["frames"])
                    exact(case.packet["policy"], prefix["policy"])
                    exact(expected, _run(out, None, command))
                    if index > 1:
                        shorter = {**prefix, "frames": prefix["frames"][:-1]}
                        exact(equal(index - 1), compare(shorter).as_dict())
                    report["reproduced"] += 1
                    # Even after appending a clean event the label must not move.
                    fixed = deepcopy(case.packet)
                    for row in fixed["frames"]:
                        row["reference"] = row["candidate"] = row["truth"]
                    exact(equal(len(fixed["frames"])), compare(fixed).as_dict())
                    healed = {
                        **case.packet,
                        "frames": case.packet["frames"] + [fixed["frames"][-1]],
                    }
                    exact(expected, compare(healed).as_dict())
                if case.partial:
                    _partial(case, root)
                    report["partial"] += 1
                report["clean" if clean else "blocked"] += 1
                report["correct"] += 1
            except Exception as error:
                raise ValueError(f"{case.name} failed: {error}") from error
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--cli", action="store_true", help="run 180 serial fresh processes"
    )
    mode.add_argument(
        "--installed",
        type=Path,
        metavar="PYTHON",
        help="use isolated interpreter for CLI",
    )
    args = parser.parse_args()
    cmd = None
    if args.installed:
        cmd = [args.installed.absolute(), "-I", "-B", "-m", "read_model_replay"]
    elif args.cli:
        cmd = [sys.executable, "-B", "-m", "read_model_replay"]
    results = check_cases(cmd)
    exact(
        {
            "correct": 100,
            "blocked": 80,
            "clean": 20,
            "partial": 10,
            "reproduced": 80,
            "false_approvals": 0,
            "false_alarms": 0,
        },
        results,
    )
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
