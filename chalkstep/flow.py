"""Explain the verifier's control flow and the possible origins of values."""
from __future__ import annotations

from dataclasses import dataclass

from .guards import guard_report, observed_routes
from .model import Program, SourceMap, display
from .verify import stack_effect, verify
from .vm import Machine


@dataclass(frozen=True, slots=True)
class Edge:
    kind: str
    target: int


@dataclass(frozen=True, slots=True)
class Block:
    """A maximal straight-line range of PCs. End is exclusive."""
    start: int
    end: int
    successors: tuple[Edge, ...]


def _blocks(program: Program) -> tuple[Block, ...]:
    code = program.code
    leaders = {0, len(code)}
    for pc, ins in enumerate(code):
        if ins.op in ("JZ", "JUMP", "HALT"):
            leaders.add(pc + 1)
        if ins.op in ("JZ", "JUMP"):
            leaders.add(ins.arg)
    boundaries = sorted(leaders)
    result = []
    for start, end in zip(boundaries, boundaries[1:]):
        last = code[end - 1]
        if last.op == "JZ":
            edges = (Edge("nonzero", end), Edge("zero", last.arg))
        elif last.op == "JUMP":
            edges = (Edge("jump", last.arg),)
        elif last.op == "HALT":
            edges = ()
        else:
            edges = (Edge("next", end),)
        result.append(Block(start, end, edges))
    return tuple(result)


def _cycles(blocks: tuple[Block, ...], parents: dict[int, list[int]]) -> tuple[tuple[int, ...], ...]:
    """Kosaraju's two graph traversals, using explicit stacks for long programs."""
    edges = {block.start: block.successors for block in blocks}
    visited = set()
    order = []
    stack = [0]
    while stack:
        pc = stack.pop()
        if pc < 0:
            order.append(~pc)
        elif pc not in visited:
            visited.add(pc)
            stack.append(~pc)  # Postorder visit.
            stack.extend(e.target for e in edges[pc])

    assigned = set()
    cycles = []
    for root in reversed(order):
        if root in assigned:
            continue
        group = []
        stack = [root]
        while stack:
            pc = stack.pop()
            if pc in assigned:
                continue
            assigned.add(pc)
            group.append(pc)
            stack.extend(parents[pc])
        if len(group) > 1 or root in parents[root]:
            cycles.append(tuple(sorted(group)))
    return tuple(sorted(cycles))


