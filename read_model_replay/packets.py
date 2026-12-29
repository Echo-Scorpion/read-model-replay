"""Strict JSON and explicit, non-overwriting evidence export."""

import json
from pathlib import Path
from typing import Any

from .comparison import Decision, compare, failing_prefix
from .profile import Packet, PacketError, validate


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise PacketError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _invalid(token):
    raise PacketError(f"invalid JSON number {token}")


def decode(raw: bytes) -> Any:
    return json.loads(
        raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_invalid
    )


def encode(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


def read_document(path: Path) -> Any:
    if path.is_symlink() or not path.is_file():
        raise PacketError(f"expected an ordinary file at {path}")
    return decode(path.read_bytes())


def read_packet(directory: str | Path) -> Packet:
    packet = read_document(Path(directory) / "input.json")
    validate(packet)
    return packet


def output_path(destination: str | Path, *sources: Path) -> Path:
    """Check the original directory entry before resolving aliases and normalizing '..'."""
    path = Path(destination)
    if path.is_symlink() or path.is_junction():
        raise PacketError("choose a fresh directory name without a link or junction")
    out = path.resolve()
    if any(out.is_relative_to(root) for root in sources):
        raise PacketError("export must be outside the input directories")
    return out


def write_new(directory: Path, documents: dict[str, object]) -> None:
    """Write a fresh evidence directory. Refuse even an empty existing destination."""
    if any(Path(name).name != name or name in {".", "..", ""} for name in documents):
        raise PacketError("expected a filename within the new directory")
    directory = output_path(directory)
    raw = {name: encode(value) + b"\n" for name, value in documents.items()}
    directory.mkdir(parents=True, exist_ok=False)
    written = []
    try:
        for name, content in raw.items():
            path = directory / name
            with path.open("xb") as output:
                written.append(path)
                output.write(content)
            if path.read_bytes() != content:
                raise OSError(f"readback failed for {path}")
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        directory.rmdir()
        raise


def export_prefix(source: str | Path, destination: str | Path) -> Decision:
    """Reopen the input, export a new standalone packet and recheck the saved bytes."""
    root = Path(source).resolve(strict=True)
    out = output_path(destination, root)
    packet = read_packet(root)
    result = compare(packet)
    prefix = failing_prefix(packet, result)
    write_new(out, {"input.json": prefix})
    if compare(read_packet(out)) != result:
        raise PacketError("export did not reproduce the original decision")
    return result
