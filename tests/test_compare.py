"""Finite-domain comparisons of user-visible program behavior."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import compile_source, compare_programs


ROOT = Path(__file__).resolve().parents[1]


def code(text):
    return compile_source(text)


class ComparisonTests(unittest.TestCase):
    def test_no_input_and_output_prefix(self):
        a = code("print 3;")
        b = code("print 3; print 5;")
        report = compare_programs(a, b, {})
        self.assertEqual(report["inputs"], {})
        self.assertEqual(report["difference"], {"field": "output[1]", "left": "end", "right": 5})
        self.assertEqual(compare_programs(b, a, {})["difference"]["right"], "end")

    def test_first_order_signed_tie_and_error_position(self):
        left = code("input q; input p; print 0;")
        right = code("input p; input q;\nassert !(p || q);\nprint 0;")
        domains = {"q": (-2, 2), "p": (-2, 2)}
        report = compare_programs(left, right, domains)
        self.assertEqual(report["inputs"], {"q": 1, "p": 0})
        self.assertEqual(report["compared"], 2)
        self.assertEqual(report["difference"]["field"], "error")
        self.assertEqual(report["difference"]["left"], "success")
        reason = report["difference"]["right"]
        self.assertEqual((reason["line"], reason["column"]), (2, 1))
        self.assertEqual(reason["message"], "assertion failed")

    def test_comparison_uses_fresh_input_for_both_sides(self):
        a = code("input n; let x=n; n=n+1; print x*2;")
        b = code("input n; print n+n;")
        domain = {"n": (-3, 4)}
        self.assertEqual(compare_programs(a, b, domain)["status"], "agree")
        report = compare_programs(a, b, domain, include_globals=True)
        self.assertEqual(report["difference"], {"field":"globals.n", "left": 1, "right": 0})
        self.assertEqual(report["inputs"], {"n": 0})
        self.assertEqual(domain, {"n": (-3, 4)})
        extra = compare_programs(code("let a=7;"), code(""), {}, include_globals=True)
        self.assertEqual(extra["difference"], {"field":"globals.a", "left": 7, "right": "absent"})

    def test_limit_stops_even_when_both_programs_diverge(self):
        p = code("input start; while start {}")
        report = compare_programs(p, p, {"start": (0, 2)}, limit=30)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["compared"], 1)
        self.assertEqual(report["inputs"], {"start": 1})
        self.assertEqual(report["side"], "left")
        self.assertEqual(report["reason"], "per-run limit")
        self.assertEqual(report["steps"], 42)

    def test_invalid_domains_rejected_before_execution(self):
        p = code("input x; print x;")
        q = code("input y; print y;")
        with self.assertRaisesRegex(ValueError, "same input"):
            compare_programs(p, q, {"x": (0, 1)})
        for domain in ({}, {"y": (1,2)}, {5: (1,2)}, [], {"x": [1,2]},
                       {"x": (1,2,3)}, {"x": (1,True)}, {"x": (1.0,2)},
                       {"x": (-2**63-1,0)}, {"x": (0,2**63)}, {"x": (5,2)}):
            with self.subTest(domain=domain), self.assertRaises(ValueError):
                compare_programs(p, p, domain)
        both = code("input x; input y;")
        with self.assertRaisesRegex(ValueError, "4096"):
            compare_programs(both, both, {"x": (0, 64), "y": (0, 63)})
        for bad in (0, -1, 1.5, False):
            with self.assertRaises(ValueError):
                compare_programs(p, p, {"x": (1,1)}, total_limit=bad)
            with self.assertRaises(ValueError):
                compare_programs(p, p, {"x": (1,1)}, limit=bad)
        with self.assertRaises(TypeError):
            compare_programs(p, p, {"x": (1,1)}, include_globals=1)

    def test_cli_witness_two_files_stdin_and_saved_bytecode(self):
        def cli(*args, stdin="", status=0):
            p = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                               cwd=ROOT, input=stdin, text=True, capture_output=True, timeout=20)
            self.assertEqual(p.returncode, status, (p.stdout, p.stderr))
            self.assertNotIn("Traceback", p.stderr)
            return p
        award, buggy = "examples/award.chalk", "examples/buggy_award.chalk"
        ranges = ("--range", "completed=0..1", "--range", "score=0..100")
        base = ("compare", award, buggy, *ranges)
        direct = json.loads(cli(*base, "--json", status=1).stdout)
        self.assertEqual(direct["inputs"], {"completed": 1, "score": 75})
        self.assertEqual(direct["steps"], 5507)
        self.assertEqual(direct["compared"], 153)
        self.assertIn("left 1  right 0", cli(*base, "--optimize", status=1).stdout)
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder)/"left.chb", Path(folder)/"right.chb"
            cli("compile", award, "-o", a)
            cli("compile", buggy, "-o", b)
            replay = cli("compare", a, b, "--bytecode", *ranges, "--json", status=1)
            self.assertEqual(json.loads(replay.stdout), direct)
        short = cli(*base, "--total-limit", "100", "--json", status=3)
        self.assertEqual(json.loads(short.stdout)["compared"], 2)
        ok = cli("compare", award, "-", *ranges,
                 stdin=(ROOT / award).read_text(encoding="utf-8"))
        self.assertIn("agree  pairs=202/202", ok.stdout)
        ok = cli("compare", award, buggy, "--range", "score=75", "--range", "completed=0")
        self.assertIn("pairs=1/1", ok.stdout)
        cli("compare", "-", "-", status=2)
        for bad in ("completed=0..", "completed=0.1", "completed=1", "invalid", "score=3..2"):
            cli(*base, "--range", bad, status=2)
        syntax = cli("compare", award, "-", *ranges, "--json", stdin="print bad;", status=1)
        self.assertEqual(json.loads(syntax.stdout)["error"]["name"], "<stdin>")
