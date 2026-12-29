import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from read_model_replay import compare, read_packet
from read_model_replay.packets import write_new
from read_model_replay.review import review
from tests.test_compare import fixture


class ReviewTests(unittest.TestCase):
    def test_receipt_rechecks_all_three_packets_including_corrected_tail(self):
        from read_model_replay.review import verify_receipt
        from read_model_replay.packets import encode, read_document

        bad, _ = fixture(1)
        fixed = copy.deepcopy(bad)
        fixed["frames"][1]["candidate"] = fixed["frames"][1]["truth"]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            old, new, saved = (root / name for name in ("before", "after", "evidence"))
            write_new(old, {"input.json": bad})
            write_new(new, {"input.json": fixed})
            receipt = review(old, saved, new, receipt=True)
            self.assertEqual(receipt["format"], "review/1")
            self.assertEqual(read_document(saved / "review.json"), receipt)
            self.assertEqual(verify_receipt(old, saved, new), receipt)
            self.assertEqual(receipt["finding"], receipt["rerun"])
            self.assertFalse(receipt["finding"]["benchmark_allowed"])
            self.assertTrue(receipt["correction"]["benchmark_allowed"])
            for folder in [old, new, saved]:
                path = folder / "input.json"
                before = path.read_bytes()
                changed = read_document(path)
                # Changing a previously clean observation invalidates the stored proof.
                changed["frames"][0]["reference"]["revision"] += 1
                path.write_bytes(encode(changed))
                with self.assertRaises(ValueError):
                    verify_receipt(old, saved, new)
                path.write_bytes(before)
            for data, folder in [(bad, old), (fixed, new)]:
                data["frames"][-1]["event"] = "equally relabeled tail"
                (folder / "input.json").write_bytes(encode(data))
            with self.assertRaisesRegex(ValueError, "receipt"):
                verify_receipt(old, saved, new)

    def test_forged_receipt_cannot_clear_failure(self):
        from read_model_replay.review import verify_receipt
        from read_model_replay.packets import encode

        bad, _ = fixture(4)
        fixed = copy.deepcopy(bad)
        fixed["frames"][0]["candidate"] = fixed["frames"][0]["truth"]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            old, new, saved = (root / name for name in ("before", "after", "evidence"))
            write_new(old, {"input.json": bad})
            write_new(new, {"input.json": fixed})
            proof = review(old, saved, new, receipt=True)
            proof["finding"]["benchmark_allowed"] = True
            (saved / "review.json").write_bytes(encode(proof))
            with self.assertRaisesRegex(ValueError, "receipt"):
                verify_receipt(old, saved, new)

    def test_originals_and_corrections(self):
        with TemporaryDirectory() as temp:
            for number in range(1, 13):
                bad, expected = fixture(number)
                if expected["status"] == "equal":
                    continue
                base = Path(temp) / str(number)
                fixed = copy.deepcopy(bad)
                for row in fixed["frames"]:
                    row["reference"] = copy.deepcopy(row["truth"])
                    row["candidate"] = copy.deepcopy(row["truth"])
                write_new(base / "bad", {"input.json": bad})
                write_new(base / "fixed", {"input.json": fixed})
                proof = review(base / "bad", base / "prefix", base / "fixed")
                self.assertEqual(proof["finding"], expected)
                self.assertEqual(proof["rerun"], expected)
                self.assertTrue(proof["correction"]["benchmark_allowed"])
                self.assertFalse(proof["finding"]["benchmark_allowed"])
                self.assertEqual(
                    compare(read_packet(base / "prefix")).as_dict(), expected
                )

    def test_unrelated_replacement_is_not_a_fix(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            bad, _ = fixture(1)
            write_new(base / "bad", {"input.json": bad})
            for kind in (
                "wrong",
                "renamed",
                "truncated",
                "different_policy",
                "evidence_child",
            ):
                corrected = copy.deepcopy(bad)
                out = base / f"out-{kind}"
                if kind == "renamed":
                    corrected["frames"][-1]["event"] = "different"
                if kind == "truncated":
                    corrected["frames"].pop()
                if kind == "different_policy":
                    corrected["policy"] = "bag"
                if kind == "evidence_child":
                    out = base / kind / "child"
                    for row in corrected["frames"]:
                        row["candidate"] = row["truth"]
                write_new(base / kind, {"input.json": corrected})
                with self.subTest(kind=kind):
                    with self.assertRaises(ValueError):
                        review(base / "bad", out, base / kind)
                    self.assertFalse(out.exists())
