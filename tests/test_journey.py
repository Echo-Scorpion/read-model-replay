"""Exercise navigation, producer/reader negotiation and a retired callback after restart."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zlib

from read_model_replay import compare, read_packet
from read_model_replay.audit import audit
from read_model_replay.demo import capture, reproduce, save
from read_model_replay.inventory import Movement, StockStore
from read_model_replay.ledger import Ledger
from read_model_replay.packets import decode, encode
from read_model_replay.transport import recover


class NavigationTests(unittest.TestCase):
    def test_query_identity_and_staged_visibility(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "projection.db"
            initial = Ledger(0).at(7)
            with (
                closing(StockStore(path, initial)) as writer,
                closing(StockStore(path)) as reader,
            ):
                filtered = reader.read(2, part="0001")
                # A row's part must never become an implicit filter for later pages.
                self.assertEqual(
                    [len(page) for page in reader.read(1)["pages"]], [1] * 6
                )
                self.assertEqual(reader.read(2), initial)
                self.assertEqual(
                    filtered,
                    {
                        "scope": "aisle-1/part=0001",
                        "revision": 7,
                        "pages": [[{"part": "0001", "qty": "4"}]],
                    },
                )
                self.assertEqual(reader.read(2, part="absent")["pages"], [])
                self.assertEqual(
                    reader.read(2, part="blank")["pages"], [[{"part": "blank"}]]
                )
                # The writer has staged 6. A different connection must still see 4.
                observations = []
                move = Movement("aisle-1", "one", 7, 8, "0001", 2)
                self.assertEqual(
                    writer.apply(
                        move, after_stage=lambda: observations.append(reader.read(2))
                    ),
                    "applied",
                )
                self.assertEqual(observations, [initial])
                self.assertEqual(reader.read(2), Ledger(0).at(8))

    def test_navigation_looks_identical_until_obsolete_completion(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            clean = save("journey", 0, root / "clean")
            self.assertTrue(clean["benchmark_allowed"])
            late = save("late", 0, root / "fault")
            self.assertEqual(late, reproduce(root / "fault"))
            self.assertEqual(late["earliest_divergence"], "late")
            self.assertFalse(late["benchmark_allowed"])
            result = compare(read_packet(root / "fault")).as_dict()
            self.assertEqual(
                (
                    result["side"],
                    result["page"],
                    result["row"],
                    result["field"],
                    result["expected"],
                    result["actual"],
                ),
                ("candidate", 1, 1, "qty", "6", "4"),
            )
            plan, observations = capture("journey")
            self.assertEqual(audit(plan, observations), clean)
            by_id = {c["id"]: c["candidate"] for c in observations["checks"]}
            self.assertEqual(by_id["narrow"]["pages"], [[{"part": "0001", "qty": "4"}]])
            self.assertEqual(by_id["restore"], Ledger(0).at(7))
            self.assertEqual(by_id["staged"], by_id["rollback"])
            self.assertEqual(by_id["reopen"], Ledger(0).at(8))
            self.assertEqual(by_id["first"]["pages"], [])
            self.assertEqual(by_id["decoded"], by_id["visible"])
            self.assertEqual(by_id["late"], by_id["refresh"])


class CompatibilityTests(unittest.TestCase):
    def test_each_reader_gets_the_highest_shared_version(self):
        from read_model_replay.rollout import transfer

        state = Ledger(0).at(8)
        state["pages"].append([])
        state["pages"][2].extend([{"part": "blank"}, {"part": "blank", "qty": ""}])
        for producer, consumer in ((1, 1), (1, 2), (2, 1), (2, 2)):
            sent = transfer(state, producer=producer, consumer=consumer)
            self.assertEqual(sent.submitted, sent.recovered)
            self.assertEqual(sent.view, state)
            self.assertEqual(
                decode(sent.submitted)["format"], f"selection/{min(producer, consumer)}"
            )
            if producer == consumer == 2:
                self.assertEqual(
                    decode(sent.submitted)["pages"][2],
                    [["blank"], ["scale", "0.00"], ["blank"], ["blank", ""]],
                )

    def test_bad_schema_and_loss_do_not_silently_pass(self):
        from read_model_replay.rollout import read_view, transfer

        sent = transfer(Ledger(0).at(7), producer=2, consumer=2)
        with self.assertRaises(ValueError):
            read_view(sent.recovered, consumer=1)
        for bad in ([], ["X", None, "extra"], [7], {"part": "X"}):
            data = decode(sent.submitted)
            data["pages"][0][0] = bad
            with self.assertRaises(ValueError):
                read_view(encode(data), consumer=2)
        for bad in (True, 0, 3, "1"):
            with self.assertRaises(ValueError):
                transfer(Ledger(0).at(7), producer=bad, consumer=1)

    def test_truncated_trailing_and_concatenated_frames(self):
        frame = zlib.compress(b"{}")
        self.assertEqual(recover(frame), b"{}")
        for bad in (frame[:-1], frame + b"x", frame + frame):
            with self.assertRaises((ValueError, zlib.error)):
                recover(bad)
