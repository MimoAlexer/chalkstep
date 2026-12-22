"""Conservative simplification after resolution and before code generation."""
from __future__ import annotations

from dataclasses import dataclass

from .arithmetic import BINARY_OPS, binary
from .model import ChalkError, Program, SourceMap, Span, checked
from .syntax import (
    Binary, Block, Call, Conditional, Control, Expr, Literal, Simple, Stmt, Tree, Unary, Variable,
)
from .verify import verify


@dataclass(frozen=True, slots=True)
class Rewrite:
    rule: str
    operator: str
    span: Span
    replacement: str


@dataclass(frozen=True, slots=True)
class Comparison:
    original: Program
    optimized: Program
    rewrites: tuple[Rewrite, ...]

    def report(self) -> dict:
        mapping = SourceMap(self.original.source)
        rows = []
        for item in self.rewrites:
            line, column = mapping.location(item.span.start)
            rows.append({"line": line, "column": column, "operator": item.operator,
                         "start": item.span.start, "end": item.span.end,
                         "rule": item.rule, "replacement": item.replacement})
        return {
            "instructions_before": len(self.original.code),
            "instructions_after": len(self.optimized.code),
            "max_stack_before": verify(self.original).max_stack,
            "max_stack_after": verify(self.optimized).max_stack,
            "rewrites": rows,
        }

    def render(self) -> str:
        info = self.report()
        lines = [f"Instructions  {info['instructions_before']} -> {info['instructions_after']}"
                 f"    max stack  {info['max_stack_before']} -> {info['max_stack_after']}"
                 f"    rewrites  {len(self.rewrites)}"]
        for row in info["rewrites"]:
            where = f"{row['line']}:{row['column']}"
            lines.append(f"{where:10} {row['rule']:15} {row['operator']:3} -> {row['replacement']}")
        return "\n".join(lines)


class Constants:
    """Literal facts for bindings with exactly one syntactic definition."""

    def __init__(self, tree: Tree):
        self.bindings = tree.bindings
        self.mutable: set[int] = set()
        self.values: dict[int, int] = {}

        def visit(stmt: Stmt) -> None:
            if isinstance(stmt, Block):
                for child in stmt.statements:
                    visit(child)
            elif isinstance(stmt, Control):
                visit(stmt.body)
                if stmt.alternate:
                    visit(stmt.alternate)
            elif isinstance(stmt, Simple) and stmt.head.kind == "id":
                self.mutable.add(self.bindings[stmt.head.span.start])

        # Check the entire tree first. A later assignment can reach earlier
        # reads via a loop backedge. A same-spelled inner declaration cannot.
        for statement in tree.statements:
            visit(statement)

    def declare(self, slot: int, initializer: Expr) -> None:
        # Each declaration owns its slot. A loop may leave and re-enter the
        # scope, but the same literal must be computed on every entry.
        if isinstance(initializer, Literal) and slot not in self.mutable:
            self.values[slot] = initializer.value

    def read(self, expr: Variable) -> int | None:
        return self.values.get(self.bindings[expr.name.span.start])


def simplify(expr: Expr, log: list[Rewrite], constants: Constants | None = None) -> Expr:
    """Only discard an operand if its evaluation cannot have a visible fault."""
    if isinstance(expr, Literal):
        return expr
    if isinstance(expr, Variable):
        if constants is not None:
            value = constants.read(expr)
            if value is not None:
                log.append(Rewrite("propagate", expr.name.text, expr.name.span, str(value)))
                return Literal(value, expr.name.span)
        return expr
    if isinstance(expr, Call):
        # Every argument is eager, including unused formal parameters.
        args = tuple(simplify(arg, log, constants) for arg in expr.arguments)
        return Call(expr.name, args, expr.span)
    op, span = expr.op.kind, expr.op.span

    def replace(rule: str, value: int) -> Literal:
        log.append(Rewrite(rule, op, span, str(value)))
        return Literal(value, span)

    if isinstance(expr, Unary):
        operand = simplify(expr.value, log, constants)
        if isinstance(operand, Literal):
            try:
                value = int(not operand.value) if op == "!" else checked(-operand.value, span)
                return replace("constant", value)
            except ChalkError:
                pass  # Keep the original operator as a runtime fault site.
        return Unary(expr.op, operand)

    if isinstance(expr, Conditional):
        test = simplify(expr.test, log, constants)
        if isinstance(test, Literal):
            selected = "true arm" if test.value else "false arm"
            log.append(Rewrite("conditional", "?:", span, selected))
            return simplify(expr.yes if test.value else expr.no, log, constants)
        return Conditional(test, expr.op, simplify(expr.yes, log, constants),
                           expr.colon, simplify(expr.no, log, constants))

    left = simplify(expr.left, log, constants)
    if isinstance(left, Literal):
        if op == "&&" and left.value == 0:
            return replace("short-circuit", 0)
        if op == "||" and left.value != 0:
            return replace("short-circuit", 1)
    right = simplify(expr.right, log, constants)
    if isinstance(left, Literal) and isinstance(right, Literal):
        try:
            if op in ("&&", "||"):  # A deciding left operand already returned above.
                value = int(right.value != 0)
            else:
                value = binary(BINARY_OPS[op], left.value, right.value, span)
            return replace("constant", value)
        except ChalkError:
            return Binary(left, expr.op, right)

    if isinstance(right, Literal) and (op, right.value) in {("+", 0), ("-", 0), ("*", 1), ("/", 1)}:
        log.append(Rewrite("identity", op, span, "left operand"))
        return left
    if isinstance(left, Literal) and (op, left.value) in {("+", 0), ("*", 1)}:
        log.append(Rewrite("identity", op, span, "right operand"))
        return right
    return Binary(left, expr.op, right)