class FlowGraph:
    """Static facts about a verified Program. No guest instructions execute."""

    def __init__(self, program: Program):
        self.proof = verify(program)
        self.program = program
        self.source_map = SourceMap(program.source)
        self.blocks = _blocks(program)
        parents = {b.start: [] for b in self.blocks}
        owners = []
        for block in self.blocks:
            owners.extend([block.start] * (block.end - block.start))
            for edge in block.successors:
                parents[edge.target].append(block.start)
        self._owners = tuple(owners)
        self.cycles = _cycles(self.blocks, parents)
        self._cyclic = frozenset(pc for group in self.cycles for pc in group)
        incoming = [[] for _ in program.code]
        for pc, targets in enumerate(self.proof.successors):
            for target in targets:
                incoming[target].append(pc)
        self.predecessors = tuple(tuple(row) for row in incoming)

    def _origins(self, pc: int, *, depth: int | None = None,
                 slot: int | None = None) -> list[int]:
        """Walk backward until the first definition on each possible path."""
        seen = set()
        found = []
        todo = list(self.predecessors[pc])
        while todo:
            before = todo.pop()
            if before in seen:
                continue
            seen.add(before)
            ins = self.program.code[before]
            if depth is not None:
                # Stack indices count from the bottom. Both incoming paths to a
                # PC have the same height, so this index is path-independent.
                consumed, _ = stack_effect(ins.op)
                unchanged = self.proof.heights[before] - consumed
                if depth >= unchanged:
                    found.append(before)
                    continue
            elif ins.arg == slot and ins.op in ("INPUT", "STORE", "CLEAR"):
                # A reaching CLEAR without another write would fail verification.
                if ins.op != "CLEAR":
                    found.append(before)
                continue
            todo.extend(self.predecessors[before])
        return sorted(found)

    def guards(self, pc: int, *, branch: int | None = None) -> dict:
        """Find direct control dependencies on paths that end at a HALT."""
        return guard_report(self.program, self.predecessors, self.source_map, pc, branch)

    def routes(self, machine: Machine, pc: int, *, count: int = 10) -> dict:
        """Relate direct guards to actual visits on the current retained timeline."""
        if type(machine) is not Machine or machine.program is not self.program:
            raise ValueError("use a machine for this same compiled program")
        if type(count) is not int or not 1 <= count <= 64:
            raise ValueError("route count must be an integer from 1 to 64")
        return observed_routes(machine, self.guards(pc), count)

    def explain(self, pc: int) -> dict:
        if type(pc) is not int or not 0 <= pc < len(self.program.code):
            raise ValueError(f"PC must be in 0..{len(self.program.code) - 1}")
        ins = self.program.code[pc]
        height = self.proof.heights[pc]
        consumed, produced = stack_effect(ins.op)
        mask = self.proof.initialized[pc]
        line, column = self.source_map.location(ins.span.start)
        return {
            "pc": pc, "op": ins.op, "arg": ins.arg, "block": self._owners[pc],
            "line": line, "column": column, "start": ins.span.start, "end": ins.span.end,
            "before": height, "consumed": consumed, "produced": produced,
            "after": height - consumed + produced,
            "predecessors": list(self.predecessors[pc]),
            "successors": list(self.proof.successors[pc]),
            "initialized": [i for i in range(len(self.program.slots)) if mask & (1 << i)],
            "operands": [self._origins(pc, depth=k) for k in range(height - consumed, height)],
            "writers": self._origins(pc, slot=ins.arg) if ins.op == "LOAD" else [],
        }

    def _site(self, pc: int) -> str:
        ins = self.program.code[pc]
        line, col = self.source_map.location(ins.span.start)
        arg = "" if ins.arg is None else f" {ins.arg}"
        return f"{pc} {ins.op}{arg} at {line}:{col}"

    def describe(self, pc: int) -> str:
        fact = self.explain(pc)
        text = self.program.source[fact["start"]:min(fact["end"], fact["start"] + 100)]
        variables = [f"{i}={self.program.slots[i]}" for i in fact["initialized"]]
        lines = [
            f"PC {self._site(pc)}    block B{fact['block']}",
            f"  {display(text)}",
            f"Stack {fact['before']} -> {fact['after']}    "
            f"consumes {fact['consumed']}, produces {fact['produced']}",
            "Definitely bound  " + (", ".join(variables) or "none"),
            f"Incoming PCs  {fact['predecessors']}    Outgoing PCs  {fact['successors']}",
        ]
        for index, sources in enumerate(fact["operands"], 1):
            lines.append(f"Operand {index} can come from")
            lines.extend(f"  PC {self._site(origin)}" for origin in sources)
        if fact["writers"]:
            lines.append(f"Slot {fact['arg']} can be set by")
            lines.extend(f"  PC {self._site(origin)}" for origin in fact["writers"])
        return "\n".join(lines)

    def report(self) -> dict:
        rows = []
        for block in self.blocks:
            pc = block.end - 1
            consumed, produced = stack_effect(self.program.code[pc].op)
            rows.append({
                "start": block.start, "end": block.end,
                "entry_height": self.proof.heights[block.start],
                "exit_height": self.proof.heights[pc] - consumed + produced,
                "terminator": self.program.code[pc].op,
                "edges": [{"kind": e.kind, "target": e.target} for e in block.successors],
                "cyclic": block.start in self._cyclic,
            })
        return {"blocks": rows, "cycles": [list(group) for group in self.cycles]}

    def render(self) -> str:
        lines = ["block   PCs inclusive    stack    last op   successors"]
        for b in self.report()["blocks"]:
            label = f"B{b['start']}"
            pcs = f"{b['start']}..{b['end'] - 1}"
            heights = f"{b['entry_height']}->{b['exit_height']}"
            targets = ", ".join(f"{e['kind']} B{e['target']}" for e in b["edges"])
            lines.append(f"{label:8}{pcs:17}{heights:9}{b['terminator']:10}{targets or '-'}")
        for group in self.cycles:
            lines.append("Cycle group  " + ", ".join(f"B{pc}" for pc in group))
        return "\n".join(lines)

    def dot(self) -> str:
        """Generate Graphviz source using only verified opcodes and integers."""
        lines = ["digraph Chalkstep {", "  node [shape=box];"]
        for block in self.blocks:
            start = block.start
            labels = [f"B{start}  entry height {self.proof.heights[start]}"]
            for pc in range(start, block.end):
                ins = self.program.code[pc]
                arg = "" if ins.arg is None else f" {ins.arg}"
                labels.append(f"{pc}  {ins.op}{arg}")
            body = "\\l".join(labels) + "\\l"
            lines.append(f'  B{start} [label="{body}"];')
            for edge in block.successors:
                lines.append(f'  B{start} -> B{edge.target} [label="{edge.kind}"];')
        lines.append("}")
        return "\n".join(lines)
