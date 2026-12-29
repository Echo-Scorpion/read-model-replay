import copy
import unittest

from tests.test_compare import fixture


def evidence():
    packet, _ = fixture(7)
    plan = {
        "format": "plan/1",
        "case": "inventory",
        "policy": "ordered",
        "history": "complete",
        "checks": [
            {
                "id": f"step-{i}",
                "event": f["event"],
                "stage": stage,
                "truth": f["truth"],
            }
            for i, (f, stage) in enumerate(
                zip(packet["frames"], ("page", "delta", "storage")), 1
            )
        ],
    }
    actual = {
        "format": "observations/1",
        "case": "inventory",
        "checks": [
            {
                "id": f"step-{i}",
                "reference": f["reference"],
                "candidate": f["candidate"],
            }
            for i, f in enumerate(packet["frames"], 1)
        ],
    }
    return plan, actual


class AuditTests(unittest.TestCase):
    def test_codec_prefix_keeps_the_known_mismatch_and_missing_bytes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from read_model_replay.audit import audit, export_evidence, inspect_evidence
        from read_model_replay.demo import capture
        from read_model_replay.packets import write_new

        plan, observed = capture("codec")
        del observed["checks"][8]["wire_hex"]
        original = audit(plan, observed)
        self.assertEqual(original["earliest_divergence"], "decoded")
        self.assertEqual(original["first_observed"]["plan_index"], 9)
        self.assertIsNone(original["first_observed"]["expected"])
        self.assertEqual(original["first_observed"]["actual"], {"absent": True})
        with TemporaryDirectory() as temp:
            root = Path(temp)
            write_new(
                root / "input", {"plan.json": plan, "observations.json": observed}
            )
            saved = export_evidence(root / "input", root / "prefix")
            self.assertEqual(inspect_evidence(root / "prefix"), saved)
            self.assertEqual(saved["first_observed"], original["first_observed"])
            self.assertEqual(saved["earliest_divergence"], "decoded")
            self.assertEqual(saved["missing_wire"], ["decoded"])
            self.assertEqual(saved["required"], 9)
            self.assertFalse(saved["benchmark_allowed"])

    def test_missing_bytes_at_the_wrong_row_do_not_erase_a_known_checkpoint(self):
        from read_model_replay.audit import audit

        plan, observed = evidence()
        # The first two views match. After restart we see 4 instead of 6.
        # Missing bytes at restart cannot move that mismatch to an earlier step.
        plan["checks"][2]["wire_hex"] = "0001"
        result = audit(plan, observed)
        self.assertEqual(result["first_observed"]["field"], "qty")
        self.assertEqual(result["earliest_divergence"], "step-3")
        self.assertEqual(result["missing_wire"], ["step-3"])
        self.assertFalse(result["complete"])
        self.assertFalse(result["benchmark_allowed"])

        # Missing bytes before restart leave a genuinely earlier change possible.
        plan["checks"][1]["wire_hex"] = "02"
        result = audit(plan, observed)
        self.assertEqual(result["first_observed"]["id"], "step-3")
        self.assertIsNone(result["earliest_divergence"])
        self.assertEqual(result["missing_wire"], ["step-2", "step-3"])
        self.assertFalse(result["benchmark_allowed"])

    def test_missing_update_preserves_closing_disagreement(self):
        from read_model_replay.audit import audit

        plan, actual = evidence()
        actual["checks"].pop(1)
        report = audit(plan, actual)
        self.assertEqual(report["missing"], ["step-2"])
        self.assertEqual(report["first_observed"]["id"], "step-3")
        self.assertEqual(report["first_observed"]["field"], "qty")
        self.assertIsNone(report["earliest_divergence"])
        self.assertFalse(report["benchmark_allowed"])

    def test_snapshot_only_keeps_power_to_disagree_but_not_to_time(self):
        from read_model_replay.audit import audit

        plan, actual = evidence()
        plan["history"] = "snapshot_only"
        for doc in (plan, actual):
            doc["checks"] = doc["checks"][-1:]
        report = audit(plan, actual)
        self.assertEqual(report["status"], "difference")
        self.assertIsNone(report["earliest_divergence"])
        self.assertEqual(report["first_observed"]["actual"], "4")
        actual["checks"][0]["candidate"] = actual["checks"][0]["reference"]
        report = audit(plan, actual)
        self.assertEqual(report["status"], "incomplete")
        self.assertFalse(report["benchmark_allowed"])
        self.assertNotIn("benchmark_allowed", str(report["first_observed"]))

    def test_byte_evidence_is_orthogonal_to_snapshot_equality(self):
        from read_model_replay.audit import audit

        plan, actual = evidence()
        actual["checks"][-1]["candidate"] = actual["checks"][-1]["reference"]
        plan["checks"][1]["wire_hex"] = "3031"
        result = audit(plan, actual)
        self.assertFalse(result["benchmark_allowed"])
        self.assertEqual(result["missing_wire"], ["step-2"])
        actual["checks"][1]["wire_hex"] = "3032"
        result = audit(plan, actual)
        self.assertEqual(result["first_observed"]["field"], "wire_bytes")
        self.assertEqual(result["first_observed"]["offset"], 1)
        self.assertFalse(result["benchmark_allowed"])
        actual["checks"][1]["wire_hex"] = "3031"
        self.assertTrue(audit(plan, actual)["benchmark_allowed"])

    def test_empty_capture_and_ambiguous_evidence(self):
        from read_model_replay.audit import audit

        plan, actual = evidence()
        blank = {**actual, "checks": []}
        self.assertEqual(audit(plan, blank)["status"], "incomplete")
        for mutation in ("reorder", "repeat", "unknown", "case", "version"):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                changed = copy.deepcopy(actual)
                rows = changed["checks"]
                if mutation == "reorder":
                    rows.reverse()
                if mutation == "repeat":
                    rows.append(rows[-1])
                if mutation == "unknown":
                    rows[-1]["id"] = "unplanned"
                if mutation == "case":
                    changed["case"] = "other"
                if mutation == "version":
                    changed["format"] = "observations/2"
                audit(plan, changed)
