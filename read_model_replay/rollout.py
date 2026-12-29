"""A fictional two-version adapter. Version 2 can read and emit version 1."""

import zlib

from .packets import decode, encode
from .profile import PacketError, Row, Snapshot, fields, snapshot
from .transport import Reconstruction, recover


def _known(version: int) -> int:
    if type(version) is not int or version not in (1, 2):
        raise PacketError("participant must support version 1 or 2")
    return version


def _unpack(row: list) -> Row:
    if not isinstance(row, list) or len(row) not in (1, 2):
        raise PacketError("expected one or two cells")
    return {"part": row[0]} if len(row) == 1 else {"part": row[0], "qty": row[1]}


def read_view(raw: bytes, *, consumer: int) -> Snapshot:
    data = decode(raw)
    fields(data, {"format", "scope", "revision", "pages"}, "selection")
    version = data.pop("format")
    _known(consumer)
    if version == "selection/2" and consumer == 2:
        pages = data["pages"]
        if not isinstance(pages, list) or not all(
            isinstance(page, list) for page in pages
        ):
            raise PacketError("invalid selection pages")
        data["pages"] = [[_unpack(row) for row in page] for page in pages]
    elif version != "selection/1":
        raise PacketError("unsupported selection format for reader")
    snapshot(data)
    return data


def transfer(view: Snapshot, *, producer: int, consumer: int) -> Reconstruction:
    """Negotiate a lossless representation. An omitted cell differs from a null cell."""
    snapshot(view)
    version = min(_known(producer), _known(consumer))
    message = {"format": f"selection/{version}", **view}
    if version == 2:
        message["pages"] = [
            [[r["part"], r["qty"]] if "qty" in r else [r["part"]] for r in page]
            for page in view["pages"]
        ]
    raw = encode(message)
    compressed = zlib.compress(raw)
    recovered = recover(compressed)
    return Reconstruction(
        raw, compressed, recovered, read_view(recovered, consumer=consumer)
    )
