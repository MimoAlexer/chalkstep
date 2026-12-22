"""End-to-end starter shortcuts. Run from the Chalkstep source directory.

Only public CLI calls are used. Expectations come from the explicit source
programs, including their original instruction numbers and stack contents.
"""
import json
import subprocess
import sys
import unittest


CLOCK = ("--lesson", "1", "--case", "One of each unit")
CUSTOM = ("--course", "examples/workshop.course.json", "--lesson", "double", "--case", "One")
GCD = ("examples/gcd_inputs.chalk", "--lesson", "gcd", "--case", "pair 1071, 462")


class StarterCLIOracle(unittest.TestCase):
    def invoke(self, *args, commands="", status=0):
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "chalkstep", *args],
            input=commands, text=True, encoding="utf-8", capture_output=True, timeout=12,
        )
        self.assertEqual(proc.returncode, status, (args, proc.stdout, proc.stderr))
        return proc

    def walk(self, *args):
        return json.loads(self.invoke("walk", *args, "--json").stdout)

    def debug(self, *args, commands, output, status=0):
        proc = self.invoke("debug", *args, commands=commands, status=status)
        self.assertEqual(proc.stdout, output)
        return " ".join(proc.stderr.split())

    def test_clock_first_wrong_print_then_undo(self):
        page = self.walk(*CLOCK, "--start", "10", "--count", "1")
        self.assertEqual((page["status"], page["next_step"], page["last_output"]), ("more", 11, 0))
        row, = page["rows"]
        self.assertEqual((row["step"], row["pc"], row["op"], row["line"], row["printed"]),
                         (10, 9, "PRINT", 4, 0))
        log = self.debug(*CLOCK, "--start-step", "10",
                         commands="preview\nmatch\nback\nexpect\nquit\n", output="0\n", status=3)
        # Preview spends nothing. Undo restores the logical output but the
        # terminal keeps the one actual print, and spent stays at ten.
        self.assertIn("before #10 pc=9", log)
        self.assertIn("'seconds': 3661", log)
        self.assertIn("stack=[0] -> [] print 0", log)
        failure = "FAIL One of each unit output[0] expected 1, got 0"
        self.assertIn(failure, log)
        after = log.split(failure, 1)[1]
        self.assertIn("steps=9 spent=10", after)
        self.assertIn("PENDING One of each unit", after)

    def test_expected_fault_is_a_passing_debug_session(self):
        log = self.debug("--lesson", "clock", "--case", "Negative seconds",
                         commands="match\nexpect\nquit\n", output="")
        self.assertIn("'seconds': -1", log)
        self.assertIn("runtime: assertion failed", log)
        self.assertIn("PASS Negative seconds", log)

    def test_custom_course_uses_starter_and_case_input(self):
        # The supplied solution prints 2. Its starter prints 0 even with x=1.
        page = self.walk(*CUSTOM)
        self.assertEqual(page["rows"][1]["write"], [0, None, 1])
        self.assertEqual((page["status"], page["steps"], page["last_output"]), ("halt", 6, 0))
        log = self.debug(*CUSTOM, commands="match\nquit\n", output="0\n", status=1)
        self.assertIn("'x': 1", log)
        self.assertIn("FAIL One output[0] expected 2, got 0", log)

    def test_explicit_file_uses_only_the_lesson_inputs_and_expectations(self):
        # The GCD starter prints a unchanged (1071). The explicit example
        # executes the remainder loop for three iterations and prints 21.
        page = self.walk(*GCD, "--count", "100")
        self.assertEqual((page["status"], page["steps"], page["last_output"]), ("halt", 70, 21))
        self.assertEqual([r["after"][-1] for r in page["rows"] if r["op"] == "MOD"],
                         [147, 21, 0])
        log = self.debug(*GCD, commands="match\nquit\n", output="21\n")
        self.assertIn("PASS pair 1071, 462", log)

    def test_practice_question_can_be_revisited_at_its_step(self):
        page = self.walk("--example", "practice", "--start", "30", "--count", "1")
        row, = page["rows"]
        self.assertEqual((row["step"], row["pc"], row["op"], row["arg"]), (30, 29, "JZ", 36))
        self.assertEqual((row["before"], row["after"], row["next_pc"]), ([1], [], 30))
        log = self.debug("--example", "practice", "--start-step", "30",
                         commands="preview\nstep\ncontinue\nquit\n", output="-3\n")
        self.assertIn("before #30 pc=29", log)
        self.assertIn("stepped JZ pc=30", log)
        self.assertIn("steps=37 spent=37", log)

    def test_walk_example_shows_multiply_before_subtract(self):
        page = self.walk("--example", "walk")
        self.assertEqual((page["status"], page["steps"], page["last_output"]), ("halt", 8, 1))
        self.assertEqual([(r["op"], r["after"]) for r in page["rows"]], [
            ("MARK", []), ("PUSH", [7]), ("PUSH", [7, 2]), ("PUSH", [7, 2, 3]),
            ("MUL", [7, 6]), ("SUB", [1]), ("PRINT", []), ("HALT", []),
        ])
        log = self.debug("--example", "walk", "--start-step", "5",
                         commands="preview\ncontinue\nquit\n", output="1\n")
        self.assertIn("before #5 pc=4", log)
        self.assertIn("stack=[7, 2, 3] -> [7, 6]", log)
        self.assertIn("steps=8 spent=8", log)


if __name__ == "__main__":
    unittest.main()
