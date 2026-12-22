"""Validate bytecode before execution and expose the proof to the debugger."""

import re
from collections import deque
from dataclasses import dataclass
from typing import NoReturn

from .worklist import VerificationLog
from .model import (
    KEYWORDS, MAX_CODE, MAX_DEPTH, MAX_INT, MAX_SLOTS, MAX_SOURCE, MAX_STACK, MIN_INT,
    ChalkError, Frame, Instruction, Program, SourceMap, Span,
)

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_BAD_LABEL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")


@dataclass(frozen=True, slots=True)
class Verification:
    """All per-PC facts describe the state *before* that instruction runs.

    Bit i of initialized[pc] means slot i is set along every path to pc.
    Conditional successors list fallthrough first and omit duplicate edges.
    """

    heights: tuple[int, ...]
    max_stack: int
    initialized: tuple[int, ...]
    successors: tuple[tuple[int, ...], ...]


# Stack effects use (consumed, produced), not just the difference. For
# instance, NEG leaves the height unchanged but still needs one operand.
_EFFECTS = {
    "INPUT": (0, 0), "SITE": (0, 0),
    "PUSH": (0, 1), "LOAD": (0, 1), "STORE": (1, 0), "CLEAR": (0, 0),
    "JUMP": (0, 0), "JZ": (1, 0), "MARK": (0, 0), "HALT": (0, 0),
    "PRINT": (1, 0), "ASSERT": (1, 0),
    "NEG": (1, 1), "NOT": (1, 1), "BOOL": (1, 1),
    "ADD": (2, 1), "SUB": (2, 1), "MUL": (2, 1), "DIV": (2, 1),
    "MOD": (2, 1), "EQ": (2, 1), "NE": (2, 1), "LT": (2, 1),
    "LE": (2, 1), "GT": (2, 1), "GE": (2, 1),
}


OPCODES = frozenset(_EFFECTS)


def stack_effect(op: str) -> tuple[int, int]:
    """Operand counts shared with the reversible execution log."""
    return _EFFECTS[op]


@dataclass(frozen=True, slots=True)
class ProofPath:
    """One route through the static graph. Facts apply on entry to each PC."""
    pcs: tuple[int, ...]
    heights: tuple[int, ...]
    ops: tuple[str, ...]
    lines: tuple[int, ...]
    initialized: tuple[bool, ...] | None = None

    def report(self) -> dict:
        return {"pcs": list(self.pcs), "heights": list(self.heights), "ops": list(self.ops),
                "lines": list(self.lines),
                "initialized": None if self.initialized is None else list(self.initialized)}


class VerificationError(ChalkError):
    """A failed stack or slot invariant, with static routes witnessing the failure."""

    def __init__(self, message: str, span: Span, kind: str, pc: int,
                 paths: tuple[ProofPath, ...], slot: int | None):
        super().__init__("verify", f"pc {pc}: {message}", span)
        self.kind, self.pc, self.paths, self.slot = kind, pc, paths, slot

    def evidence(self) -> dict:
        return {"kind": self.kind, "pc": self.pc, "slot": self.slot,
                "paths": [path.report() for path in self.paths]}

    def render(self, source: str | SourceMap = "", name: str = "<input>") -> str:
        lines = [super().render(source, name)]
        for number, path in enumerate(self.paths, 1):
            notes = f"height {path.heights[-1]}"
            if self.slot is not None:
                notes += f", slot {self.slot} unset"
                for i in range(len(path.pcs) - 2, -1, -1):
                    if path.initialized[i] and not path.initialized[i + 1]:
                        notes += f" after CLEAR at pc {path.pcs[i]}"
                        break
            route = list(map(str, path.pcs)) if len(path.pcs) <= 12 else [
                *map(str, path.pcs[:3]), "...", *map(str, path.pcs[-8:])]
            lines.append(f"  static path {number}  {notes}")
            lines.append("    PCs  " + " -> ".join(route))
        return "\n".join(lines)


