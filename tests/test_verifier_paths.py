"""Concrete rejection routes, structural boundaries, CLI and bounded rendering."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c

ROOT = Path(__file__).resolve().parents[1]


class PathTests(unittest.TestCase):
    def rejected(self, source, kind):
        with self.assertRaises(c.VerificationError) as caught:
            c.assemble(source)
        error = caught.exception
        self.assertIsInstance(error, c.ChalkError)
        self.assertEqual(error.phase, "verify")
        self.assertEqual(error.kind, kind)
        return error

    def test_seeded_path_replay_sample(self):
        from tools.check_paths import survey

        rows = survey(1000)
        self.assertEqual(sum(rows.values()), 1000)
        self.assertEqual(set(rows), {"merge", "underflow", "uninitialized", "nonempty", "valid", "structural"})

    def test_published_merge(self):
        source = (ROOT / "examples/bad_join.csa").read_text(encoding="utf-8")
        error = self.rejected(source, "merge")
        self.assertEqual(error.pc, 8)
        self.assertIsNone(error.slot)
        low, high = error.paths
        self.assertEqual(low.pcs, (0, 1, 2, 3, 4, 7, 8))
        self.assertEqual(high.pcs, (0, 1, 2, 3, 4, 5, 6, 8))
        self.assertEqual(low.heights, (0, 0, 0, 0, 1, 0, 0))
        self.assertEqual(high.heights, (0, 0, 0, 0, 1, 0, 1, 1))
        self.assertEqual(low.lines, (3, 4, 5, 6, 7, 11, 13))
        self.assertEqual(high.ops[-3:], ("PUSH", "JUMP", "PRINT"))
        self.assertIsNone(high.initialized)
        self.assertIn("static path 2  height 1", error.render(source))
        error.evidence()["paths"][0]["pcs"].clear()
        self.assertEqual(error.paths[0].pcs[0], 0)
        fixed = c.assemble(source.replace("missing:\nMARK", "missing:\nPUSH 0"))
        for flag in (0, 1):
            self.assertEqual(c.Machine(fixed, inputs={"flag": flag}).run().output, (flag,))

    def test_backedge_and_cleared_flag(self):
        source = (ROOT / "examples/bad_scope.csa").read_text(encoding="utf-8")
        error = self.rejected(source, "uninitialized")
        self.assertEqual((error.pc, error.slot), (3, 0))
        route, = error.paths
        self.assertEqual(route.pcs, (0, 1, 2, 3, 4, 5, 6, 2, 3))
        self.assertEqual(route.initialized, (False, False, True, True, True, True, False, False, False))
        self.assertIn("slot 0 unset after CLEAR at pc 5", error.render(source))
        fixed = c.assemble(source.replace("CLEAR 0", "PUSH 0\nSTORE 0"))
        self.assertEqual(c.Machine(fixed).run().globals, {"x": 0})

    def test_bounded_render_complete_arrays_and_same_named_slots(self):
        source = ".slot x\n.slot x\nPUSH 3\nSTORE 0\n" + "MARK\n" * 9000 + "LOAD 1\nPRINT\nHALT"
        error = self.rejected(source, "uninitialized")
        route, = error.paths
        self.assertEqual(len(route.pcs), 9003)
        self.assertTrue(all(value is False for value in route.initialized))
        self.assertEqual(len(error.evidence()["paths"][0]["pcs"]), 9003)
        self.assertLess(len(error.render(source)), 600)
        self.assertIn("...", error.render(source))

    def test_partial_data_is_never_accepted_for_execution(self):
        for source in ("NOPE\nHALT", "PUSH 1", "HALT\nHALT", "JUMP nowhere\nHALT"):
            with self.assertRaises(c.ChalkError) as caught:
                c.assemble(source)
            self.assertNotIsInstance(caught.exception, c.VerificationError)
        path = self.rejected("PUSH 6\nNEG\nADD\nHALT", "underflow").paths[0]
        self.assertEqual(path.pcs, (0, 1, 2))
        self.assertEqual(path.heights, (0, 1, 1))
        self.assertEqual(self.rejected("PUSH 7\nHALT", "nonempty").pc, 1)

    def test_saved_json_and_binary(self):
        invalid = bytes.fromhex("89 43 53 42 01 00 00 00 02 07 00 00 00 00 00 00")
        record = json.dumps({"format":"chalkstep/1", "name":"demo", "slots":[], "source":"",
                             "code":[["PRINT",None,0,0],["HALT",None,0,0]]}).encode("utf-8")
        for raw in (record, invalid):
            with self.assertRaises(c.VerificationError) as caught:
                c.decode_program(raw)
            self.assertEqual(caught.exception.paths[0].heights, (0,))
            self.assertEqual(caught.exception.paths[0].ops, ("PRINT",))

    def test_cli_check_without_artifacts(self):
        def invoke(*args, data=b"", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *args],
                                    cwd=ROOT, input=data, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, status, result.stderr + result.stdout)
            self.assertNotIn(b"Traceback", result.stderr)
            return result

        error = invoke("check", "examples/bad_join.csa", "--asm", status=1)
        self.assertIn(b"static path 1  height 0", error.stderr)
        self.assertEqual(error.stdout, b"")
        report = json.loads(invoke("check", "examples/bad_scope.csa", "--asm", "--json", status=1).stdout)
        self.assertFalse(report["ok"])
        self.assertFalse(report["evidence"]["paths"][0]["initialized"][-1])
        ok = json.loads(invoke("check", "examples/join.csa", "--asm", "--json").stdout)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["inputs"], ["choose"])
        self.assertEqual(ok["max_stack"], 2)
        good = c.pack(c.compile_source("print 1 + 2 * 3;"))
        self.assertEqual(json.loads(invoke("verify", "-", "--json", data=good).stdout)["max_stack"], 3)
        invalid = json.loads(invoke("verify", "-", "--json", data=b"{}", status=1).stdout)
        self.assertFalse(invalid["ok"])
        self.assertNotIn("evidence", invalid)
        invoke("check", "-", "--asm", "--optimize", status=2)
