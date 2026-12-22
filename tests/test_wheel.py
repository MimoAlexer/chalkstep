"""A second reader checks the wheel schema, manifest and isolated runtime."""
import base64
import csv
from email.parser import BytesParser
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from chalkstep import __version__
from tools.portable import runtime_files
from tools.wheel import FILENAME, build_wheel, wheel_bytes


class WheelTests(unittest.TestCase):
    def test_manifest_metadata_and_repeatability(self):
        with tempfile.TemporaryDirectory(prefix="Chalkstep wheel ") as directory:
            self.assertEqual(build_wheel(directory), FILENAME)
            path = Path(directory) / FILENAME
            before = path.read_bytes()
            self.assertEqual(before, wheel_bytes())
            with self.assertRaises(FileExistsError):
                build_wheel(directory)
            self.assertEqual(path.read_bytes(), before)
            info = f"chalkstep-{__version__}.dist-info/"
            with ZipFile(path) as wheel:
                expected = runtime_files()
                self.assertEqual(set(wheel.namelist()), set(expected) |
                                 {info + k for k in ("METADATA", "WHEEL", "entry_points.txt", "RECORD")})
                self.assertEqual(len(wheel.namelist()), len(set(wheel.namelist())))
                for name, original in expected.items():
                    self.assertEqual(wheel.read(name), original)
                metadata = BytesParser().parsebytes(wheel.read(info + "METADATA"))
                self.assertEqual(metadata["Name"], "chalkstep")
                self.assertEqual(metadata["Version"], __version__)
                self.assertEqual(metadata["Requires-Python"], ">=3.11")
                self.assertIsNone(metadata["Requires-Dist"])
                self.assertIn(b"chalkstep = chalkstep.__main__:main", wheel.read(info + "entry_points.txt"))
                self.assertIn(b"Tag: py3-none-any", wheel.read(info + "WHEEL"))
                record = info + "RECORD"
                rows = list(csv.reader(wheel.read(record).decode("utf-8").splitlines()))
                self.assertCountEqual([r[0] for r in rows], wheel.namelist())
                for name, digest, size in rows:
                    if name == record:
                        self.assertEqual((digest, size), ("", ""))
                        continue
                    data = wheel.read(name)
                    raw = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii")
                    self.assertEqual(digest, "sha256=" + raw.rstrip("="))
                    self.assertEqual(int(size), len(data))

    def test_isolated_import_and_course_resource_without_site_packages(self):
        with tempfile.TemporaryDirectory(prefix="Chalkstep isolated ") as directory:
            path = Path(directory) / build_wheel(directory)
            program = """
import json, sys
sys.path.insert(0, sys.argv[1])
import chalkstep as c
l = c.lesson('clock')
result = c.run(l.solution, inputs={'seconds': 3661})
print(json.dumps([c.__version__, result.output, c.__file__]))
"""
            proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", program, str(path)],
                                  cwd=directory, text=True, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            version, values, location = json.loads(proc.stdout)
            self.assertEqual((version, values), (__version__, [1, 1, 1]))
            self.assertTrue(location.startswith(str(path) + os.sep))
