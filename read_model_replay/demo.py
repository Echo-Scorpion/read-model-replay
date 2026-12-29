"""Deterministic, offline demonstrations with a second, action-level replay."""

import argparse
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import zlib

from .audit import audit, fingerprint
from .inventory import Movement, StockStore, Viewer
from .ledger import Ledger
from .packets import encode, read_document, write_new
from .profile import PacketError, Snapshot, fields
from .rollout import transfer
from .transport import reconstruct

SCENARIOS = (
    "clean",
    "boundary",
    "restart",
    "shared",
    "gap",
    "codec",
    "wire",
    "stale",
    "jobs",
    "journey",
    "late",
)


class _ListProjection:
    """Current implementation in the example, independent of the paged SQL adapter."""

    def __init__(self, facts: Ledger):
        self.scope = facts.scope
        self.revision = 7
        self.rows = [
            {"part": "0001", "qty": str(facts.opening)},
            {"part": "A-1", "qty": "0"},
            {"part": "A.1", "qty": "0"},
            {"part": "Z", "qty": None},
            {"part": "blank"},
            {"part": "scale", "qty": "0.00"},
        ]

    def receive(self, quantity: int):
        self.rows[0]["qty"] = str(int(self.rows[0]["qty"]) + quantity)
        self.revision += 1

    def read(self) -> Snapshot:
        rows = deepcopy(self.rows)
        return {
            "scope": self.scope,
            "revision": self.revision,
            "pages": [rows[i : i + 2] for i in range(0, len(rows), 2)],
        }


def _require(condition: bool, step: str):
    if not condition:
        raise RuntimeError(f"unexpected adapter outcome during {step}")


def _jobs(seed: int) -> tuple[dict, dict]:
    # Separate allocation decisions. The line with the smaller allocation must stay first.
    offset = seed % 31

    def view(a, b):
        return {
            "scope": "jobs",
            "revision": 1,
            "pages": [
                [
                    {"part": "J0002", "qty": str(a + offset)},
                    {"part": "J0006", "qty": str(b + offset)},
                ]
            ],
        }

    checks, observed = [], []
    for key in ("schedule", "refresh"):
        checks.append(dict(id=key, stage="assignment", event=key, truth=view(3, 7)))
        observed.append(
            dict(
                id=key,
                reference=view(3, 7),
                candidate=view(7, 3) if key == "schedule" else view(3, 7),
            )
        )
    case = f"jobs-{seed}"
    return (
        dict(
            format="plan/1",
            case=case,
            history="complete",
            policy="ordered",
            checks=checks,
        ),
        dict(format="observations/1", case=case, checks=observed),
    )


def _observe(
    store: StockStore, reference: _ListProjection, facts: Ledger, fault: str
) -> tuple[list, bytes]:
    seen = []

    def record(key, state, *, old=None, recovered=None):
        row = {
            "id": key,
            "reference": reference.read() if old is None else deepcopy(old),
            "candidate": deepcopy(state),
        }
        if recovered is not None:
            row["wire_hex"] = recovered.hex()
        seen.append(row)

    opening = store.read(2)
    if fault == "boundary":
        a, b, _ = opening["pages"]
        a[1], b[0] = b[0], a[1]
    record("opening", opening)
    first, second, third = facts.receipts
    receipt = Movement(facts.scope, "r1", 7, 8, "0001", first)
    _require(
        store.apply(receipt, interrupt="before_commit") == "interrupted",
        "pre-commit cut",
    )
    record("before", store.read(2))
    _require(
        store.apply(receipt, interrupt="after_commit") == "reply_lost",
        "post-commit cut",
    )
    reference.receive(first)
    record("committed", store.read(2))
    store.restart()
    resumed = store.read(2)
    if fault in ("restart", "shared"):
        resumed["pages"][0][0]["qty"] = str(facts.opening)
    record("restart", resumed, old=resumed if fault == "shared" else None)
    _require(store.apply(receipt) == "duplicate", "retry")
    record("duplicate", store.read(2))
    gap = Movement(facts.scope, "r3", 9, 10, "0001", third)
    _require(store.apply(gap) == "resync", "gap")
    before = store.read(2)
    record("gap", before)
    reference.receive(second)
    reference.receive(third)
    store.resync(reference.read())
    fresh = store.read(2)
    if fault != "gap":
        record("resync", fresh)
    closing_view = store.read(2)
    if fault == "gap":
        closing_view["pages"] = before["pages"]
    record("closing", closing_view)

    wire = reconstruct(fresh, fault=fault if fault in ("wire", "codec") else None)
    record("decoded", wire.view, recovered=wire.recovered)
    ui = Viewer()
    cached = ui.request(facts.scope, 10, "archive")
    _require(ui.finish(cached, fresh), "cache return")
    visible = ui.visible
    record("cached", visible)
    late = ui.request(facts.scope, 10, "archive")
    current = ui.request(facts.scope, 10, "live")
    empty = {"scope": facts.scope, "revision": 10, "pages": []}
    record("switch", visible if fault == "stale" else ui.visible, old=empty)
    _require(ui.finish(current, wire.view), "current response")
    record("display", ui.visible)
    _require(not ui.finish(late, {**before, "revision": 10}), "late response")
    _require(not ui.cancel(late), "late cleanup")
    record("late", ui.visible)
    latest = ui.request(facts.scope, 10, "live")
    _require(ui.finish(latest, store.read(2)), "refresh")
    record("refresh", ui.visible)
    return seen, wire.submitted


