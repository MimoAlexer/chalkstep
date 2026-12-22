"""Nearest-loop transfers and the debug-visible lifetime of local slots."""
from pathlib import Path
import unittest

from chalkstep import (
    ChalkError, Console, Machine, Span, assemble, compile_source, dumps, interpret,
    loads, restore_session, run, save_session, to_assembly, verify,
)


EXAMPLE = (Path(__file__).resolve().parents[1] / "examples" / "skip.chalk").read_text(
    encoding="utf-8")


class Transfers(unittest.TestCase):
    def test_branch_shapes_and_zero_trip(self):
        for body in (
            "if i == 2 { continue; } else { print i; }",
            "if i != 2 { print i; } else { continue; }",
            "if i == 2 { continue; } print i;",
            "{ if i == 2 { continue; } } print i;",
            "if i == 2 { continue; } else { print i; continue; }",
        ):
            source = ("let i=0; while 0 { continue; } while i<4 { i=i+1; "
                      + body + " } print i;")
            with self.subTest(body=body):
                self.assertEqual(interpret(source).output, (1, 3, 4, 4))
                for optimize in (False, True):
                    code = compile_source(source, optimize=optimize)
                    verify(code)
                    self.assertEqual(Machine(loads(dumps(code))).run().output, (1, 3, 4, 4))
                    rebuilt = assemble(to_assembly(code))
                    self.assertEqual(Machine(rebuilt).run().output, (1, 3, 4, 4))

    def test_nearest_loop_and_mixed_paths(self):
        source = """
        let i = 0;
        while i < 3 {
            i = i + 1;
            let j = 0;
            while 1 {
                j = j + 1;
                if j == 1 { continue; } else { break; }
            }
            print 10*i + j;
            if i == 2 { break; }
        }
        while 1 { { let first = 1; { break; } } }
        """
        for result in (interpret(source), run(source), run(source, optimize=True)):
            self.assertEqual((result.output, result.globals), ((12, 22), {"i": 2}))

    def test_contextual_words_keep_existing_names(self):
        source = ("input break; let continue = break+1; continue = continue+1; "
                  "break=continue; while break {break;} print break;")
        for engine in (run, interpret):
            self.assertEqual(engine(source, inputs={"break": 6}).output, (8,))
        repl = Console()
        repl.submit("let continue=9")
        self.assertEqual(repl.submit("continue").output, (9,))
        self.assertEqual(repl.submit("while 1 { print continue; break; }").output, (9,))

    def test_reject_invalid_context_with_precise_spans(self):
        for source, bad, phrase in (
            ("break;", "break", "requires a loop"),
            ("if 0 { continue; }", "continue", "requires a loop"),
            ("while 0 { break; } continue;", "continue", "requires a loop"),
            ("while 1 { break; print 1; }", "print 1;", "unconditional"),
            ("while 1 { {continue;} {} }", "{}", "unconditional"),
            ("while 1 { if 1 {break;} else {continue;} let x=1; }",
             "let x=1;", "unconditional"),
        ):
            for engine in (compile_source, interpret):
                with self.subTest(source=source, engine=engine):
                    with self.assertRaisesRegex(ChalkError, phrase) as err:
                        engine(source)
                    at = source.index(bad)
                    self.assertEqual((err.exception.phase, err.exception.span),
                                     ("resolve", Span(at, at+len(bad))))
        for engine in (compile_source, interpret):
            with self.assertRaisesRegex(ChalkError, "expected ';'"):
                engine("while 1 { break }")

    def test_watch_shadow_cleanup_in_reverse_and_replay(self):
        source = """let v = 100;
let n = 0;
while 1 {
    let v = v + 1;
    n = n + 1;
    {
        let v = v + 1;
        if n == 1 {
            continue;
        }
        break;
    }
}
print v;"""
        machine = Machine(compile_source(source), history=200)
        machine.watch("v")
        changes = []
        while machine.resume() == "watchpoint":
            hit = machine.last_watch
            changes.append((hit.slot, hit.new, machine.variables["v"]))
            if hit.new is None:
                self.assertEqual(machine.program.code[hit.pc].op, "CLEAR")
                span = machine.program.code[hit.pc].span
                word = "continue" if machine.variables["n"] == 1 else "break"
                self.assertEqual(source[span.start:span.end], word)
                machine.back()
                self.assertEqual(machine.variables["v"], hit.old)
                self.assertEqual(machine.resume(), "watchpoint")
                self.assertEqual(machine.last_watch, hit)
        self.assertEqual(changes, [(0, 100, 100)] + 2 * [
            (2, 101, 101), (3, 102, 102), (3, None, 101), (2, None, 100)])
        self.assertEqual(machine.output, (100,))
        self.assertEqual(machine.slots, (100, 2, None, None))
        self.assertEqual(machine.spent, machine.steps + 4)

    def test_step_rewind_and_restore_at_each_transfer(self):
        machine = Machine(compile_source(EXAMPLE), history=256)
        for site, target, value in ((11, 4, 2), (8, 15, 11)):
            machine.add_breakpoint(site)
            self.assertEqual(machine.resume(), "breakpoint")
            machine = restore_session(save_session(machine))
            self.assertEqual(machine.variables["candidate"], value)
            self.assertEqual(machine.next_statement(), "statement")
            line = machine.source_map.location(machine.instruction.span.start)[0]
            self.assertEqual(line, target)
            self.assertNotIn("candidate", machine.variables)
            self.assertEqual(machine.previous_statement(), "statement")
            self.assertEqual(machine.variables["candidate"], value)
            machine.remove_breakpoint(site)
        self.assertEqual(machine.run().output, (25,))
        self.assertEqual(interpret(EXAMPLE).output, (25,))

    def test_infinite_continue_obeys_both_budgets(self):
        for engine in (run, interpret):
            with self.assertRaises(ChalkError) as err:
                engine("while 1 {continue;}", limit=41)
            self.assertEqual(err.exception.phase, "limit")

    def test_clear_only_earlier_declarations(self):
        source = ("let n=0; while 1 { n=n+1; if n==1 { continue; } "
                  "let later = n; break; } print n;")
        events = list(Machine(compile_source(source)).trace())
        self.assertEqual([e.write for e in events if e.op == "CLEAR"], [(1, 2, None)])
        self.assertEqual(run(source).globals, {"n": 2})
