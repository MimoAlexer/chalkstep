"""Source feedback from lexical scopes and backwards bytecode liveness."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from .compiler import _lower
from .model import ChalkError, Program, SourceMap, Span
from .optimize import simplify
from .syntax import (
    Binary, Block, Call, Conditional, Control, Expr, Input, Literal, Simple, Stmt, Token, Transfer, Unary,
    Variable, analyze,
)
from .verify import verify


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    message: str
    span: Span
    line: int
    column: int
    hint: str

    def render(self, source: str | SourceMap, name: str = "<input>") -> str:
        warning = ChalkError(f"warning [{self.code}]", self.message, self.span)
        return warning.render(source, name) + "\n  Hint  " + self.hint


def _live_after(program: Program, exports: int) -> list[int]:
    """May a value in this slot be read before the slot is replaced or cleared?"""
    proof = verify(program)
    count = len(program.code)
    predecessors = [[] for _ in range(count)]
    for pc, edges in enumerate(proof.successors):
        for dest in edges:
            predecessors[dest].append(pc)

    # A read creates a demand. A write satisfies it and prevents propagation
    # to an older value. Each successful return exposes the global bindings.
    before, after = [0] * count, [0] * count
    work = deque(reversed(range(count)))
    queued = bytearray([1]) * count
    while work:
        pc = work.popleft()
        queued[pc] = 0
        inst = program.code[pc]
        live = after[pc]
        if inst.op == "HALT":
            live = exports
        elif inst.op == "LOAD":
            live |= 1 << inst.arg
        elif inst.op in ("STORE", "INPUT", "CLEAR"):
            live &= ~(1 << inst.arg)
        added = live & ~before[pc]
        if added:
            before[pc] = live
            for prev in predecessors[pc]:
                if added & ~after[prev]:
                    after[prev] |= added
                    if not queued[prev]:
                        work.append(prev)
                        queued[prev] = 1
    return after


@dataclass(slots=True)
class _Loop:
    writes: set[int] = field(default_factory=set)
    can_break: bool = False


def lint(source: str, name: str = "<input>") -> tuple[Diagnostic, ...]:
    """Compile without running. Invalid programs raise the usual ChalkError."""
    tree = analyze(source)
    program = _lower(tree, source, name, None)
    mapping = SourceMap(source)
    warnings = []
    loops: list[_Loop] = []
    scopes: list[dict[str, Token]] = [{}]
    calls: set[str] = set()
    parameters: set[int] = set()

    def warn(code: str, span: Span, text: str, hint: str) -> None:
        line, column = mapping.location(span.start)
        warnings.append(Diagnostic(code, text, span, line, column, hint))

    def declare(token: Token) -> None:
        for scope in reversed(scopes[:-1]):
            if token.text in scope:
                line, col = mapping.location(scope[token.text].span.start)
                warn("shadowed-name", token.span,
                     f"'{token.text}' hides the declaration at {line}:{col}",
                     "Use a different local name or drop let to assign to the outer variable.")
                break
        scopes[-1][token.text] = token

    def expression(root: Expr) -> tuple[set[int], int | None]:
        # Reuse only proven-safe folds, so a skipped divide cannot trigger a
        # warning. Retain expressions which would fault at run time.
        reduced = simplify(root, [])
        reads = set()
        pending = [reduced]
        while pending:
            value = pending.pop()
            if isinstance(value, Binary):
                if (value.op.kind in ("/", "%") and isinstance(value.right, Literal)
                        and value.right.value == 0):
                    warn("zero-divisor", value.op.span, "divisor is always zero if evaluated",
                         "Check the right operand before using division or remainder.")
                pending.extend((value.right, value.left))
            elif isinstance(value, Conditional):
                pending.extend((value.no, value.yes, value.test))
            elif isinstance(value, Unary):
                pending.append(value.value)
            elif isinstance(value, Call):
                # Eager arguments can read variables in the surrounding guard.
                calls.add(value.name.text)
                pending.extend(value.arguments)
            elif isinstance(value, Variable):
                reads.add(tree.bindings[value.name.span.start])
        return reads, reduced.value if isinstance(reduced, Literal) else None

    def visit(stmt: Stmt) -> None:
        if isinstance(stmt, Block):
            scopes.append({})
            for child in stmt.statements:
                visit(child)
            scopes.pop()
        elif isinstance(stmt, Input):
            declare(stmt.name)
        elif isinstance(stmt, Transfer):
            if stmt.head.text == "break":
                loops[-1].can_break = True
        elif isinstance(stmt, Simple):
            _, constant = expression(stmt.value)
            if stmt.declaration:
                declare(stmt.name)
            elif stmt.head.kind == "id":
                for loop in loops:
                    loop.writes.add(tree.bindings[stmt.name.span.start])
            elif stmt.head.kind == "assert" and constant == 0:
                warn("false-assertion", stmt.head.span, "assertion always fails when reached",
                     "Inspect the comparison or use this as an intentional failing example.")
        elif isinstance(stmt, Control):
            reads, constant = expression(stmt.test)
            is_loop = stmt.head.kind == "while"
            if constant is not None and (not is_loop or constant == 0):
                outcome = "true" if constant else "false"
                warn("constant-guard", stmt.span, f"condition is always {outcome}",
                     "Check which branch can run and whether the condition uses your input.")
            if is_loop:
                loops.append(_Loop())
            visit(stmt.body)
            if stmt.alternate is not None:
                visit(stmt.alternate)
            if is_loop:
                loop = loops.pop()
                if constant != 0 and not loop.can_break and reads.isdisjoint(loop.writes):
                    warn("invariant-loop", stmt.span,
                         "once entered, this loop cannot exit normally",
                         "Update a variable in the guard or provide a reachable break.")

    for fn in tree.functions.values():
        reads, _ = expression(fn.body)
        for param in fn.params:
            slot = tree.bindings[param.span.start]
            parameters.add(slot)
            if slot not in reads:
                warn("unused-parameter", param.span, f"'{param.text}' is unused in '{fn.name.text}'",
                     "Check the formula. Arguments still run when the parameter is unused.")
    for statement in tree.statements:
        visit(statement)
    for name_token in (fn.name for fn in tree.functions.values()):
        if name_token.text not in calls:
            warn("unused-function", name_token.span, f"no call to '{name_token.text}'",
                 "Call the function in an expression or remove the unused definition.")

    exported = sum(1 << tree.bindings[t.span.start] for t in scopes[0].values())
    live = _live_after(program, exported)
    for pc, inst in enumerate(program.code):
        if (inst.op in ("STORE", "INPUT") and inst.arg not in parameters
                and not live[pc] & (1 << inst.arg)):
            variable = program.slots[inst.arg]
            warn("unused-value", inst.span,
                 f"this value of '{variable}' is never read or returned",
                 "Check for a later overwrite or a local that goes out of scope.")
    return tuple(sorted(warnings, key=lambda d: (d.span.start, d.code)))
