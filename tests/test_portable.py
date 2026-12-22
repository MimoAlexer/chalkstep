"""The single-file entry point must be independent of workspace state."""
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from tools.portable import application_files, build, check


class PortableTests(unittest.TestCase):
    def test_reproducible_isolated_and_source_only(self):
        with tempfile.TemporaryDirectory(prefix="Chalkstep package ") as directory:
            first = Path(directory) / "a path with spaces.pyz"
            second = Path(directory) / "second.pyz"
            build(first)
            build(second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with self.assertRaises(FileExistsError):
                build(first)
            with ZipFile(first) as archive:
                self.assertEqual(set(archive.namelist()), set(application_files()))
                self.assertIn("chalkstep/__main__.py", archive.namelist())
                self.assertTrue(all(name == "__main__.py" or name.startswith("chalkstep/")
                                    for name in archive.namelist()))
                self.assertFalse(any(name.endswith(".pyc") for name in archive.namelist()))
            check(first)
