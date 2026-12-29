"""Time a verified JSON/zlib input only. Evidence is rechecked on every invocation."""

import argparse
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter_ns
import zlib

from .audit import audit, fingerprint
from .comparison import compare
from .inventory import Viewer
from .packets import decode, encode, read_document
from .transport import recover


def _stats(values):
    return {"min": min(values), "median": median(values), "max": max(values)}


def measure(
    plan: dict,
    observations: dict,
    check: str,
    samples: int,
    *,
    decoder=decode,
    clock=perf_counter_ns,
) -> dict:
    """Measure one named input. A repeat that fails discards the entire timing set."""
    if type(samples) is not int or samples < 1:
        raise ValueError("positive sample count required")
    decision = audit(plan, observations)
    evidence = {
        name: decision[name] for name in ("case", "plan_sha256", "observations_sha256")
    }
    evidence["check"] = check

    def reject(reason, difference=None):
        return dict(
            evidence,
            benchmark_allowed=False,
            status="blocked",
            reason=reason,
            difference=difference,
        )

    if not decision["benchmark_allowed"]:
        return reject(decision["status"], decision["first_observed"])
    index = next((i for i, p in enumerate(plan["checks"]) if p["id"] == check), None)
    if index is None or "wire_hex" not in plan["checks"][index]:
        return reject("no byte evidence for that check")
    # A decoder can reuse caller-owned buffers between samples. Freeze the
    # comparison before invoking it, even if it later restores the originals.
    policy = plan["policy"]
    step = deepcopy(plan["checks"][index])
    actual = observations["checks"][index]
    reference = deepcopy(actual["reference"])
    # Copy the input. An equally decoded but different byte stream is another workload.
    raw = encode(actual["candidate"])
    if raw != bytes.fromhex(step["wire_hex"]):
        return reject("the tested JSON input differs from the submitted bytes")
    evidence["input_sha256"] = sha256(raw).hexdigest()
    times = {
        name: []
        for name in (
            "prepare",
            "encode",
            "compress",
            "decompress",
            "decode",
            "reconstruct",
            "total",
            "verify",
        )
    }

    for run in range(samples + 1):
        # Run zero establishes this exact pipeline's correctness without a timer.
        now = clock if run else lambda: 0
        start = now()
        source = decode(raw)
        prepared = now()
        submitted = encode(source)
        encoded = now()
        frame = zlib.compress(submitted)
        compressed = now()
        recovered = recover(frame)
        uncompressed = now()
        view = decoder(recovered)
        decoded = now()
        viewer = Viewer()
        request = viewer.request(
            step["truth"]["scope"], step["truth"]["revision"], "benchmark"
        )
        accepted = viewer.finish(request, view)
        shown = viewer.visible if accepted else view
        end = now()
        if submitted != raw or recovered != raw:
            return reject("wire bytes changed")
        result = compare(
            {
                "policy": policy,
                "frames": [
                    {
                        "event": step["event"],
                        "truth": step["truth"],
                        "reference": reference,
                        "candidate": shown,
                    }
                ],
            }
        )
        if not result.benchmark_allowed:
            return reject("reconstructed view changed", result.as_dict())
        if not accepted:
            return reject("viewer rejected this selection")
        verified = now()
        if run:
            for name, elapsed in (
                ("prepare", prepared - start),
                ("encode", encoded - prepared),
                ("compress", compressed - encoded),
                ("decompress", uncompressed - compressed),
                ("decode", decoded - uncompressed),
                ("reconstruct", end - decoded),
                ("total", end - start),
                ("verify", verified - end),
            ):
                times[name].append(elapsed)
    if (
        fingerprint(plan) != evidence["plan_sha256"]
        or fingerprint(observations) != evidence["observations_sha256"]
    ):
        return reject("captured evidence changed during measurement")
    return dict(
        evidence,
        status="measured",
        benchmark_allowed=True,
        pipeline="JSON + zlib + display"
        if decoder is decode
        else "JSON + zlib + supplied decoder + display",
        python=platform.python_version(),
        zlib=zlib.ZLIB_RUNTIME_VERSION,
        samples=samples,
        original_bytes=len(raw),
        stored_bytes=len(frame),
        nanoseconds={name: _stats(values) for name, values in times.items()},
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--check", default="decoded")
    parser.add_argument("--samples", type=int, default=11)
    args = parser.parse_args(argv)
    try:
        report = measure(
            read_document(args.directory / "plan.json"),
            read_document(args.directory / "observations.json"),
            args.check,
            args.samples,
        )
        sys.stdout.buffer.write(encode(report) + b"\n")
        return 0 if report["benchmark_allowed"] else 1
    except (ValueError, OSError, RecursionError, OverflowError, zlib.error) as error:
        print(f"read-model-benchmark: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
