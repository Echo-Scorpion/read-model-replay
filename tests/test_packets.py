import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from read_model_replay import compare
from tests.test_compare import ROOT, fixture


class ProfileTests(unittest.TestCase):
    def test_reject_destination_links_even_if_their_target_does_not_exist(self):
        from read_model_replay import export_prefix
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = next((ROOT / "examples").glob("01-*"))
            path = root / "alias"
            # Simulate the final entry being a dangling directory link even on
            # Windows hosts where creating a link requires special privileges.
            original = Path.is_symlink
            with patch.object(
                Path, "is_symlink", lambda loc: loc == path or original(loc)
            ):
                with self.assertRaisesRegex(ValueError, "link"):
                    export_prefix(source, path)
            self.assertFalse(path.exists())

    def test_export_cannot_create_intermediate_directories_in_the_input(self):
        from read_model_replay import export_prefix
        from read_model_replay.packets import write_new

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input"
            write_new(source, {"input.json": fixture(1)[0]})
            export_prefix(source, source / "unwanted" / ".." / ".." / "packet")
            self.assertTrue((root / "packet" / "input.json").exists())
            self.assertEqual([path.name for path in source.iterdir()], ["input.json"])

    def test_no_accidental_approval_on_invalid_evidence(self):
        for path, value in [
            (("frames",), []),
            (("policy",), "set"),
            (("frames", 0, "event"), 5),
            (("frames", 0, "truth"), None),
            (("frames", 0, "truth", "pages"), [None]),
            (("frames", 0, "candidate", "revision"), True),
            (("frames", 0, "reference", "revision"), 7.0),
            (("frames", 0, "candidate", "scope"), 1),
            (("frames", 0, "truth", "pages", 0, 0), {"qty": "1"}),
            (("frames", 0, "truth", "pages", 0, 0, "qty"), 1),
            (("frames", 0, "truth", "pages", 0, 0, "part"), "\ud800"),
            (("frames", 0, "candidate", "pages", 0, 0, "extra"), "lost"),
        ]:
            with self.subTest(path=path):
                packet, _ = fixture(11)
                branch = packet
                for step in path[:-1]:
                    branch = branch[step]
                branch[path[-1]] = value
                with self.assertRaises(ValueError):
                    compare(packet)

    def test_replay_all_original_findings(self):
        from read_model_replay import failing_prefix

        for n in range(1, 13):
            packet, expected = fixture(n)
            result = compare(packet)
            with self.subTest(n=n):
                if result.benchmark_allowed:
                    with self.assertRaises(ValueError):
                        failing_prefix(packet)
                    continue
                good = copy.deepcopy(packet["frames"][0])
                good.update(
                    event="healed", reference=good["truth"], candidate=good["truth"]
                )
                packet["frames"].append(good)
                before = copy.deepcopy(packet)
                prefix = failing_prefix(packet, result)
                self.assertEqual(len(prefix["frames"]), expected["checked"])
                self.assertEqual(compare(prefix), result)
                self.assertEqual(compare(prefix).as_dict(), expected)
                prefix["frames"][0]["truth"]["scope"] = "another"
                self.assertEqual(packet, before)

    def test_refuse_stale_decision(self):
        from read_model_replay import failing_prefix

        packet, _ = fixture(7)
        decision = compare(packet)
        packet["frames"][2]["candidate"]["pages"][0][0]["qty"] = "5"
        with self.assertRaises(ValueError):
            failing_prefix(packet, decision)


class CommandTests(unittest.TestCase):
    def call(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "app.py"), *args],
            capture_output=True,
            timeout=30,
        )

    def test_explicit_export_and_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "new input name"
            source.mkdir()
            packet, expected = fixture(1)
            path = source / "input.json"
            raw = json.dumps(packet).encode("utf-8-sig")
            path.write_bytes(raw)
            out = Path(tmp) / "small packet"
            run = self.call(source, "--export", out)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout), expected)
            self.assertEqual(run.stderr, b"")
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(len(list(source.iterdir())), 1)
            self.assertEqual(
                len(json.loads((out / "input.json").read_bytes())["frames"]), 2
            )
            self.assertEqual(self.call(out).stdout, run.stdout)
            for dest in (source, source / "copy", out):
                self.assertNotEqual(self.call(source, "--export", dest).returncode, 0)
            self.assertFalse((source / "copy").exists())
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(self.call(out).stdout, run.stdout)

    def test_structural_error_has_no_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            for raw in (b'{"policy":1,"policy":2}', b"[NaN]", b"\xff", b"{}", b"{}{}"):
                (Path(tmp) / "input.json").write_bytes(raw)
                result = self.call(tmp)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(b"Traceback", result.stderr)
