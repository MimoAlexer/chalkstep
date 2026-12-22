"""The proof log is an optional observation of validation, including failures."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import chalkstep as c
from chalkstep.__main__ import main


ROOT = Path(__file__).resolve().parents[1]
ASM = ROOT / "examples/converge.csa"
BAD = ROOT / "examples/bad_scope.csa"
GCD = ROOT / "examples/gcd.chalk"


def cli(*args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(map(str, args)))
    return code, out.getvalue(), err.getvalue()


class Worklist(unittest.TestCase):
    def test_late_failure_keeps_details_and_reuses_log(self):
        log = c.VerificationLog()
        self.assertFalse(log.started)
        with self.assertRaises(c.VerificationError) as cm:
            c.assemble(BAD.read_text(encoding="utf-8"), log=log)
        first = log.report()
        self.assertFalse(first["accepted"])
        self.assertEqual(first["edges"]["narrow"], 2)
        loads = [r for r in first["rows"] if r["op"] == "LOAD"]
        self.assertEqual([r["before"]["slots"] for r in loads], [[0], []])
        self.assertEqual(loads[0]["after"]["height"], 1)
        self.assertIsNone(loads[-1]["after"])
        self.assertEqual(cm.exception.pc, loads[-1]["pc"])
        self.assertIn("removed=[0]", log.render())
        program = c.compile_source("print 1;")
        self.assertEqual(c.verify(program, log=log), c.verify(program))
        following = log.report()
        self.assertTrue(following["accepted"])
        self.assertEqual(following["visits"], len(program.code))
        following["rows"][0]["edges"].clear()
        self.assertTrue(log.report()["rows"][0]["edges"])
        self.assertFalse(first["accepted"])

    def test_pagination_and_all_readers(self):
        source = ASM.read_text(encoding="utf-8")
        log = c.VerificationLog(count=256)
        program = c.assemble(source, log=log)
        reference = log.report()
        changes = [(r, e) for r in reference["rows"] for e in r["edges"] if e["action"] == "narrow"]
        self.assertEqual(len(changes), 1)
        route, change = changes[0]
        self.assertEqual((route["pc"], change["target"], change["removed"], change["queued"]),
                         (8, 9, [1], False))
        self.assertEqual(reference["visits"], len(program.code))
        for mode, raw in ((c.loads, c.dumps(program)), (c.unpack, c.pack(program)),
                          (c.decode_program, c.dumps(program).encode()), (c.decode_program, c.pack(program))):
            latest = c.VerificationLog(count=256)
            self.assertEqual(program, mode(raw, log=latest))
            self.assertEqual(latest.report(), reference)
        for width in (1, 2, 7, 13, 14):
            collected = []
            start = 1
            while start:
                page = c.VerificationLog(start=start, count=width)
                c.verify(program, log=page)
                report = page.report()
                self.assertEqual(report["edges"], reference["edges"])
                self.assertLessEqual(len(report["rows"]), width)
                collected.extend(report["rows"])
                start = report["next_visit"]
            self.assertEqual(collected, reference["rows"])

    def test_bad_join_and_last_page(self):
        path = ROOT / "examples/bad_join.csa"
        code, out, err = cli("check", path, "--asm", "--worklist", "--json")
        self.assertEqual((code, err), (1, ""))
        data = json.loads(out)
        self.assertEqual(data["evidence"]["kind"], "merge")
        edge = data["worklist"]["rows"][-1]["edges"][-1]
        self.assertEqual((edge["action"], edge["target"], edge["previous"]["height"]),
                         ("conflict", 8, 0))
        self.assertIsNone(edge["slots"])
        self.assertNotIn("worklist", json.loads(cli("check", path, "--asm", "--json")[1]))
        code, out, err = cli("check", BAD, "--asm", "--worklist", "--start", "9", "--count", "2")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("rejected", err)
        self.assertIn("static path", err)

    def test_cli_source_and_saved_bytecode(self):
        code, out, err = cli("check", GCD, "--worklist", "--count", "1", "--json")
        self.assertEqual((code, err), (0, ""))
        result = json.loads(out)
        self.assertTrue(result["worklist"]["accepted"])
        self.assertEqual(result["worklist"]["next_visit"], 2)
        self.assertIn("continue with --start 2", cli("check", GCD, "--worklist", "--count", "1")[1])
        compiled = c.compile_source(GCD.read_text(encoding="utf-8"), str(GCD))
        with TemporaryDirectory() as directory:
            for name, data in (("a.csb", c.pack(compiled)), ("b.chb", c.dumps(compiled).encode())):
                dest = Path(directory) / name
                dest.write_bytes(data)
                actual = cli("verify", dest, "--worklist", "--count", "1", "--json")
                self.assertEqual(json.loads(actual[1]), result)
        self.assertEqual(cli("check", GCD, "--count", "1")[0], 2)
        self.assertEqual(cli("check", GCD, "--worklist", "--count", "257")[0], 2)

    def test_bounds_and_rejection_without_reachability(self):
        for options in (dict(start=False), dict(count=True), dict(count=257), dict(start=0)):
            with self.assertRaises(ValueError):
                c.VerificationLog(**options)
        with self.assertRaises(TypeError):
            c.verify(c.compile_source(""), log=object())
        log = c.VerificationLog()
        with self.assertRaises(c.ChalkError):
            c.verify(c.Program("", (), ()), log=log)
        self.assertTrue(log.started)
        self.assertFalse(log.report()["accepted"])
        self.assertEqual(log.report()["rows"], [])
