import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.test_compare import fixture


class StoreTests(unittest.TestCase):
    def setUp(self):
        from read_model_replay.inventory import Movement, StockStore

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.opening = fixture(7)[0]["frames"][0]["truth"]
        self.stock = StockStore(Path(tmp.name) / "stock.db", self.opening)
        self.addCleanup(self.stock.close)
        self.move = Movement("red", "receive-1", 7, 8, "0001", 2)

    def test_before_commit_rolls_back_then_retry_works(self):
        self.assertEqual(
            self.stock.apply(self.move, interrupt="before_commit"), "interrupted"
        )
        self.stock.restart()
        self.assertEqual(self.stock.read(2), self.opening)
        self.assertEqual(self.stock.apply(self.move), "applied")
        self.assertEqual(self.stock.read(2), fixture(7)[0]["frames"][1]["truth"])

    def test_restart_in_staged_callback_cannot_acknowledge_a_rollback(self):
        # Closing this connection before COMMIT loses both +2 and the receipt.
        outcome = self.stock.apply(self.move, after_stage=self.stock.restart)
        self.assertEqual(outcome, "interrupted")
        self.assertEqual(self.stock.read(2), self.opening)
        self.assertEqual(self.stock.apply(self.move), "applied")
        self.assertEqual(self.stock.apply(self.move), "duplicate")
        self.assertEqual(self.stock.read(2), fixture(7)[0]["frames"][1]["truth"])

    def test_rejected_nested_operation_leaves_staged_receipt_intact(self):
        # Trying to start another transaction must not unwind the caller's one.
        def observe():
            with self.assertRaises(sqlite3.OperationalError):
                self.stock.read(1)
            with self.assertRaises(sqlite3.OperationalError):
                self.stock.resync(fixture(7)[0]["frames"][1]["truth"])

        self.assertEqual(self.stock.apply(self.move, after_stage=observe), "applied")
        self.stock.restart()
        self.assertEqual(self.stock.read(2), fixture(7)[0]["frames"][1]["truth"])
        self.assertEqual(self.stock.apply(self.move), "duplicate")

    def test_after_commit_loses_reply_but_not_effect(self):
        from dataclasses import replace

        self.assertEqual(
            self.stock.apply(self.move, interrupt="after_commit"), "reply_lost"
        )
        self.stock.restart()
        self.stock.restart()
        self.assertEqual(self.stock.apply(self.move), "duplicate")
        self.assertEqual(self.stock.apply(replace(self.move, units=99)), "conflict")
        self.assertEqual(self.stock.read(2), fixture(7)[0]["frames"][2]["truth"])
        self.assertEqual(self.stock.apply(replace(self.move, key="new")), "resync")

    def test_gap_or_other_stream_requires_fresh_snapshot(self):
        from dataclasses import replace

        self.assertEqual(
            self.stock.apply(replace(self.move, scope="blue")), "wrong_scope"
        )
        self.assertEqual(
            self.stock.apply(replace(self.move, base=8, target=9)), "resync"
        )
        self.assertEqual(self.stock.read(2), self.opening)
        fresh = copy.deepcopy(self.opening)
        fresh.update(revision=10)
        fresh["pages"][0][0]["qty"] = "12"
        self.stock.resync(fresh)
        self.stock.restart()
        self.assertEqual(self.stock.read(2), fresh)
        self.assertEqual(self.stock.apply(self.move), "resync")
        with self.assertRaises(ValueError):
            self.stock.resync(self.opening)
        self.assertEqual(self.stock.read(2), fresh)

    def test_gap_survives_restart_until_authorized_replacement_covers_it(self):
        from dataclasses import replace
        from read_model_replay.inventory import StockStore

        # The store at 7 learns about 10 before it receives 8 or 9.
        gap = replace(self.move, key="third", base=9, target=10)
        self.assertEqual(self.stock.apply(gap), "resync")
        self.stock.restart()
        other = StockStore(self.stock.path)
        self.addCleanup(other.close)
        self.assertEqual(other.apply(self.move), "resync")
        self.assertEqual(self.stock.read(2), self.opening)
        with self.assertRaises(ValueError):
            other.resync(fixture(7)[0]["frames"][1]["truth"])  # only revision 8
        with self.assertRaises(ValueError):
            other.resync({**self.opening, "scope": "blue", "revision": 11})

        # A second gap raises the necessary cut. Neither a late retry nor a
        # failed snapshot write may lower it. Keep displaying the durable 7.
        later = replace(self.move, key="fourth", base=10, target=11)
        self.assertEqual(other.apply(later), "resync")
        self.assertEqual(self.stock.apply(gap), "resync")
        with self.assertRaises(ValueError):
            self.stock.resync({**self.opening, "revision": 10})
        broken = copy.deepcopy(self.opening)
        broken["revision"] = 11
        broken["pages"].append(broken["pages"][0])
        with self.assertRaises(sqlite3.IntegrityError):
            self.stock.resync(broken)
        self.stock.restart()
        self.assertEqual(self.stock.apply(self.move), "resync")
        self.assertEqual(self.stock.read(2), self.opening)

        fresh = copy.deepcopy(self.opening)
        fresh["revision"] = 11
        fresh["pages"][0][0]["qty"] = "12"  # four independent receipts of two
        other.resync(fresh)
        self.assertEqual(self.stock.read(2), fresh)
        self.assertEqual(self.stock.apply(later), "resync")  # stale, no new gap
        fifth = replace(self.move, key="fifth", base=11, target=12)
        self.assertEqual(self.stock.apply(fifth), "applied")
        self.stock.restart()
        self.assertEqual(self.stock.apply(fifth), "duplicate")
        self.assertEqual(self.stock.read(2)["pages"][0][0]["qty"], "14")

    def test_gap_cannot_be_cleared_by_a_partial_replacement(self):
        from dataclasses import replace

        gap = replace(self.move, key="third", base=9, target=10)
        self.assertEqual(self.stock.apply(gap), "resync")
        with self.assertRaises(ValueError):
            self.stock.resync({**self.opening, "revision": 9})
        self.assertEqual(self.stock.read(2), self.opening)

    def test_older_store_upgrades_only_when_a_gap_needs_persistence(self):
        from contextlib import closing
        from dataclasses import replace
        from read_model_replay.inventory import StockStore

        # The original demo database held revision 8, one item and the receipt
        # that advanced 4 to 6. A rejected or duplicate receipt is a no-op.
        path = self.stock.path.with_name("original.db")
        with closing(sqlite3.connect(path)) as legacy:
            legacy.executescript("""
                PRAGMA application_id=0x524D5231;
                CREATE TABLE selection(scope TEXT, revision INTEGER);
                CREATE TABLE stock(slot INTEGER PRIMARY KEY, part TEXT UNIQUE, present INTEGER, qty TEXT);
                CREATE TABLE receipts(id TEXT PRIMARY KEY, base INTEGER, target INTEGER, part TEXT, units INTEGER);
                INSERT INTO selection VALUES ('red', 8);
                INSERT INTO stock VALUES (0, '0001', 1, '6');
                INSERT INTO receipts VALUES ('receive-1', 7, 8, '0001', 2);
            """)

        def version():
            with closing(sqlite3.connect(path)) as check:
                return check.execute("PRAGMA application_id").fetchone()[0]

        with closing(StockStore(path)) as saved:
            self.assertEqual(saved.read(1)["pages"], [[{"part": "0001", "qty": "6"}]])
            self.assertEqual(
                saved.apply(replace(self.move, scope="other")), "wrong_scope"
            )
            self.assertEqual(saved.apply(self.move), "duplicate")
            self.assertEqual(version(), 0x524D5231)
            gap = replace(self.move, key="third", base=9, target=10)
            self.assertEqual(saved.apply(gap), "resync")
            self.assertEqual(version(), 0x524D5232)
        with closing(StockStore(path)) as reopened:
            self.assertEqual(reopened.apply(self.move), "duplicate")
            self.assertEqual(
                reopened.apply(replace(self.move, key="second", base=8, target=9)),
                "resync",
            )
            fresh = dict(
                scope="red", revision=10, pages=[[{"part": "0001", "qty": "10"}]]
            )
            reopened.resync(fresh)
            self.assertEqual(reopened.read(1), fresh)
            self.assertEqual(reopened.apply(self.move), "duplicate")

    def test_preserves_absence_and_rejects_unknown_receipt(self):
        from dataclasses import replace

        fresh = copy.deepcopy(self.opening)
        fresh["revision"] = 8
        fresh["pages"][0][1].pop("qty")
        self.stock.resync(fresh)
        self.assertEqual(self.stock.read(2), fresh)
        for part in ("Z", "A-1", "no-such-part"):
            with self.assertRaises(ValueError):
                self.stock.apply(replace(self.move, base=8, target=9, part=part))
        self.assertEqual(self.stock.read(2), fresh)
        self.assertEqual([len(p) for p in self.stock.read(3)["pages"]], [3, 1])

    def test_mid_page_commit_does_not_mix_revisions(self):
        # A second writer commits after the first page. The second page must be old too.
        from dataclasses import replace
        from read_model_replay.inventory import StockStore

        other = StockStore(self.stock.path)
        self.addCleanup(other.close)
        update = replace(self.move, part="A.1")
        read = self.stock.read(2, after_first=lambda: other.apply(update))
        self.assertEqual(read, self.opening)
        self.assertEqual(self.stock.read(2)["pages"][1][0]["qty"], "2")

    def test_rejected_nested_read_keeps_pages_pinned(self):
        from dataclasses import replace
        from read_model_replay.inventory import StockStore

        other = StockStore(self.stock.path)
        self.addCleanup(other.close)

        def between_pages():
            with self.assertRaises(sqlite3.OperationalError):
                self.stock.read(2)
            self.assertEqual(other.apply(replace(self.move, part="A.1")), "applied")

        # Revision 7 has A.1 = 0. Only a new read may show revision 8 and A.1 = 2.
        self.assertEqual(self.stock.read(2, after_first=between_pages), self.opening)
        next_view = self.stock.read(2)
        self.assertEqual(next_view["revision"], 8)
        self.assertEqual(next_view["pages"][1][0]["qty"], "2")

    def test_rejected_nested_writes_do_not_lock_out_the_real_writer(self):
        from dataclasses import replace
        from read_model_replay.inventory import StockStore

        writer = StockStore(self.stock.path)
        self.addCleanup(writer.close)
        for kind in ("apply", "resync"):
            with self.subTest(operation=kind):
                prior = self.stock.read(1)
                base = prior["revision"]
                update = replace(
                    self.move, key=kind, base=base, target=base + 1, part="A.1"
                )

                def between_pages():
                    with self.assertRaises(sqlite3.OperationalError):
                        if kind == "apply":
                            self.stock.apply(update)
                        else:
                            self.stock.resync({**prior, "revision": base + 1})
                    self.assertEqual(writer.apply(update), "applied")

                self.assertEqual(self.stock.read(1, after_first=between_pages), prior)
                self.assertEqual(self.stock.read(1)["revision"], base + 1)


