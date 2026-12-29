"""Durability without a clean close and exhaustive short viewer sequences."""

from contextlib import closing
from itertools import product
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from read_model_replay.inventory import Movement, StockStore, Viewer
from read_model_replay.ledger import Ledger


# The helper exits only its own process. A crash leaves no context-manager cleanup.
CUT = """
import os
from pathlib import Path
import sys
from read_model_replay.inventory import Movement, StockStore

store = StockStore(Path(sys.argv[1]))
receipt = Movement("aisle-1", "invoice", 7, 8, "0001", 2)
if sys.argv[2] == "staged":
    store.apply(receipt, after_stage=lambda: os._exit(71))
elif store.apply(receipt) == "applied":
    os._exit(72)
raise RuntimeError("unreached cut")
"""


def expected_view(ledger, accepted):
    view = ledger.at(7)
    view["revision"] = 7 + len(accepted)
    view["pages"][0][0]["qty"] = str(ledger.opening + sum(accepted))
    return view


class CrashTests(unittest.TestCase):
    def test_process_termination_on_each_side_of_commit(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "after crash.sqlite"
            ledger = Ledger(0)
            StockStore(path, ledger.at(7)).close()
            for mode, code, revision in (("staged", 71, 7), ("committed", 72, 8)):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", CUT, path, mode],
                    cwd=Path(__file__).resolve().parents[1],
                    capture_output=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                with closing(StockStore(path)) as restored:
                    self.assertEqual(restored.read(2), ledger.at(revision))
                    restored.restart()
                    self.assertEqual(restored.read(2), ledger.at(revision))
            with closing(StockStore(path)) as restored:
                self.assertEqual(
                    restored.apply(Movement("aisle-1", "invoice", 7, 8, "0001", 2)),
                    "duplicate",
                )
                self.assertEqual(restored.read(2), ledger.at(8))

    def test_seeded_receipt_retries_against_facts(self):
        # The oracle stores the accepted facts, independently summing them from the opening.
        for seed in (13, 28, 125, 1776):
            with self.subTest(seed=seed), TemporaryDirectory() as temp:
                rng = random.Random(seed)
                ledger = Ledger(seed)
                applied = []
                accepted = []
                with closing(
                    StockStore(Path(temp) / "history.db", ledger.at(7))
                ) as store:
                    for index in range(24):
                        revision = 7 + len(accepted)
                        action = rng.choice(
                            [
                                "read",
                                "receive",
                                "receive",
                                "before",
                                "lost",
                                "dup",
                                "gap",
                                "restart",
                            ]
                        )
                        receipt = Movement(
                            ledger.scope,
                            str(index),
                            revision,
                            revision + 1,
                            "0001",
                            rng.randrange(1, 10),
                        )
                        if action == "restart":
                            store.restart()
                        elif action == "dup" and applied:
                            self.assertEqual(
                                store.apply(rng.choice(applied)), "duplicate"
                            )
                        elif action == "gap":
                            gap = Movement(
                                ledger.scope,
                                str(index),
                                revision + 1,
                                revision + 2,
                                "0001",
                                7,
                            )
                            self.assertEqual(store.apply(gap), "resync")
                            # The durable view cannot advance until recovery.
                            prior = expected_view(ledger, accepted)
                            self.assertEqual(store.read(2), prior)
                            store.restart()
                            self.assertEqual(store.apply(receipt), "resync")
                            self.assertEqual(store.read(2), prior)
                            # Independent source records supply a missed +1 and
                            # the later +7. The next receipt starts at that cut.
                            accepted.extend([1, 7])
                            store.resync(expected_view(ledger, accepted))
                        elif action == "before":
                            self.assertEqual(
                                store.apply(receipt, interrupt="before_commit"),
                                "interrupted",
                            )
                        elif action in ("receive", "lost"):
                            lost = action == "lost"
                            self.assertEqual(
                                store.apply(
                                    receipt, interrupt="after_commit" if lost else None
                                ),
                                "reply_lost" if lost else "applied",
                            )
                            accepted.append(receipt.units)
                            applied.append(receipt)
                            if lost:
                                self.assertEqual(store.apply(receipt), "duplicate")
                        self.assertEqual(
                            store.read(2),
                            expected_view(ledger, accepted),
                            (seed, index, action),
                        )


def check_sequence(actions):
    """State oracle tracks chronological ownership independent of token identity."""
    viewer = Viewer()
    tokens = []
    active = None
    phase = "idle"
    expected = None
    error = None
    for event in actions:
        if event == "request":
            active = len(tokens)
            tokens.append(viewer.request("east", 4, f"source-{active}"))
            phase = "loading"
            error = None
            expected = {"scope": "east", "revision": 4, "pages": []}
        else:
            index = 0 if event.startswith("old") else len(tokens) - 1
            token = tokens[index]
            owns = index == active
            ready = owns and phase == "loading"
            if event.endswith("done"):
                data = {
                    "scope": "east",
                    "revision": 4,
                    "pages": [[{"part": str(index)}]],
                }
                actual = viewer.finish(token, data)
                if ready:
                    expected = data
                    phase = "ready"
            elif event.endswith("error"):
                actual = viewer.fail(token, str(index))
                if ready:
                    phase = "error"
                    error = str(index)
            else:
                ready = owns
                actual = viewer.cancel(token)
                if owns:
                    active = expected = error = None
                    phase = "idle"
            if actual != ready:
                raise AssertionError((actions, event, "acceptance", actual, ready))
        if (viewer.phase, viewer.visible, viewer.error) != (phase, expected, error):
            raise AssertionError((actions, event, "display", viewer.phase, phase))


class DisplaySequences(unittest.TestCase):
    def test_all_four_step_interleavings_after_an_initial_request(self):
        alphabet = (
            "request",
            "done",
            "error",
            "cancel",
            "old-done",
            "old-error",
            "old-cancel",
        )
        for tail in product(alphabet, repeat=4):
            check_sequence(("request", *tail))
