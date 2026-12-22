"""Test the release gate without recursively launching the suite."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from chalkstep import __version__
from tools import release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.archive = self.root / f"chalkstep-{__version__}-source.zip"
        screen = redirect_stdout(StringIO())
        screen.__enter__()
        self.addCleanup(screen.__exit__, None, None, None)

    def test_failure_on_last_interpreter_leaves_no_release(self):
        calls = []
        def failure(path, interpreter, *, install):
            self.assertTrue(path.is_file())
            self.assertFalse(self.archive.exists())
            calls.append((interpreter, install))
            if interpreter == "second":
                raise RuntimeError("second installation failed")
        with patch.object(release, "exercise", side_effect=failure):
            with self.assertRaisesRegex(RuntimeError,"second installation"):
                release.checked_archive(self.root, ["first","second"], install=True)
        self.assertEqual(calls, [("first",True),("second",True)])
        self.assertEqual(list(self.root.iterdir()),[])

    def test_existing_archive_is_only_ever_read(self):
        with patch.object(release, "exercise") as check:
            with self.assertRaises(FileNotFoundError):
                release.checked_archive(self.root, ["py"], verify_only=True)
            saved = release.checked_archive(self.root, ["py"])
            self.assertEqual(saved,self.archive.resolve())
            original = saved.read_bytes()
            with self.assertRaises(FileExistsError):
                release.checked_archive(self.root, ["py"])
            self.assertEqual(check.call_count,1)
            self.assertEqual(release.checked_archive(self.root, ["py"], verify_only=True),saved)
            self.assertEqual(check.call_count,2)
            self.assertEqual(original,saved.read_bytes())
        other = self.root / "again.zip"
        release.build(other)
        self.assertEqual(original,other.read_bytes())

    def test_mismatch_detected_without_extracting(self):
        with ZipFile(self.archive,"x") as z:
            z.writestr("unexpected/other.txt","unknown")
        with self.assertRaisesRegex(RuntimeError,"membership"):
            release.exercise(self.archive)
        self.assertEqual(list(self.root.iterdir()),[self.archive])

    def test_changed_bytes_and_empty_interpreter_list(self):
        with self.assertRaises(ValueError):
            release.checked_archive(self.root,[])
        with ZipFile(self.archive,"x") as z:
            for item in release.members():
                data = item.read_bytes()
                if item.name == "README.md":
                    data = b"!" + data[1:]
                z.writestr("chalkstep/"+item.relative_to(release.ROOT).as_posix(),data)
        with ZipFile(self.archive) as z, self.assertRaisesRegex(RuntimeError,"README"):
            release.check_contents(z)
