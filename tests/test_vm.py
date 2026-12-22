"""Driver isolation, breakpoints, source spans and exact budget semantics."""
from pathlib import Path
import unittest

from chalkstep import ChalkError, Machine, SourceMap, Span, compile_source, interpret, run


GCD = (Path(__file__).resolve().parents[1] / "examples/gcd.chalk").read_text(encoding="utf-8")


class MachineTests(unittest.TestCase):
    def test_trace_invariants_and_source_positions(self):
        vm = Machine(compile_source(GCD))
        rows = list(vm.trace())
        self.assertEqual(len(rows), vm.steps)
        self.assertEqual(rows[0].pc, 0)
        self.assertIsNone(rows[-1].next_pc)
        self.assertEqual(rows[-1].op, "HALT")
        self.assertEqual([e.printed for e in rows if e.printed is not None], [21])
        self.assertEqual([e.write[2] for e in rows if e.write and e.write[0] == 2],
                         [147, None, 21, None, 0, None])
        for i, e in enumerate(rows):
            self.assertEqual(e.step, i + 1)
            self.assertEqual(len(e.before), vm.verification.heights[e.pc])
            if i:
                self.assertEqual(rows[i - 1].after, e.before)
                self.assertEqual(rows[i - 1].next_pc, e.pc)
                self.assertIn(e.pc, vm.verification.successors[rows[i - 1].pc])
            if e.op == "MOD":
                self.assertEqual((e.line, e.column), (5, 23))
                self.assertEqual(GCD[e.start:e.end], "%")
        self.assertEqual(vm.run().globals, {"a": 21, "b": 0})
        self.assertEqual(vm.stack, ())
        self.assertIsNone(vm.step())
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.next_statement(), "halt")

    def test_debugger_stops_before_each_execution(self):
        vm = Machine(compile_source(GCD))
        for line in (1, 8, 0, True, 100):
            with self.assertRaises(ValueError):
                vm.add_breakpoint(line)
        vm.add_breakpoint(5)
        for a, b in ((1071, 462), (462, 147), (147, 21)):
            self.assertEqual(vm.resume(), "breakpoint")
            self.assertEqual(vm.instruction.op, "MARK")
            self.assertEqual(vm.variables, {"a": a, "b": b})
            self.assertEqual(vm.stack, ())
            self.assertEqual(vm.step().op, "MARK")
            self.assertEqual(vm.next_statement(), "statement")
            self.assertEqual(vm.variables["remainder"], a % b)
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.output, (21,))
        vm.restart()
        self.assertEqual((vm.steps, vm.pc, vm.output, vm.variables), (0, 0, (), {}))
        self.assertEqual(vm.breakpoints, {5})
        self.assertEqual(vm.resume(), "breakpoint")
        vm.remove_breakpoint(5)
        self.assertEqual(vm.resume(), "halt")

    def test_initial_and_same_line_breakpoints(self):
        vm = Machine(compile_source("print 0; print 1;"))
        vm.add_breakpoint(1)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.steps, 0)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.output, (0,))
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.output, (0, 1))

    def test_snapshot_isolation_and_scope_exit(self):
        program = compile_source("let x = 7; { let x = x + 2; print x; } print x;")
        a, b = Machine(program), Machine(program)
        a.next_statement()
        copied = a.variables
        copied["x"] = 999
        self.assertEqual(a.variables, {"x": 7})
        a.next_statement()
        self.assertEqual(a.slots, (7, 9))
        self.assertEqual(a.variables, {"x": 9})
        self.assertEqual(b.variables, {})
        a.next_statement()
        self.assertEqual(a.slots, (7, None))
        self.assertEqual(a.variables, {"x": 7})
        self.assertEqual(a.run(), b.run())

    def test_runtime_fault_never_partly_consumes_operands(self):
        for source, op, stack in [
            ("print 1 / 0;", "DIV", (1, 0)),
            ("assert 0;", "ASSERT", (0,)),
            ("print -(-9223372036854775808);", "NEG", (-(2**63),)),
            ("print 9223372036854775807 + 1;", "ADD", (2**63 - 1, 1)),
        ]:
            vm = Machine(compile_source(source))
            with self.assertRaises(ChalkError) as first:
                vm.run()
            pc, count = vm.pc, vm.steps
            self.assertEqual((vm.stack, vm.instruction.op), (stack, op))
            with self.assertRaises(ChalkError) as again:
                vm.step()
            self.assertEqual((vm.pc, vm.steps, vm.stack), (pc, count, stack))
            self.assertEqual(first.exception.span, again.exception.span)

    def test_limits_count_halt_and_never_reset_on_resume(self):
        self.assertEqual(run("", limit=1).steps, 1)
        self.assertEqual(run("print 4;", limit=4).output, (4,))
        machine = Machine(compile_source("while 1 {}"), limit=6)
        machine.add_breakpoint(1)
        self.assertEqual(machine.resume(), "breakpoint")
        self.assertEqual(machine.resume(), "breakpoint")
        with self.assertRaises(ChalkError) as caught:
            machine.resume()
        self.assertEqual(caught.exception.phase, "limit")
        self.assertEqual(machine.steps, 6)
        with self.assertRaises(ChalkError):
            machine.step()
        self.assertEqual(machine.steps, 6)
        for bad in (False, 0, -1, "1", 1.0):
            for engine in (run, interpret):
                with self.assertRaises(ValueError):
                    engine("", limit=bad)

    def test_unicode_crlf_span_and_diagnostic(self):
        source = "// 🎵\r\n\tprint 1 / 0;\r\n"
        pos = source.index("/")
        self.assertEqual(SourceMap(source).location(pos), (1, 1))
        with self.assertRaises(ChalkError) as caught:
            run(source)
        err = caught.exception
        self.assertEqual(err.span, Span(source.rindex("/"), source.rindex("/") + 1))
        self.assertIn("demo:2:10:", err.render(source, "demo"))
        self.assertNotIn("\x1b", err.render(source, "\x1b[2J"))
