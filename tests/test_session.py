"""Bounded cooperative slices and portable debugger continuation."""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from chalkstep import ChalkError, Machine, compile_source, restore_session, save_session

ROOT = Path(__file__).resolve().parents[1]
GCD = compile_source((ROOT / "examples/gcd_inputs.chalk").read_text(encoding="utf-8"))
PAIR = {"a": 1071, "b": 462}


def state(vm):
    return (
        vm.pc, vm.stack, vm.slots, vm.output, vm.halted, vm.steps, vm.spent, vm.history_size,
        vm.history_capacity, vm.inputs, vm.limit, vm.breakpoints, vm.watchpoints, vm.last_watch,
    )


class SessionTests(unittest.TestCase):
    def test_every_yield_point_is_replayable(self):
        vm = Machine(GCD, inputs=PAIR, history=7)
        while True:
            snapshot = save_session(vm)
            restored = restore_session(snapshot)
            self.assertEqual(state(restored), state(vm))
            self.assertEqual(save_session(restored), snapshot)
            self.assertEqual(restored.step(), vm.step())
            if vm.halted:
                self.assertEqual(state(restore_session(save_session(vm))), state(vm))
                break
        self.assertEqual(vm.output, (21,))

    def test_mixed_commands_and_partial_undo(self):
        rng = random.Random(401)
        for capacity in (0, 1, 3, 7, 50, 200):
            vm = Machine(GCD, inputs=PAIR, history=capacity, limit=200)
            vm.watch("a")
            vm.add_breakpoint(7)
            for index in range(400):
                if vm.halted or vm.spent == vm.limit:
                    if capacity and vm.spent < vm.limit and rng.random() < 0.7:
                        vm.back()
                    else:
                        vm.restart()
                else:
                    action = rng.choice([vm.step, vm.next_statement, vm.resume, vm.back,
                                         vm.previous_statement, lambda: vm.run_for(7)])
                    try:
                        action()
                    except ValueError as exc:
                        self.assertIn("retained history", str(exc))
                    except ChalkError as exc:
                        self.assertEqual(exc.phase, "limit")
                encoded = save_session(vm)
                other = restore_session(encoded, max_limit=200)
                self.assertEqual(state(other), state(vm), (capacity, index))
                self.assertEqual(save_session(other), encoded)

    def test_cooperative_stops_and_limit(self):
        vm = Machine(compile_source("let x = 7;\nprint x;"), history=30, limit=7)
        vm.add_breakpoint(2)
        self.assertEqual(vm.run_for(3), "breakpoint")  # Exactly at the slice boundary.
        self.assertEqual(vm.run_for(1), "yield")
        self.assertEqual(vm.run_for(3), "halt")
        self.assertEqual(vm.output, (7,))
        vm.back()
        with self.assertRaisesRegex(ChalkError, "limit"):
            vm.run_for(1)
        vm.restart()
        vm.watch("x")
        self.assertEqual(vm.run_for(3), "watchpoint")
        self.assertEqual(vm.run_for(3), "breakpoint")
        for bad in (0, -1, True, 1.0):
            with self.assertRaises(ValueError):
                vm.run_for(bad)

    def test_stops_and_undo_after_eviction(self):
        vm = Machine(GCD, inputs=PAIR, history=6, limit=100)
        vm.watch("r")
        vm.add_breakpoint(7)
        self.assertEqual(vm.resume(), "watchpoint")
        other = restore_session(save_session(vm))
        self.assertEqual(state(other), state(vm))
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(other.resume(), "breakpoint")
        paused = restore_session(save_session(vm))
        self.assertEqual(paused.resume(), vm.resume())
        self.assertEqual(state(paused), state(vm))
        vm.back()
        vm.back()
        vm.back()
        self.assertEqual(vm.history_size, 3)
        restored = restore_session(save_session(vm))
        self.assertEqual(state(restored), state(vm))
        for _ in range(3):
            vm.back()
            restored.back()
            self.assertEqual(state(restored), state(vm))
        with self.assertRaises(ValueError):
            restored.back()

    def test_serialized_state_cannot_install_a_stack_or_change_the_pc(self):
        vm = Machine(GCD, inputs=PAIR, history=4)
        vm.run_for(5)
        data = json.loads(save_session(vm))
        for change in (
            {"pc": 5}, {"stack": [9]}, {"output": [0]}, {"steps": -1},
            {"steps": 7}, {"steps": True}, {"spent": 100001}, {"spent": "5"},
            {"history": 65537}, {"retained": -1}, {"retained": 5}, {"retained": 0},
            {"limit": 100001}, {"paused": 1}, {"paused": True, "watched": True},
            {"breakpoints": [999]}, {"watchpoints": ["unknown"]},
            {"breakpoints": [2, 2]}, {"watchpoints": [0]}, {"inputs": None},
            {"program": "{}"}, {"program": []}, {"format": "other"},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ChalkError):
                    restore_session(json.dumps(data | change))
        with self.assertRaises(ChalkError):
            restore_session('{"steps":2,' + save_session(vm)[1:])
        with self.assertRaises(ChalkError):
            restore_session(save_session(vm), max_limit=99)

    def test_no_forged_progress_past_end_or_fault(self):
        for source, steps in (("", 2), ("assert 0;", 3)):
            snapshot = json.loads(save_session(Machine(compile_source(source))))
            snapshot.update(steps=steps, spent=steps)
            with self.assertRaises(ChalkError):
                restore_session(json.dumps(snapshot))

    def test_bad_session_syntax_is_a_restore_error(self):
        for document in ("{", '{"foo":2,"foo":3}', "4.5"):
            with self.assertRaises(ChalkError) as caught:
                restore_session(document)
            self.assertEqual(caught.exception.phase, "restore")

    def test_two_process_resume_and_output_suppression(self):
        def cli(*args, stdin, expected=0):
            proc = subprocess.run([sys.executable, "-m", "chalkstep", *map(str, args)],
                                  cwd=ROOT, text=True, input=stdin, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            return proc
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "paused demo.chs"
            first = cli("debug", "examples/scopes.chalk", "--break", "7",
                        stdin=f"continue\nsave {path}\nquit\n")
            self.assertEqual(first.stdout, "18\n")
            saved = path.read_bytes()
            second = cli("resume", path, stdin=f"save {path}\noutput\ncontinue\nquit\n")
            self.assertEqual(second.stdout, "24\n")
            self.assertIn("output=[18]", second.stderr)
            self.assertEqual(path.read_bytes(), saved)
            cli("resume", path, "--limit", "10", stdin="", expected=1)
            cli("resume", "-", stdin="", expected=2)
