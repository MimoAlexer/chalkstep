"""Finite-exit oracle using forward search over (instruction, target seen)."""
from itertools import product
import unittest

import chalkstep as c


def edges(code, pc):
    ins = code[pc]
    if ins.op == "HALT":
        return ()
    if ins.op == "JUMP":
        return (ins.arg,)
    if ins.op == "JZ":
        return (ins.arg, pc + 1)
    return (pc + 1,)


def exits(code, first, target):
    # Start after the chosen branch. A later visit to that branch still counts.
    pending, seen, flags = [(first, first == target)], set(), set()
    while pending:
        pc, hit = pending.pop()
        if (pc, hit) in seen:
            continue
        seen.add((pc, hit))
        if code[pc].op == "HALT":
            flags.add(hit)
        for nxt in edges(code, pc):
            pending.append((nxt, hit or nxt == target))
    return flags


def label(flags):
    if len(flags) == 2:
        return "sometimes"
    if not flags:
        return "no-exit"
    return "always" if True in flags else "never"


class GuardOracleTests(unittest.TestCase):
    def certificate(self, code, path, branch, successor, target, hit):
        self.assertIsInstance(path, list)
        self.assertEqual(path[:2], [branch, successor])
        self.assertTrue(all(type(pc) is int and 0 <= pc < len(code) for pc in path))
        for pc, nxt in zip(path, path[1:]):
            self.assertIn(nxt, edges(code, pc))
        self.assertEqual(code[path[-1]].op, "HALT")
        self.assertEqual(target in path[1:], hit)

    def check_program(self, program):
        graph, code = c.FlowGraph(program), program.code
        branches = [pc for pc, ins in enumerate(code) if ins.op == "JZ"]
        keys = ("pc", "zero", "nonzero", "guaranteed_by")
        for target in range(len(code)):
            catalog = graph.guards(target)
            guards = []
            for pc in branches:
                with self.subTest(target=target, branch=pc):
                    first = {"zero": code[pc].arg, "nonzero": pc + 1}
                    flags = {side: exits(code, nxt, target) for side, nxt in first.items()}
                    z, nz = flags["zero"], flags["nonzero"]
                    side = ("zero" if z == {True} and False in nz else
                            "nonzero" if nz == {True} and False in z else None)
                    expected = dict(pc=pc, zero=label(z), nonzero=label(nz), guaranteed_by=side)
                    if side is not None:
                        guards.append(expected)
                    report = graph.guards(target, branch=pc)
                    self.assertEqual(report["pc"], target)
                    self.assertEqual(report["guards"], catalog["guards"])
                    self.assertEqual({k: report["selected"][k] for k in keys}, expected)
                    for outcome, nxt in first.items():
                        for kind, hit in (("visit", True), ("avoid", False)):
                            path = report["paths"][outcome][kind]
                            if hit in flags[outcome]:
                                self.certificate(code, path, pc, nxt, target, hit)
                            else:
                                self.assertIsNone(path)
            self.assertEqual(catalog["pc"], target)
            self.assertEqual([{k: row[k] for k in keys} for row in catalog["guards"]], guards)

    def test_every_three_branch_destination_tuple(self):
        # Fallthrough reaches all PCs. Zero can skip, loop or merge with fallthrough.
        span = c.Span(0, 0)
        for targets in product((0, 2, 4, 6), repeat=3):
            code = []
            for dest in targets:
                code.extend((c.Instruction("PUSH", 0, span), c.Instruction("JZ", dest, span)))
            code.append(c.Instruction("HALT", None, span))
            with self.subTest(targets=targets):
                self.check_program(c.Program("", tuple(code), ()))

    def test_two_halts_and_two_closed_components(self):
        # Choosing a closed component cannot witness a visit on a finite exit.
        self.check_program(c.assemble(
            "PUSH 1\nJZ right\nPUSH 1\nJZ closed\nHALT\n"
            "closed:\nJUMP next\nnext:\nJUMP closed\n"
            "right:\nPUSH 0\nJZ spin\nHALT\n"
            "spin:\nPUSH 1\nJZ spin\nJUMP spin"))
        # Either outcome can lead to a dead end while the other has two exits.
        self.check_program(c.assemble(
            "PUSH 1\nJZ left\nPUSH 1\nJZ dead\nJUMP choice\n"
            "left:\nPUSH 0\nJZ choice\ndead:\nJUMP dead\n"
            "choice:\nPUSH 1\nJZ high\nHALT\nhigh:\nHALT"))
        self.check_program(c.assemble("HALT"))


if __name__ == "__main__":
    unittest.main()
