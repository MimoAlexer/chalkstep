"""Independent grading locations and budget controls for explained suites."""

import json
import unittest

import chalkstep as c


COUNTDOWN = c.assemble(""".slot n
INPUT 0
again:
LOAD 0
JZ done
LOAD 0
PRINT
LOAD 0
PUSH 1
SUB
STORE 0
JUMP again
done:
HALT""")


class FeedbackOracle(unittest.TestCase):
    def compare(self, program, cases, **limits):
        text = json.dumps({"format": "chalkstep-tests/1", "cases": cases})
        plain = c.run_suite(program, text, **limits)
        rich = c.run_suite(program, text, explain=True, **limits)
        self.assertEqual(plain["summary"], rich["summary"])
        self.assertEqual(plain["coverage"], rich["coverage"])
        failures = {}
        for old, new in zip(plain["cases"], rich["cases"], strict=True):
            self.assertNotIn("explanation", old)
            self.assertEqual(old, {k: v for k, v in new.items() if k != "explanation"})
            if old["status"] == "fail":
                failures[old["name"]] = new["explanation"]
            else:
                self.assertNotIn("explanation", new)
        return failures

    def location(self, item, kind, step, pc, op, line, column=1):
        keys = ("kind", "step", "pc", "op", "line", "column")
        self.assertEqual((kind, step, pc, op, line, column), tuple(item[k] for k in keys))
        self.assertIs(item["committed"], kind != "fault")
        self.assertIsInstance(item["values"], list)
        self.assertIn("last_branch", item)

    def test_first_mismatch_and_actual_terminal_state(self):
        cases = [
            dict(name="good", inputs={"n": 2}, output=[2, 1]),
            dict(name="wrong", inputs={"n": 130}, output=[130, -1]),
            dict(name="extra", inputs={"n": 2}, output=[2]),
            dict(name="short", inputs={"n": 2}, output=[2, 1, 0]),
            dict(name="binding", inputs={"n": 2}, output=[2, 1], bindings={"n": 9}),
            dict(name="missing", inputs={}, output=[]),
        ]
        bad = self.compare(COUNTDOWN, cases)
        self.assertEqual({"kind": "input"}, bad["missing"])
        # Each loop visit takes nine commits. For n=130, the second print
        # would already have been evicted at HALT (step 1174).
        for name, number in (("wrong", 129), ("extra", 1)):
            item = bad[name]
            self.location(item, "print", 14, 4, "PRINT", 7)
            value, = item["values"]
            self.assertEqual((number, 14, True), (value["value"], value["root"], value["complete"]))
            self.assertEqual([1, 6, 7, 8, 9, 13, 14], [n["step"] for n in value["nodes"]])
            branch = item["last_branch"]
            self.assertEqual(12, branch["origin"]["root"])
            keys = ("step", "pc", "value", "outcome", "next_pc")
            self.assertEqual((12, 2, number, "nonzero", 3),
                             tuple(branch["decision"][k] for k in keys))
        for name, kind in (("short", "halt"), ("binding", "binding")):
            self.location(bad[name], kind, 22, 10, "HALT", 14)
            latest = bad[name]["last_branch"]["decision"]
            self.assertEqual((21, "zero", 10), (latest["step"], latest["outcome"], latest["next_pc"]))

    def test_fault_uses_attempt_number(self):
        code = c.assemble(".slot d\nINPUT 0\nPUSH 9\nLOAD 0\n  DIV\nPRINT\nHALT")
        other = dict(phase="runtime", message="assertion failed")
        bad = self.compare(code, [
            dict(name="pass", inputs={"d": 0}, error=dict(phase="runtime", message="division by zero")),
            dict(name="unexpected", inputs={"d": 0}, output=[9]),
            dict(name="other", inputs={"d": 0}, error=other),
            dict(name="normal", inputs={"d": 3}, error=other),
        ])
        self.assertEqual({"unexpected", "other", "normal"}, set(bad))
        for name in ("unexpected", "other"):
            self.location(bad[name], "fault", 4, 3, "DIV", 5, 3)
            self.assertIsNone(bad[name]["last_branch"])
        self.location(bad["normal"], "halt", 6, 5, "HALT", 7)

    def test_limits_take_precedence_over_a_prior_wrong_print(self):
        good = dict(name="good", inputs={"n": 2}, output=[2, 1])
        wrong = dict(name="wrong", inputs={"n": 2}, output=[-1])
        for options in (dict(limit=13), dict(output_limit=1), dict(total_limit=35)):
            # A 22-step pass leaves 13 shared steps, so the final case is skipped.
            rows = [good, wrong, dict(good, name="skip")] if "total_limit" in options else [wrong]
            bad = self.compare(COUNTDOWN, rows, **options)
            self.assertEqual({"wrong"}, set(bad))
            self.location(bad["wrong"], "fault", 14, 4, "PRINT", 7)

    def test_producer_evicted_before_print(self):
        code = c.assemble("PUSH 9\n" + "SITE\n"*1024 + "PRINT\nHALT")
        bad = self.compare(code, [dict(name="late", output=[0])])
        self.location(bad["late"], "print", 1026, 1025, "PRINT", 1026)
        value, = bad["late"]["values"]
        self.assertEqual((9, 1026, "history"), (value["value"], value["root"], value["truncated_by"]))
        self.assertFalse(value["complete"])
