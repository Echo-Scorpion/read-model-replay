"""Closed v1 JSON profile. Do not silently drop a new column or coerce a number."""

from typing import Literal, NotRequired, TypedDict


class PacketError(ValueError):
    """The input cannot support a decision under the requested profile."""


class Row(TypedDict):
    part: str
    qty: NotRequired[str | None]


class Snapshot(TypedDict):
    scope: str
    revision: int
    pages: list[list[Row]]


class Frame(TypedDict):
    event: str
    truth: Snapshot
    reference: Snapshot
    candidate: Snapshot


class Packet(TypedDict):
    policy: Literal["ordered", "bag"]
    frames: list[Frame]


def fields(value: object, required: set[str], path: str) -> None:
    if not isinstance(value, dict) or value.keys() != required:
        raise PacketError(f"{path} expects exactly {', '.join(sorted(required))}")


def text(value: object, path: str) -> None:
    if not isinstance(value, str):
        raise PacketError(f"{path} expects text")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise PacketError(f"{path} contains invalid Unicode") from error


def snapshot(value: Snapshot, path: str = "snapshot") -> None:
    fields(value, {"scope", "revision", "pages"}, path)
    text(value["scope"], f"{path}.scope")
    if type(value["revision"]) is not int:
        raise PacketError(f"{path}.revision expects an integer")
    if not isinstance(value["pages"], list):
        raise PacketError(f"{path}.pages expects an array")
    for page_index, page in enumerate(value["pages"], 1):
        at = f"{path}, page {page_index}"
        if not isinstance(page, list):
            raise PacketError(f"{at} expects an array")
        for index, row in enumerate(page, 1):
            where = f"{at}, row {index}"
            if (
                not isinstance(row, dict)
                or "part" not in row
                or row.keys() - {"part", "qty"}
            ):
                raise PacketError(f"{where} expects part and optionally qty")
            text(row["part"], f"{where}.part")
            if "qty" in row and row["qty"] is not None:
                text(row["qty"], f"{where}.qty")


def validate(packet: Packet) -> None:
    fields(packet, {"policy", "frames"}, "packet")
    if packet["policy"] not in ("ordered", "bag"):
        raise PacketError("policy expects ordered or bag")
    if not isinstance(packet["frames"], list) or not packet["frames"]:
        raise PacketError("frames expects a nonempty array")
    for index, frame in enumerate(packet["frames"], 1):
        path = f"frame {index}"
        fields(frame, {"event", "truth", "reference", "candidate"}, path)
        text(frame["event"], f"{path}.event")
        for name in ("truth", "reference", "candidate"):
            snapshot(frame[name], f"{path}.{name}")