def _path(program: Program, edges: tuple[tuple[int, ...], ...], heights: list[int],
          mapping: SourceMap, end: int, slot: int | None = None,
          conflict: tuple[int, int] | None = None) -> ProofPath:
    # Only a rejected program pays for this search. A PC may need two visits
    # when a backedge changes the failing slot from initialized to unset.
    parent = [-1] * (2 * len(heights))
    parent[0] = 0
    queue = deque([0])
    while queue:
        state = queue.popleft()
        pc, initialized = divmod(state, 2)
        if pc == end and not initialized:
            break
        inst = program.code[pc]
        pop, push = stack_effect(inst.op)
        outgoing = heights[pc] - pop + push
        if heights[pc] < pop or outgoing > MAX_STACK:
            continue
        if inst.op in ("MARK", "HALT") and heights[pc] != 0:
            continue
        if slot is not None and inst.arg == slot:
            if inst.op in ("STORE", "INPUT"):
                initialized = 1
            elif inst.op == "CLEAR":
                initialized = 0
        for target in edges[pc]:
            candidate = 2 * target + initialized
            if heights[target] == outgoing and parent[candidate] == -1:
                parent[candidate] = state
                queue.append(candidate)
    else:
        raise AssertionError("missing route to discovered verifier state")

    states = [state]
    while states[-1] != 0:
        states.append(parent[states[-1]])
    states.reverse()
    pcs = tuple(s // 2 for s in states)
    depth = tuple(heights[pc] for pc in pcs)
    if conflict is not None:
        # All earlier edges agree. Retain the final *disagreeing* height.
        target, actual = conflict
        pcs += (target,)
        depth += (actual,)
    flags = tuple(bool(s & 1) for s in states) if slot is not None else None
    return ProofPath(pcs, depth, tuple(program.code[pc].op for pc in pcs),
                     tuple(mapping.location(program.code[pc].span.start)[0] for pc in pcs), flags)


def _fail_flow(program: Program, successors: tuple[tuple[int, ...], ...], heights: list[int],
               kind: str, message: str, pc: int, *, slot: int | None = None,
               other: tuple[int, int] | None = None) -> NoReturn:
    mapping = SourceMap(program.source)
    paths = (_path(program, successors, heights, mapping, pc, slot),)
    if other is not None:
        predecessor, incoming = other
        paths += (_path(program, successors, heights, mapping, predecessor,
                        conflict=(pc, incoming)),)
    error = VerificationError(message, program.code[pc].span, kind, pc, paths, slot)
    error.source_map = mapping
    raise error


def _reject(message: str, pc: int | None = None, span: Span = Span(0, 0)) -> NoReturn:
    prefix = "" if pc is None else f"pc {pc}: "
    raise ChalkError("verify", prefix + message, span)


def _check_program(program: Program) -> None:
    # Dataclass annotations alone do not enforce types for embedded callers.
    if type(program) is not Program:
        _reject("expected a Program")
    if type(program.source) is not str or len(program.source) > MAX_SOURCE:
        _reject(f"source must be a string of at most {MAX_SOURCE} characters")
    if _SURROGATE.search(program.source):
        _reject("source contains a Unicode surrogate")
    if (
        type(program.name) is not str
        or len(program.name) > 1024
        or _BAD_LABEL.search(program.name)
    ):
        _reject("invalid program name")
    if type(program.slots) is not tuple or len(program.slots) > MAX_SLOTS:
        _reject(f"expected a tuple of at most {MAX_SLOTS} slot names")
    for index, name in enumerate(program.slots):
        if type(name) is not str or not _IDENTIFIER.fullmatch(name) or name in KEYWORDS:
            _reject(f"invalid identifier for slot {index}")
    if type(program.code) is not tuple or not 1 <= len(program.code) <= MAX_CODE:
        _reject(f"expected a tuple of 1 to {MAX_CODE} instructions")


def _edges(program: Program, pc: int, inst: Instruction) -> tuple[int, ...]:
    """Check structure and compute successors, even for unreachable code."""
    if type(inst) is not Instruction:
        _reject("expected an Instruction", pc)
    op, arg, span = inst.op, inst.arg, inst.span
    if (
        type(span) is not Span
        or type(span.start) is not int
        or type(span.end) is not int
        or not 0 <= span.start <= span.end <= len(program.source)
    ):
        _reject("invalid source span", pc)
    if type(op) is not str or op not in _EFFECTS:
        _reject("unknown opcode", pc, span)

    size = len(program.code)
    if op == "PUSH":
        if type(arg) is not int or not MIN_INT <= arg <= MAX_INT:
            _reject("PUSH requires a signed 64-bit integer", pc, span)
    elif op in ("LOAD", "STORE", "CLEAR", "INPUT"):
        if type(arg) is not int or not 0 <= arg < len(program.slots):
            _reject(f"{op} requires a valid slot index", pc, span)
    elif op in ("JUMP", "JZ"):
        if type(arg) is not int or not 0 <= arg < size:
            _reject(f"{op} requires a valid jump target", pc, span)
        if op == "JUMP":
            return (arg,)
        if arg != pc + 1 and pc + 1 < size:
            return (pc + 1, arg)
    elif arg is not None:
        _reject(f"{op} takes no operand", pc, span)

    if op == "HALT":
        return ()
    if pc + 1 == size:
        _reject("control flow falls off the end", pc, span)
    return (pc + 1,)


def _validate_frames(program: Program, proof: Verification) -> None:
    """Validate optional inlining ranges. They never direct VM execution.

    A SITE begins a range. Every edge crosses exactly those boundaries
    implied by its source and destination. Inside each range the caller's
    stack prefix must survive and every successful exit adds one result.
    """
    frames, code = program.frames, program.code
    if type(frames) is not tuple or len(frames) > len(code):
        _reject("invalid frame table")
    if not frames:
        return  # Older bytecode and hand-written assembly can have bare SITE.
    parents = []
    owner = [-1] * len(code)
    active: list[int] = []
    for pc, ins in enumerate(code):
        while active and frames[active[-1]].end == pc:
            active.pop()
        if ins.op == "SITE":
            index = len(parents)
            if index >= len(frames):
                _reject("missing function frame", pc, ins.span)
            frame = frames[index]
            if (type(frame) is not Frame or type(frame.site) is not int or frame.site != pc
                    or type(frame.end) is not int or not pc + 1 < frame.end < len(code)):
                _reject("invalid function range", pc, ins.span)
            call = frame.call
            if (type(call) is not Span or type(call.start) is not int or type(call.end) is not int
                    or not 0 <= call.start < call.end <= len(program.source)
                    or call.end - call.start > 64
                    or not _IDENTIFIER.fullmatch(program.source[call.start:call.end])
                    or program.source[call.start:call.end] in KEYWORDS):
                _reject("invalid function name span", pc, ins.span)
            if len(active) >= MAX_DEPTH or active and frame.end > frames[active[-1]].end:
                _reject("crossing or too deeply nested function ranges", pc, ins.span)
            if proof.heights[frame.end] != proof.heights[pc] + 1:
                _reject("function must leave exactly one result", pc, ins.span)
            parents.append(active[-1] if active else -1)
            active.append(index)
        if active:
            owner[pc] = active[-1]
            site = frames[active[-1]].site
            consumed, _ = stack_effect(ins.op)
            if ins.op in ("HALT", "MARK", "INPUT", "PRINT", "ASSERT"):
                _reject("statement operation inside an expression frame", pc, ins.span)
            if proof.heights[pc] - consumed < proof.heights[site]:
                _reject("function would consume a caller operand", pc, ins.span)
    if len(parents) != len(frames):
        _reject("frame table contains extra entries")

    for pc, successors in enumerate(proof.successors):
        for target in successors:
            current = owner[pc]
            if current >= 0 and not pc < target <= frames[current].end:
                _reject("control flow leaves or repeats a function body", pc, code[pc].span)
            # Several nested tail expressions can finish at the same PC.
            while current >= 0 and target == frames[current].end:
                current = parents[current]
            expected = owner[target]
            if code[target].op == "SITE":
                expected = parents[expected]
            if current != expected:
                _reject("control flow crosses a function boundary", pc, code[pc].span)


def verify(program: Program, *, log: VerificationLog | None = None) -> Verification:
    """Prove reachability, consistent stack heights and safe slot reads.

    Each PC is discovered with one incoming state. Additional paths must
    agree on height and can only remove initialized bits. A backedge can
    therefore force a revisit, but each PC loses at most len(slots) bits.
    """
    if log is not None:
        if type(log) is not VerificationLog:
            raise TypeError("log must be a VerificationLog or None")
        log._reset()
    _check_program(program)
    try:
        proof = _verify_code(program, log)
        if log is not None:
            log._accepted = True
        return proof
    except ChalkError as error:
        # Decode can fail before returning the Program to its caller. Keep the
        # validated source for any diagnostic with an instruction location.
        if error.source_map is None and error.span != Span(0, 0):
            error.source_map = SourceMap(program.source)
        raise


def _verify_code(program: Program, log: VerificationLog | None) -> Verification:
    code = program.code
    successors = tuple(_edges(program, pc, inst) for pc, inst in enumerate(code))
    declared = set()
    for pc, inst in enumerate(code):
        if inst.op == "INPUT":
            name = program.slots[inst.arg]
            if name in declared:
                _reject(f"duplicate input '{name}'", pc, inst.span)
            declared.add(name)
    if not any(inst.op == "HALT" for inst in code):
        _reject("program has no HALT")

    heights = [-1] * len(code)
    heights[0] = 0
    initialized = [0] * len(code)
    pending = deque([0])
    queued = bytearray(len(code))
    queued[0] = 1

    while pending:
        pc = pending.popleft()
        queued[pc] = 0
        inst = code[pc]
        op, arg = inst.op, inst.arg
        height, mask = heights[pc], initialized[pc]
        if log is not None:
            log._visit(pc, inst, height, mask, pending)
        consumed, produced = stack_effect(op)
        if height < consumed:
            _fail_flow(program, successors, heights, "underflow", f"stack underflow at {op}", pc)
        if op in ("MARK", "HALT") and height:
            _fail_flow(program, successors, heights, "nonempty",
                       f"{op} requires an empty stack", pc)
        outgoing = height - consumed + produced
        if outgoing > MAX_STACK:
            _fail_flow(program, successors, heights, "overflow",
                       f"operand stack exceeds {MAX_STACK} entries", pc)

        if op in ("LOAD", "STORE", "CLEAR", "INPUT"):
            assert arg is not None  # checked by _edges
            bit = 1 << arg
            if op in ("STORE", "INPUT"):
                mask |= bit
            elif op == "CLEAR":
                mask &= ~bit
            elif not mask & bit:
                _fail_flow(program, successors, heights, "uninitialized",
                           f"LOAD of possibly uninitialized slot {arg}", pc, slot=arg)

        if log is not None:
            log._transfer(outgoing, mask)
        for target in successors[pc]:
            previous = heights[target]
            prior = initialized[target]
            if previous == -1:
                heights[target] = outgoing
                initialized[target] = mask
            elif previous != outgoing:
                if log is not None:
                    log._edge(target, "conflict", False, previous, prior, None)
                _fail_flow(
                    program, successors, heights, "merge",
                    f"inconsistent stack height at merge (got {previous} and {outgoing})",
                    target, other=(pc, outgoing),
                )
            else:
                common = prior & mask
                if common == prior:
                    if log is not None:
                        log._edge(target, "stable", False, previous, prior, prior)
                    continue
                initialized[target] = common
            if log is not None:
                action = "new" if previous == -1 else "narrow"
                log._edge(target, action, not queued[target], previous, prior, initialized[target])
            if not queued[target]:
                pending.append(target)
                queued[target] = 1

    if -1 in heights:
        pc = heights.index(-1)
        _reject("unreachable instruction", pc, code[pc].span)
    proof = Verification(tuple(heights), max(heights), tuple(initialized), successors)
    _validate_frames(program, proof)
    return proof
