"""Data-only interchange. No invalid file may reach execution."""
import json
import unittest
from dataclasses import replace

from chalkstep import ChalkError, Machine, compile_source, disassemble, dumps, loads
from chalkstep.format import MAX_FILE


class FormatTests(unittest.TestCase):
    def setUp(self):
        self.program = compile_source("// π\nlet x = -4; print x / 2;", "demo.chalk")
        self.text = dumps(self.program)

    def reject(self, text):
        with self.assertRaises(ChalkError) as error:
            loads(text)
        self.assertEqual(error.exception.phase, "verify")

    def test_round_trip_and_listing(self):
        restored = loads(self.text)
        self.assertEqual(restored, self.program)
        self.assertEqual(self.text, dumps(restored))
        self.assertEqual(Machine(restored).run().output, (-2,))
        listing = disassemble(restored)
        for expected in ("max stack 2", "2:21", "LOAD 0", "(x)", "DIV", "HALT"):
            self.assertIn(expected, listing)

    def test_schema_and_opcode_rejections(self):
        for field in ("name", "format", "slots", "code", "source"):
            data = json.loads(self.text)
            del data[field]
            self.reject(json.dumps(data))
        for change in (
            {"extra": 1}, {"format": "chalkstep/99"}, {"slots": "x"}, {"code": "x"},
            {"slots": [2]}, {"source": []}, {"name": None}, {"code": [[]]},
            {"code": [["EVAL", None, 0, 0]]}, {"code": [["HALT", None, True, 1]]},
            {"code": [["HALT", 0, 0, 0]]}, {"name": "\x1b[0m"},
            {"slots": ["while"]}, {"code": [["HALT", None, 0, 5000]]},
        ):
            self.reject(json.dumps(json.loads(self.text) | change))

    def test_json_edges_and_size(self):
        for text in [
            "{}", "", "{", "[]", "NaN", "1.0", "1e10", "Infinity", "9" * 5000,
            "[" * 5000 + "]" * 5000, " " * (MAX_FILE + 1),
            '{"name":"x",' + self.text[1:], self.text + self.text,
        ]:
            self.reject(text)

    def test_program_is_rechecked_at_each_boundary(self):
        broken = replace(self.program, code=self.program.code[:-1])
        for operation in (dumps, Machine, disassemble):
            with self.assertRaises(ChalkError):
                operation(broken)
