"""Fictional inventory consumer for controlled durability and display tests.

One SQLite file represents one ordered selection in one scope. This example
has one line per part and applies integer receipts. The v1 comparator has
neither restriction.
"""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote

from .profile import Row, Snapshot, snapshot, text


_ORIGINAL_STORE = 0x524D5231
_RECOVERY_STORE = 0x524D5232


@dataclass(frozen=True, slots=True)
class Movement:
    scope: str
    key: str
    base: int
    target: int
    part: str
    units: int

    def __post_init__(self):
        if not all(isinstance(s, str) and s for s in (self.scope, self.key, self.part)):
            raise ValueError("receipt needs a scope, key and part")
        if any(type(n) is not int for n in (self.base, self.target, self.units)):
            raise ValueError("integer receipt and revisions required")
        if self.units <= 0 or self.target <= self.base:
            raise ValueError("expected positive receipt and advancing revision")


class StockStore:
    """Create a new test store from a snapshot or reopen one of this demo's stores."""

    def __init__(self, path: Path, opening: Snapshot | None = None):
        self.path = Path(path).absolute()
        if opening is not None:
            snapshot(opening)
            self.path.touch(exist_ok=False)
        self._db = self._connect()
        try:
            if opening is None:
                version = self._db.execute("PRAGMA application_id").fetchone()[0]
                if version not in (_ORIGINAL_STORE, _RECOVERY_STORE):
                    raise ValueError("expected a replay store")
            else:
                self._db.execute("PRAGMA journal_mode=WAL")
                with self._db:
                    self._db.execute("BEGIN IMMEDIATE")
                    self._db.execute(f"PRAGMA application_id={_RECOVERY_STORE}")
                    self._db.execute(
                        "CREATE TABLE selection(scope TEXT, revision INTEGER, required_revision INTEGER)"
                    )
                    self._db.execute(
                        "CREATE TABLE stock(slot INTEGER PRIMARY KEY, part TEXT UNIQUE, "
                        "present INTEGER, qty TEXT)"
                    )
                    self._db.execute(
                        "CREATE TABLE receipts(id TEXT PRIMARY KEY, base INTEGER, "
                        "target INTEGER, part TEXT, units INTEGER)"
                    )
                    self._replace(opening)
        except BaseException:
            self.close()
            raise

    def _connect(self):
        return sqlite3.connect(
            self.path.as_uri() + "?mode=rw", uri=True, isolation_level=None
        )

    def close(self) -> None:
        self._db.close()

    def restart(self) -> None:
        self.close()
        self._db = self._connect()

    def _begin(self, *, write: bool) -> sqlite3.Connection:
        # A nested BEGIN IMMEDIATE can acquire a write lock before failing.
        # Reject it before executing SQL or entering the rollback context.
        if self._db.in_transaction:
            raise sqlite3.OperationalError(
                "nested operation requires a separate stock connection"
            )
        self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        return self._db

    def _selection(self) -> tuple[str, int, int | None]:
        row = self._db.execute("SELECT * FROM selection").fetchone()
        return (row[0], row[1], None) if len(row) == 2 else row

    def _record_gap(self, target: int) -> None:
        # Upgrade the demo file only if it needs to remember a gap. The ID
        # and the new lower bound commit together. Older readers reject this ID.
        version = self._db.execute("PRAGMA application_id").fetchone()[0]
        if version == _ORIGINAL_STORE:
            self._db.execute(
                "ALTER TABLE selection ADD COLUMN required_revision INTEGER"
            )
            self._db.execute(f"PRAGMA application_id={_RECOVERY_STORE}")
        self._db.execute("UPDATE selection SET required_revision=?", (target,))

    def _replace(self, data: Snapshot):
        self._db.execute("DELETE FROM selection")
        self._db.execute(
            "INSERT INTO selection(scope, revision) VALUES (?,?)",
            (data["scope"], data["revision"]),
        )
        self._db.execute("DELETE FROM stock")
        rows = (r for page in data["pages"] for r in page)
        self._db.executemany(
            "INSERT INTO stock VALUES (?,?,?,?)",
            (
                (i, row["part"], "qty" in row, row.get("qty"))
                for i, row in enumerate(rows)
            ),
        )

    def resync(self, fresh: Snapshot) -> None:
        """Recover a missing interval from a complete newer authorized snapshot."""
        snapshot(fresh)
        with self._begin(write=True):
            scope, revision, required = self._selection()
            if fresh["scope"] != scope or fresh["revision"] <= revision:
                raise ValueError("replacement must advance the same scope")
            if required is not None and fresh["revision"] < required:
                raise ValueError(f"replacement must cover revision {required}")
            self._replace(fresh)

    def read(
        self,
        width: int,
        *,
        part: str | None = None,
        after_first: Callable[[], object] | None = None,
    ) -> Snapshot:
        """Pin metadata and every page to a single read transaction."""
        if type(width) is not int or width < 1:
            raise ValueError("positive page width required")
        if part is not None and not isinstance(part, str):
            raise ValueError("part filter must be text")
        pages = []
        with self._begin(write=False):
            scope, revision, _ = self._selection()
            if part is not None:
                scope = f"{scope}/part={quote(part, safe='')}"
            cursor = -1
            while True:
                page: list[Row] = []
                for slot, row_part, present, qty in self._db.execute(
                    "SELECT slot, part, present, qty FROM stock WHERE slot > ? "
                    "AND (? IS NULL OR part = ?) ORDER BY slot LIMIT ?",
                    (cursor, part, part, width),
                ):
                    row: Row = {"part": row_part}
                    if present:
                        row["qty"] = qty
                    page.append(row)
                    cursor = slot
                if not page:
                    break
                pages.append(page)
                if len(pages) == 1 and after_first is not None:
                    after_first()
                if len(page) < width:
                    break
        return {"scope": scope, "revision": revision, "pages": pages}

    def _stage(self, move: Movement) -> str:
        scope, revision, required = self._selection()
        if scope != move.scope:
            return "wrong_scope"
        old = self._db.execute(
            "SELECT base, target, part, units FROM receipts WHERE id=?", (move.key,)
        ).fetchone()
        receipt = (move.base, move.target, move.part, move.units)
        if old is not None:
            return "duplicate" if old == receipt else "conflict"
        if required is not None or revision != move.base:
            # Keep the last committed view. Reject out-of-order changes until a
            # complete selection covers every newer revision already observed.
            if move.target > (revision if required is None else required):
                self._record_gap(move.target)
            return "resync"
        result = self._db.execute(
            "SELECT qty FROM stock WHERE part=?", (move.part,)
        ).fetchone()
        if not result or not re.fullmatch(r"0|[1-9][0-9]*", result[0] or ""):
            raise ValueError("receipt requires a known, nonnegative integer quantity")
        self._db.execute(
            "UPDATE stock SET qty=? WHERE part=?",
            (str(int(result[0]) + move.units), move.part),
        )
        self._db.execute("UPDATE selection SET revision=?", (move.target,))
        self._db.execute(
            "INSERT INTO receipts VALUES (?,?,?,?,?)", (move.key, *receipt)
        )
        return "applied"

    def apply(
        self,
        move: Movement,
        *,
        interrupt: str | None = None,
        after_stage: Callable[[], object] | None = None,
    ) -> str:
        """Commit receipt, content and revision together. Test cuts close the connection."""
        if interrupt not in (None, "before_commit", "after_commit"):
            raise ValueError("invalid interruption point")
        writer = self._begin(write=True)
        try:
            outcome = self._stage(move)
            if outcome == "applied" and after_stage is not None:
                after_stage()
                # A callback can reopen the store, rolling back the staged receipt.
                # A commit on the replacement connection would be a successful no-op.
                if writer is not self._db or not writer.in_transaction:
                    return "interrupted"
            if outcome == "applied" and interrupt == "before_commit":
                self.restart()  # close while the transaction is still open
                return "interrupted"
            writer.commit()
        except BaseException:
            if writer is self._db:
                writer.rollback()
            raise
        if outcome == "applied" and interrupt == "after_commit":
            self.restart()
            return "reply_lost"
        return outcome


