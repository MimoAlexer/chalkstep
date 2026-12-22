"""Address stops work on every opcode and survive portable replay."""
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import ChalkError, Machine, assemble, compile_source, restore_session, save_session
from chalkstep.debugger import debug_session

ROOT = Path(__file__).resolve().parents[1]
SUM = assemble((ROOT / "examples/sum.csa").read_text(encoding="utf-8"))


def state(vm):
    return (vm.pc, vm.steps, vm.stack, vm.slots, vm.output, vm.frames)


class AddressTests(unittest.TestCase):
    def test_every_address_matches_the_forward_trace_and_restores(self):
        reference = Machine(SUM, inputs={"n": 3})
        boundaries = []
        while not reference.halted:
            boundaries.append(state(reference))
            reference.step()
        vm = Machine(SUM, inputs={"n": 3}, history=100)
        for pc in range(len(SUM.code)):
            vm.add_pc_breakpoint(pc)
        for expected in boundaries:
            self.assertEqual(vm.resume(), "breakpoint")
            self.assertEqual(state(vm), expected)
            self.assertEqual(len(vm.stack), vm.verification.heights[vm.pc])
            snapshot = save_session(vm)
            vm = restore_session(snapshot)
            self.assertEqual(save_session(vm), snapshot)
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(state(vm), state(reference))
        for expected in reversed(boundaries):
            self.assertEqual(vm.reverse_continue(), "breakpoint")
            self.assertEqual(state(vm), expected)
        self.assertEqual(vm.steps, 0)
        self.assertEqual(vm.spent, reference.steps)

    def test_pc_zero_and_halt_in_marker_free_program(self):
        vm = Machine(assemble("PUSH 7\nPUSH 8\nADD\nPRINT\nHALT\n"), history=20)
        self.assertFalse(vm.executable_lines)
        for pc in (0, 2, 4):
            vm.add_pc_breakpoint(pc)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.pc, 0)
        self.assertEqual(vm.run_for(2), "breakpoint")
        self.assertEqual((vm.pc, vm.stack), (2, (7, 8)))
        self.assertEqual(vm.run_to_output(), "output")
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.pc, 4)
        self.assertFalse(vm.halted)
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.output, (15,))
        vm.restart()
        self.assertEqual(vm.pc_breakpoints, frozenset({0, 2, 4}))

    def test_mixed_conditions_pause_once_and_keep_older_session_versions(self):
        vm = Machine(compile_source("print 1;\nprint 2;"), history=30)
        self.assertEqual(json.loads(save_session(vm))["format"], "chalkstep-session/1")
        vm.add_breakpoint(1, condition="1/0")
        self.assertEqual(json.loads(save_session(vm))["format"], "chalkstep-session/2")
        vm.add_pc_breakpoint(0)
        vm.add_pc_breakpoint(1)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertIsNone(vm.last_condition_error)
        self.assertEqual(json.loads(save_session(vm))["format"], "chalkstep-session/3")
        vm = restore_session(save_session(vm))
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.pc, 1)
        vm.remove_pc_breakpoint(1)
        vm.remove_pc_breakpoint(0)
        self.assertEqual(json.loads(save_session(vm))["format"], "chalkstep-session/2")
        vm = restore_session(save_session(vm))
        self.assertEqual(vm.resume(), "halt")
        vm.restart()
        self.assertEqual(vm.resume(), "condition-error")

    def test_reverse_at_a_marker_free_address_and_watch_priority(self):
        vm = Machine(assemble(".slot x\nPUSH 7\nSTORE 0\nLOAD 0\nPRINT\nHALT"), history=10)
        vm.watch("x")
        vm.add_pc_breakpoint(2)
        self.assertEqual(vm.resume(), "watchpoint")
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.reverse_continue(), "breakpoint")
        self.assertEqual((vm.steps, vm.pc), (2, 2))
        self.assertIsNone(vm.last_watch)
        restored = restore_session(save_session(vm))
        self.assertEqual(restored.resume(), "halt")
        self.assertEqual(restored.output, (7,))

    def test_invalid_addresses_and_session_invariants(self):
        vm = Machine(assemble("PUSH 4\nPRINT\nHALT"))
        for value in (-1, 3, False, True, "0", 2.0):
            with self.assertRaises(ValueError):
                vm.add_pc_breakpoint(value)
        self.assertFalse(vm.pc_breakpoints)
        vm.add_pc_breakpoint(1)
        vm.resume()
        data = json.loads(save_session(vm))
        for invalid in ([], [0], [True], [1, 1], [-1], [3], [1, "x"], "x", [None]):
            with self.subTest(invalid=invalid), self.assertRaises(ChalkError):
                restore_session(json.dumps(data | {"pc_breakpoints": invalid}))
        for change in ({"format": "chalkstep-session/2"}, {"format": "chalkstep-session/1"},
                       {"conditions": None}, {"paused": True, "watched": True}):
            with self.assertRaises(ChalkError):
                restore_session(json.dumps(data | change))
        vm.run()
        with self.assertRaises(ChalkError):
            restore_session(json.dumps(json.loads(save_session(vm)) | {"paused": True,
                                                                         "pc_breakpoints": [2]}))

    def test_listing_and_invalid_debugger_commands_preserve_machine(self):
        vm = Machine(SUM, inputs={"n": 3}, history=6)
        out, err = StringIO(), StringIO()
        cmds = "break-pc 13\ncontinue\ncode\ncode 0\ncode 999\nbreak-pc -1\ndelete-pc 88\nquit\n"
        self.assertEqual(debug_session(vm, StringIO(cmds), out, err), 0)
        self.assertEqual((vm.pc, vm.stack, vm.pc_breakpoints), (13, (0, 3), frozenset({13})))
        self.assertIn(">*    13", err.getvalue())
        self.assertIn("instruction address outside", err.getvalue())
        self.assertIn("zero-based", err.getvalue())
        self.assertIn("no breakpoint at that", err.getvalue())
        self.assertEqual(out.getvalue(), "")

    def test_direct_assembly_and_saved_resume_from_cli(self):
        def cli(*args, commands="", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                    cwd=ROOT, input=commands, text=True, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            return result
        args = ("debug", "examples/sum.csa", "--asm", "--input", "n=10", "--break-pc", "13")
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "address stop.chs"
            first = cli(*args, commands=f"continue\nsave {saved}\nquit\n")
            self.assertIn("stack=[0, 10]", first.stderr)
            second = cli("resume", saved, commands="continue\ndelete-pc 13\ncontinue\n")
            self.assertIn("stack=[10, 9]", second.stderr)
            self.assertEqual(second.stdout, "55\n")
        cli(*args, "--bytecode", status=2)
        cli(*args, "--optimize", status=2)
        cli(*args, "--break-pc", "-1", status=2)
        cli("debug", "examples/bad_join.csa", "--asm", status=1)
