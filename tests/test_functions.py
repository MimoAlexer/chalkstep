"""Pure expression functions and debug-visible inlining semantics."""
from io import StringIO
import json
from pathlib import Path
import unittest

from chalkstep import (
    ChalkError, Console, Machine, Profile, assemble, check_trace, compile_source,
    dumps, interpret, lint, loads, restore_session, run, save_session, to_assembly,
    trace_record, verify,
)
from chalkstep.console import repl
from chalkstep.debugger import debug_session


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
DISTANCE = (EXAMPLES / "functions.chalk").read_text(encoding="utf-8")
ARGS = {"x": 3, "y": 4}


class PureFunctions(unittest.TestCase):
    def test_nested_same_call_and_contextual_names(self):
        source = """
        input x;
        fn sub(x, y) = x - y;
        fn fn(fn) = sub(fn, 2);
        fn offset() = 2;
        let fn = x;
        fn = fn(fn) + offset();
        print sub(9, sub(8, 3));
        print fn;
        print x;
        """
        for engine in (interpret, run):
            result = engine(source, inputs={"x": 21})
            self.assertEqual(result.output, (4, 21, 21))
            self.assertEqual(result.globals, {"fn": 21, "x": 21})

    def test_resolver_rejects_invalid_contexts_even_when_skipped(self):
        for marked in (
            "fn f(x)=x; fn @f(x)=x;",
            "fn f(x,@x)=x;",
            "fn f()=@f();",
            "fn f()=@g(); fn g()=1;",
            "input x; fn f()=@x;",
            "fn f(x)=1||@unknown;",
            "print 1 || @absent(7);",
            "fn f(x)=x; print @f();",
            "fn f()=1; print @f(9);",
            "print 1; @fn f()=2;",
            "while 0 {@fn x()=1;}",
            "fn f()=@open();",
            "print @__import__(1);",
        ):
            for engine in (compile_source, interpret):
                with self.subTest(marked=marked, engine=engine):
                    with self.assertRaises(ChalkError) as exc:
                        engine(marked.replace("@", ""))
                    self.assertEqual(exc.exception.phase, "resolve")
                    self.assertEqual(exc.exception.span.start, marked.index("@"))
        for malformed in ("fn f(a,)=1;", "fn f()={};", "print f(,1);", "print f(1,);",
                          "fn f()=print 1;", "fn f(x) x;", "fn f(x)=x; f(1);"):
            with self.assertRaises(ChalkError) as exc:
                compile_source(malformed)
            self.assertEqual(exc.exception.phase, "parse")

    def test_distance_debugger_pause_replay_and_why(self):
        vm = Machine(compile_source(DISTANCE), inputs=ARGS, history=128)
        vm.add_breakpoint(2)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual((vm.pc, vm.instruction.op, vm.variables["x"]), (18, "SITE", 3))
        self.assertEqual(vm.stack, ())
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual((vm.pc, vm.variables["x"], vm.stack), (27, 4, (9,)))
        self.assertEqual(vm.why(name="x").value, 4)
        self.assertEqual(vm.why(slot=0).value, 3)
        self.assertEqual(vm.why(stack=0).nodes[-1].op, "MUL")
        restored = restore_session(save_session(vm))
        self.assertEqual(restored.why(name="x"), vm.why(name="x"))
        self.assertEqual(restored.resume(), "halt")
        self.assertEqual(restored.output, (25,))
        self.assertEqual(restored.variables, {"x": 3, "y": 4, "d": 25})
        self.assertTrue(restored.why(output=1).complete)
        self.assertEqual(vm.previous_statement(), "statement")
        self.assertEqual(vm.pc, 18)
        self.assertEqual(vm.next_statement(), "statement")
        self.assertEqual((vm.pc, vm.stack), (27, (9,)))
        self.assertEqual(vm.run(), restored.run())

    def test_callee_formal_hides_caller_until_clear(self):
        source = ("fn twice(x)=x+x;\nfn outer(x)=twice(x+1)+x;\n"
                  "let x=10;\nprint 100+outer(3);\nprint x;")
        vm = Machine(compile_source(source), history=100)
        vm.watch("x")
        states = []
        while vm.resume() == "watchpoint":
            states.append((vm.last_watch.slot, vm.variables["x"]))
        self.assertEqual(states, [(0, 10), (1, 3), (2, 4), (2, 3), (1, 10)])
        self.assertEqual(vm.output, (111, 10))
        vm.restart()
        vm.unwatch("x")
        vm.add_breakpoint(1, condition="x==4")
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual((vm.stack, vm.inspect("x+1")), ((100,), 5))
        with self.assertRaisesRegex(ChalkError, "function calls"):
            vm.inspect("twice(x)")
        self.assertEqual(vm.resume(), "halt")

    def test_failure_is_atomic_and_preserves_parameter_or_argument_scope(self):
        for optimize in (False, True):
            vm = Machine(compile_source("fn div(x,y)=x/y; let x=8; print div(3,0);",
                                        optimize=optimize), history=128)
            with self.assertRaisesRegex(ChalkError, "division by zero"):
                vm.run()
            self.assertEqual(vm.variables, {"x": 3, "y": 0})
            self.assertEqual(vm.why(stack=1).value, 0)
            self.assertEqual(vm.previous_statement(), "statement")
            self.assertEqual(vm.instruction.op, "SITE")
            self.assertEqual(vm.previous_statement(), "statement")
            self.assertEqual(vm.variables, {"x": 8})
            vm = Machine(compile_source("fn f(x,y)=x; let x=8; print f(3,1/0);",
                                        optimize=optimize))
            with self.assertRaises(ChalkError):
                vm.run()
            self.assertEqual(vm.slots, (8, None, None))

    def test_bytecode_version_and_assembly_rules(self):
        p = compile_source(DISTANCE)
        record = json.loads(dumps(p))
        self.assertEqual(record["format"], "chalkstep/4")
        self.assertEqual(loads(dumps(p)), p)
        for fmt in ("chalkstep/1", "chalkstep/2"):
            with self.assertRaises(ChalkError):
                loads(json.dumps(record | {"format": fmt}))
        self.assertEqual(json.loads(dumps(compile_source("fn f()=1;")))["format"], "chalkstep/1")
        self.assertEqual(json.loads(dumps(compile_source("input x;")))["format"], "chalkstep/2")
        rewritten = assemble(to_assembly(p))
        self.assertEqual(Machine(rewritten, inputs=ARGS).run().output, (25,))
        self.assertEqual(verify(rewritten), verify(p))
        carried = assemble("PUSH 5\nSITE\nPRINT\nHALT")
        self.assertEqual(verify(carried).heights[1], 1)
        self.assertEqual(json.loads(dumps(carried))["format"], "chalkstep/3")
        for bad in ("PUSH 5\nMARK\nPRINT\nHALT", "SITE 2\nHALT", "CALL\nHALT"):
            with self.assertRaises(ChalkError):
                assemble(bad)

    def test_traces_count_sites_and_preserve_shapes(self):
        p = compile_source(DISTANCE)
        profile = Profile(p)
        result = profile.run(inputs=ARGS)
        self.assertEqual((result.steps, result.output), (42, (25,)))
        report = profile.report()
        self.assertEqual(report["summary"]["statements_covered"], 7)
        self.assertEqual(report["opcodes"]["SITE"], 3)
        self.assertTrue(report["summary"]["complete"])
        vm = Machine(p, inputs=ARGS)
        rows = [trace_record(event) for event in vm.trace()]
        replay = check_trace(p, "".join(json.dumps(row)+"\n" for row in rows), inputs=ARGS)
        self.assertTrue(replay.ok)
        self.assertEqual((replay.max_stack, replay.steps), (4, 42))
        self.assertTrue(all(r["before"] == r["after"] for r in rows if r["op"] == "SITE"))

    def test_lint_and_short_circuit_optimization(self):
        self.assertEqual(lint(DISTANCE), ())
        while_call = "fn active(n)=n>0; input n; while active(n){n=n-1;}"
        self.assertEqual(lint(while_call), ())
        self.assertEqual([d.code for d in lint(while_call.replace("n=n-1;", "print n;"))],
                         ["invariant-loop"])
        unused = "fn skip(a,b)=a; fn other()=1; print skip(1,2); print skip(0,3);"
        self.assertEqual([d.code for d in lint(unused)], ["unused-parameter", "unused-function"])
        s = "fn fail(x)=1/x; print 0 && fail(0); print 1 || fail(0);"
        for flag in (True, False):
            p = compile_source(s, optimize=flag)
            self.assertEqual(Machine(p).run().output, (0, 1))
            self.assertEqual(any(i.op == "SITE" for i in p.code), not flag)

    def test_function_guards_and_structured_exits(self):
        s = """fn odd(n)=n%2; fn more(x)=x<9;
        let n=0;
        while more(n) {
            n=n+1;
            if !odd(n) { continue; }
            if n>=7 {break;}
            print n;
        }
        """
        self.assertEqual(interpret(s).output, (1, 3, 5))
        self.assertEqual(run(s, optimize=True).output, (1, 3, 5))


