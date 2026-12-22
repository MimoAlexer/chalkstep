"""Independent tree walker using lexical dictionaries and direct control flow."""
from __future__ import annotations

from .inputs import bind
from .model import (
    DEFAULT_LIMIT, ChalkError, Invocation, OutputLimit, Result, SourceMap, Span, checked,
    require_limit, require_output_limit,
)
from .syntax import (
    Block, Call, Conditional, Control, Expr, Input, Literal, Stmt, Transfer, Tree, Unary, Variable, analyze,
)


def interpret(source: str, *, limit: int = DEFAULT_LIMIT,
              inputs: dict[str, int] | None = None, output_limit: int | None = None) -> Result:
    """Evaluate the tree without compiling. Budget counts visited tree nodes."""
    require_limit(limit)
    require_output_limit(output_limit)
    result, error = _evaluate(analyze(source), inputs, limit, output_limit)
    if error is not None:
        error.source_map = SourceMap(source)
        raise error
    return result


def _evaluate(tree: Tree, inputs: dict[str, int] | None, limit: int,
              output_limit: int | None) -> tuple[Result, ChalkError | None]:
    """Return work and printed values even when a guest operation faults."""
    required = tuple((s.name.text, s.name.span) for s in tree.statements if isinstance(s, Input))
    initial = bind(required, inputs)
    scopes: list[dict[str, int]] = [{}]
    output: list[int] = []
    steps = 0

    def tick(span: Span) -> None:
        nonlocal steps
        if steps >= limit:
            raise ChalkError("limit", f"tree visit limit {limit} reached", span)
        steps += 1

    def frame(name: str) -> dict[str, int]:
        return next(scope for scope in reversed(scopes) if name in scope)

    def evaluate(expr: Expr, params: dict[str, int] | None = None) -> int:
        if isinstance(expr, Literal):
            tick(expr.span)
            return expr.value
        if isinstance(expr, Variable):
            tick(expr.name.span)
            if params is not None:
                return params[expr.name.text]
            return frame(expr.name.text)[expr.name.text]
        if isinstance(expr, Call):
            tick(expr.name.span)
            fn = tree.functions[expr.name.text]
            arguments = {}
            for param, argument in zip(fn.params, expr.arguments):
                arguments[param.text] = evaluate(argument, params)
            try:
                return evaluate(fn.body, arguments)
            except ChalkError as exc:
                # Eager arguments were evaluated in the caller. A callee
                # becomes active only when its body is entered.
                here = Invocation(expr.name.text, expr.name.span, fn.header)
                exc.calls = (here, *exc.calls)
                raise
        op, span = expr.op.kind, expr.op.span
        tick(span)
        if isinstance(expr, Conditional):
            test = evaluate(expr.test, params)
            return evaluate(expr.yes if test else expr.no, params)
        if isinstance(expr, Unary):
            n = evaluate(expr.value, params)
            return int(not n) if op == "!" else checked(-n, span)
        a = evaluate(expr.left, params)
        if op == "&&":
            return int(bool(a and evaluate(expr.right, params)))
        if op == "||":
            return int(bool(a or evaluate(expr.right, params)))
        b = evaluate(expr.right, params)
        if op == "+":
            return checked(a + b, span)
        if op == "-":
            return checked(a - b, span)
        if op == "*":
            return checked(a * b, span)
        if op in ("/", "%"):
            if b == 0:
                raise ChalkError("runtime", "division by zero", span)
            # Convert Python floor division to truncation, independently of the VM.
            q, r = divmod(a, b)
            if r and ((a < 0) != (b < 0)):
                q += 1
                r -= b
            return checked(q if op == "/" else r, span)
        return int({"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b,
                    "==": a == b, "!=": a != b}[op])

    def execute(stmt: Stmt) -> str | None:
        if isinstance(stmt, Block):
            # Even an empty block costs work. Omitting this charge lets one
            # loop iteration scan thousands of scopes for two visits.
            tick(stmt.span)
            scopes.append({})
            try:
                for child in stmt.statements:
                    transfer = execute(child)
                    if transfer:
                        return transfer
            finally:
                scopes.pop()
        elif isinstance(stmt, Transfer):
            tick(stmt.span)
            return stmt.head.text
        elif isinstance(stmt, Input):
            tick(stmt.span)
            scopes[0][stmt.name.text] = initial[stmt.name.text]
        elif isinstance(stmt, Control):
            while True:
                tick(stmt.span)
                if not evaluate(stmt.test):
                    return execute(stmt.alternate) if stmt.alternate else None
                transfer = execute(stmt.body)
                if stmt.head.kind != "while":
                    return transfer
                if transfer == "break":
                    break
                # Normal fallthrough and continue both reevaluate the guard.
        else:
            tick(stmt.span)
            value = evaluate(stmt.value)
            if stmt.declaration:
                scopes[-1][stmt.name.text] = value
            elif stmt.head.kind == "id":
                frame(stmt.name.text)[stmt.name.text] = value
            elif stmt.head.kind == "print":
                if output_limit is not None and len(output) == output_limit:
                    raise OutputLimit(output_limit, stmt.head.span)
                output.append(value)
            elif not value:
                raise ChalkError("runtime", "assertion failed", stmt.head.span)

    try:
        for statement in tree.statements:
            execute(statement)
    except ChalkError as exc:
        return Result(tuple(output), scopes[0], steps), exc.with_traceback(None)
    return Result(tuple(output), scopes[0], steps), None
