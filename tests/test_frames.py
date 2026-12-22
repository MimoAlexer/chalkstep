"""Call navigation across breakpoints, saved sessions and shared returns."""
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import unittest

from chalkstep import (
    ChalkError, Frame, Machine, Span, assemble, compile_source, dumps, loads,
    restore_session, save_session, to_assembly, verify,
)
from chalkstep.debugger import debug_session

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SOURCE = (EXAMPLES / "functions.chalk").read_text(encoding="utf-8")
INPUTS = {"x": 3, "y": 4}


def new_vm(**opts):
    return Machine(loads(dumps(compile_source(SOURCE))), inputs=INPUTS, history=128, **opts)


class InlineFrames(unittest.TestCase):
    def test_stepping_over_a_statement_skips_internal_stops(self):
        vm = new_vm()
        vm.add_breakpoint(2)
        vm.add_breakpoint(6)
        self.assertEqual(vm.resume(), "breakpoint")
        vm.watch("x")
        self.assertEqual(vm.step_over(), "statement")
        self.assertEqual((vm.pc, vm.stack, vm.frames), (38, (), ()))
        self.assertEqual(vm.variables, {"x": 3, "y": 4, "d": 25})
        with self.assertRaisesRegex(ValueError, "no active"):
            vm.finish()
        self.assertEqual(vm.step_over(), "halt")
        self.assertEqual((vm.output, vm.spent), ((25,), 42))
        self.assertEqual(vm.step_over(), "halt")
        self.assertEqual(vm.previous_statement(), "statement")
        self.assertEqual(vm.pc, 38)
        self.assertEqual(vm.previous_statement(), "statement")
        self.assertEqual(vm.pc, 27)
        self.assertEqual(len(vm.frames), 2)

    def test_undo_and_restore_each_return(self):
        vm = new_vm()
        vm.add_breakpoint(2)
        self.assertEqual(vm.resume(), "breakpoint")
        outer, first, second = vm.program.frames
        self.assertEqual(vm.frames, (outer, first))
        self.assertEqual(vm.finish(), "return")
        self.assertEqual((vm.pc, vm.stack, vm.frames), (23, (9,), (outer,)))
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.frames, (outer, second))
        self.assertEqual(vm.step_over(), "return")
        self.assertEqual((vm.pc, vm.stack), (32, (9, 16)))
        vm = restore_session(save_session(vm))
        self.assertEqual(vm.frames, (outer,))
        self.assertEqual(vm.finish(), "return")
        self.assertEqual((vm.pc, vm.stack, vm.frames), (37, (25,), ()))
        self.assertEqual(vm.why(stack=0).nodes[-1].op, "ADD")
        vm.back()
        self.assertEqual(vm.frames, (outer,))
        self.assertEqual(vm.finish(), "return")
        self.assertEqual(vm.run().output, (25,))
        self.assertEqual(vm.spent, 43)

    def test_sibling_and_nested_returns_and_conditional_branches(self):
        source = """fn a()=1;
        fn b()=2;
        fn alias()=a();
        fn choose(x)=x && (a()+b());
        print alias()+b();
        print choose(0);
        print choose(1);"""
        p = compile_source(source)
        vm = Machine(p, history=128)
        vm.add_breakpoint(1)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(len(vm.frames), 2)
        self.assertEqual(vm.frames[0].end, vm.frames[1].end)
        self.assertEqual(vm.finish(), "return")
        self.assertEqual(vm.instruction.op, "SITE")
        self.assertEqual(vm.stack, (1,))
        self.assertEqual(len(vm.frames), 1)
        self.assertEqual(vm.finish(), "return")
        self.assertEqual(vm.stack, (1, 2))
        self.assertEqual(vm.run().output, (3, 0, 1))
        for optimize in (False, True):
            vm = Machine(compile_source(source, optimize=optimize))
            while not vm.halted:
                expected = tuple(f for f in vm.program.frames if f.site <= vm.pc < f.end)
                self.assertEqual(vm.frames, expected)
                vm.step()

    def test_only_active_frames_at_every_address(self):
        terms = "+".join(f"f({i})" for i in range(60))
        source = "fn s(a)=a*a; fn f(v)=s(v)+s(v+1); print " + terms + ";"
        vm = Machine(compile_source(source))
        self.assertEqual(len(vm.program.frames), 180)
        while not vm.halted:
            self.assertEqual(vm.frames, tuple(f for f in vm.program.frames if f.site <= vm.pc < f.end))
            vm.step()

    def test_faults_and_fuel_still_stop_at_exact_op(self):
        source = "fn inv(x)=9/x;\nfn wrapped(y)=inv(y);\nprint wrapped(0);"
        vm = Machine(compile_source(source), history=32)
        vm.next_statement()
        self.assertEqual(len(vm.frames), 1)
        with self.assertRaisesRegex(ChalkError, "division by zero"):
            vm.finish()
        self.assertEqual(len(vm.frames), 2)
        self.assertEqual((vm.instruction.op, vm.stack), ("DIV", (9, 0)))
        before = save_session(vm)
        with self.assertRaises(ChalkError):
            vm.step_over()
        self.assertEqual(save_session(vm), before)
        limited = new_vm(limit=20)
        limited.add_breakpoint(2)
        limited.resume()
        with self.assertRaisesRegex(ChalkError, "limit"):
            limited.finish()
        self.assertEqual((limited.pc, limited.spent, len(limited.frames)), (20, 20, 2))

    def test_legacy_sites_are_step_targets_without_frames(self):
        program = compile_source(SOURCE)
        legacy = assemble(to_assembly(program))
        self.assertEqual(loads(dumps(legacy)).frames, ())
        vm = Machine(legacy, inputs=INPUTS)
        while vm.instruction.op != "SITE":
            vm.next_statement()
        with self.assertRaises(ValueError):
            vm.finish()
        self.assertEqual(vm.run().output, (25,))
        plain = json.loads(dumps(program))
        del plain["frames"]
        plain["format"] = "chalkstep/3"
        self.assertEqual(loads(json.dumps(plain)), replace(program, frames=()))

    def test_format_strictness(self):
        p = compile_source(SOURCE)
        raw = json.loads(dumps(p))
        for bad in (None, [], {}, [None], [True], [[1,2,3]], [[True,23,98,6]],
                    [[18,23,98,6]], [[13,37,159,False]], [[13,37,159,65]],
                    raw["frames"][::-1], raw["frames"][:-1]):
            with self.assertRaises(ChalkError):
                loads(json.dumps(raw | {"frames": bad}))
        for position in (SOURCE.index("x"), SOURCE.index("="), SOURCE.index("let")):
            bad = Frame(13, 37, Span(position, position+(3 if position == SOURCE.index("let") else 1)))
            if position == SOURCE.index("x"):
                # A foreign valid identifier of one character is still data.
                verify(replace(p, frames=(bad,) + p.frames[1:]))
            else:
                with self.assertRaises(ChalkError):
                    verify(replace(p, frames=(bad,) + p.frames[1:]))

    def test_script_stops_and_frames_at_fault(self):
        out, err = StringIO(), StringIO()
        script = (EXAMPLES / "frames.txt").read_text(encoding="utf-8")
        self.assertEqual(debug_session(new_vm(), StringIO(script), out, err), 0)
        self.assertEqual(out.getvalue(), "25\n")
        self.assertIn("square  called at 3:32", err.getvalue())
        self.assertIn("square  called at 3:50", err.getvalue())
        self.assertIn("return pc=37", err.getvalue())
        self.assertIn("stack=[9, 16]", err.getvalue())
        out, err = StringIO(), StringIO()
        vm = Machine(compile_source("fn bad()=1/0;\nprint bad();"))
        status = debug_session(vm, StringIO("o\nframes\nquit\n"), out, err)
        self.assertEqual(status, 1)
        self.assertIn("bad  called at 2:7", err.getvalue())
