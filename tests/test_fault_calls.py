"""Check call context independently in the tree evaluator and both VM formats."""
import json
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c
from chalkstep.tracecheck import error_record

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "examples/functions.chalk").read_text(encoding="utf-8")
HUGE = 3037000500


def fail(action):
    try:
        action()
    except c.ChalkError as error:
        return error
    raise AssertionError("expected a language fault")


class CallTests(unittest.TestCase):
    def test_which_call_site_and_saved_formats(self):
        for key, column in (("x",32), ("y",50)):
            inputs = {"x":3,"y":3} | {key:HUGE}
            expected = fail(lambda:c.interpret(SOURCE, inputs=inputs))
            self.assertEqual([i.name for i in expected.calls], ["distance2","square"])
            self.assertIn("  distance2  called at 6:9  defined at 3:1", expected.render())
            self.assertIn(f"  square  called at 3:{column}  defined at 2:1", expected.render())
            inner = expected.calls[1].report(c.SourceMap(SOURCE))
            self.assertEqual((inner["call"]["line"],inner["call"]["column"]), (3,column))
            for optimized in (True,False):
                program = c.compile_source(SOURCE, optimize=optimized)
                for saved in (program,c.loads(c.dumps(program)),c.unpack(c.pack(program))):
                    vm = c.Machine(saved, inputs=inputs)
                    actual = fail(vm.run)
                    self.assertEqual(actual.calls,expected.calls)
                    self.assertEqual(actual.render(),expected.render())
                    self.assertEqual(actual.span,expected.span)
        report = c.crosscheck(SOURCE, {"x":(3,3),"y":(HUGE-1,HUGE+1)})
        self.assertEqual((report["status"],report["faults"]), ("agree",2))
        self.assertEqual(report["first_fault"]["error"]["calls"][1]["call"]["column"],50)

    def test_arguments_evaluate_outside_callee_and_unchosen_calls_are_absent(self):
        source = ("fn inverse(x)=10/x; fn twice(x)=x+x; "
                  "fn wrap(x)=twice(inverse(x)); print 0 ? twice(0) : wrap(0);")
        for run in (c.run,c.interpret):
            problem = fail(lambda:run(source))
            self.assertEqual([f.name for f in problem.calls], ["wrap","inverse"])
            external = fail(lambda:run("fn id(x)=x; print id(3/0);"))
            self.assertEqual(external.calls,())
            self.assertNotIn("called at",external.render())

    def test_maximum_depth_report_and_preview_atomicity(self):
        source = ("fn f0()=1/0;\n" + "".join(f"fn f{i}()=f{i-1}();\n" for i in range(1,90))
                  + "print f89();")
        vm = c.Machine(c.compile_source(source),history=256)
        original = fail(vm.run)
        self.assertEqual(len(original.calls),90)
        self.assertEqual(original.calls,fail(lambda:c.interpret(source)).calls)
        self.assertEqual(original.render().count("called at"),12)
        self.assertIn("78 more calls",original.render())
        self.assertIn("  f0  called at",original.render())
        before = c.save_session(vm)
        self.assertEqual(fail(vm.preview).calls,original.calls)
        self.assertEqual(c.save_session(vm), before)
        restored = c.restore_session(before)
        self.assertEqual(fail(restored.step).calls,original.calls)

    def test_instruction_limit_and_controller_status(self):
        vm = c.Machine(c.compile_source(SOURCE),limit=20,inputs={"x":3,"y":4})
        limited = fail(vm.run)
        self.assertEqual(limited.phase,"limit")
        self.assertEqual([i.name for i in limited.calls], ["distance2","square"])
        program = c.compile_source(SOURCE)
        values = {"x":3,"y":HUGE}
        output = BytesIO()
        req = BytesIO(b'{"op":"continue"}\n{"op":"state"}\n')
        self.assertEqual(c.control_session(program,req,output,inputs=values),1)
        response, state = map(json.loads,output.getvalue().splitlines())
        self.assertEqual(response["error"],state["state"]["fault"])
        self.assertEqual(response["error"]["calls"][1]["call"]["column"],50)
        for view in (c.walk,c.statement_walk):
            walk = view(program, count=64, inputs=values)
            self.assertEqual(walk["fault"]["calls"], response["error"]["calls"])

    def test_unchanged_strict_trace_schema_from_cli(self):
        command = [sys.executable, "-B", "-m", "chalkstep", "run", "examples/functions.chalk",
                   "--input","x=3","--input",f"y={HUGE}", "--trace"]
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode,1)
        self.assertEqual(proc.stdout,b"")
        fault = json.loads(proc.stderr.splitlines()[-1])["error"]
        self.assertNotIn("calls",fault)
        values = {"x":3,"y":HUGE}
        program = c.compile_source(SOURCE,"examples/functions.chalk")
        self.assertTrue(c.check_trace(program,proc.stderr,inputs=values).ok)
        vm = c.Machine(program, inputs=values)
        exc = fail(vm.run)
        rich = error_record(exc,vm.source_map,program.name,calls=True)["error"]
        self.assertEqual(len(rich.pop("calls")),2)
        self.assertEqual(rich,fault)
