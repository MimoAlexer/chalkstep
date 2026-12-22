"""Exercise the exact importable ZIP in isolation and alongside the full package."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

import chalkstep as c
from tools.core import build, core_files, dependencies

ROOT = Path(__file__).resolve().parents[1]


class CoreTests(unittest.TestCase):
    def test_closure_contains_only_engine_source(self):
        files = core_files()
        self.assertTrue(all(n.startswith("chalkstep_core/") and n.endswith(".py") for n in files))
        for module in ("vm", "compiler", "reference", "verify", "control", "session", "binary"):
            self.assertIn(f"chalkstep_core/{module}.py", files)
        for module in ("__main__", "cli_options", "console", "practice", "course", "workbook"):
            self.assertNotIn(f"chalkstep_core/{module}.py", files)
        self.assertEqual(len(files), 19)
        for name, value in files.items():
            if not name.endswith("/__init__.py"):
                self.assertEqual(value, (ROOT / "chalkstep" / Path(name).name).read_bytes())
            for module in dependencies(value):
                self.assertIn(f"chalkstep_core/{module}.py", files)

    def test_local_import_discovery_and_invalid_dependency(self):
        self.assertEqual(dependencies(
            b"from .model import Program\ndef f():\n    from .vm import Machine\n"), {"model", "vm"})
        self.assertEqual(dependencies(b"import json\nfrom pathlib import Path"), set())
        for source in (b"from ..external import host", b"from . import compiler",
                       b"import something_not_in_stdlib", b"from chalkstep import run"):
            with self.assertRaises(ValueError):
                dependencies(source)

    def test_build_import_and_interchange(self):
        with tempfile.TemporaryDirectory(prefix="Tiny engine ") as folder:
            path = Path(folder) / "some spaces.zip"
            other = Path(folder) / "identical.zip"
            build(path)
            build(other)
            self.assertEqual(path.read_bytes(), other.read_bytes())
            with self.assertRaises(FileExistsError):
                build(path)
            self.assertEqual(path.read_bytes(), other.read_bytes())
            with ZipFile(path) as archive:
                self.assertEqual(archive.namelist(), sorted(core_files()))
                self.assertIsNone(archive.testzip())
                self.assertTrue(all(i.date_time == (2000, 1, 1, 0, 0, 0) for i in archive.infolist()))
            # The child needs no installation, site packages, writable project or current directory.
            code = """
import json, sys
sys.path.insert(0,sys.argv[1])
import chalkstep_core as e
assert 'chalkstep' not in sys.modules
assert all(hasattr(e, k) for k in e.__all__)
assert not hasattr(e, 'workbook')
for line in sys.stdin.buffer:
    row = json.loads(line)
    p = e.unpack(bytes.fromhex(row['wire']))
    def evaluate(f):
        try:
            result = f()
            return ['ok', list(result.output), result.globals]
        except e.ChalkError as exc:
            return ['error', exc.phase, exc.message, exc.span.start, exc.span.end]
    vm = e.Machine(p, inputs=row['inputs'])
    result = evaluate(vm.run)
    direct = evaluate(lambda: e.interpret(p.source, inputs=row['inputs']))
    assert direct == result, (direct, result)
    print(json.dumps({'result':result, 'steps':vm.steps, 'json':e.dumps(p)}))
"""
            batches = []
            expected = []
            for item in c.workbook():
                p = c.compile_source(item.solution, item.id + ".chalk")
                for case in c.load_cases(item.suite):
                    vm = c.Machine(p, inputs=case.inputs)
                    try:
                        result = vm.run()
                        row = ["ok", list(result.output), result.globals]
                    except c.ChalkError as exc:
                        row = ["error", exc.phase, exc.message, exc.span.start, exc.span.end]
                    batches.append({"wire": c.pack(p).hex(), "inputs": case.inputs})
                    expected.append((row, vm.steps, p))
            self.assertEqual(len(batches), 130)
            self.assertEqual(sum(row[0] == "error" for row, _, _ in expected), 24)
            data = "".join(json.dumps(row) + "\n" for row in batches)
            run = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, path],
                                 cwd=folder, input=data.encode("utf-8"), capture_output=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            reports = [json.loads(line) for line in run.stdout.splitlines()]
            self.assertEqual(len(reports), len(expected))
            for row, (result, steps, program) in zip(reports, expected):
                self.assertEqual(row["result"], result)
                self.assertEqual(row["steps"], steps)
                self.assertEqual(row["json"], c.dumps(program))
                self.assertEqual(c.loads(row["json"]), program)
