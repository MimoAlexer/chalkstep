"""The printed-value cap measures logical results, independently of instruction cost."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "examples/countdown.chalk").read_text(encoding="utf-8")
PROGRAM = c.compile_source(SOURCE)
PRINT = SOURCE.index("print")
TWO_PRINTS = c.compile_source("print 1;\nprint 2;")


class OutputLimits(unittest.TestCase):
    def test_bounded_countdown_on_all_engines(self):
        for n in range(-2, 9):
            for cap in [None, *range(10)]:
                values = tuple(range(n, 0, -1))
                for engine, flags in ((c.run, {}), (c.run, {"optimize": True}), (c.interpret, {})):
                    with self.subTest(n=n, cap=cap, engine=engine.__name__, flags=flags):
                        if cap is None or len(values) <= cap:
                            result = engine(SOURCE, inputs={"n": n}, output_limit=cap, **flags)
                            self.assertEqual(result.output, values)
                        else:
                            with self.assertRaises(c.OutputLimit) as caught:
                                engine(SOURCE, inputs={"n": n}, output_limit=cap, **flags)
                            self.assertEqual(caught.exception.phase, "limit")
                            self.assertEqual(caught.exception.span, c.Span(PRINT, PRINT + 5))
                            self.assertEqual(caught.exception.limit, cap)

    def test_preview_preserves_source_and_original_cap(self):
        program = c.compile_source("print 7;\n\n  print 9;")
        vm = c.Machine(program, output_limit=1, history=10)
        vm.seek(6)
        before = c.save_session(vm)
        reports = []
        for action in (vm.preview, vm.preview, vm.step):
            with self.assertRaises(c.OutputLimit) as raised:
                action()
            error = raised.exception
            self.assertEqual(error.limit, 1)
            self.assertIs(error.source_map, vm.source_map)
            self.assertEqual(c.save_session(vm), before)
            reports.append(error.render(name="demo.chalk"))
        self.assertEqual(len(set(reports)), 1)
        self.assertIn("demo.chalk:3:3: limit: output limit 1 reached", reports[0])
        self.assertIn("print 9;", reports[0])

    def test_rejected_print_is_atomic_even_at_a_breakpoint(self):
        vm = c.Machine(PROGRAM, inputs={"n": 4}, output_limit=2, history=40)
        self.assertEqual(vm.run_to_output(), "output")
        self.assertEqual(vm.run_to_output(), "output")
        vm.add_pc_breakpoint(next(i for i, ins in enumerate(PROGRAM.code) if ins.op == "PRINT"))
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual((vm.stack, vm.output, vm.variables["n"]), ((2,), (4, 3), 2))
        snapshot = c.save_session(vm)
        for action in (vm.step, vm.run, vm.run_to_output, vm.resume, lambda: vm.run_for(10)):
            with self.assertRaises(c.OutputLimit):
                action()
            self.assertEqual(c.save_session(vm), snapshot)
            self.assertEqual((vm.stack, vm.output, vm.variables["n"]), ((2,), (4, 3), 2))
        vm = c.restore_session(snapshot)
        with self.assertRaises(c.OutputLimit):
            vm.resume()

    def test_back_releases_logical_room_and_restart_keeps_cap(self):
        vm = c.Machine(TWO_PRINTS, history=20, output_limit=1)
        self.assertEqual(vm.run_to_output(), "output")
        vm.back()
        self.assertEqual(vm.output, ())
        self.assertEqual(vm.run_to_output(), "output")
        self.assertGreater(vm.spent, vm.steps)
        with self.assertRaises(c.OutputLimit):
            vm.run()
        vm.restart()
        self.assertEqual((vm.spent, vm.output, vm.output_limit), (0, (), 1))
        with self.assertRaises(c.OutputLimit):
            vm.run()
        self.assertEqual(vm.output, (1,))

    def test_fault_precedence_and_assembly(self):
        for engine in (c.run, c.interpret):
            with self.assertRaisesRegex(c.ChalkError, "division by zero"):
                engine("print 1 / 0;", output_limit=0)
            self.assertEqual(engine("assert 1;", output_limit=0).output, ())
        machine = c.Machine(c.assemble("PUSH 5\nPRINT\nHALT"), output_limit=0, limit=1)
        with self.assertRaisesRegex(c.ChalkError, "instruction limit"):
            machine.run()
        machine.restart(limit=2)
        with self.assertRaises(c.OutputLimit):
            machine.run()
        self.assertEqual(machine.stack, (5,))

    def test_strict_types_and_session_limits(self):
        for bad in (False, True, -1, 2.0, "2", [2]):
            for make in (lambda: c.Machine(TWO_PRINTS, output_limit=bad),
                         lambda: c.interpret("", output_limit=bad),
                         lambda: c.Console(output_limit=bad),
                         lambda: c.restore_session("{}", max_output=bad)):
                with self.assertRaises(ValueError):
                    make()
        vm = c.Machine(TWO_PRINTS, output_limit=10**18)
        with self.assertRaises(ValueError):
            c.save_session(vm)
        data = json.loads(c.save_session(c.Machine(TWO_PRINTS, output_limit=0)))
        self.assertEqual(data["format"], "chalkstep-session/4")
        self.assertEqual((data["pc_breakpoints"], data["conditions"]), ([], []))
        for bad in (False, None, -1, 10**18, "0", 0.0):
            with self.assertRaises(c.ChalkError):
                c.restore_session(json.dumps(data | {"output_limit": bad}))

    def test_replay_only_tightens_and_rejects_unreplayable_output(self):
        vm = c.Machine(TWO_PRINTS, output_limit=1, history=7)
        vm.add_breakpoint(2, condition="1")
        vm.add_pc_breakpoint(2)
        self.assertEqual(vm.resume(), "breakpoint")
        raw = c.save_session(vm)
        self.assertEqual(c.save_session(c.restore_session(raw, max_output=10)), raw)
        vm = c.restore_session(raw, max_output=0)
        self.assertEqual(vm.output_limit, 0)
        self.assertEqual(vm.conditions, {2: "1"})
        with self.assertRaises(c.OutputLimit):
            vm.resume()
        for cap in (None, 2):
            vm = c.Machine(TWO_PRINTS, output_limit=cap)
            vm.run_to_output()
            self.assertEqual(c.restore_session(c.save_session(vm), max_output=1).output_limit, 1)
            vm.run()
            with self.assertRaisesRegex(c.ChalkError, "effective output limit") as err:
                c.restore_session(c.save_session(vm), max_output=1)
            self.assertEqual(err.exception.phase, "restore")

    def test_batch_console_and_profile_do_not_commit_failed_results(self):
        profile = c.Profile(PROGRAM)
        batch = c.Batch(PROGRAM, total_limit=1000, profile=profile, output_limit=1)
        with self.assertRaises(c.OutputLimit):
            batch.execute({"n": 2})
        self.assertEqual(batch.execute({"n": 1}).output, (1,))
        stats = profile.report()["summary"]
        self.assertEqual((stats["runs"], stats["completed"]), (2, 1))
        self.assertEqual(stats["steps"], 1000 - batch.remaining)
        with self.assertRaises(c.OutputLimit):
            profile.run(inputs={"n": 2}, output_limit=0)
        console = c.Console(output_limit=1)
        console.submit("let a = 2")
        old = console.remaining
        with self.assertRaises(c.OutputLimit) as error:
            console.submit("a = 6; print a; print 3;")
        self.assertEqual(error.exception.span, c.Span(16, 21))
        self.assertLess(console.remaining, old)
        self.assertEqual((console.variables, console.count), ({"a": 2}, 1))
        self.assertEqual(console.submit("a").output, (2,))

    def test_budget_is_distinct_from_a_case_deadline(self):
        suite = json.dumps({"format": "chalkstep-tests/1", "cases": [
            {"name": "one only", "error": {"phase": "limit", "line": 2,
                                           "message": "output limit 1 reached"}}]})
        result = c.run_suite(TWO_PRINTS, suite, total_limit=6, output_limit=1)
        self.assertEqual(result["summary"]["passed"], 1)
        result = c.run_suite(TWO_PRINTS, suite, total_limit=5, output_limit=1)
        self.assertEqual(result["cases"][0]["difference"]["field"], "budget")
        machine = c.Machine(TWO_PRINTS, output_limit=1, history=20)
        machine.run_to_output()
        machine.back()
        with self.assertRaises(c.OutputLimit) as failure:
            machine.run()
        case, = c.load_cases(suite)
        self.assertEqual(c.assess(case, machine, failure.exception).status, "pass")

    def test_finite_search_and_record_refuse_partial_evidence(self):
        grid = {"n": (0, 3)}
        report = c.compare_programs(PROGRAM, PROGRAM, grid, output_limit=1)
        self.assertEqual((report["status"], report["reason"], report["compared"]),
                         ("inconclusive", "output limit", 2))
        report = c.cover_inputs(PROGRAM, grid, output_limit=1)
        self.assertEqual((report["search"]["completed"], report["search"]["limited"]), (2, 2))
        self.assertTrue(all(row["n"] <= 1 for row in report["rows"]))
        with self.assertRaisesRegex(c.ChalkError, "row 2 .*output limit"):
            c.record_suite(PROGRAM, [{"n": 1}, {"n": 2}], output_limit=1)

    def test_command_output_trace_and_sessions(self):
        def cli(*args, stdin="", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                    cwd=ROOT, text=True, input=stdin, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            return result

        path = "examples/countdown.chalk"
        binding = ["--input", "n=4", "--output-limit", "2"]
        error = cli("run", path, *binding, "--trace", status=1)
        self.assertEqual(error.stdout, "")
        records = [json.loads(x) for x in error.stderr.splitlines()]
        self.assertEqual([x["printed"] for x in records[:-1] if x["op"] == "PRINT"], [4, 3])
        self.assertEqual(records[-1]["error"]["line"], 3)
        check = cli("check-trace", path, "-", *binding, stdin=error.stderr)
        self.assertIn("matched  limit", check.stdout)
        cli("run", path, "--output-limit", "-1", status=2)
        partial = cli("record", path, "-", "--output-limit", "1",
                      stdin='{"n":1}\n{"n":3}\n', status=1)
        self.assertEqual(partial.stdout, "")
        with tempfile.TemporaryDirectory() as folder:
            bytecode = Path(folder) / "loop.chb"
            cli("compile", path, "-o", bytecode)
            failure = cli("exec", bytecode, *binding, status=1)
            self.assertIn("3:5: limit: output limit 2 reached", failure.stderr)
            saved = Path(folder) / "loop.chs"
            cli("debug", path, *binding, stdin=f"until-print\nsave {saved}\nquit\n")
            self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["output_limit"], 2)
            error = cli("resume", saved, "--output-limit", "0", status=1)
            self.assertIn("effective output limit", error.stderr)
