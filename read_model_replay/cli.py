"""CLI for the original single-packet protocol."""

import argparse
from pathlib import Path
import sys

from .comparison import compare
from .packets import encode, export_prefix, read_packet


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Locate the first difference against reviewed truth."
    )
    parser.add_argument("directory", type=Path, help="directory containing input.json")
    parser.add_argument(
        "--export",
        type=Path,
        metavar="NEW_DIRECTORY",
        help="write and verify the shortest failing prefix outside the input",
    )
    args = parser.parse_args(argv)
    try:
        if args.export is not None:
            result = export_prefix(args.directory, args.export)
        else:
            result = compare(read_packet(args.directory))
        sys.stdout.buffer.write(encode(result.as_dict()) + b"\n")
    except (ValueError, OSError, RecursionError, OverflowError) as error:
        print(f"read-model-replay: {error}", file=sys.stderr)
        return 2
    return 0
