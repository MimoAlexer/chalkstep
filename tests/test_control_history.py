"""Host-side program pages, provenance and reversed stops over JSON Lines."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import chalkstep as c
from tests.test_control import commands, exchange

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "examples/gcd.chalk").read_text(encoding="utf-8")
SESSION = (ROOT / "examples/control_history.jsonl").read_bytes()


class HistoryProtocolTests(unittest.TestCase):
    def test_demo_reconstructs_dependency_and_backedge(self):
        rows = exchange(SOURCE, SESSION)
        self.assertEqual([r["seq"] for r in rows], list(range(1, 11)))
        origin = rows[1]["explanation"]
        self.assertEqual((origin["root"], origin["value"], len(origin["nodes"])), (73, 21, 22))
        self.assertTrue(origin["complete"])
        self.assertEqual(origin["nodes"][-1]["op"], "PRINT")
        self.assertTrue(all(node["step"] <= 73 for node in origin["nodes"]))
        self.assertEqual([(d["step"], d["next_pc"]) for d in rows[2]["decisions"]],
                         [(11, 11), (29, 11), (47, 11), (65, 24)])
        self.assertEqual(rows[3]["explanation"]["nodes"][-1]["op"], "JZ")
        self.assertEqual(rows[3]["explanation"]["value"], 0)
        self.assertEqual(rows[5]["reason"], "breakpoint")
        state = rows[6]["state"]
        self.assertEqual((state["steps"], state["spent"], state["pc"]), (47, 74, 11))
        self.assertEqual(state["variables"], {"a":147, "b":21})
        self.assertFalse(state["halted"])
        self.assertEqual(state["output_count"], 0)
        self.assertEqual([i["op"] for i in rows[7]["instructions"]],
                         ["MARK", "LOAD", "LOAD", "MOD", "STORE"])
        self.assertEqual(rows[8]["text"], SOURCE.splitlines()[0])

    def test_unicode_and_machine_proof_pages(self):
        source = "// 🙂\x1bλ\r\nlet x = 7;\nprint x;"
        program = c.compile_source(source)
        proof = c.verify(program)
        requests = [{"op":"source", "start":k, "count":3} for k in range(0, len(source), 3)]
        rows = exchange(c.unpack(c.pack(program)), commands(*requests,
            {"op":"source", "start":len(source)}, {"op":"code","start":0,"count":64},
            {"op":"code","start":len(program.code)}, "state"))
        self.assertEqual("".join(r["text"] for r in rows[:-4]), source)
        self.assertEqual(rows[-4]["text"], "")
        self.assertEqual(rows[-2]["instructions"], [])
        self.assertEqual(rows[-1]["state"]["program"]["characters"], len(source))
        self.assertTrue(all(r["state"]["spent"] == 0 for r in rows))
        for pc, inst in enumerate(rows[-3]["instructions"]):
            self.assertEqual(inst["pc"], pc)
            self.assertEqual(inst["height"], proof.heights[pc])
            self.assertEqual(inst["successors"], list(proof.successors[pc]))
            self.assertEqual(inst["initialized"], [0] if pc > 2 else [])

    def test_stack_name_slot_and_truncation(self):
        rows = exchange("let n=7; print n+2;", commands(
            {"op":"break","pc":6}, "continue", {"op":"why","slot":0},
            {"op":"why","name":"n"}, {"op":"why","stack":0},
            {"op":"why","stack":1,"max_nodes":1}, "continue", {"op":"why","output":1,"max_nodes":2}))
        self.assertEqual(rows[2]["explanation"], rows[3]["explanation"])
        self.assertEqual(rows[4]["explanation"]["value"], 7)
        self.assertEqual(rows[5]["explanation"]["value"], 2)
        self.assertEqual(rows[-1]["explanation"]["truncated_by"], "max_nodes")
        expired = exchange("print 1;", commands("continue", {"op":"why","output":1}), history=1)
        self.assertEqual(expired[-1]["explanation"]["truncated_by"], "history")

    def test_reverse_after_fault_and_failed_search(self):
        rows = exchange("let a=2;\na=a+4;\nassert 0;", commands(
            "continue", "reverse", "state", {"op":"watch","name":"a"}, "reverse", "state"),
            status=1)
        self.assertEqual(rows[0]["reason"], "fault")
        self.assertTrue(rows[2]["state"]["faulted"])
        self.assertEqual(rows[4]["reason"], "watchpoint")
        self.assertEqual((rows[4]["change"]["old"],rows[4]["change"]["new"]), (2,6))
        self.assertIsNone(rows[5]["state"]["fault"])
        self.assertEqual(rows[5]["state"]["spent"], rows[0]["state"]["spent"])

    def test_limits_and_strict_selectors(self):
        bad = [
            {"op":"code","count":65}, {"op":"source","count":4097},
            {"op":"code","start":999}, {"op":"source","start":999},
            {"op":"why"}, {"op":"why","slot":0,"name":"x"}, {"op":"why","stack":True},
            {"op":"why","output":0}, {"op":"why","branch":0}, {"op":"why","slot":-1},
            {"op":"why","name":"x","max_nodes":129}, {"op":"decisions","count":65},
            {"op":"reverse","step":1}, {"op":"code","path":"outside"},
        ]
        rows = exchange(SOURCE, commands(*bad, "state"), status=1)
        self.assertTrue(all(not r["ok"] for r in rows[:-1]))
        self.assertEqual(rows[-1]["state"]["spent"], 0)
        with patch("chalkstep.control.MAX_INSPECTION", 4):
            rows = exchange("print 9;", commands("continue", "decisions", "reverse", "back"), status=1)
        self.assertEqual(rows[1]["state"]["inspection_left"], 0)
        self.assertEqual(rows[2]["reason"], "request-error")
        self.assertTrue(rows[2]["state"]["halted"])
        self.assertFalse(rows[3]["state"]["halted"])

    def test_cli_history_exchange(self):
        child = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "control",
                                "examples/gcd.chalk"], cwd=ROOT, input=SESSION,
                               capture_output=True, timeout=30)
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(child.stderr, b"")
        expected = exchange(c.compile_source(SOURCE, "examples/gcd.chalk"), SESSION)
        self.assertEqual([json.loads(row) for row in child.stdout.splitlines()], expected)
