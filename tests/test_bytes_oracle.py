"""Hand-encoded CSB v1 fixtures for the byte-layout API and command.

Run this module from the Chalkstep source root. No temporary files are needed.
"""

import json
from pathlib import Path
import subprocess
import sys
import unittest


# Each row gives the half-open file range, record kind, index, and exact bytes.
# There is deliberately no production encoder, decoder, or verifier in the oracle.
TINY = (
    (0, 5, "magic", None, "89 43 53 42 01"),
    (5, 6, "name", None, "00"),
    (6, 7, "source", None, "00"),
    (7, 8, "slot_count", None, "00"),
    (8, 9, "instruction_count", None, "01"),
    (9, 12, "instruction", 0, "00 00 00"),
    (12, 13, "frame_count", None, "00"),
)

# The label is alpha. The source is 127 spaces followed by pi, f, g.
# Its 131 UTF-8 bytes occupy 130 code points. The frame names are at 128, 129.
# On x != 0, assign yy = f(g()) where g returns -65 and f negates it.
# On x == 0, print MIN_INT. Both paths merge at the final HALT.
RICH = (
    (0, 5, "magic", None, "89 43 53 42 01"),
    (5, 8, "name", None, "02 ce b1"),
    (8, 141, "source", None, "83 01 " + "20 " * 127 + "cf 80 66 67"),
    (141, 142, "slot_count", None, "02"),
    (142, 144, "slot", 0, "01 78"),
    (144, 147, "slot", 1, "02 79 79"),
    (147, 148, "instruction_count", None, "0c"),
    (148, 152, "instruction", 0, "06 00 00 01"),
    (152, 156, "instruction", 1, "03 00 00 01"),
    (156, 160, "instruction", 2, "0a 09 00 01"),
    (160, 164, "instruction", 3, "19 80 01 01"),
    (164, 168, "instruction", 4, "19 81 01 01"),
    # ZigZag(-65) = 129 = 81 01 in unsigned LEB128.
    (168, 174, "instruction", 5, "02 81 01 81 01 01"),
    (174, 178, "instruction", 6, "0b 80 01 01"),
    (178, 182, "instruction", 7, "04 01 00 01"),
    (182, 186, "instruction", 8, "09 0b 00 01"),
    # ZigZag(-2**63) = 2**64 - 1, nine ff bytes followed by 01.
    (186, 199, "instruction", 9, "02 ff ff ff ff ff ff ff ff ff 01 00 01"),
    (199, 202, "instruction", 10, "07 00 01"),
    (202, 206, "instruction", 11, "00 82 01 00"),
    (206, 207, "frame_count", None, "02"),
    (207, 212, "frame", 0, "03 07 80 01 01"),
    (212, 217, "frame", 1, "04 06 81 01 01"),
)

# op, arg, height before, height after, successors in fallthrough-first order.
FACTS = (
    ("INPUT", 0, 0, 0, [1]),
    ("LOAD", 0, 0, 1, [2]),
    ("JZ", 9, 1, 0, [3, 9]),
    ("SITE", None, 0, 0, [4]),
    ("SITE", None, 0, 0, [5]),
    ("PUSH", -65, 0, 1, [6]),
    ("NEG", None, 1, 1, [7]),
    ("STORE", 1, 1, 0, [8]),
    ("JUMP", 11, 0, 0, [11]),
    ("PUSH", -(2**63), 0, 1, [10]),
    ("PRINT", None, 1, 0, [11]),
    ("HALT", None, 0, 0, []),
)


def raw(rows):
    return bytes.fromhex(" ".join(row[4] for row in rows))


def rich_expected(row):
    start, end, kind, index, hexdump = row
    result = dict(start=start, end=end, kind=kind, index=index)
    if kind == "instruction":
        op, arg, height, after, successors = FACTS[index]
        result.update(op=op, arg=arg, height=height, after=after,
                      successors=successors, hex=hexdump)
    return result


