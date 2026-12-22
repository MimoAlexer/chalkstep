"""The frontend. Parsing and resolution are shared by both execution engines."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .model import (
    KEYWORDS, MAX_CODE, MAX_DEPTH, MAX_INT, MAX_SLOTS, MAX_SOURCE, MAX_STACK, MIN_INT,
    ChalkError, Span,
)


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    span: Span


class Expected(ChalkError):
    """Retain the token gap so a hint can precede comments and whitespace."""

    def __init__(self, kind: str, got: Token, previous_end: int):
        expected = "an identifier" if kind == "id" else repr(kind)
        super().__init__("parse", f"expected {expected}", got.span)
        self.kind = kind
        self.got = got
        self.previous_end = previous_end


class UnboundName(ChalkError):
    """Keep the visible namespace at an unsuccessful lookup."""

    def __init__(self, token: Token, message: str, names: tuple[str, ...]):
        super().__init__("resolve", message, token.span)
        self.names = names


# One pass through the input. No pattern may match an empty string.
_TOKEN = re.compile(
    r"(?P<space>[ \r\n\t]+|//[^\n]*)"
    r"|(?P<id>[a-zA-Z_][a-zA-Z0-9_]*)"
    r"|(?P<num>[0-9]+)"
    r"|(?P<op>==|!=|<=|>=|&&|\|\||[=+\-*/%<>!;,(){}?:])"
)


def tokenize(source: str, *, include_comments: bool = False) -> list[Token]:
    if type(source) is not str:
        raise TypeError("source must be a string")
    if len(source) > MAX_SOURCE:
        raise ChalkError("limit", f"source exceeds {MAX_SOURCE} characters",
                         Span(MAX_SOURCE, MAX_SOURCE + 1))
    invalid = re.search(r"[\ud800-\udfff]", source)
    if invalid:
        raise ChalkError("lex", "invalid Unicode scalar", Span(*invalid.span()))
    tokens = []
    pos = 0
    while pos < len(source):
        match = _TOKEN.match(source, pos)
        if match is None:
            raise ChalkError("lex", f"unexpected character {ascii(source[pos])}",
                             Span(pos, pos + 1))
        pos = match.end()
        kind = match.lastgroup
        if kind == "space":
            if include_comments and source.startswith("//", match.start()):
                tokens.append(Token("comment", match.group(), Span(*match.span())))
            continue
        text = match.group()
        span = Span(*match.span())
        if kind == "id" and len(text) > 64:
            raise ChalkError("lex", "identifier exceeds 64 characters", span)
        if kind == "op" or text in KEYWORDS:
            kind = text
        tokens.append(Token(kind, text, span))
    tokens.append(Token("eof", "", Span(pos, pos)))
    return tokens


@dataclass(frozen=True, slots=True)
class Literal:
    value: int
    span: Span


@dataclass(frozen=True, slots=True)
class Variable:
    name: Token


@dataclass(frozen=True, slots=True)
class Unary:
    op: Token
    value: Expr


@dataclass(frozen=True, slots=True)
class Binary:
    left: Expr
    op: Token
    right: Expr


@dataclass(frozen=True, slots=True)
class Conditional:
    test: Expr
    op: Token
    yes: Expr
    colon: Token
    no: Expr


@dataclass(frozen=True, slots=True)
class Call:
    name: Token
    arguments: tuple[Expr, ...]
    span: Span


Expr = Literal | Variable | Unary | Binary | Conditional | Call


@dataclass(frozen=True, slots=True)
class Function:
    head: Token
    name: Token
    params: tuple[Token, ...]
    body: Expr
    header: Span
    span: Span


@dataclass(frozen=True, slots=True)
class Input:
    head: Token
    name: Token
    span: Span


@dataclass(frozen=True, slots=True)
class Simple:
    """Binding, assignment, print or assert. Head is the keyword or assigned name."""
    head: Token
    name: Token | None
    value: Expr
    span: Span

    @property
    def declaration(self) -> bool:
        return self.head.kind in ("let", "const")


@dataclass(frozen=True, slots=True)
class Block:
    statements: tuple[Stmt, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class Transfer:
    head: Token
    span: Span


@dataclass(frozen=True, slots=True)
class Control:
    head: Token
    test: Expr
    body: Block
    alternate: Block | None
    span: Span  # the header only, stopping before the opening brace


Stmt = Simple | Block | Control | Input | Transfer | Function

_PREC = {
    "||": 1, "&&": 2, "==": 3, "!=": 3,
    "<": 4, ">": 4, "<=": 4, ">=": 4,
    "+": 5, "-": 5, "*": 6, "/": 6, "%": 6,
}


def _number(token: Token) -> int:
    # Bound conversion even when the source contains thousands of digits.
    digits = token.text.lstrip("0") or "0"
    if len(digits) > 19 or int(digits) > -MIN_INT:
        raise ChalkError("parse", "integer literal outside signed 64-bit range", token.span)
    return int(digits)


class Parser:
    def __init__(self, source: str, *, extents: dict[int, list[Span]] | None = None):
        self.extents = extents
        self.tokens = tokenize(source)
        self.i = 0

    @property
    def here(self) -> Token:
        return self.tokens[self.i]

    def take(self, kind: str | None = None) -> Token:
        token = self.here
        if kind is not None and kind != token.kind:
            previous = self.tokens[self.i - 1].span.end if self.i else 0
            raise Expected(kind, token, previous)
        self.i += 1
        return token

    def expression(self, minimum: int = 1, depth: int = 0) -> Expr:
        """Left-associative binary levels, then the right-associative conditional."""
        if depth > MAX_DEPTH:
            raise ChalkError("limit", "expression nesting too deep", self.here.span)
        head = self.take()
        if head.kind == "num":
            value = _number(head)
            if value > MAX_INT:
                raise ChalkError("parse", "integer literal outside signed 64-bit range",
                                 head.span)
            left = Literal(value, head.span)
        elif head.kind == "id":
            if self.here.kind != "(":
                left = Variable(head)
            else:
                self.take("(")
                args = []
                if self.here.kind != ")":
                    while True:
                        args.append(self.expression(1, depth + 1))
                        if self.here.kind != ",":
                            break
                        self.take(",")
                end = self.take(")").span.end
                left = Call(head, tuple(args), Span(head.span.start, end))
        elif head.kind == "(":
            left = self.expression(1, depth + 1)
            self.take(")")
        elif head.kind in ("-", "!"):
            # Accept I64_MIN without first creating an out-of-range positive value.
            if head.kind == "-" and self.here.kind == "num" and _number(self.here) == -MIN_INT:
                left = Literal(MIN_INT, Span(head.span.start, self.take().span.end))
            else:
                left = Unary(head, self.expression(7, depth + 1))
        else:
            raise ChalkError("parse", "expected an integer, name, unary operator or '('",
                             head.span)
        if self.extents is not None:
            # A parenthesized expression reuses its node. Keep its inner span
            # and append one outer extent per pair, without changing the AST.
            # Identity avoids recursive dataclass hashing on unchecked input.
            self.extents.setdefault(id(left), []).append(
                Span(head.span.start, self.tokens[self.i - 1].span.end))
        while (prec := _PREC.get(self.here.kind, 0)) >= minimum:
            op = self.take()
            left = Binary(left, op, self.expression(prec + 1, depth + 1))
            if self.extents is not None:
                self.extents[id(left)] = [Span(head.span.start, self.tokens[self.i - 1].span.end)]
        # Both alternatives are full expressions. Recursing here lets each
        # question mark consume its matching colon, including in the middle arm.
        if minimum == 1 and self.here.kind == "?":
            question = self.take("?")
            yes = self.expression(1, depth + 1)
            colon = self.take(":")
            no = self.expression(1, depth + 1)
            left = Conditional(left, question, yes, colon, no)
            if self.extents is not None:
                self.extents[id(left)] = [Span(head.span.start, self.tokens[self.i - 1].span.end)]
        return left

    def block(self, depth: int) -> Block:
        if depth > MAX_DEPTH:
            raise ChalkError("limit", "block nesting too deep", self.here.span)
        start = self.take("{").span.start
        statements = []
        while self.here.kind not in ("}", "eof"):
            statements.append(self.statement(depth))
        return Block(tuple(statements), Span(start, self.take("}").span.end))

    def statement(self, depth: int = 0) -> Stmt:
        if self.here.kind == "{":
            return self.block(depth + 1)
        head = self.take()
        if head.text == "fn" and self.here.kind != "=":
            name = self.take("id")
            self.take("(")
            params = []
            if self.here.kind != ")":
                while True:
                    params.append(self.take("id"))
                    if self.here.kind != ",":
                        break
                    self.take(",")
            header = Span(head.span.start, self.take(")").span.end)
            self.take("=")
            body = self.expression()
            span = Span(head.span.start, self.take(";").span.end)
            return Function(head, name, tuple(params), body, header, span)
        if head.text in ("break", "continue") and self.here.kind != "=":
            return Transfer(head, Span(head.span.start, self.take(";").span.end))
        if head.text == "input" and self.here.kind != "=":
            name = self.take("id")
            return Input(head, name, Span(head.span.start, self.take(";").span.end))
        if head.kind in ("if", "while"):
            test = self.expression()
            span = Span(head.span.start, self.tokens[self.i - 1].span.end)
            body = self.block(depth + 1)
            alternate = None
            if head.kind == "if" and self.here.kind == "else":
                self.take()
                alternate = self.block(depth + 1)
            return Control(head, test, body, alternate, span)
        if head.text == "const" and self.here.kind != "=":
            head = Token("const", head.text, head.span)
        if head.kind in ("let", "const", "id"):
            name = self.take("id") if head.kind != "id" else head
            self.take("=")
        elif head.kind in ("print", "assert"):
            name = None
        else:
            raise ChalkError("parse", "expected a statement", head.span)
        value = self.expression()
        return Simple(head, name, value, Span(head.span.start, self.take(";").span.end))

    def parse(self) -> tuple[Stmt, ...]:
        statements = []
        while self.here.kind != "eof":
            statements.append(self.statement())
        return tuple(statements)


@dataclass(frozen=True, slots=True)
class Tree:
    statements: tuple[Stmt, ...]
    slots: tuple[str, ...]
    bindings: dict[int, int]  # token start -> slot
    functions: dict[str, Function]


@dataclass(frozen=True, slots=True)
class _Shape:
    depth: int
    peak: int
    cost: int


def analyze(source: str, *, extents: dict[int, list[Span]] | None = None,
            binary_operators: list[Token] | None = None,
            readonly_inputs: frozenset[str] = frozenset()) -> Tree:
    """Allocate stable slots and check every name, including unreachable branches."""
    statements = Parser(source, extents=extents).parse()
    scopes: list[dict[str, int]] = [{}]
    # Slot numbers last for the whole compilation, even when a scope ends.
    readonly: set[int] = set()
    slots: list[str] = []
    bindings: dict[int, int] = {}

    functions: dict[str, Function] = {}
    shapes: dict[str, _Shape] = {}
    parameter_reads: dict[int, int] = {}  # use offset -> parameter declaration offset

    def lookup(name: Token, parameters: dict[str, Token] | None = None) -> None:
        if parameters is not None:
            if name.text not in parameters:
                raise UnboundName(name, f"'{name.text}' is not a parameter", tuple(parameters))
            parameter_reads[name.span.start] = parameters[name.text].span.start
            return
        for frame in reversed(scopes):
            if name.text in frame:
                bindings[name.span.start] = frame[name.text]
                return
        visible = tuple(dict.fromkeys(key for scope in scopes for key in scope))
        raise UnboundName(name, f"unknown name '{name.text}'", visible)

    def expression(expr: Expr, depth: int = 0,
                   parameters: dict[str, Token] | None = None) -> _Shape:
        # Measure each definition exactly once. A short chain of definitions can
        # double the expanded code size repeatedly without deeper source syntax.
        span = expr.op.span if isinstance(expr, (Unary, Binary, Conditional)) else (
            expr.name.span if isinstance(expr, (Variable, Call)) else expr.span)
        if depth > MAX_DEPTH:
            raise ChalkError("limit", "expression tree too deep", span)
        if isinstance(expr, Literal):
            return _Shape(0, 1, 1)
        if isinstance(expr, Variable):
            lookup(expr.name, parameters)
            return _Shape(0, 1, 1)
        if isinstance(expr, Unary):
            operand = expression(expr.value, depth + 1, parameters)
            result = _Shape(1 + operand.depth, operand.peak, 1 + operand.cost)
        elif isinstance(expr, Conditional):
            test = expression(expr.test, depth + 1, parameters)
            yes = expression(expr.yes, depth + 1, parameters)
            no = expression(expr.no, depth + 1, parameters)
            # Both arms exist in code. JZ consumes the test before either arm runs.
            result = _Shape(1 + max(test.depth, yes.depth, no.depth),
                            max(test.peak, yes.peak, no.peak),
                            test.cost + yes.cost + no.cost + 2)
        elif isinstance(expr, Binary):
            if binary_operators is not None:
                binary_operators.append(expr.op)
            left = expression(expr.left, depth + 1, parameters)
            right = expression(expr.right, depth + 1, parameters)
            logical = expr.op.kind in ("&&", "||")
            result = _Shape(1 + max(left.depth, right.depth),
                            max(left.peak, right.peak + int(not logical)),
                            left.cost + right.cost + (4 if logical else 1))
        else:
            definition = functions.get(expr.name.text)
            if definition is None:
                raise UnboundName(expr.name, f"unknown function '{expr.name.text}'",
                                  tuple(functions))
            arity = len(definition.params)
            if len(expr.arguments) != arity:
                raise ChalkError("resolve", f"'{expr.name.text}' expects {arity} arguments", span)
            body = shapes[expr.name.text]
            height, peak, cost = body.depth, body.peak, body.cost + 2 * arity + 1
            for i, arg in enumerate(expr.arguments):
                shape = expression(arg, depth + 1, parameters)
                height = max(height, shape.depth)
                peak = max(peak, i + shape.peak)
                cost += shape.cost
            result = _Shape(1 + height, peak, cost)
        if depth + result.depth > MAX_DEPTH:
            raise ChalkError("limit", "expanded expression too deep", span)
        if result.peak > MAX_STACK:
            raise ChalkError("limit", f"expression needs more than {MAX_STACK} stack entries", span)
        if result.cost > MAX_CODE:
            raise ChalkError("limit", f"expanded expression exceeds {MAX_CODE} instructions", span)
        return result

    def function(stmt: Function) -> None:
        if stmt.name.text in functions:
            raise ChalkError("resolve", f"duplicate function '{stmt.name.text}'", stmt.name.span)
        params = {}
        for token in stmt.params:
            if token.text in params:
                raise ChalkError("resolve", f"duplicate parameter '{token.text}'", token.span)
            params[token.text] = token
        # Only earlier functions are visible. No recursive path is possible.
        shapes[stmt.name.text] = expression(stmt.body, parameters=params)
        functions[stmt.name.text] = stmt

    def declare(name: Token) -> None:
        if name.text in scopes[-1]:
            raise ChalkError("resolve", f"duplicate declaration '{name.text}'", name.span)
        if len(slots) >= MAX_SLOTS:
            raise ChalkError("limit", f"more than {MAX_SLOTS} declarations", name.span)
        scopes[-1][name.text] = bindings[name.span.start] = len(slots)
        slots.append(name.text)

    def statement(stmt: Stmt, loops: int = 0) -> bool:
        """Return whether a statement has a structural fallthrough path."""
        if isinstance(stmt, Block):
            scopes.append({})
            falls = True
            for child in stmt.statements:
                if not falls:
                    raise ChalkError("resolve", "statement after unconditional loop transfer",
                                     child.span)
                falls = statement(child, loops)
            scopes.pop()
            return falls
        elif isinstance(stmt, Function):
            raise ChalkError("resolve", "function must be at top level", stmt.head.span)
        elif isinstance(stmt, Transfer):
            if not loops:
                raise ChalkError("resolve", f"{stmt.head.text} requires a loop", stmt.head.span)
            return False
        elif isinstance(stmt, Input):
            if len(scopes) != 1:
                raise ChalkError("resolve", "input must be at top level", stmt.head.span)
            declare(stmt.name)
            if stmt.name.text in readonly_inputs:  # Preserved console bindings.
                readonly.add(bindings[stmt.name.span.start])
        elif isinstance(stmt, Control):
            expression(stmt.test)
            body_falls = statement(stmt.body, loops + int(stmt.head.kind == "while"))
            if stmt.alternate:
                other_falls = statement(stmt.alternate, loops)
                return body_falls or other_falls
        else:
            if stmt.head.kind == "id":
                lookup(stmt.head)
                if bindings[stmt.head.span.start] in readonly:
                    raise ChalkError("resolve", f"cannot assign to constant '{stmt.head.text}'",
                                     stmt.head.span)
            expression(stmt.value)
            if stmt.declaration:
                declare(stmt.name)
                if stmt.head.kind == "const":
                    readonly.add(bindings[stmt.name.span.start])
        return True

    accepting_declarations = True
    executable = []
    for stmt in statements:
        if isinstance(stmt, (Input, Function)):
            if not accepting_declarations:
                kind = "input" if isinstance(stmt, Input) else "function"
                raise ChalkError("resolve", f"{kind} declarations must come first", stmt.head.span)
            if isinstance(stmt, Function):
                function(stmt)
                continue
        else:
            accepting_declarations = False
        statement(stmt)
        executable.append(stmt)

    # Callees are always declared before callers. Binding arguments only after
    # all have run means each function has at most one live parameter set.
    # Higher-numbered slots shadow lower ones in the debugger.
    for definition in reversed(functions.values()):
        scopes.append({})
        for param in definition.params:
            declare(param)
        scopes.pop()
    for use, declaration in parameter_reads.items():
        bindings[use] = bindings[declaration]
    return Tree(tuple(executable), tuple(slots), bindings, functions)
