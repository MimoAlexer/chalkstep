"""Canonical compact wire format, malformed inputs and mixed-format CLI actions."""
from dataclasses import replace
import json
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c
from chalkstep.binary import MAGIC, MAX_BINARY, WIRE_OPS
from chalkstep.verify import OPCODES


ROOT = Path(__file__).resolve().parents[1]
EMPTY = bytes.fromhex("89 43 53 42 01 00 00 00 01 00 00 00 00")


class BinaryTests(unittest.TestCase):
    def reject(self, blob):
        with self.assertRaises(c.ChalkError) as error:
            c.unpack(blob)
        self.assertEqual(error.exception.phase, "verify")

    def test_golden_empty_program_and_types(self):
        self.assertEqual(set(WIRE_OPS), OPCODES)
        self.assertEqual(len(WIRE_OPS), len(OPCODES))
        program = c.compile_source("", "")
        self.assertEqual(c.pack(program), EMPTY)
        self.assertEqual(c.unpack(EMPTY), program)
        self.assertEqual(c.decode_program(EMPTY), program)
        self.assertEqual(c.decode_program(b" \n" + c.dumps(program).encode()), program)
        self.reject(c.dumps(program).encode())
        for value in (None, 42, bytearray(EMPTY), memoryview(EMPTY), "bad"):
            for loader in (c.unpack, c.decode_program):
                with self.assertRaises(TypeError):
                    loader(value)
        with self.assertRaises(c.ChalkError):
            c.pack(replace(program, code=()))
        for bad in (b"\xff", MAGIC[:1] + c.dumps(program).encode(), b"{}", EMPTY + b"\x00"):
            with self.assertRaises(c.ChalkError):
                c.decode_program(bad)

    def test_catalog_programs_diagnostics_and_assembled_code(self):
        programs = []
        for lesson in c.workbook():
            for optimized in (False, True):
                original = c.compile_source(lesson.solution, lesson.id + ".chalk", optimize=optimized)
                loaded = c.unpack(c.pack(original))
                self.assertEqual(c.run_suite(loaded, lesson.suite)["summary"]["failed"], 0)
                programs.append(original)
        for path in sorted((ROOT / "examples").glob("*.chalk")):
            programs.append(c.compile_source(path.read_text(encoding="utf-8"), path.name))
        programs.extend([c.assemble("SITE\nPUSH 2\nPRINT\nHALT"),
                         c.compile_source("fn f()=4; fn g()=f(); print g();"),
                         c.compile_source("// λ🙂\r\nlet x=5; {let x=-7; print x;} print x;", "λ🙂")])
        for program in programs:
            blob = c.pack(program)
            loaded = c.decode_program(blob)
            self.assertEqual(loaded, program)
            self.assertEqual(c.pack(loaded), blob)
            self.assertEqual(c.verify(loaded), c.verify(program))
            self.assertEqual(c.disassemble(loaded), c.disassemble(program))
            self.assertLess(len(blob), len(c.dumps(program).encode()))

    def test_all_prefixes_and_appended_bytes(self):
        nested = c.pack(c.compile_source("fn f(x)=x+x; fn g(x)=f(x); input n; print g(n);"))
        for good in (EMPTY, nested):
            for end in range(len(good)):
                self.reject(good[:end])
            for tail in (b"\0", good, b"\n"):
                self.reject(good + tail)

    def test_bad_lengths_overlong_integers_and_bad_control_flow(self):
        for bad in [
            b"\x89CSB\x02" + EMPTY[5:], MAGIC + b"\x80\x00" + EMPTY[6:],
            MAGIC + b"\x01\xff" + EMPTY[6:], MAGIC + b"\x00\x01\x80" + EMPTY[7:],
            MAGIC + b"\xff" * 20, MAGIC + b"\x00\x00\x81\x02",
            MAGIC + b"\x00\x00\x00\x81\x80\x04",
            EMPTY[:9] + b"\xff" + EMPTY[10:],
            EMPTY[:10] + b"\x01" + EMPTY[11:],
            EMPTY[:11] + b"\x01" + EMPTY[12:],
            EMPTY[:-1] + b"\x01",
            MAGIC + b"\x00\x00\x00\x02\x07\x00\x00\x00\x00\x00\x00",  # PRINT underflow
            MAGIC + b"\x00\x00\x00\x02\x09\x02\x00\x00\x00\x00\x00\x00",  # bad JUMP
            b"\x89" + bytes(MAX_BINARY),
        ]:
            self.reject(bad)
        # Form a valid PUSH 0, PRINT, HALT and corrupt only its literal.
        head, tail = MAGIC + b"\0\0\0\x03\x02", bytes.fromhex("00 00 07 00 00 00 00 00 00")
        self.assertEqual(c.Machine(c.unpack(head + b"\0" + tail)).run().output, (0,))
        for error in [b"\x80\x00", b"\x81\x00", b"\x80" * 9 + b"\x02", b"\xff" * 10 + b"\0"]:
            self.reject(head + error + tail)

    def test_character_bounds_and_slot_255(self):
        source = "🙂" * 65536
        end = c.Span(len(source), len(source))
        slots = tuple(f"v{i}" for i in range(256))
        code = tuple(c.Instruction(op, value, end)
                     for op, value in [("PUSH", -7), ("STORE", 255), ("LOAD", 255),
                                       ("PRINT", None), ("HALT", None)])
        program = c.Program(source, code, slots, "λ" * 1024)
        loaded = c.unpack(c.pack(program))
        self.assertEqual(loaded, program)
        self.assertEqual(c.Machine(loaded).run().output, (-7,))

    def test_largest_instruction_table_and_last_jump_index(self):
        end = c.Span(65536, 65536)
        code = (c.Instruction("PUSH", 1, end), c.Instruction("JZ", 65535, end))
        code += (c.Instruction("MARK", None, end),) * 65533
        code += (c.Instruction("HALT", None, end),)
        program = c.Program("🙂" * 65536, code, (), "☺" * 1024)
        self.assertEqual(c.unpack(c.pack(program)), program)

    def test_each_accepted_single_bit_edit_is_canonical_and_verified(self):
        rng = Random(4321)
        seed = c.pack(c.compile_source("fn f(x)=x*3; input n; if n {print f(n);} else {print 0;}"))
        accepted = rejected = 0
        for _ in range(512):
            data = bytearray(seed)
            data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
            try:
                result = c.unpack(bytes(data))
            except c.ChalkError:
                rejected += 1
            else:
                accepted += 1
                self.assertEqual(c.pack(result), bytes(data))
                c.verify(result)
        self.assertGreater(accepted, 0)
        self.assertGreater(rejected, 0)

    def test_entry_point_round_trips_stdin_and_debugger(self):
        def cli(*args, stdin=b"", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                    cwd=ROOT, input=stdin, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, status, result.stderr + result.stdout)
            self.assertNotIn(b"Traceback", result.stderr)
            return result

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            small = root / "bytecode with spaces.txt"
            json_file = root / "also binary.csb"
            other = root / "round trip"
            src = "examples/functions.chalk"
            cli("compile", src, "--binary", "-o", small)
            binary = small.read_bytes()
            self.assertTrue(binary.startswith(MAGIC))
            cli("compile", src, "--binary", "-o", small, status=2)
            self.assertEqual(small.read_bytes(), binary)
            cli("verify", "-", stdin=binary)
            cli("convert", "-", "--to", "json", "-o", json_file, stdin=binary)
            cli("convert", json_file, "--to", "binary", "-o", other)
            dual = other.read_bytes()
            self.assertEqual(dual, binary)
            self.assertEqual(c.decode_program(dual), c.loads(json_file.read_text(encoding="utf-8")))
            cli("compare", small, json_file, "--bytecode", "--range", "x=0..1", "--range", "y=1")
            values = ["--input", "x=3", "--input", "y=4"]
            run = cli("exec", "-", *values, "--trace", stdin=binary)
            self.assertEqual(run.stdout, b"25\n")
            cli("check-trace", small, "-", "--bytecode", *values, stdin=run.stderr)
            debug = cli("debug", small, "--bytecode", *values,
                        stdin=b"break-pc 21\ncontinue\nframes\ncontinue\n")
            self.assertIn(b"square  called at 3:32", debug.stderr)
            self.assertEqual(debug.stdout, b"25\n")
            command = cli("locate", small, "2:18", "--bytecode", "--json")
            self.assertEqual([row["pc"] for row in json.loads(command.stdout)["instructions"]], [21, 30])
            new = root / "sum file"
            cli("assemble", "examples/sum.csa", "--binary", "-o", new)
            self.assertEqual(cli("exec", new, "--input", "n=10").stdout, b"55\n")
            fail = root / "no partial"
            cli("convert", "-", "--to", "json", "-o", fail, stdin=binary[:-1], status=1)
            self.assertFalse(fail.exists())
            malformed = cli("exec", "-", "--trace", stdin=binary + b"x", status=1)
            self.assertEqual(malformed.stdout, b"")
            self.assertEqual(json.loads(malformed.stderr)["error"]["phase"], "verify")
