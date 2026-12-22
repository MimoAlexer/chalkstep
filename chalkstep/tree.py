"""A source-level tree for exploring grouping, precedence and lexical scope."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .model import ChalkError, SourceMap, Span
from .syntax import (
    Binary, Block, Call, Conditional, Control, Expr, Function, Input, Literal, Simple, Stmt,
    Token, Transfer, Unary, Variable, analyze,
)


@dataclass(frozen=True, slots=True)
class SyntaxNode:
    """Preorder identity and links use indices in the same SyntaxTree.nodes."""

    id: int
    parent: int | None
    depth: int
    role: str
    kind: str
    value: str | int | None
    span: Span
    focus: Span
    line: int
    column: int
    slot: int | None
    declaration: int | None

    def render(self) -> str:
        role = "" if self.role in ("root", "statement") else self.role + " "
        value = "" if self.value is None else f" {self.value}"
        slot = "" if self.slot is None else f"  slot {self.slot}"
        target = "" if self.declaration is None else f"  -> #{self.declaration}"
        indent = "  " * self.depth
        return (f"{indent}#{self.id}  {role}{self.kind}{value}{slot}{target}"
                f"  @{self.line}:{self.column}  [{self.span.start},{self.span.end})")


class SyntaxTree:
    """Build one flat, unexpanded view of a resolved program in source order."""

    def __init__(self, source: str):
        extents: dict[int, list[Span]] = {}
        tree = analyze(source, extents=extents)
        self._map = SourceMap(source)
        nodes: list[SyntaxNode] = []
        variables: dict[int, int] = {}
        functions: dict[str, int] = {}

        def add(parent: int | None, role: str, kind: str, span: Span, focus: Span,
                value: str | int | None = None, slot: int | None = None,
                declaration: int | None = None) -> int:
            index = len(nodes)
            depth = 0 if parent is None else nodes[parent].depth + 1
            line, column = self._map.location(focus.start)
            nodes.append(SyntaxNode(index, parent, depth, role, kind, value, span, focus,
                                    line, column, slot, declaration))
            return index

        def binding(parent: int, role: str, kind: str, span: Span, token: Token) -> int:
            slot = tree.bindings[token.span.start]
            defines = kind in ("input", "let", "const", "parameter")
            target = None if defines else variables[slot]
            index = add(parent, role, kind, span, token.span, token.text, slot, target)
            if defines:
                variables[slot] = index
            return index

        def expression(parent: int, role: str, node: Expr) -> None:
            # The parser discards redundant parentheses from the executable
            # tree. Its optional extent list preserves each surrounding pair.
            core, *groups = extents[id(node)]
            for group in reversed(groups):
                start = Span(group.start, group.start + 1)
                parent = add(parent, role, "group", group, start)
                role = "inside"
            if isinstance(node, Literal):
                add(parent, role, "literal", core, node.span, node.value)
            elif isinstance(node, Variable):
                binding(parent, role, "read", core, node.name)
            elif isinstance(node, Call):
                call = add(parent, role, "call", core, node.name.span, node.name.text,
                           declaration=functions[node.name.text])
                for i, arg in enumerate(node.arguments):
                    expression(call, f"argument[{i}]", arg)
            elif isinstance(node, Unary):
                head = add(parent, role, "unary", core, node.op.span, node.op.text)
                expression(head, "operand", node.value)
            elif isinstance(node, Conditional):
                head = add(parent, role, "conditional", core, node.op.span, "?:")
                expression(head, "test", node.test)
                expression(head, "true", node.yes)
                expression(head, "false", node.no)
            elif isinstance(node, Binary):
                head = add(parent, role, "binary", core, node.op.span, node.op.text)
                expression(head, "left", node.left)
                expression(head, "right", node.right)

        def statement(parent: int, stmt: Stmt, role: str = "statement") -> None:
            if isinstance(stmt, Block):
                i = add(parent, role, "block", stmt.span, Span(stmt.span.start, stmt.span.start + 1))
                for child in stmt.statements:
                    statement(i, child)
            elif isinstance(stmt, Function):
                i = add(parent, role, "function", stmt.span, stmt.name.span, stmt.name.text)
                functions[stmt.name.text] = i
                for n, param in enumerate(stmt.params):
                    binding(i, f"formal[{n}]", "parameter", param.span, param)
                expression(i, "body", stmt.body)
            elif isinstance(stmt, Input):
                binding(parent, role, "input", stmt.span, stmt.name)
            elif isinstance(stmt, Control):
                end = (stmt.alternate or stmt.body).span.end
                span = Span(stmt.span.start, end)
                i = add(parent, role, stmt.head.text, span, stmt.head.span)
                expression(i, "test", stmt.test)
                statement(i, stmt.body, "then" if stmt.head.text == "if" else "body")
                if stmt.alternate:
                    statement(i, stmt.alternate, "else")
            elif isinstance(stmt, Simple):
                if stmt.name is None:
                    i = add(parent, role, stmt.head.text, stmt.span, stmt.head.span)
                else:
                    kind = stmt.head.kind if stmt.declaration else "assign"
                    i = binding(parent, role, kind, stmt.span, stmt.name)
                expression(i, "value", stmt.value)
            elif isinstance(stmt, Transfer):
                add(parent, role, stmt.head.text, stmt.span, stmt.head.span)

        root = add(None, "root", "program", Span(0, len(source)), Span(0, 0))
        ordered = (*tree.functions.values(), *tree.statements)
        for item in sorted(ordered, key=lambda stmt: stmt.span.start):
            statement(root, item)
        self.nodes = tuple(nodes)

    def path(self, line: int, column: int) -> tuple[SyntaxNode, ...]:
        """All enclosing nodes at a one-based source character, from root to leaf."""
        if any(type(n) is not int or n < 1 for n in (line, column)):
            raise ValueError("expected positive integer line and column")
        starts = self._map.starts
        size = len(self._map.source)
        if line > len(starts):
            raise ChalkError("tree", "line outside source", Span(size, size))
        offset = starts[line - 1] + column - 1
        end = starts[line] - 1 if line < len(starts) else size
        if offset >= end:
            raise ChalkError("tree", "column outside source line", Span(end, end))
        return tuple(row for row in self.nodes if row.span.start <= offset < row.span.end)

    def report(self, location: tuple[int, int] | None = None) -> dict:
        """Flat rows keep JSON depth independent of the language nesting depth."""
        rows = self.path(*location) if location is not None else self.nodes
        return {"nodes": [asdict(row) for row in rows]}

    def render(self, location: tuple[int, int] | None = None) -> str:
        rows = self.path(*location) if location is not None else self.nodes
        return "\n".join(row.render() for row in rows)
