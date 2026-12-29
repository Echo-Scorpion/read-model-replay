import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fixture(number):
    path = next((ROOT / "examples").glob(f"{number:02}-*/input.json"))
    packet = json.loads(path.read_text(encoding="utf-8"))
    expected = ROOT / "expected" / f"{path.parent.name}.json"
    return packet, json.loads(expected.read_text(encoding="utf-8"))


class CompareTests(unittest.TestCase):
    def test_first_crossing_survives_refresh(self):
        from read_model_replay import compare

        packet, expected = fixture(1)
        self.assertEqual(compare(packet).as_dict(), expected)

    def test_all_reviewed_decisions_and_input_preservation(self):
        from read_model_replay import compare

        for n in range(1, 13):
            with self.subTest(n=n):
                packet, expected = fixture(n)
                before = json.dumps(packet)
                result = compare(packet)
                self.assertEqual(result.as_dict(), expected)
                self.assertEqual(
                    result.benchmark_allowed, expected["status"] == "equal"
                )
                self.assertEqual(json.dumps(packet), before)

    def test_discarded_duplicate(self):
        from read_model_replay import compare

        packet, expected = fixture(4)
        # Two equal A-1 lines are owed. Removing two of the three leaves only one.
        packet["frames"][0]["candidate"]["pages"][0] = [
            {"part": "A.1", "qty": "0"},
            {"part": "A-1", "qty": "0"},
        ]
        expected["actual"]["count"] = 1
        self.assertEqual(compare(packet).as_dict(), expected)

    def test_bag_presence_and_unicode_order(self):
        from read_model_replay import compare

        for first, later in [
            ({"part": "X"}, {"part": "X", "qty": None}),
            ({"part": "X", "qty": None}, {"part": "X", "qty": ""}),
            ({"part": "X", "qty": "10"}, {"part": "X", "qty": "2"}),
            ({"part": "\uff21"}, {"part": "\U0001f680"}),
        ]:
            with self.subTest(first=first):
                packet, _ = fixture(4)
                frame = packet["frames"][0]
                frame["truth"]["pages"] = [[later], [first]]
                frame["reference"]["pages"] = [[first, later]]
                frame["candidate"]["pages"] = [[later, later]]
                result = compare(packet).as_dict()
                self.assertEqual(result["side"], "candidate")
                self.assertEqual(result["expected"], {"item": first, "count": 1})
                self.assertEqual(result["actual"], {"item": first, "count": 0})
                self.assertIsNone(result["page"])
                self.assertIsNone(result["row"])

    def test_shared_error_precedes_candidate_even_if_candidate_fails_scope(self):
        from read_model_replay import compare

        packet, expected = fixture(8)
        self.assertEqual(
            packet["frames"][0]["candidate"], packet["frames"][0]["reference"]
        )
        self.assertEqual(compare(packet).as_dict(), expected)
        packet["frames"][0]["candidate"]["scope"] = "other"
        self.assertEqual(compare(packet).as_dict(), expected)

    def test_precedence_ignores_member_insertion_order(self):
        from itertools import permutations
        from read_model_replay import compare

        for order in permutations(("scope", "revision", "pages")):
            packet, _ = fixture(1)
            f = packet["frames"][1]
            f["truth"] = {key: f["truth"][key] for key in order}
            c = f["candidate"]
            c.update(scope="blue", revision=10)
            c["pages"][0][1] = {"qty": "9", "part": "A.1"}
            for field in ("scope", "revision"):
                self.assertEqual(compare(packet).as_dict()["field"], field)
                c[field] = f["truth"][field]
            # Visit rows of page one before checking the length of page two.
            c["pages"][1].clear()
            self.assertEqual(compare(packet).as_dict()["field"], "part")
