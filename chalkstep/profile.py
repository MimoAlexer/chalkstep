"""Bounded statement and branch coverage from committed virtual instructions."""
from __future__ import annotations

from collections import Counter

from .model import DEFAULT_LIMIT, STOP_OPS, Program, Result, SourceMap, display
from .verify import verify
from .vm import Machine


class Profile:
    """Aggregate complete runs and committed prefixes of faulting runs."""

    def __init__(self, program: Program):
        self._proof = verify(program)
        self._program = program
        self._source = SourceMap(program.source)
        self._hits = [0] * len(program.code)
        self._zero = [0] * len(program.code)
        self._peak = self._runs = self._completed = 0

    @property
    def program(self) -> Program:
        return self._program

    def _events(self, machine: Machine):
        return machine.trace()

    def measure(self, machine: Machine) -> Result:
        """Take an untouched machine through one run, counting every committed step."""
        if machine.program is not self.program:
            raise ValueError("profile requires the same compiled program")
        if machine.spent:
            raise ValueError("profile requires a fresh or restarted machine")
        self._runs += 1
        for event in self._events(machine):
            self._hits[event.pc] += 1
            self._peak = max(self._peak, len(event.after))
            if event.op == "JZ" and event.before[-1] == 0:
                # An empty branch can have the same destination on both edges.
                self._zero[event.pc] += 1
        self._completed += 1
        return machine.run()

    def run(self, *, inputs: dict[str, int] | None = None, limit: int = DEFAULT_LIMIT,
            output_limit: int | None = None) -> Result:
        return self.measure(Machine(self.program, inputs=inputs, limit=limit, output_limit=output_limit))

    def report(self) -> dict:
        """Return a detached, JSON-compatible report in source/PC order."""
        statements, branches = [], []
        ops = Counter()
        slots = [{"index": i, "name": name, "reads": 0, "writes": 0, "clears": 0}
                 for i, name in enumerate(self.program.slots)]
        for pc, ins in enumerate(self.program.code):
            count = self._hits[pc]
            ops[ins.op] += count
            if ins.op == "LOAD":
                slots[ins.arg]["reads"] += count
            elif ins.op in ("INPUT", "STORE"):
                slots[ins.arg]["writes"] += count
            elif ins.op == "CLEAR":
                slots[ins.arg]["clears"] += count
            if ins.op not in STOP_OPS and ins.op != "JZ":
                continue
            line, column = self._source.location(ins.span.start)
            site = {"pc": pc, "line": line, "column": column,
                    "start": ins.span.start, "end": ins.span.end, "hits": count}
            if ins.op in STOP_OPS:
                statements.append(site)
            else:
                branches.append(site | {"zero": self._zero[pc], "nonzero": count - self._zero[pc],
                                        "target": ins.arg, "fallthrough": pc + 1})
        covered = sum(site["hits"] > 0 for site in statements)
        outcomes = sum(int(b["zero"] > 0) + int(b["nonzero"] > 0) for b in branches)
        summary = {
            "runs": self._runs, "completed": self._completed,
            "steps": sum(self._hits), "peak_stack": self._peak,
            "stack_bound": self._proof.max_stack,
            "statements_covered": covered, "statements_total": len(statements),
            "outcomes_covered": outcomes, "outcomes_total": 2 * len(branches),
            "complete": bool(self._runs and covered == len(statements)
                             and outcomes == 2 * len(branches)),
        }
        return {"summary": summary, "statements": statements, "branches": branches,
                "opcodes": dict(sorted(ops.items())), "slots": slots,
                "pc_hits": list(self._hits)}

    def render(self) -> str:
        report = self.report()
        s = report["summary"]
        lines = [
            f"Runs completed  {s['completed']}/{s['runs']}    Instructions  {s['steps']}"
            f"    Peak stack  {s['peak_stack']}/{s['stack_bound']}",
            f"Statements  {s['statements_covered']}/{s['statements_total']}"
            f"    Branch outcomes  {s['outcomes_covered']}/{s['outcomes_total']}",
            "", "   pc  source        hits   statement",
        ]
        for site in report["statements"]:
            position = f"{site['line']}:{site['column']}"
            fragment = self.program.source[site["start"]:min(site["end"], site["start"] + 88)]
            mark = " " if site["hits"] else "!"
            lines.append(f"{site['pc']:5}  {position:10} {site['hits']:6} {mark} {display(fragment)}")
        if report["branches"]:
            lines.extend(["", "   pc  source        zero  nonzero   test"])
            for b in report["branches"]:
                position = f"{b['line']}:{b['column']}"
                token = self.program.source[b["start"]:min(b["end"], b["start"] + 32)]
                mark = " " if b["zero"] and b["nonzero"] else "!"
                lines.append(f"{b['pc']:5}  {position:10} {b['zero']:6}  {b['nonzero']:7}"
                             f" {mark} {display(token)}")
        lines.extend(["", "! marks a missed statement or an unobserved branch outcome."])
        return "\n".join(lines)
