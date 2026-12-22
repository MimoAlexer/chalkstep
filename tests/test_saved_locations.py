"""Rejected artifacts retain the source locations used by their proof paths."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "// hello\n  print 123;"
CODE = [["MARK", None, 11, 21], ["PRINT", None, 11, 16], ["HALT", None, 21, 21]]


def record(code):
    return json.dumps({"format": "chalkstep/1", "name": "bad", "source": SOURCE,
                       "slots": [], "code": code}).encode()


# Name 'bad', zero slots, three instructions with the same spans, no frames.
BINARY = (b"\x89CSB\x01\x03bad\x15" + SOURCE.encode() +
          bytes.fromhex("00 03 01 0b 0a 07 0b 05 00 15 00 00"))


def verify(raw, *options):
    proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "verify", "-", *options],
                          cwd=ROOT, input=raw, capture_output=True, timeout=30)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    return proc


class SavedLocationTests(unittest.TestCase):
    def test_text_json_and_direct_render_agree(self):
        for raw in (record(CODE), BINARY):
            with self.assertRaises(c.VerificationError) as caught:
                c.decode_program(raw)
            problem = caught.exception
            self.assertEqual(problem.source_map.source, SOURCE)
            self.assertIn(":2:3: verify:", problem.render())
            text = verify(raw).stderr
            self.assertIn(b":2:3: verify:", text)
            self.assertIn(b"print 123;\n    ^^^^^", text)
            report = json.loads(verify(raw, "--json").stdout)
            error = report["error"]
            self.assertEqual((error["line"], error["column"], error["start"]), (2, 3, 11))
            self.assertEqual(report["evidence"]["paths"][0]["lines"], [2, 2])

    def test_known_span_for_invalid_operand_and_no_span_for_invalid_source(self):
        invalid = record([["LOAD", 999, 17, 20], CODE[-1]])
        report = json.loads(verify(invalid, "--json").stdout)
        self.assertEqual(report["error"]["column"], 9)
        self.assertEqual(report["error"]["line"], 2)
        self.assertNotIn("evidence", report)
        with self.assertRaises(c.ChalkError) as raised:
            c.verify(c.Program(None, (), ()))
        self.assertIsNone(raised.exception.source_map)
        self.assertIn("1:1", raised.exception.render())