def _navigate(
    store: StockStore, reference: _ListProjection, facts: Ledger, fault: str
) -> tuple[list, bytes]:
    """Run a search, retry after two cuts and deliver a response from the old request."""
    seen = []
    ui = Viewer()

    def record(key, state, *, old=None):
        seen.append(
            dict(
                id=key,
                reference=reference.read() if old is None else old,
                candidate=state,
            )
        )

    def show(state):
        token = ui.request(state["scope"], state["revision"], "inventory")
        _require(ui.finish(token, state), "show inventory")
        return ui.visible

    original = store.read(2)
    record("initial", show(original))
    delayed = ui.request(facts.scope, 7, "inventory")
    narrow = {
        "scope": facts.scope + "/part=0001",
        "revision": 7,
        "pages": [[row.copy() for row in reference.rows if row["part"] == "0001"]],
    }
    record("narrow", show(store.read(2, part="0001")), old=narrow)
    record("restore", show(store.read(2)))

    receipt = Movement(facts.scope, "r1", 7, 8, "0001", facts.receipts[0])
    with closing(StockStore(store.path)) as observer:
        outcome = store.apply(
            receipt,
            interrupt="before_commit",
            after_stage=lambda: record("staged", observer.read(2)),
        )
    _require(outcome == "interrupted", "interrupted write")
    record("rollback", store.read(2))
    _require(
        store.apply(receipt, interrupt="after_commit") == "reply_lost", "lost reply"
    )
    reference.receive(receipt.units)
    store.restart()
    record("reopen", store.read(2))
    _require(store.apply(receipt) == "duplicate", "receipt retry")
    record("deduplicate", store.read(2))

    delivery = transfer(store.read(2), producer=2, consumer=2)
    record("decoded", delivery.view)
    seen[-1]["wire_hex"] = delivery.recovered.hex()
    current = ui.request(facts.scope, 8, "replacement")
    record("first", ui.visible, old=dict(scope=facts.scope, revision=8, pages=[]))
    _require(ui.finish(current, delivery.view), "current display")
    record("visible", ui.visible)
    _require(not ui.finish(delayed, original), "delayed success")
    _require(not ui.fail(delayed, "obsolete"), "delayed error")
    _require(not ui.cancel(delayed), "delayed cleanup")
    visible = ui.visible
    if fault == "late":
        # Simulate a view layer overwriting only rows while retaining the current label.
        visible["pages"] = original["pages"]
    record("late", visible)
    record("refresh", show(store.read(2)))
    return seen, delivery.submitted


def capture(scenario: str, seed: int = 0) -> tuple[dict, dict]:
    """Run from opening facts in a new temporary store, returning two separate streams."""
    if scenario not in SCENARIOS:
        raise ValueError("unknown scenario")
    facts = Ledger(seed)
    if scenario == "jobs":
        return _jobs(seed)
    navigation = scenario in ("journey", "late")
    plan = facts.navigation() if navigation else facts.plan()
    run = _navigate if navigation else _observe
    reference = _ListProjection(facts)
    with TemporaryDirectory() as temp:
        with closing(StockStore(Path(temp) / "stock.db", reference.read())) as store:
            seen, original_bytes = run(store, reference, facts, scenario)
    # Compression must recover exactly what was submitted. Business truth is independent.
    next(c for c in plan["checks"] if c["id"] == "decoded")["wire_hex"] = (
        original_bytes.hex()
    )
    return plan, {"format": "observations/1", "case": plan["case"], "checks": seen}


def _documents(scenario, seed):
    plan, observed = capture(scenario, seed)
    result = audit(plan, observed)
    docs = {
        "plan.json": plan,
        "observations.json": observed,
        "recipe.json": {"format": "demo/1", "scenario": scenario, "seed": seed},
    }
    # A v1 packet cannot represent coverage gaps or a byte-only mismatch.
    if (
        result["complete"]
        and (result["first_observed"] or {}).get("field") != "wire_bytes"
    ):
        docs["input.json"] = {
            "policy": plan["policy"],
            "frames": [
                {
                    "event": p["event"],
                    "truth": p["truth"],
                    "reference": o["reference"],
                    "candidate": o["candidate"],
                }
                for p, o in zip(plan["checks"], observed["checks"], strict=True)
            ],
        }
    return docs, result


def save(scenario: str, seed: int, destination: str | Path) -> dict:
    documents, report = _documents(scenario, seed)
    write_new(Path(destination), documents)
    return report


def reproduce(directory: str | Path) -> dict:
    """Re-execute a versioned recipe. Never execute an arbitrary input command."""
    root = Path(directory)
    recipe = read_document(root / "recipe.json")
    fields(recipe, {"format", "scenario", "seed"}, "recipe")
    if recipe["format"] != "demo/1":
        raise PacketError("unknown demo recipe")
    docs, report = _documents(recipe["scenario"], recipe["seed"])
    for name, expected in docs.items():
        if fingerprint(read_document(root / name)) != fingerprint(expected):
            raise PacketError(f"could not reproduce {name}")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Exercise a fictional read from source to display."
    )
    parser.add_argument(
        "directory", type=Path, help="new destination or existing replay directory"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--scenario", choices=SCENARIOS)
    group.add_argument(
        "--replay", action="store_true", help="rerun the saved recipe in fresh storage"
    )
    parser.add_argument("--seed", type=int)
    args = parser.parse_args(argv)
    if args.replay and args.seed is not None:
        parser.error("replay takes the seed from recipe.json")
    try:
        result = (
            reproduce(args.directory)
            if args.replay
            else save(args.scenario, args.seed or 0, args.directory)
        )
        sys.stdout.buffer.write(encode(result) + b"\n")
    except (
        ValueError,
        OSError,
        RecursionError,
        OverflowError,
        RuntimeError,
        sqlite3.Error,
        zlib.error,
    ) as error:
        print(f"read-model-demo: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
