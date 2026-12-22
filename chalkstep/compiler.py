"""Lower the resolved syntax tree into source-mapped stack code."""
from __future__ import annotations

from dataclasses import dataclass, field

from .arithmetic import BINARY_OPS
from .optimize import Comparison, Constants, Rewrite, simplify
from .model import MAX_CODE, ChalkError, Frame, Instruction, Program, Span
from .syntax import (
    Binary, Block, Call, Conditional, Control, Expr, Input, Literal, Simple, Stmt, Transfer,
    Token, Tree, Unary, Variable, analyze,
)
from .verify import verify


@dataclass(slots=True)
class _Loop:
    header: int
    scope_depth: int
    exits: list[int] = field(default_factory=list)


class _Emitter:
    def __init__(self, tree: Tree, rewrites: list[Rewrite] | None = None,
                 operator: Token | None = None):
        self.operator = operator
        self.tree = tree
        self.rewrites = rewrites
        self.constants = Constants(tree) if rewrites is not None else None
        self.code: list[Instruction] = []
        self.scopes: list[list[int]] = []
        self.loops: list[_Loop] = []
        self.bodies: dict[str, Expr] = {}
        self.frames: list[Frame] = []

    def emit(self, op: str, span: Span, arg: int | None = None) -> int:
        if len(self.code) >= MAX_CODE:
            raise ChalkError("limit", f"more than {MAX_CODE} instructions", span)
        self.code.append(Instruction(op, arg, span))
        return len(self.code) - 1

    def patch(self, pc: int) -> None:
        branch = self.code[pc]
        self.code[pc] = Instruction(branch.op, len(self.code), branch.span)

    def root_expression(self, expr: Expr) -> Expr:
        if self.rewrites is not None:
            expr = simplify(expr, self.rewrites, self.constants)
        self.expression(expr)
        return expr

    def expression(self, expr: Expr) -> None:
        if isinstance(expr, Literal):
            self.emit("PUSH", expr.span, expr.value)
        elif isinstance(expr, Variable):
            self.emit("LOAD", expr.name.span, self.tree.bindings[expr.name.span.start])
        elif isinstance(expr, Call):
            definition = self.tree.functions[expr.name.text]
            for argument in expr.arguments:
                self.expression(argument)
            # All arguments are now on the stack, in left-to-right order.
            # Bind only now, so f(f(x)) can reuse the same parameter slots.
            for param in reversed(definition.params):
                self.emit("STORE", param.span, self.tree.bindings[param.span.start])
            site = self.emit("SITE", definition.header)
            frame = len(self.frames)
            self.frames.append(Frame(site, -1, expr.name.span))
            if expr.name.text not in self.bodies:
                body = definition.body
                if self.rewrites is not None:
                    body = simplify(body, self.rewrites)
                self.bodies[expr.name.text] = body
            self.expression(self.bodies[expr.name.text])
            for param in definition.params:
                self.emit("CLEAR", expr.name.span, self.tree.bindings[param.span.start])
            self.frames[frame] = Frame(site, len(self.code), expr.name.span)
        elif isinstance(expr, Unary):
            self.expression(expr.value)
            self.emit("NEG" if expr.op.kind == "-" else "NOT", expr.op.span)
        elif isinstance(expr, Conditional):
            self.expression(expr.test)
            choose_no = self.emit("JZ", expr.op.span)
            self.expression(expr.yes)
            done = self.emit("JUMP", expr.colon.span)
            self.patch(choose_no)
            self.expression(expr.no)
            self.patch(done)
        elif isinstance(expr, Binary):
            op, span = expr.op.kind, expr.op.span
            # A lesson trial substitutes exactly one resolved operator, including
            # every inlined copy. Keep the original grouping and source coordinates.
            if self.operator is not None and self.operator.span == span:
                op = self.operator.kind
            self.expression(expr.left)
            if op not in ("&&", "||"):
                self.expression(expr.right)
                self.emit(BINARY_OPS[op], span)
                return

            # JZ consumes the left operand. Each arm leaves one canonical truth value.
            jump_false = self.emit("JZ", span)
            if op == "&&":
                self.expression(expr.right)
                self.emit("BOOL", span)
            else:
                self.emit("PUSH", span, 1)
            finish = self.emit("JUMP", span)
            self.patch(jump_false)
            if op == "&&":
                self.emit("PUSH", span, 0)
            else:
                self.expression(expr.right)
                self.emit("BOOL", span)
            self.patch(finish)

    def _clear(self, first_scope: int, span: Span) -> None:
        for scope in reversed(self.scopes[first_scope:]):
            for slot in reversed(scope):
                self.emit("CLEAR", span, slot)

    def statement(self, stmt: Stmt) -> bool:
        """Emit reachable code. A false result means there is no fallthrough."""
        if isinstance(stmt, Block):
            self.scopes.append([])
            falls = True
            for child in stmt.statements:
                falls = self.statement(child)
                if isinstance(child, Simple) and child.declaration:
                    self.scopes[-1].append(self.tree.bindings[child.name.span.start])
            if falls:
                self._clear(len(self.scopes) - 1, Span(stmt.span.end - 1, stmt.span.end))
            self.scopes.pop()
            return falls

        start = self.emit("MARK", stmt.span)
        if isinstance(stmt, Transfer):
            loop = self.loops[-1]
            self._clear(loop.scope_depth, stmt.head.span)
            if stmt.head.text == "break":
                loop.exits.append(self.emit("JUMP", stmt.head.span))
            else:
                self.emit("JUMP", stmt.head.span, loop.header)
            return False
        if isinstance(stmt, Input):
            self.emit("INPUT", stmt.name.span, self.tree.bindings[stmt.name.span.start])
        elif isinstance(stmt, Control):
            self.root_expression(stmt.test)
            branch = self.emit("JZ", stmt.head.span)
            if stmt.head.kind == "while":
                loop = _Loop(start, len(self.scopes))
                self.loops.append(loop)
                if self.statement(stmt.body):
                    self.emit("JUMP", stmt.head.span, start)
                self.loops.pop()
                for jump in loop.exits:
                    self.patch(jump)
                self.patch(branch)
                return True

            then_falls = self.statement(stmt.body)
            if stmt.alternate is not None:
                finish = self.emit("JUMP", stmt.head.span) if then_falls else None
                self.patch(branch)
                else_falls = self.statement(stmt.alternate)
                if finish is not None:
                    self.patch(finish)
                return then_falls or else_falls
            self.patch(branch)
        else:
            value = self.root_expression(stmt.value)
            if stmt.name is None:
                self.emit(stmt.head.kind.upper(), stmt.head.span)
            else:
                slot = self.tree.bindings[stmt.name.span.start]
                self.emit("STORE", stmt.name.span, slot)
                if stmt.declaration and self.constants is not None:
                    self.constants.declare(slot, value)
        return True


def _lower(tree: Tree, source: str, name: str, rewrites: list[Rewrite] | None,
           *, operator: Token | None = None) -> Program:
    emitter = _Emitter(tree, rewrites, operator)
    for stmt in tree.statements:
        emitter.statement(stmt)
    emitter.emit("HALT", Span(len(source), len(source)))
    program = Program(source, tuple(emitter.code), tree.slots, name, tuple(emitter.frames))
    verify(program)
    return program


def compile_source(source: str, name: str = "<input>", *, optimize: bool = False) -> Program:
    """Compile and verify a self-contained program. Does not run it."""
    if type(optimize) is not bool:
        raise TypeError("optimize must be a boolean")
    return _lower(analyze(source), source, name, [] if optimize else None)


def compare_optimization(source: str, name: str = "<input>") -> Comparison:
    """Compile the same analyzed tree twice and retain every rewrite."""
    tree = analyze(source)
    rewrites = []
    original = _lower(tree, source, name, None)
    optimized = _lower(tree, source, name, rewrites)
    return Comparison(original, optimized, tuple(rewrites))