class ByteOracle(unittest.TestCase):
    def test_hand_layout(self):
        """Check every hand-counted endpoint even before BinaryMap is available."""
        for rows, size in ((TINY, 13), (RICH, 217)):
            self.assertEqual(len(raw(rows)), size)
            cursor = 0
            for start, end, kind, index, hexdump in rows:
                with self.subTest(size=size, kind=kind, index=index):
                    self.assertEqual(start, cursor)
                    self.assertEqual(end - start, len(bytes.fromhex(hexdump)))
                    self.assertGreater(end, start)
                cursor = end
            self.assertEqual(cursor, size)
        self.assertEqual(raw(RICH)[10:141].decode(), " " * 127 + "πfg")
        self.assertEqual(raw(RICH)[187:197], b"\xff" * 9 + b"\x01")
        self.assertEqual(len(FACTS), 12)
        for _, _, _, after, edges in FACTS:
            for pc in edges:
                self.assertEqual(after, FACTS[pc][2])

    def test_all_addresses_and_instruction_indices(self):
        from chalkstep import BinaryMap

        for rows in (TINY, RICH):
            data = raw(rows)
            view = BinaryMap(data)
            self.assertIsInstance(view.records, tuple)
            self.assertEqual(len(view.records), len(rows))
            for record, (start, end, kind, index, _) in zip(view.records, rows):
                with self.subTest(size=len(data), kind=kind, index=index):
                    self.assertIs(type(record.start), int)
                    self.assertIs(type(record.end), int)
                    self.assertIs(type(record.index), type(index))
                    self.assertEqual((record.start, record.end, record.kind, record.index),
                                     (start, end, kind, index))
                    for offset in range(start, end):
                        self.assertEqual(view.at(offset), record, f"byte {offset}")
                    if kind == "instruction":
                        self.assertEqual(view.instruction(index), record)

    def test_invalid_addresses_and_pcs(self):
        from chalkstep import BinaryMap

        view = BinaryMap(raw(RICH))
        for lookup, size in ((view.at, 217), (view.instruction, 12)):
            for value in (-1, size, size + 1, True, False, 1.0, "1", None):
                with self.subTest(lookup=lookup.__name__, value=value):
                    with self.assertRaises(ValueError):
                        lookup(value)

    def invoke(self, data, *args, status=0):
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "chalkstep", "bytes", "-", *args, "--json"],
            input=data, capture_output=True, timeout=30, cwd=Path(__file__).resolve().parents[1],
        )
        self.assertEqual(proc.returncode, status, (args, proc.stdout, proc.stderr))
        if status == 2:
            return
        report = json.loads(proc.stdout or proc.stderr)
        self.assertIsInstance(report, dict)
        if status == 1:
            self.assertTrue(report.get("error"), report)
        return report

    def test_cli_summary_and_selections(self):
        summary = self.invoke(raw(TINY))
        self.assertEqual((summary["size"], summary["instructions"], summary["frames"],
                          summary["records"]), (13, 1, 0, []))
        cases = (
            (("--all",), RICH),
            (("--pc", "2"), (RICH[9],)),       # JZ
            (("--offset", "195"), (RICH[16],)),  # Inside ten-byte operand
        )
        for args, rows in cases:
            with self.subTest(args=args):
                report = self.invoke(raw(RICH), *args)
                self.assertEqual((report["size"], report["instructions"], report["frames"]),
                                 (217, 12, 2))
                self.assertEqual(len(report["records"]), len(rows))
                for got, row in zip(report["records"], rows):
                    wanted = rich_expected(row)
                    # Comparing JSON distinguishes booleans from integers.
                    subset = {key: got[key] for key in wanted}
                    self.assertEqual(json.dumps(subset), json.dumps(wanted))

    def test_cli_rejects_wrong_format_and_unverified_code(self):
        # This is valid JSON bytecode, which a generic bytecode loader accepts.
        self.invoke(b'{"format":"chalkstep/1","name":"","source":"","slots":[],'
                    b'"code":[["HALT",null,0,0]]}', status=1)
        data = raw(RICH)
        self.invoke(data[:-1], status=1)  # missing final call span length
        # Replacing PRINT with NEG leaves one branch with a nonempty stack.
        self.invoke(data[:199] + b"\x0b" + data[200:], status=1)

    def test_cli_out_of_bounds(self):
        self.invoke(raw(RICH), "--offset", "217", status=2)
        self.invoke(raw(RICH), "--pc", "12", status=2)


if __name__ == "__main__":
    unittest.main()
