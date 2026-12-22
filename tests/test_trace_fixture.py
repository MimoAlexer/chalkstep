"""An independent, hand-calculated JSONL trace for the public CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SOURCE = "input n;\nn = n + 1;\nprint n;\n"
LOW = -9223372036854775808
RESULT = -9223372036854775807
BINDING = f"n={LOW}"


def event(pc, op, arg, start, end, line, column, before=(), after=(), write=None, printed=None):
    # Only this straight-line example has step = pc + 1.
    return dict(step=pc + 1, pc=pc, op=op, arg=arg, start=start, end=end,
                line=line, column=column, before=list(before), after=list(after),
                next_pc=None if op == "HALT" else pc + 1, write=write, printed=printed)


# Offsets count characters from zero. Lines begin at 0, 9, 20 and 29.
TRACE = [
    event(0, "MARK", None, 0, 8, 1, 1),
    event(1, "INPUT", 0, 6, 7, 1, 7, write=[0, None, LOW]),
    event(2, "MARK", None, 9, 19, 2, 1),
    event(3, "LOAD", 0, 13, 14, 2, 5, after=[LOW]),
    event(4, "PUSH", 1, 17, 18, 2, 9, [LOW], [LOW, 1]),
    event(5, "ADD", None, 15, 16, 2, 7, [LOW, 1], [RESULT]),
    event(6, "STORE", 0, 9, 10, 2, 1, [RESULT], write=[0, LOW, RESULT]),
    event(7, "MARK", None, 20, 28, 3, 1),
    event(8, "LOAD", 0, 26, 27, 3, 7, after=[RESULT]),
    event(9, "PRINT", None, 20, 25, 3, 1, [RESULT], printed=RESULT),
    event(10, "HALT", None, 29, 29, 4, 1),
]


def jsonl(rows):
    return "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)


class HandTraceTests(unittest.TestCase):
    def cli(self, *args, stdin="", status=0):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "chalkstep", *args, "--input", BINDING],
            input=stdin, text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, status, (args, result.stdout, result.stderr))
        return result

    def test_emitter_matches_hand_fixture(self):
        run = self.cli("run", "-", "--trace", stdin=SOURCE)
        self.assertEqual(run.stdout, f"{RESULT}\n")
        # Compare JSON spellings after normalizing whitespace and key order.
        # Python's plain dict equality would incorrectly accept True for 1.
        self.assertEqual(jsonl(map(json.loads, run.stderr.splitlines())), jsonl(TRACE))

    def check(self, text, *, prefix=False, bad_record=None):
        with tempfile.TemporaryDirectory(prefix="chalkstep trace ") as directory:
            program = Path(directory) / "source.chalk"
            trace = Path(directory) / "events.jsonl"
            program.write_bytes(SOURCE.encode("utf-8"))
            trace.write_bytes(text.encode("utf-8"))
            flags = ["--prefix"] if prefix else []
            result = self.cli("check-trace", str(program), str(trace), "--json", *flags,
                              status=0 if bad_record is None else 1)
        report = json.loads(result.stdout)
        self.assertIs(report["ok"], bad_record is None)
        if bad_record is not None:
            self.assertEqual(report["termination"], "mismatch")
            self.assertEqual(report["issue"]["record"], bad_record)
        return report

    def test_halt_and_prefix(self):
        for count, prefix, termination in [(11, False, "halt"), (5, True, "prefix")]:
            with self.subTest(count=count):
                report = self.check(jsonl(TRACE[:count]), prefix=prefix)
                self.assertEqual((report["records"], report["steps"], report["termination"]),
                                 (count, count, termination))
        self.check(jsonl(TRACE[:-1]), bad_record=11)
        self.check(jsonl(TRACE[:5]) + '{"step":6,', prefix=True, bad_record=6)
        self.check(jsonl(TRACE + [TRACE[-1]]), bad_record=12)

    def test_first_incorrect_record(self):
        for number, patch in [
            (1, {"step": True}),
            (5, {"after": [LOW, True]}),
            (6, {"end": 17}),
            (7, {"write": [0, RESULT, RESULT]}),
            (10, {"printed": LOW}),
        ]:
            with self.subTest(number=number):
                altered = TRACE.copy()
                altered[number - 1] = altered[number - 1] | patch
                self.check(jsonl(altered), bad_record=number)


if __name__ == "__main__":
    unittest.main()
