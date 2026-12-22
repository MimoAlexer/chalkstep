"""Token inspection and a deterministic, comment-preserving source formatter."""
from __future__ import annotations

from .compiler import compile_source
from .model import MAX_SOURCE, ChalkError
from .syntax import Token, tokenize


def scan(source: str) -> tuple[Token, ...]:
    """Include line comments and the explicit end-of-file token."""
    return tuple(tokenize(source, include_comments=True))


def _spelling(token: Token) -> str:
    # The scanner includes CR in the comment token on CRLF input.
    return token.text.rstrip("\r") if token.kind == "comment" else token.text


def _space(before: str, kind: str, unary: bool) -> bool:
    if before == "(" or unary or kind in (";", ",", ")", "}"):
        return False
    if before == "id" and kind == "(":
        return False
    return True


def format_source(source: str) -> str:
    """Keep the syntax and comments in order, normalizing indentation to four spaces."""
    compile_source(source)
    tokens = scan(source)
    chunks: list[str] = []
    size = depth = 0
    open_line = False
    unary = False
    previous = ""
    end = 0

    def append(text: str) -> None:
        nonlocal size
        size += len(text)
        if size > MAX_SOURCE:
            raise ChalkError("format", "formatted program exceeds the source limit", token.span)
        chunks.append(text)

    def newline() -> None:
        nonlocal open_line
        if open_line:
            append("\n")
            open_line = False

    for token in tokens:
        kind = token.kind
        if kind == "eof":
            newline()
            break
        same_line = "\n" not in source[end:token.span.start]
        end = token.span.end
        continuation = previous not in ("", "{", "}", ";")

        if kind == "comment":
            if open_line and same_line:
                append("  ")
            else:
                newline()
                append("    " * (depth + int(continuation)))
            append(_spelling(token))
            open_line = True
            newline()
            continue

        if kind == "}":
            depth -= 1
            if previous != "{":
                newline()
        elif previous in (";", "{", "}") and not (previous == "}" and kind == "else"):
            newline()

        if not open_line:
            extra = continuation and kind not in ("{", "}")
            append("    " * (depth + int(extra)))
        elif _space(previous, kind, unary):
            append(" ")
        append(token.text)
        open_line = True
        if kind == "{":
            depth += 1
        unary = kind == "!" or (kind == "-" and previous not in ("num", "id", ")"))
        previous = kind

    result = "".join(chunks)
    # Check the complete lexical sequence before releasing the output. This
    # catches an accidentally fused operator or a comment hiding a token.
    formatted = scan(result)
    if len(formatted) != len(tokens) or any(
            a.kind != b.kind or _spelling(a) != _spelling(b)
            for a, b in zip(tokens, formatted)):
        raise ChalkError("format", "formatting would change tokens", tokens[0].span)
    return result
