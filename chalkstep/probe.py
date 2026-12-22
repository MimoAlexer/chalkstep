"""Read-only debugger expressions compiled by the same language frontend."""
from __future__ import annotations

from .compiler import compile_source
from .model import ChalkError, Span
from .syntax import Parser

MAX_PROBES = 32
MAX_EXPRESSION = 512
MAX_NAMES = 64


class Probe:
    """A bounded expression, evaluated against a copy of visible bindings."""

    def __init__(self, text: str, known: tuple[str, ...]):
        from .vm import Machine

        if type(text) is not str or len(text) > MAX_EXPRESSION:
            raise ChalkError("condition", f"expected at most {MAX_EXPRESSION} characters", Span(0, 0))
        self.text = text
        self._offset = 0
        try:
            parser = Parser(text)
            parser.expression()
            parser.take("eof")  # Exclude assignments, trailing statements and blocks.
            self._names = {}
            for index, token in enumerate(parser.tokens):
                if token.kind != "id":
                    continue
                if parser.tokens[index + 1].kind == "(":
                    raise ChalkError("condition", "function calls are unavailable in debugger expressions",
                                     token.span)
                if token.text not in known:
                    raise ChalkError("condition", f"unknown name '{token.text}'", token.span)
                self._names.setdefault(token.text, token.span)
            if len(self._names) > MAX_NAMES:
                raise ChalkError("condition", f"at most {MAX_NAMES} distinct names", Span(0, len(text)))
            prefix = "".join(f"input {name};\n" for name in self._names) + "print "
            self._offset = len(prefix)
            # A newline prevents a trailing comment from swallowing the terminator.
            program = compile_source(prefix + text + "\n;", "<condition>")
        except ChalkError as error:
            raise self._remap(error) from None
        self._vm = Machine(program, limit=2048, inputs=dict.fromkeys(self._names, 0))

    def _remap(self, error: ChalkError) -> ChalkError:
        def local(offset: int) -> int:
            return max(0, min(len(self.text), offset - self._offset))
        site = Span(local(error.span.start), local(error.span.end))
        return ChalkError("condition", error.message, site)

    def read(self, visible: dict[str, int]) -> int:
        inputs = {}
        for name, span in self._names.items():
            if name not in visible:
                raise ChalkError("condition", f"'{name}' is not bound at this stop", span)
            inputs[name] = visible[name]
        try:
            self._vm.restart(inputs=inputs)
            return self._vm.run().output[0]
        except ChalkError as error:
            raise self._remap(error) from None