class DisplayTests(unittest.TestCase):
    def test_invalid_request_identity_cannot_displace_the_current_owner(self):
        from read_model_replay.inventory import Viewer

        viewer = Viewer()
        active = viewer.request("red", 1, "stock")
        # True and 1.0 compare equal to 1 in Python but are not revision labels.
        for args in (
            ("red", True, "stock"),
            ("red", 1.0, "stock"),
            (None, 1, "stock"),
            ("red", 1, None),
        ):
            with self.subTest(identity=args), self.assertRaises(ValueError):
                viewer.request(*args)
            self.assertEqual(
                viewer.visible, {"scope": "red", "revision": 1, "pages": []}
            )
        self.assertTrue(
            viewer.finish(active, {"scope": "red", "revision": 1, "pages": [[]]})
        )
        self.assertEqual(viewer.visible["pages"], [[]])

    def test_retired_source_cannot_own_results_errors_or_cleanup(self):
        from read_model_replay.inventory import Viewer

        viewer = Viewer()
        first = fixture(7)[0]["frames"][0]["truth"]
        newer = copy.deepcopy(first)
        newer["pages"][0][0]["qty"] = "6"
        cache = viewer.request("red", 7, "original")
        viewer.finish(cache, first)
        late = viewer.request("red", 7, "original")
        new = viewer.request("red", 7, "replacement")
        self.assertEqual(viewer.visible["pages"], [])
        self.assertEqual(viewer.phase, "loading")
        self.assertFalse(viewer.fail(late, "old error"))
        self.assertIsNone(viewer.error)
        self.assertTrue(viewer.finish(new, newer))
        self.assertFalse(viewer.finish(late, first))
        self.assertFalse(viewer.cancel(late))
        self.assertEqual(viewer.visible, newer)
        self.assertEqual(viewer.phase, "ready")
        newer["pages"].clear()
        self.assertEqual(len(viewer.visible["pages"]), 2)

    def test_other_viewer_scope_and_cancel(self):
        from read_model_replay.inventory import Viewer

        one, two = Viewer(), Viewer()
        token = one.request("red", 7, "front")
        other = two.request("red", 7, "front")
        page = fixture(1)[0]["frames"][0]["truth"]
        self.assertFalse(two.finish(token, page))
        self.assertTrue(two.finish(other, page))
        self.assertTrue(one.cancel(token))
        self.assertFalse(one.finish(token, page))
        self.assertEqual(one.phase, "idle")
        self.assertTrue(two.visible["pages"])
        waiting = two.request("blue", 7, "front")
        self.assertEqual(two.visible["pages"], [])
        self.assertFalse(two.finish(waiting, page))
        self.assertTrue(two.fail(waiting, "mismatch"))
        self.assertEqual(two.phase, "error")
