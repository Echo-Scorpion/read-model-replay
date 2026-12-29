"""Hand-derived plans for the fictional demo. No storage, codec or display imports."""

from dataclasses import dataclass

from .profile import Snapshot


@dataclass(frozen=True, slots=True)
class Ledger:
    """An opening count, one acknowledged receipt and two later receipts."""

    seed: int

    def __post_init__(self):
        if type(self.seed) is not int or not 0 <= self.seed < 2**32:
            raise ValueError("seed must be an unsigned 32-bit integer")

    @property
    def scope(self) -> str:
        return f"aisle-{1 + self.seed % 17}"

    @property
    def opening(self) -> int:
        return 4 + self.seed % 113

    @property
    def receipts(self) -> tuple[int, int, int]:
        return (2 + self.seed % 7, 1 + self.seed % 3, 2 + self.seed % 5)

    def count(self, revision: int) -> int:
        if not 7 <= revision <= 10:
            raise ValueError("unknown revision")
        return self.opening + sum(self.receipts[: revision - 7])

    def at(self, revision: int) -> Snapshot:
        return {
            "scope": self.scope,
            "revision": revision,
            "pages": [
                [
                    {"part": "0001", "qty": str(self.count(revision))},
                    {"part": "A-1", "qty": "0"},
                ],
                [{"part": "A.1", "qty": "0"}, {"part": "Z", "qty": None}],
                [{"part": "blank"}, {"part": "scale", "qty": "0.00"}],
            ],
        }

    def navigation(self) -> dict:
        """Independent visibility rules for search, recovery and a delayed callback."""
        timeline = (
            ("initial", "display", "show the paged list", 7),
            ("narrow", "search", "show only 0001", 7),
            ("restore", "paging", "clear the search and restore every page", 7),
            ("staged", "storage", "observe while the update is uncommitted", 7),
            ("rollback", "recovery", "reopen after the interrupted update", 7),
            ("reopen", "recovery", "recover the retry after a lost acknowledgement", 8),
            ("deduplicate", "storage", "repeat the acknowledged receipt", 8),
            ("decoded", "codec", "decode the current negotiated representation", 8),
            ("first", "display", "commit the new selection before results arrive", 8),
            ("visible", "display", "show the recovered list", 8),
            ("late", "display", "deliver the retired request after restart", 8),
            ("refresh", "display", "refresh the active list", 8),
        )
        checks = []
        for key, stage, event, revision in timeline:
            truth = self.at(revision)
            if key == "narrow":
                truth["scope"] = self.scope + "/part=0001"
                truth["pages"] = [[{"part": "0001", "qty": str(self.opening)}]]
            if key == "first":
                truth["pages"] = []
            checks.append(dict(id=key, stage=stage, event=event, truth=truth))
        return dict(
            format="plan/1",
            case=f"journey-{self.seed}",
            policy="ordered",
            history="complete",
            checks=checks,
        )

    def plan(self) -> dict:
        # Ordered list fixes the capture contract before observing an adapter.
        timeline = (
            ("opening", "paging", "read the opening pages", 7),
            ("before", "recovery", "reopen after interruption before commit", 7),
            ("committed", "delta", "apply the receipt once", 8),
            ("restart", "recovery", "reopen at the committed revision", 8),
            ("duplicate", "retry", "retry with the same receipt ID", 8),
            ("gap", "reconnect", "withhold a delta whose predecessor is missing", 8),
            ("resync", "reconnect", "replace from a complete snapshot", 10),
            ("closing", "projection", "read after reconnect", 10),
            ("decoded", "codec", "decode recovered bytes", 10),
            ("cached", "display", "return the cached selection", 10),
            ("switch", "display", "first commit on replacement source", 10),
            ("display", "display", "first result from the current request", 10),
            ("late", "display", "older request completes and cleans up", 10),
            ("refresh", "display", "clean refresh", 10),
        )
        checks = []
        for key, stage, event, revision in timeline:
            truth = self.at(revision)
            if key == "switch":
                truth["pages"] = []
            checks.append(dict(id=key, stage=stage, event=event, truth=truth))
        return {
            "format": "plan/1",
            "case": f"inventory-{self.seed}",
            "policy": "ordered",
            "history": "complete",
            "checks": checks,
        }