class DefinitionLimits(unittest.TestCase):
    def reject(self, source, message):
        for engine in (compile_source, interpret):
            with self.assertRaisesRegex(ChalkError, message) as err:
                engine(source)
            self.assertEqual(err.exception.phase, "limit")

    def test_repeated_doubling_is_checked_before_expansion(self):
        source = "fn f0(x)=x;" + "".join(f"fn f{i}(x)=f{i-1}(x)+f{i-1}(x);" for i in range(1, 40))
        self.reject(source + "print f39(1);", "instructions")

    def test_expanded_depth_and_declared_slots(self):
        chain = "fn f0()=1;" + "".join(f"fn f{i}()=f{i-1}();" for i in range(1, 96))
        self.assertEqual(run(chain + "print f95();").output, (1,))
        self.reject(chain + "fn last()=f95(); print last();", "deep")
        many = "fn f(" + ",".join(f"x{i}" for i in range(256)) + ")=x1;"
        self.reject(many + "let x=0;", "declarations")

    def test_pending_arguments_count_toward_stack_bound(self):
        def source(n):
            params = ",".join(f"x{i}" for i in range(n))
            inner = "f(" + "1,"*(n-1) + "9)"
            return f"fn f({params})=x{n-1}; print f(" + "2,"*(n-1) + inner + ");"
        self.assertEqual(verify(compile_source(source(128))).max_stack, 255)
        self.assertEqual(run(source(128)).output, (9,))
        self.reject(source(129), "stack entries")


