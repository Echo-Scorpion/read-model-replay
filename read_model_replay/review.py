"""Review a reported v1 failure, its standalone prefix and the proposed correction."""

import argparse
from pathlib import Path
import sys

from .audit import fingerprint
from .comparison import compare, failing_prefix
from .packets import encode, output_path, read_document, read_packet, write_new
from .profile import Packet, PacketError


def _expectations(packet: Packet):
    return packet["policy"], [(f["event"], f["truth"]) for f in packet["frames"]]


def _run(packet: Packet, fix: Packet, *, receipt: bool):
    if _expectations(packet) != _expectations(fix):
        raise PacketError(
            "the correction changed the policy, events or expected answers"
        )
    finding = compare(packet)
    prefix = failing_prefix(packet, finding)
    fixed = compare(fix)
    if not fixed.benchmark_allowed:
        raise PacketError(f"correction still differs at frame {fixed.checked}")
    rerun = compare(prefix)
    if rerun != finding:
        raise PacketError("the saved prefix did not reproduce the finding")
    report = {
        "finding": finding.as_dict(),
        "rerun": rerun.as_dict(),
        "correction": fixed.as_dict(),
    }
    if receipt:
        report.update(
            format="review/1",
            source_sha256=fingerprint(packet),
            prefix_sha256=fingerprint(prefix),
            correction_sha256=fingerprint(fix),
        )
    return prefix, report


def verify_receipt(
    source: str | Path, destination: str | Path, corrected: str | Path
) -> dict:
    """Recompute against all three packets. A digest alone never grants eligibility."""
    out = Path(destination)
    prefix, report = _run(read_packet(source), read_packet(corrected), receipt=True)
    saved = read_packet(out)
    if (
        saved != prefix
        or compare(saved).as_dict() != report["rerun"]
        or fingerprint(read_document(out / "review.json")) != fingerprint(report)
    ):
        raise PacketError("review receipt does not match these packets")
    return report


def review(
    source: str | Path,
    destination: str | Path,
    corrected: str | Path,
    *,
    receipt: bool = False,
) -> dict:
    """Require a correction of the same workload. Preserve both input directories."""
    old, new = Path(source).resolve(strict=True), Path(corrected).resolve(strict=True)
    out = output_path(destination, old, new)
    prefix, report = _run(read_packet(old), read_packet(new), receipt=receipt)
    documents = {"input.json": prefix}
    if receipt:
        documents["review.json"] = report
    write_new(out, documents)
    if receipt:
        return verify_receipt(old, out, new)
    if compare(read_packet(out)).as_dict() != report["rerun"]:
        raise PacketError("the saved prefix did not reproduce the finding")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("failure", type=Path)
    parser.add_argument("correction", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--export", type=Path, metavar="NEW_DIRECTORY")
    action.add_argument("--verify-receipt", type=Path, metavar="SAVED_DIRECTORY")
    parser.add_argument(
        "--receipt", action="store_true", help="also save and recheck review.json"
    )
    args = parser.parse_args(argv)
    try:
        if args.verify_receipt is not None:
            if args.receipt:
                parser.error("--receipt requires --export")
            report = verify_receipt(args.failure, args.verify_receipt, args.correction)
        else:
            report = review(
                args.failure, args.export, args.correction, receipt=args.receipt
            )
        sys.stdout.buffer.write(encode(report) + b"\n")
    except (OSError, ValueError, OverflowError, RecursionError) as error:
        print(f"read-model-review: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
