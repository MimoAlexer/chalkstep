"""Black-box workbook directory checks. Run from the Chalkstep source root."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


# Catalog order intentionally differs from filename order. No worked solutions
# are provided, so a progress checker must grade each submitted file itself.
STARTERS = {
    "zero": "// à revoir π\nprint 8;\n",
    "echo-val": "input x;\nprint 0;\n",
    "add": "print 0;\n",
}
ANSWERS = {
    "zero": "// terminé π\nprint 7;\n",
    "echo-val": "input x;\nprint x;\n",
    "add": "print 2 + 3;\n",
}
CHECKS = {
    "zero": [{"name": "Seven", "output": [7]}],
    "echo-val": [
        {"name": "Negative", "inputs": {"x": -9}, "output": [-9], "globals": {"x": -9}},
        {"name": "Zero", "inputs": {"x": 0}, "output": [0], "globals": {"x": 0}},
    ],
    "add": [{"name": "Five", "output": [5]}],
}
COURSE = {
    "format": "chalkstep-course/1",
    "lessons": [
        {
            "id": key, "title": f"Exercice {key}", "prompt": "Corrigez le résultat.",
            "hints": ["Read the examples.", "Check the output."],
            "starter": text, "suite": {"format": "chalkstep-tests/2", "cases": CHECKS[key]},
        }
        for key, text in STARTERS.items()
    ],
}
BUILTIN_IDS = set("clock receipt countdown digits gcd average prime leap median multiples packs table".split())
STATUSES = ("solved", "failed", "invalid", "missing", "inconclusive")


def snapshot(folder):
    """Detect added, replaced or rewritten files without following links."""
    items = {}
    for path in folder.rglob("*"):
        info = path.lstat()
        payload = (path.readlink() if path.is_symlink() else
                   path.read_bytes() if path.is_file() else None)
        items[path.relative_to(folder)] = (info.st_mode, info.st_ino, info.st_mtime_ns, payload)
    return items


class ProgressOracle(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="Chalkstep élèves ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.course = self.root / "cours été.json"
        self.course.write_bytes(json.dumps(COURSE, ensure_ascii=False).encode("utf-8"))
        self.work = self.root / "réponses de Zoé"

    def cli(self, *args, status=0, builtin=False):
        selection = [] if builtin else ["--course", str(self.course)]
        result = subprocess.run(
            [sys.executable, "-B", "-m", "chalkstep", "learn", *selection, *map(str, args)],
            input=b"", capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, status, (args, result.stdout, result.stderr))
        return result.stdout

    def submit(self, files):
        self.work.mkdir(exist_ok=True)
        for key, source in files.items():
            (self.work / f"{key}.chalk").write_bytes(source.encode("utf-8"))

    def grade(self, expected, *, status, steps, passed, budget=None, cases=None):
        before = snapshot(self.root)
        flags = [] if budget is None else ["--total-limit", str(budget)]
        data = self.cli("--progress", self.work, "--json", *flags, status=status)
        self.assertEqual(snapshot(self.root), before)
        report = json.loads(data)
        rows, summary = report["lessons"], report["summary"]
        self.assertIsInstance(rows, list)
        self.assertEqual(len(rows), len(STARTERS))
        self.assertEqual({row["id"]: row["status"] for row in rows},
                         dict(zip(STARTERS, expected, strict=True)))
        counts = {key: expected.count(key) for key in STATUSES}
        counts.update(total=3, steps=steps, passed=passed)
        if cases is not None:
            counts["cases"] = cases
        for key in (*STATUSES, "total", "steps", "passed", "cases"):
            self.assertIs(type(summary[key]), int, key)
        for key, number in counts.items():
            self.assertEqual(summary[key], number, key)
        self.assertLessEqual(passed, summary["cases"])
        self.assertLessEqual(summary["cases"], 4)

    def test_exact_starters_and_exclusive_destinations(self):
        self.cli("--init-all", self.work)
        self.assertEqual({p.name: p.read_bytes() for p in self.work.iterdir()},
                         {f"{k}.chalk": text.encode("utf-8") for k, text in STARTERS.items()})
        empty = self.root / "empty folder"
        empty.mkdir()
        occupied = self.root / "existing file"
        occupied.write_bytes(b"keep me")
        for target in (empty, occupied, self.work):
            with self.subTest(target=target.name):
                before = snapshot(self.root)
                self.cli("--init-all", target, status=2)
                self.assertEqual(snapshot(self.root), before)
        # Each literal PRINT takes four commits. INPUT followed by PRINT
        # takes six per case. Only the x=0 starter case passes.
        self.grade(("failed", "failed", "failed"), status=1, steps=20, passed=1, cases=4)

    def test_missing_invalid_and_unrelated_files(self):
        self.submit({"zero": ANSWERS["zero"]})
        (self.work / "unrelated.chalk").write_bytes(b"\xff")
        (self.work / "echo-val.chalk.bak").write_bytes(b"input x; print x;")
        (self.work / "notes").mkdir()
        (self.work / "notes" / "add.chalk").write_bytes(b"print 5;")
        self.grade(("solved", "missing", "missing"), status=3, steps=4, passed=1)
        self.submit({"echo-val": "input x;\nprint ;\n"})
        self.grade(("solved", "invalid", "missing"), status=1, steps=4, passed=1)
        # A bad file must not prevent grading later, independently valid work.
        self.submit({"add": ANSWERS["add"]})
        self.grade(("solved", "invalid", "solved"), status=1, steps=10, passed=2)

    def test_shared_budget_boundaries(self):
        self.submit(ANSWERS)
        # 4 + 6 + 6 + 6 commits, including each HALT. At 21, even though
        # the final PRINT succeeded, a correct result is still unconfirmed.
        for budget, status, solved, passed in ((10, 3, 1, 2), (21, 3, 2, 3), (22, 0, 3, 4)):
            with self.subTest(budget=budget):
                expected = ("solved",) * solved + ("inconclusive",) * (3 - solved)
                self.grade(expected, status=status, steps=budget, passed=passed, budget=budget,
                           cases=4 if budget == 22 else None)

    def test_wrong_answer_takes_priority_over_exhausted_budget(self):
        self.submit(STARTERS)
        self.grade(("failed", "inconclusive", "inconclusive"),
                   status=1, steps=4, passed=0, budget=4)

    def test_matching_symlink_is_rejected(self):
        self.work.mkdir()
        target = self.root / "answer elsewhere.chalk"
        target.write_bytes(ANSWERS["zero"].encode("utf-8"))
        try:
            (self.work / "zero.chalk").symlink_to(target)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlinks unavailable on this host: {exc}")
        before = snapshot(self.root)
        self.cli("--progress", self.work, "--json", status=2)
        self.assertEqual(snapshot(self.root), before)

    def test_builtin_workbook(self):
        self.cli("--init-all", self.work, builtin=True)
        self.assertEqual({p.name for p in self.work.iterdir()}, {f"{k}.chalk" for k in BUILTIN_IDS})
        before = snapshot(self.root)
        data = self.cli("--progress", self.work, "--json", status=1, builtin=True)
        self.assertEqual(snapshot(self.root), before)
        report = json.loads(data)
        self.assertEqual({r["id"]: r["status"] for r in report["lessons"]},
                         dict.fromkeys(BUILTIN_IDS, "failed"))
        self.assertEqual(report["summary"]["cases"], 130)


if __name__ == "__main__":
    unittest.main()
