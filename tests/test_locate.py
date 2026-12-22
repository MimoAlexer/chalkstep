"""Source-to-address inspection on compiled code, saved code and debugger state."""
from dataclasses import FrozenInstanceError, replace
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c
from chalkstep.debugger import debug_session


ROOT = Path(__file__).resolve().parents[1]
DISTANCE = c.compile_source((ROOT / "examples/functions.chalk").read_text(encoding="utf-8"))


class LocateTests(unittest.TestCase):
    def test_inline_copies_and_callers(self):
        index = c.AddressMap(DISTANCE)
        spot = index.locate(2, 18)
        self.assertEqual(spot, c.locate(c.loads(c.dumps(DISTANCE)), 2, 18))
        self.assertEqual([(a.pc, a.op, a.height, a.frame) for a in spot.instructions],
                         [(21, "MUL", 2, 18), (30, "MUL", 3, 27)])
        self.assertEqual([(frame.site, frame.name, frame.line, frame.column, frame.parent)
                          for frame in spot.frames],
                         [(13, "distance2", 6, 9, None), (18, "square", 3, 32, 13),
                          (27, "square", 3, 50, 13)])
        call = index.locate(3, 50)
        self.assertEqual(call.calls, (27,))
        self.assertEqual([a.pc for a in call.instructions], [31])
        self.assertEqual([a.pc for a in call.markers], [])
        self.assertEqual([frame.site for frame in call.frames], [13, 27])
        self.assertIn("call targets  pc=27", call.render())
        report = spot.report()
        report["instructions"][0]["span"]["start"] = 0
        self.assertEqual(index.locate(2, 18), spot)
        self.assertGreater(spot.instructions[0].span.start, 0)
        with self.assertRaises(FrozenInstanceError):
            spot.line = 0

    def test_round_trip_endpoints_and_invalid_columns(self):
        source = "// λ\t\r\nprint 3;\n"
        grid = c.AddressMap(c.compile_source(source))
        sm = c.SourceMap(source)
        for i in range(len(source) + 1):
            self.assertEqual(grid.locate(*sm.location(i)).offset, i)
        self.assertEqual(grid.locate(3, 1).instructions[0].op, "HALT")
        self.assertEqual(grid.locate(1, 7).instructions, ())
        self.assertIn("no mapped", grid.locate(1, 4).render())
        self.assertEqual(c.locate(c.compile_source(""), 1, 1).instructions[0].pc, 0)
        for where in ((1, 8), (3, 2), (4, 1), (2, 1000000000)):
            with self.assertRaises(c.ChalkError):
                grid.locate(*where)
        for where in ((0, 1), (1, -1), (1, True), ("2", 2), (None, 1)):
            with self.assertRaises(ValueError):
                grid.locate(*where)

    def test_unusual_verified_span_overlap_and_zero_anchors(self):
        base = c.assemble("PUSH 4\nPUSH 6\nADD\nPRINT\nHALT\n")
        spans = [c.Span(0, 12), c.Span(4, 9), c.Span(5, 5), c.Span(4, 9), c.Span(1, 2)]
        program = replace(base, code=tuple(replace(ins, span=span)
                                           for ins, span in zip(base.code, spans)))
        index = c.AddressMap(program)
        for offset in range(len(base.source) + 1):
            wanted = [i for i, s in enumerate(spans)
                      if s.start <= offset < s.end or s.start == offset == s.end]
            where = c.SourceMap(base.source).location(offset)
            self.assertEqual([a.pc for a in index.locate(*where).instructions], wanted)
        with self.assertRaises(c.ChalkError):
            c.AddressMap(replace(base, code=base.code[1:]))

    def test_folded_expression_keeps_only_real_mapping(self):
        text = "print (2 + 3) * 4;"
        ordinary = c.compile_source(text)
        optimized = c.compile_source(text, optimize=True)
        self.assertEqual(c.locate(ordinary, 1, 10).instructions[0].op, "ADD")
        result = c.locate(optimized, 1, 10)
        self.assertEqual(result.instructions, ())
        self.assertEqual([m.op for m in result.markers], ["MARK"])
        self.assertEqual(c.locate(optimized, 1, 15).instructions[0].arg, 20)
        self.assertEqual(c.locate(ordinary, 1, 19).instructions[0].op, "HALT")

    def test_scripted_debugger_and_bad_queries_preserve_state(self):
        vm = c.Machine(DISTANCE, inputs={"x": 3, "y": 4}, history=50)
        out, err = StringIO(), StringIO()
        commands = (ROOT / "examples/locate.txt").read_text(encoding="utf-8")
        self.assertEqual(debug_session(vm, StringIO("locate 1:999\nlocate 2\n" + commands),
                                       out, err), 0)
        self.assertEqual(out.getvalue(), "25\n")
        self.assertIn("column outside source line", err.getvalue())
        self.assertIn("pc=21  MUL  stack=2  frame=18", err.getvalue())
        self.assertIn("pc=30  MUL  stack=3  frame=27", err.getvalue())
        self.assertEqual(err.getvalue().count("breakpoint  pc="), 2)
        self.assertEqual(vm.spent, len(DISTANCE.code))
        self.assertTrue(vm.halted)

    def test_lookup_does_not_mask_a_fault(self):
        vm = c.Machine(c.compile_source("print 1/0;"))
        err = StringIO()
        code = debug_session(vm, StringIO("continue\nlocate 1:8\nlocate 90:1\nquit\n"),
                             StringIO(), err)
        self.assertEqual(code, 1)
        self.assertIn("division by zero", err.getvalue())
        self.assertIn("line outside source", err.getvalue())
        self.assertEqual(vm.instruction.op, "DIV")

    def test_entry_point_for_saved_program_assembly_and_source(self):
        def lookup(*args, source="", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "locate",
                                     *map(str, args)], text=True, input=source, cwd=ROOT,
                                    capture_output=True, timeout=25)
            self.assertEqual(result.returncode, status, result.stderr + result.stdout)
            self.assertNotIn("Traceback", result.stderr)
            return result.stdout
        original = lookup("examples/functions.chalk", "2:18", "--json")
        self.assertEqual(json.loads(original), c.locate(DISTANCE, 2, 18).report())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "distance.chb"
            path.write_text(c.dumps(DISTANCE), encoding="utf-8")
            self.assertEqual(lookup(path, "2:18", "--bytecode", "--json"), original)
        self.assertIn("pc=1  PRINT", lookup("-", "2:3", "--asm", source="PUSH 5\nPRINT\nHALT"))
        self.assertIn("PUSH 5", lookup("-", "1:8", "--optimize", source="print 2+3;"))
        error = lookup("-", "2:3", "--json", source="print 4;", status=1)
        self.assertEqual(json.loads(error)["error"]["phase"], "locate")
        lookup("-", "0:1", status=2)
        lookup("-", "1:1", "--bytecode", "--asm", status=2)
        lookup("-", "1:1", "--optimize", "--asm", status=2)