class FunctionConsole(unittest.TestCase):
    def test_undo_export_restore_and_budget(self):
        for flag in (False, True):
            shell = Console(optimize=flag)
            shell.submit("fn inc(x) = x + 1")
            shell.submit("fn add2(x) = inc(inc(x))")
            self.assertEqual(shell.submit("add2(20)").output, (22,))
            self.assertEqual(run(shell.source).output, (22,))
            with self.assertRaisesRegex(ChalkError, "before the first"):
                shell.submit("fn late() = 0")
            shell.undo()
            shell.undo()
            with self.assertRaisesRegex(ChalkError, "unknown function"):
                shell.submit("add2(20)")
            self.assertEqual(shell.submit("inc(41)").output, (42,))
            self.assertEqual(shell.count, 2)
            shell.reset()
            with self.assertRaises(ChalkError):
                shell.submit("inc(1)")

    def test_definitions_charged_once_and_fault_locations(self):
        shell = Console()
        shell.submit("fn divide(x,y) = x / y")
        for _ in range(130):
            self.assertEqual(shell.submit("divide(6,3)").output, (2,))
        with self.assertRaisesRegex(ChalkError, "saved definition at 1:20"):
            shell.submit("divide(1,0)")
        self.assertEqual(shell.count, 131)
        self.assertEqual(run(shell.source).output, (2,)*130)
        with self.assertRaisesRegex(ChalkError, "separately"):
            Console().submit("fn one()=1; print one();")

    def test_classroom_scripts(self):
        script = (EXAMPLES / "functions.repl").read_text(encoding="utf-8")
        out, err = StringIO(), StringIO()
        self.assertEqual(repl(Console(), StringIO(script), out, err), 0)
        self.assertEqual(out.getvalue(), "25\n16\n")
        script = (EXAMPLES / "functions.txt").read_text(encoding="utf-8")
        out, err = StringIO(), StringIO()
        vm = Machine(compile_source(DISTANCE), inputs=ARGS, history=128)
        self.assertEqual(debug_session(vm, StringIO(script), out, err), 0)
        self.assertIn("stack=[9]", err.getvalue())
        self.assertIn("output 1 = 25", err.getvalue())
        self.assertEqual(out.getvalue(), "25\n")
