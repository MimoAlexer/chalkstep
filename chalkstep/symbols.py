"""Lexical declaration lookup and checked source-level renaming."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import re

from .compiler import _lower
from .model import KEYWORDS, MAX_SOURCE, ChalkError, SourceMap, Span
from .syntax import (
    Binary, Block, Call, Conditional, Control, Expr, Input, Simple, Stmt, Token, Unary, Variable, analyze,
)


@dataclass(frozen=True, slots=True)
class Occurrence:
    role: str
    span: Span
    line: int
    column: int


@dataclass(frozen=True, slots=True)
class Symbol:
    name: str
    kind: str
    slot: int | None
    declaration: Occurrence
    uses: tuple[Occurrence, ...]

    def render(self, *, details: bool = True) -> str:
        d = self.declaration
        slot = "" if self.slot is None else f"  slot {self.slot}"
        label = "use" if len(self.uses) == 1 else "uses"
        lines = [f"{d.line}:{d.column}  {self.kind} {self.name}{slot}  {len(self.uses)} {label}"]
        if details:
            for use in self.uses:
                lines.append(f"  {use.line}:{use.column}  {use.role}")
        return "\n".join(lines)


class SourceIndex:
    """Group declarations and uses by binding identity, even in skipped code."""

    def __init__(self, source: str):
        tree = analyze(source)
        _lower(tree, source, "<input>", None)
        self._source = source
        self._map = SourceMap(source)
        declarations = {}
        references = {}
        # Nonnegative keys are variable slots. Negative keys identify functions
        # in definition order. Both remain stable across spelling changes.
        functions = {name: -i for i, name in enumerate(tree.functions, 1)}

        def site(token: Token, role: str) -> Occurrence:
            line, column = self._map.location(token.span.start)
            return Occurrence(role, token.span, line, column)

        def declare(token: Token, kind: str) -> None:
            key = functions[token.text] if kind == "function" else tree.bindings[token.span.start]
            declarations[key] = (token.text, kind, site(token, "declaration"))

        def refer(token: Token, role: str) -> None:
            key = functions[token.text] if role == "call" else tree.bindings[token.span.start]
            references.setdefault(key, []).append(site(token, role))

        def expression(expr: Expr) -> None:
            if isinstance(expr, Variable):
                refer(expr.name, "read")
            elif isinstance(expr, Call):
                refer(expr.name, "call")
                for arg in expr.arguments:
                    expression(arg)
            elif isinstance(expr, Unary):
                expression(expr.value)
            elif isinstance(expr, Conditional):
                expression(expr.test)
                expression(expr.yes)
                expression(expr.no)
            elif isinstance(expr, Binary):
                expression(expr.left)
                expression(expr.right)

        def visit(stmt: Stmt) -> None:
            if isinstance(stmt, Block):
                for child in stmt.statements:
                    visit(child)
            elif isinstance(stmt, Input):
                declare(stmt.name, "input")
            elif isinstance(stmt, Simple):
                if stmt.declaration:
                    declare(stmt.name, "constant" if stmt.head.kind == "const" else "variable")
                elif stmt.head.kind == "id":
                    refer(stmt.name, "write")
                expression(stmt.value)
            elif isinstance(stmt, Control):
                expression(stmt.test)
                visit(stmt.body)
                if stmt.alternate:
                    visit(stmt.alternate)

        for definition in tree.functions.values():
            declare(definition.name, "function")
            for param in definition.params:
                declare(param, "parameter")
            expression(definition.body)
        for stmt in tree.statements:
            visit(stmt)

        self._bindings = {}
        entries = []
        for key, (name, kind, definition) in declarations.items():
            uses = tuple(sorted(references.get(key, ()), key=lambda item: item.span.start))
            self._bindings[key] = Symbol(name, kind, key if key >= 0 else None, definition, uses)
            for occurrence in (definition, *uses):
                entries.append((occurrence.span.start, key, occurrence))
        self._entries = tuple(sorted(entries, key=lambda item: item[0]))
        self._starts = tuple(entry[0] for entry in self._entries)
        self._symbols = tuple(sorted(self._bindings.values(), key=lambda s: s.declaration.span.start))

    @property
    def symbols(self) -> tuple[Symbol, ...]:
        return self._symbols

    def find(self, line: int, column: int) -> Symbol:
        """Find the symbol containing a one-based Unicode source position."""
        if any(type(n) is not int or n < 1 for n in (line, column)):
            raise ValueError("expected positive integer line and column")
        if line > len(self._map.starts):
            raise ChalkError("symbols", "line outside source", Span(len(self._source), len(self._source)))
        start = self._map.starts[line-1]
        end = self._map.starts[line] - 1 if line < len(self._map.starts) else len(self._source)
        offset = start + column - 1
        i = bisect_right(self._starts, offset) - 1
        if i >= 0 and offset < end:
            _, key, occurrence = self._entries[i]
            if offset < occurrence.span.end:
                return self._bindings[key]
        raise ChalkError("symbols", "no identifier here", Span(min(offset, end), min(offset+1, end)))

    def rename(self, line: int, column: int, new_name: str) -> str:
        """Replace exactly one declaration and its references without capture."""
        symbol = self.find(line, column)
        if (type(new_name) is not str or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", new_name)
                or new_name in KEYWORDS):
            raise ChalkError("rename", "expected a non-reserved identifier", symbol.declaration.span)
        if new_name == symbol.name:
            return self._source
        sites = (symbol.declaration, *symbol.uses)
        size = len(self._source) + len(sites) * (len(new_name) - len(symbol.name))
        if size > MAX_SOURCE:
            raise ChalkError("rename", "renamed source would exceed the source limit",
                             symbol.declaration.span)
        chunks = []
        tail = 0
        for item in sites:
            chunks.extend((self._source[tail:item.span.start], new_name))
            tail = item.span.end
        chunks.append(self._source[tail:])
        proposed = "".join(chunks)
        try:
            checked = SourceIndex(proposed)
        except ChalkError as exc:
            raise ChalkError("rename", f"cannot rename to '{new_name}': {exc.message}",
                             symbol.declaration.span) from None

        # Even valid output can change the meaning of an unrelated name.
        # Compare all uses, including initializers and each skipped branch.
        if len(self._entries) != len(checked._entries):
            raise ChalkError("rename", "rename would change program structure", symbol.declaration.span)
        for (_, old, before), (_, new, after) in zip(self._entries, checked._entries):
            if old != new or before.role != after.role:
                raise ChalkError("rename", "rename would change the binding of this identifier",
                                 before.span)
        return proposed


def rename(source: str, line: int, column: int, new_name: str) -> str:
    return SourceIndex(source).rename(line, column, new_name)