@dataclass(frozen=True, slots=True, eq=False)
class Request:
    generation: int
    scope: str
    revision: int
    source: str


class Viewer:
    """A strict, per-instance display. First commit and async completion are separate."""

    def __init__(self):
        self._generation = 0
        self._owner = None
        self.phase = "idle"
        self.error = None
        self._visible = None

    @property
    def visible(self) -> Snapshot | None:
        return deepcopy(self._visible)

    def request(self, scope: str, revision: int, source: str) -> Request:
        loading: Snapshot = {"scope": scope, "revision": revision, "pages": []}
        snapshot(loading, "request")
        text(source, "request.source")
        self._generation += 1
        self._owner = Request(self._generation, scope, revision, source)
        self._visible = loading
        self.phase, self.error = "loading", None
        return self._owner

    def finish(self, token: Request, data: Snapshot) -> bool:
        if token is not self._owner or self.phase != "loading":
            return False
        snapshot(data)
        if data["scope"] != token.scope or data["revision"] != token.revision:
            return False
        self._visible = deepcopy(data)
        self.phase = "ready"
        return True

    def fail(self, token: Request, error: str) -> bool:
        if token is not self._owner or self.phase != "loading":
            return False
        self.phase, self.error = "error", error
        return True

    def cancel(self, token: Request) -> bool:
        if token is not self._owner:
            return False
        self._owner = self._visible = self.error = None
        self.phase = "idle"
        return True
