import unittest

from validation.heldout import histories
from validation.run import check_cases


class BlindCases(unittest.TestCase):
    def test_detection_controls_against_the_fictional_cases(self):
        from tools.measure import detection, originals

        # In examples 05, 07 and 08 the total changes. Scope also catches 06.
        # Comparing only readers misses 08, and a final view misses 01.
        examples = detection(originals())
        # Each of the following families occurs five times. Six change totals,
        # one more changes scope, three share a fault, and eight end faulty.
        # All four clean families reorder their bags.
        generated = detection((c.name, c.packet, c.expected) for c in histories())
        for counts, repeat, faults, reordered, hits in (
            (examples, 1, 10, 1, (3, 4, 9, 9)),
            (generated, 5, 16, 4, (6, 7, 13, 8)),
        ):
            self.assertEqual(counts["policy"], {"hits": faults * repeat, "alarms": 0})
            self.assertEqual(
                counts["nested"],
                {"hits": faults * repeat, "alarms": reordered * repeat},
            )
            for key, n in zip(
                ("totals", "summary", "pairwise", "last"), hits, strict=True
            ):
                self.assertEqual(counts[key], {"hits": n * repeat, "alarms": 0})

    def test_four_panels_of_five_families_and_five_variants(self):
        cases = list(histories())
        self.assertEqual(len(cases), 100)
        self.assertEqual(len({case.name for case in cases}), 100)
        for panel in ("jobs", "display", "movements", "precedence"):
            subset = [case for case in cases if case.name.startswith(panel + "-")]
            self.assertEqual(len(subset), 25)
            self.assertEqual(
                sum(case.expected["benchmark_allowed"] for case in subset), 5
            )
        self.assertEqual(sum(case.partial for case in cases), 10)

    def test_all_independent_answers_and_prefixes(self):
        report = check_cases()
        self.assertEqual(report["correct"], 100)
        self.assertEqual(report["clean"], 20)
        self.assertEqual(report["blocked"], 80)
        self.assertEqual(report["partial"], 10)
        self.assertEqual(report["reproduced"], 80)
        self.assertEqual(report["false_approvals"], 0)
        self.assertEqual(report["false_alarms"], 0)
