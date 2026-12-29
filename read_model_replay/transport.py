"""One example transport. Verify the recovered input bytes and decoded meaning separately."""

from dataclasses import dataclass
import zlib

from .packets import decode, encode
from .profile import PacketError, Snapshot, snapshot


@dataclass(frozen=True, slots=True)
class Reconstruction:
    submitted: bytes
    compressed: bytes
    recovered: bytes
    view: Snapshot


def recover(frame: bytes) -> bytes:
    stream = zlib.decompressobj()
    data = stream.decompress(frame) + stream.flush()
    if stream.unused_data or stream.unconsumed_tail or not stream.eof:
        raise PacketError("expected exactly one complete zlib stream")
    return data


def reconstruct(source: Snapshot, *, fault: str | None = None) -> Reconstruction:
    """The fault switches model a bad decoder and a byte-changing transport."""
    if fault not in {None, "codec", "wire"}:
        raise ValueError("invalid reconstruction fault")
    snapshot(source)
    submitted = encode(source)
    frame = zlib.compress(submitted)
    recovered = recover(frame)
    if fault == "wire":
        recovered += b" "  # JSON values still agree
    view = decode(recovered)
    if fault == "codec":
        for page in view["pages"]:
            for row in page:
                if "qty" in row and row["qty"] is None:
                    del row["qty"]
    snapshot(view)
    return Reconstruction(submitted, frame, recovered, view)
