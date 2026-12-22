"""Cross-check byte ranges against source mappings, stack proofs and control flow."""
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c
from chalkstep.binarymap import render_bytes

ROOT = Path(__file__).resolve().parents[1]
FILE = "examples/functions.chalk"


class InspectionTests(unittest.TestCase):
    def setUp(self):
        program = c.compile_source((ROOT / FILE).read_text(encoding="utf-8"), FILE)
        self.blob = c.pack(program)
        self.view = c.BinaryMap(self.blob)

    def test_partition_and_detached_records(self):
        view = self.view
        summary = view.report()
        self.assertEqual(summary["size"], len(self.blob))
        self.assertEqual(sum(summary["sizes"].values()), len(self.blob))
        self.assertEqual(summary["records"], [])
        self.assertIn("432 bytes", render_bytes(summary))
        rows = view.report(include_all=True)["records"]
        self.assertEqual(len(rows), len(view.records))
        end = 0
        for record, row in zip(view.records, rows):
            self.assertEqual(record.start, end)
            self.assertGreater(record.end, record.start)
            self.assertIs(view.at(record.start), record)
            self.assertIs(view.at(record.end - 1), record)
            end = record.end
            self.assertEqual(row["end"], end)
            self.assertEqual(row["kind"], record.kind)
            self.assertEqual(bytes.fromhex(row["hex"]),
                             self.blob[record.start:record.end][:24])
            self.assertEqual(row["omitted"], max(0, end - record.start - 24))
        self.assertEqual(end, len(self.blob))
        summary["sizes"].clear()
        rows[0]["hex"] = ""
        self.assertTrue(view.report()["sizes"])
        self.assertEqual(view.report(offset=0)["records"][0]["hex"], "89 43 53 42 01")

    def test_published_multiplies_and_frames(self):
        for pc, start, height in ((21, 332, 2), (30, 366, 3)):
            record = self.view.instruction(pc)
            self.assertEqual(record, c.BinaryRecord("instruction", pc, start, start + 3))
            row = self.view.report(offset=start + 1)["records"][0]
            self.assertEqual(row, self.view.report(pc=pc)["records"][0])
            self.assertEqual((row["op"], row["line"], row["column"], row["hex"]),
                             ("MUL", 2, 18, "10 3e 01"))
            self.assertEqual(row["height"], height)
            self.assertEqual(row["after"], height - 1)
            self.assertEqual([f["value"] for f in row["fields"]], [16, 62, 1])
            self.assertIn(f"pc={pc}  MUL", render_bytes(self.view.report(pc=pc)))
        frame = self.view.report(offset=422)["records"][0]
        self.assertEqual((frame["kind"], frame["name"]), ("frame", "distance2"))
        self.assertEqual([x["value"] for x in frame["fields"]], [13, 37, 159, 9])
        self.assertEqual(frame["fields"][2]["hex"], "9f 01")
        self.assertIn("pc=[13,37)", render_bytes(self.view.report(offset=422)))

    def test_every_opcode_field_agrees_with_byte_boundaries(self):
        checked = set()
        for item in c.workbook():
            blob = c.pack(c.compile_source(item.solution))
            index = c.BinaryMap(blob)
            proof = c.verify(index.program)
            for pc, ins in enumerate(index.program.code):
                checked.add(ins.op)
                row = index.report(pc=pc)["records"][0]
                self.assertEqual((row["op"], row["arg"]), (ins.op, ins.arg))
                self.assertEqual(row["height"], proof.heights[pc])
                self.assertEqual(row["successors"], list(proof.successors[pc]))
                for target in row["successors"]:
                    self.assertEqual(row["after"], proof.heights[target])
                if ins.op in ("JUMP", "JZ"):
                    self.assertEqual(index.at(row["target_offset"]), index.instruction(ins.arg))
                elif ins.op in ("INPUT", "CLEAR", "STORE", "LOAD"):
                    self.assertEqual(row["slot_name"], index.program.slots[ins.arg])
                parts = row["fields"]
                self.assertEqual(b"".join(bytes.fromhex(part["hex"]) for part in parts),
                                 blob[row["start"]:row["end"]])
        self.assertTrue({"JUMP", "JZ", "PUSH", "LOAD", "STORE", "INPUT"} <= checked)

    def test_signed_literal_and_unicode_preview(self):
        blob = c.pack(c.compile_source("// 🙂\x1b\nprint -9223372036854775808;", "λ"))
        index = c.BinaryMap(blob)
        summary = index.report(include_all=True)
        self.assertNotIn("\x1b", render_bytes(summary))
        source = summary["records"][2]
        self.assertEqual(source["utf8_bytes"], source["characters"] + 3)
        self.assertEqual(source["end"] - source["payload_start"], source["utf8_bytes"])
        pc = next(i for i, ins in enumerate(index.program.code) if ins.op == "PUSH")
        literal = index.report(pc=pc)["records"][0]["fields"][1]
        self.assertEqual(literal["value"], -(2**63))
        self.assertEqual(literal["hex"], "ff " * 9 + "01")

    def test_bad_selector_combinations_and_malformed_data(self):
        for selector in [dict(pc=0, offset=0), dict(pc=0, include_all=True),
                         dict(offset=0, include_all=True), dict(include_all=1)]:
            with self.assertRaises(ValueError):
                self.view.report(**selector)
        for data in (self.blob[:-1], self.blob + b"x", c.dumps(self.view.program).encode()):
            with self.assertRaises(c.ChalkError):
                c.BinaryMap(data)
        for values, expected in [(["--pc", "21", "--offset", "332"], 2),
                                 (["--pc", "-1"], 2), (["--pc", "42"], 2),
                                 (["--offset", "432"], 2), (["--pc", "21"], 0)]:
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "bytes", "-", *values],
                                    cwd=ROOT, input=self.blob, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertNotIn(b"Traceback", result.stderr)
            if not expected:
                self.assertIn(b"[333,334)  3e  span_start=62", result.stdout)
