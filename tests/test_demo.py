"""Answers derived from the receipt ledger and the display's empty-first rule."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from read_model_replay import compare
from read_model_replay.audit import audit, export_evidence
from read_model_replay.demo import capture, reproduce, save
from read_model_replay.packets import encode, read_document, read_packet


class DemoTests(unittest.TestCase):
    def test_seed_zero_ledger_and_cuts(self):
        plan, seen = capture("clean", seed=0)
        report = audit(plan, seen)
        self.assertTrue(report["benchmark_allowed"])
        snapshots = {check["id"]: check["candidate"] for check in seen["checks"]}
        # Opening 4, interrupted +2 does not commit, applied once even after retry.
        for key, qty, revision in (
            ("opening", "4", 7),
            ("before", "4", 7),
            ("committed", "6", 8),
            ("restart", "6", 8),
            ("duplicate", "6", 8),
            ("gap", "6", 8),
            ("resync", "9", 10),
        ):
            self.assertEqual(snapshots[key]["pages"][0][0]["qty"], qty)
            self.assertEqual(snapshots[key]["revision"], revision)
        self.assertEqual(snapshots["switch"]["pages"], [])
        self.assertEqual(snapshots["late"], snapshots["display"])
        self.assertEqual(snapshots["decoded"], snapshots["resync"])

    def test_known_faults(self):
        for scenario, first, field, value, actual in (
            ("boundary", "opening", "part", "A-1", "A.1"),
            ("restart", "restart", "qty", "6", "4"),
            ("shared", "restart", "qty", "6", "4"),
            ("stale", "switch", "page_count", 0, 3),
            ("codec", "decoded", "qty", None, {"absent": True}),
            ("wire", "decoded", "wire_bytes", None, 32),
            ("jobs", "schedule", "qty", "3", "7"),
            ("gap", "closing", "qty", "9", "6"),
        ):
            with self.subTest(scenario=scenario):
                plan, seen = capture(scenario)
                result = audit(plan, seen)
                diff = result["first_observed"]
                self.assertEqual(diff["id"], first)
                self.assertEqual(diff["field"], field)
                self.assertEqual(diff["expected"], value)
                self.assertEqual(diff["actual"], actual)
                self.assertEqual(
                    diff["side"], "reference" if scenario == "shared" else "candidate"
                )
                self.assertFalse(result["benchmark_allowed"])
                if scenario == "gap":
                    self.assertFalse(result["complete"])
                    self.assertIsNone(result["earliest_divergence"])
                    self.assertIn("resync", result["missing"])
                else:
                    self.assertEqual(result["earliest_divergence"], first)
                # Last state was repaired in the complete histories.
                if result["complete"]:
                    self.assertEqual(
                        seen["checks"][-1]["candidate"], plan["checks"][-1]["truth"]
                    )

    def test_seed_and_packet_replay(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for scenario in (
                "boundary",
                "restart",
                "shared",
                "stale",
                "codec",
                "jobs",
                "wire",
                "gap",
            ):
                out = root / scenario
                save(scenario, 13, out)
                original = reproduce(out)
                self.assertFalse(original["benchmark_allowed"])
                brief = export_evidence(out, root / (scenario + " reduced"))
                self.assertEqual(original["first_observed"], brief["first_observed"])
                self.assertEqual(
                    brief["required"], original["first_observed"]["plan_index"]
                )
                self.assertFalse(brief["benchmark_allowed"])
                if scenario in {"wire", "gap"}:
                    self.assertFalse((out / "input.json").exists())
                else:
                    decision = compare(read_packet(out))
                    self.assertEqual(
                        decision.event, original["first_observed"]["event"]
                    )
                    self.assertEqual(
                        decision.checked, original["first_observed"]["plan_index"]
                    )
            self.assertNotEqual(capture("clean", seed=13), capture("clean", seed=0))

    def test_reject_changed_evidence(self):
        with TemporaryDirectory() as temp:
            out = Path(temp) / "input"
            save("clean", 0, out)
            self.assertTrue(reproduce(out)["benchmark_allowed"])
            with self.assertRaises(ValueError):
                export_evidence(out, out.parent / "empty")
            path = out / "observations.json"
            seen = read_document(path)
            seen["checks"].pop()
            path.write_bytes(encode(seen))
            with self.assertRaisesRegex(ValueError, "reproduce"):
                reproduce(out)

    def test_oracle_is_not_a_copy_of_capture(self):
        plan, seen = capture("clean", seed=7)
        initial = deepcopy(plan)
        seen["checks"][0]["candidate"]["pages"].clear()
        self.assertEqual(plan, initial)
        self.assertEqual(audit(plan, seen)["first_observed"]["side"], "candidate")
