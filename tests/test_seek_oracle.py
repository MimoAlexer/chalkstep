"""Seek by execution step, including repeated addresses and partial history."""

import unittest

import chalkstep as c


LOOP = c.assemble(""".slot n
INPUT 0
loop:
MARK
LOAD 0
JZ done
LOAD 0
PRINT
LOAD 0
PUSH 1
SUB
STORE 0
JUMP loop
done:
HALT""")


def snapshot(vm):
    return (vm.steps, vm.pc, vm.halted, vm.stack, vm.slots, dict(vm.variables), vm.output)


class SeekOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        forward = c.Machine(LOOP, inputs={"n": 3}, limit=40)
        cls.states = [snapshot(forward)]
        while not forward.halted:
            forward.step()
            cls.states.append(snapshot(forward))

    def test_repeated_pc_replay_and_eviction(self):
        # PRINT is reached on steps 6, 16 and 26 with a different operand.
        self.assertEqual(36, len(self.states))  # initial state plus 35 commits
        vm = c.Machine(LOOP, inputs={"n": 3}, history=12, limit=80)
        cursor = spent = floor = 0
        for step in (1, 6, 16, 26, 13, 14, 27, 16, 35, 36, 70, 35, 35, 36, 1):
            with self.subTest(step=step, cursor=cursor):
                target = min(step - 1, 35)
                if target < floor:
                    before = c.save_session(vm)
                    with self.assertRaises(ValueError):
                        vm.seek(step)
                    self.assertEqual(before, c.save_session(vm))
                else:
                    spent += max(0, target - cursor)
                    cursor = target
                    floor = max(floor, cursor - 12)
                    self.assertEqual("halt" if cursor == 35 else "seek", vm.seek(step))
                self.assertEqual(self.states[cursor], snapshot(vm))
                self.assertEqual((spent, cursor - floor), (vm.spent, vm.history_size))
                # Keep using the restored machine, including across evictions.
                saved = c.save_session(vm)
                vm = c.restore_session(saved)
                self.assertEqual(saved, c.save_session(vm))
                self.assertEqual(self.states[cursor], snapshot(vm))

    def test_arrival_skips_only_the_current_stop(self):
        vm = c.Machine(LOOP, inputs={"n": 3}, history=40)
        vm.watch("n")
        vm.add_pc_breakpoint(5)  # PRINT
        vm.add_breakpoint(4)     # loop's MARK
        self.assertEqual("seek", vm.seek(16))
        for machine in (vm, c.restore_session(c.save_session(vm))):
            self.assertEqual(self.states[15], snapshot(machine))
            self.assertEqual("watchpoint", machine.resume())  # STORE after PRINT
            self.assertEqual(self.states[20], snapshot(machine))
            self.assertEqual("breakpoint", machine.resume())  # next MARK
            self.assertEqual(self.states[21], snapshot(machine))
            self.assertEqual("seek", machine.seek(12))         # earlier MARK
            self.assertEqual("breakpoint", machine.resume())  # second PRINT
            self.assertEqual(self.states[15], snapshot(machine))
            machine.unwatch("n")
            machine.remove_breakpoint(4)
            self.assertEqual("breakpoint", machine.resume())  # third PRINT
            self.assertEqual(self.states[25], snapshot(machine))
            self.assertEqual(35, machine.spent)

    def test_limits_keep_committed_prefix_without_refunds(self):
        for options, committed in (({"limit": 16}, 16), ({"output_limit": 1}, 15)):
            vm = c.Machine(LOOP, inputs={"n": 3}, history=20, **options)
            with self.assertRaises(c.ChalkError) as fault:
                vm.seek(36)
            self.assertEqual("limit", fault.exception.phase)
            self.assertEqual(self.states[committed], snapshot(vm))
            self.assertEqual((committed, committed), (vm.spent, vm.history_size))
            vm = c.restore_session(c.save_session(vm))
            self.assertEqual("seek", vm.seek(6))
            self.assertEqual(self.states[5], snapshot(vm))
            if "limit" in options:
                with self.assertRaises(c.ChalkError) as retry:
                    vm.seek(7)
                self.assertEqual("limit", retry.exception.phase)
                self.assertEqual(self.states[5], snapshot(vm))
            else:
                self.assertEqual("seek", vm.seek(7))  # output room recovered
                self.assertEqual(self.states[6], snapshot(vm))
            self.assertEqual(16, vm.spent)

    def test_fault_replay_and_restart(self):
        code = c.assemble(".slot x\nINPUT 0\nPUSH 8\nLOAD 0\nDIV\nPRINT\nHALT")
        vm = c.Machine(code, inputs={"x": 0}, history=8)
        for spent in (3, 5):
            with self.assertRaises(c.ChalkError) as fault:
                vm.seek(7)
            self.assertEqual("runtime", fault.exception.phase)
            self.assertEqual((3, 3, spent, (8, 0)), (vm.steps, vm.pc, vm.spent, vm.stack))
            self.assertEqual("seek", vm.seek(2))
        vm.restart(inputs={"x": 2})
        self.assertEqual("halt", vm.seek(7))
        self.assertEqual(((4,), 6, 6), (vm.output, vm.steps, vm.spent))
