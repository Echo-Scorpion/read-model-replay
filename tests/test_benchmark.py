"""No timings may escape when a workload or a repeated run disagrees."""

from copy import deepcopy
import unittest

from read_model_replay.benchmark import measure
from read_model_replay.packets import encode, decode


def evidence():
    state = {"scope": "west", "revision": 9, "pages": [[{"part": "X", "qty": "0.00"}]]}
    wire = encode(state).hex()
    plan = {
        "format": "plan/1",
        "case": "west9",
        "policy": "ordered",
        "history": "complete",
        "checks": [
            {
                "id": "decoded",
                "event": "restore",
                "stage": "codec",
                "truth": state,
                "wire_hex": wire,
            }
        ],
    }
    seen = {
        "format": "observations/1",
        "case": "west9",
        "checks": [
            {
                "id": "decoded",
                "reference": deepcopy(state),
                "candidate": deepcopy(state),
                "wire_hex": wire,
            }
        ],
    }
    return plan, seen


class BenchmarkTests(unittest.TestCase):
    def test_complete_clean_and_bound_to_check(self):
        plan, seen = evidence()
        report = measure(plan, seen, "decoded", 3)
        self.assertTrue(report["benchmark_allowed"])
        self.assertEqual(report["samples"], 3)
        self.assertEqual(report["check"], "decoded")
        self.assertEqual(len(report["plan_sha256"]), 64)
        self.assertEqual(len(report["observations_sha256"]), 64)
        self.assertEqual(len(report["input_sha256"]), 64)
        self.assertGreater(report["stored_bytes"], 0)
        for key in (
            "prepare",
            "encode",
            "compress",
            "decompress",
            "decode",
            "reconstruct",
            "total",
            "verify",
        ):
            stats = report["nanoseconds"][key]
            self.assertLessEqual(stats["min"], stats["median"])
            self.assertLessEqual(stats["median"], stats["max"])

    def test_stages_cover_input_to_first_display_without_verification(self):
        ticks = iter(range(100))
        report = measure(*evidence(), "decoded", 2, clock=lambda: next(ticks))
        self.assertEqual(report["nanoseconds"]["total"]["median"], 6)
        self.assertEqual(report["nanoseconds"]["verify"]["median"], 1)

    def test_moving_goalposts_discard_results(self):
        plan, seen = evidence()

        def late(data):
            plan["checks"][0]["truth"]["revision"] = 8
            return decode(data)

        result = measure(plan, seen, "decoded", 2, decoder=late)
        self.assertFalse(result["benchmark_allowed"])
        self.assertNotIn("nanoseconds", result)

    def test_shared_decoder_buffer_cannot_move_the_expected_value(self):
        plan, seen = evidence()
        buffer = plan["checks"][0]["truth"]
        seen["checks"][0]["reference"] = buffer
        # Preflight and the last repeat are correct. The middle sample corrupted
        # the same mutable object used to prepare the expected and reference views.
        quantities = iter(("0.00", "999", "0.00"))

        def reuse(_):
            buffer["pages"][0][0]["qty"] = next(quantities)
            return buffer

        result = measure(plan, seen, "decoded", 2, decoder=reuse)
        self.assertFalse(result["benchmark_allowed"])
        self.assertNotIn("nanoseconds", result)
        self.assertEqual(result["difference"]["expected"], "0.00")
        self.assertEqual(result["difference"]["actual"], "999")

    def test_transient_policy_change_cannot_hide_a_crossed_boundary(self):
        plan, seen = evidence()
        step, row = plan["checks"][0], seen["checks"][0]
        for view in (step["truth"], row["reference"], row["candidate"]):
            view["pages"].append([{"part": "Y"}])
        step["wire_hex"] = row["wire_hex"] = encode(step["truth"]).hex()
        policies = iter(("ordered", "bag", "ordered"))

        def decode_and_reorder(data):
            view = decode(data)
            plan["policy"] = next(policies)
            if plan["policy"] == "bag":
                view["pages"].reverse()
            return view

        result = measure(plan, seen, "decoded", 2, decoder=decode_and_reorder)
        self.assertFalse(result["benchmark_allowed"])
        self.assertNotIn("nanoseconds", result)
        self.assertEqual(result["difference"]["field"], "part")

    def test_changed_unrelated_capture_also_voids_receipt(self):
        plan, seen = evidence()

        def clock():
            seen["case"] = "another-run"
            return 0

        result = measure(plan, seen, "decoded", 2, clock=clock)
        self.assertFalse(result["benchmark_allowed"])
        self.assertIn("evidence changed", result["reason"])
        self.assertNotIn("nanoseconds", result)

    def test_different_incomplete_or_unbound_never_starts_clock(self):
        for kind in (
            "history",
            "missing",
            "unverified",
            "both",
            "stale",
            "scope",
            "empty",
        ):
            plan, seen = evidence()
            row = seen["checks"][0]
            check = "decoded"
            if kind == "history":
                plan["history"] = "snapshot_only"
            if kind == "missing":
                seen["checks"] = []
            if kind == "empty":
                check = "other"
            if kind == "unverified":
                del row["wire_hex"], plan["checks"][0]["wire_hex"]
            if kind == "both":
                row["candidate"]["revision"] = row["reference"]["revision"] = 8
            if kind == "stale":
                row["wire_hex"] = plan["checks"][0]["wire_hex"] = "7b7d"
            if kind == "scope":
                row["candidate"]["scope"] = "east"
            with self.subTest(kind=kind):
                report = measure(
                    plan, seen, check, 2, clock=lambda: self.fail("clock started")
                )
                self.assertFalse(report["benchmark_allowed"])
                self.assertNotIn("nanoseconds", report)

    def test_late_defect_withholds_all_samples(self):
        plan, seen = evidence()
        count = 0

        def flaky(data):
            nonlocal count
            count += 1
            out = decode(data)
            if count == 3:
                out["pages"][0][0]["qty"] = "0"
            return out

        report = measure(plan, seen, "decoded", 4, decoder=flaky)
        self.assertEqual(count, 3)
        self.assertFalse(report["benchmark_allowed"])
        self.assertEqual(report["difference"]["field"], "qty")
        self.assertNotIn("nanoseconds", report)
        self.assertNotIn("stored_bytes", report)

    def test_samples_cannot_be_empty_or_a_bool(self):
        for value in [0, -1, True]:
            with self.assertRaises(ValueError):
                measure(*evidence(), "decoded", value)
