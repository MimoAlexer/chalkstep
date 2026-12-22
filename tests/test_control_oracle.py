"""Interactive JSON Lines contract checked solely through the user-facing CLI."""

from contextlib import contextmanager
import json
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import tempfile
from threading import Thread
import unittest


ROOT = Path(__file__).resolve().parents[1]

X = 2**63 - 1
ASSEMBLY = """.slot x
INPUT 0
LOAD 0
PUSH 1
SUB
PRINT
LOAD 0
PRINT
HALT
"""


class ControlOracle(unittest.TestCase):
    @contextmanager
    def session(self, status=0):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "two prints.csa"
            path.write_text(ASSEMBLY, encoding="utf-8")
            cmd = [sys.executable, "-B", "-m", "chalkstep", "control", str(path),
                   "--asm", "--input", f"x={X}"]
            with subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8") as child:
                replies = Queue()

                def read_lines():
                    for line in child.stdout:
                        replies.put(line)
                    replies.put(None)

                reader = Thread(target=read_lines, daemon=True)
                reader.start()
                seq = 0

                def send(op, steps, spent=None, ok=True, **fields):
                    nonlocal seq
                    seq += 1
                    wire = json.dumps(dict(op=op, **fields)) + "\n"
                    if op == "quit":
                        wire += '{"op":"must-be-ignored"}\n'
                    child.stdin.write(wire)
                    child.stdin.flush()
                    # Wait before sending another request, keeping stdin open.
                    try:
                        raw = replies.get(timeout=10)
                    except Empty:
                        self.fail(f"Request {seq} ({op}) had no flushed reply")
                    self.assertIsNotNone(raw, op)
                    self.assertTrue(raw.endswith("\n"))
                    row = json.loads(raw)
                    self.assertEqual("chalkstep-control/1", row["protocol"])
                    self.assertEqual(seq, row["seq"])
                    self.assertIs(ok, row["ok"])
                    # PRINT commits at logical steps 5 and 7. HALT stays at PC 7.
                    count = int(steps >= 5) + int(steps >= 7)
                    expected = dict(pc=min(steps, 7), steps=steps,
                                    spent=steps if spent is None else spent,
                                    halted=steps == 8, history_size=steps,
                                    output_count=count, last_output=(None, X-1, X)[count])
                    for key, value in expected.items():
                        self.assertEqual(value, row["state"][key], (op, seq, key))
                    return row

                try:
                    yield send
                    child.stdin.close()
                    self.assertEqual(status, child.wait(timeout=10), child.stderr.read())
                    self.assertIsNone(replies.get(timeout=10), "extra stdout after final reply")
                finally:
                    if child.poll() is None:
                        child.kill()
                    child.wait(timeout=10)
                    reader.join(timeout=10)

    def test_preview_pause_print_halt_and_rewind(self):
        with self.session() as send:
            initial = send("state", 0)["state"]
            self.assertEqual(({}, []), (initial["variables"], initial["stack"]))
            send("watch", 0, name="x")
            send("break", 0, pc=4)
            self.assertEqual("watchpoint", send("continue", 1)["reason"])
            self.assertEqual("yield", send("continue", 3, quantum=2)["reason"])
            state = send("state", 3)["state"]
            self.assertEqual(({"x": X}, [X, 1]), (state["variables"], state["stack"]))
            sub = send("preview", 3)["event"]
            self.assertEqual(("SUB", [X, 1], [X-1]), (sub["op"], sub["before"], sub["after"]))
            self.assertEqual(sub, send("step", 4)["event"])
            self.assertEqual("breakpoint", send("continue", 4)["reason"])
            emit = send("preview", 4)["event"]
            fields = ("step", "pc", "op", "before", "after", "next_pc", "printed")
            self.assertEqual((5, 4, "PRINT", [X-1], [], 5, X-1), tuple(emit[k] for k in fields))
            # Resuming skips this exact breakpoint once, even after preview.
            self.assertEqual("yield", send("continue", 5, quantum=1)["reason"])
            self.assertEqual([sub, emit], send("history", 5, count=2)["events"])
            send("back", 4, 5)
            self.assertEqual([X-1], send("state", 4, 5)["state"]["stack"])
            send("delete", 4, 5, pc=4)
            self.assertEqual(emit, send("step", 5, 6)["event"])
            self.assertEqual("halt", send("continue", 8, 9)["reason"])
            self.assertIsNone(send("preview", 8, 9)["event"])
            self.assertIsNone(send("step", 8, 9)["event"])
            values = send("output", 8, 9, start=0, count=16)["values"]
            self.assertEqual([X-1, X], values)
            self.assertTrue(all(type(value) is int for value in values))
            tail = send("history", 8, 9, count=3)["events"]
            self.assertEqual(["LOAD", "PRINT", "HALT"], [event["op"] for event in tail])
            send("back", 7, 9)
            halt = send("preview", 7, 9)["event"]
            self.assertEqual((8, 7, "HALT", [], [], None, None), tuple(halt[k] for k in fields))
            self.assertEqual(tail[-1], halt)
            send("back", 6, 9)
            self.assertEqual([X], send("state", 6, 9)["state"]["stack"])
            self.assertEqual("halt", send("continue", 8, 11)["reason"])
            send("quit", 8, 11)

    def test_error_replies_preserve_state_and_eof_status(self):
        with self.session(status=1) as send:
            send("unknown-command", 0, ok=False)
            send("back", 0, ok=False)
            send("step", 1)
            self.assertEqual({"x": X}, send("state", 1)["state"]["variables"])
