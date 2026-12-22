"""An incremental, transactional console over ordinary Chalkstep programs."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from .batch import TOTAL_LIMIT
from .compiler import _lower, compile_source
from .format import disassemble
from .model import (
    DEFAULT_LIMIT, MAX_CODE, MAX_SLOTS, MAX_SOURCE, ChalkError, OutputLimit, Result, SourceMap, Span, display,
    require_limit, require_output_limit,
)
from .syntax import Function, Parser, Simple, analyze
from .vm import Machine

MAX_ENTRIES = 256


@dataclass(slots=True)
class _Attempt:
    """Temporary execution state used only while a submission is active."""
    machine: Machine | None = None
    calls: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ConsoleFailure:
    """Immutable failure details. Keep no mutable machine or exception traceback."""
    source: str
    phase: str
    message: str
    span: Span
    step: int | None
    pc: int | None
    op: str | None
    stack: tuple[int, ...]
    discarded_outputs: int
    calls: tuple[str, ...]

    @classmethod
    def _capture(cls, raw: str, error: ChalkError, attempt: _Attempt) -> ConsoleFailure:
        vm = attempt.machine
        details = ((vm.steps + 1, vm.pc, vm.instruction.op, vm.stack, vm.output_count)
                   if vm is not None else (None, None, None, (), 0))
        return cls(raw[:MAX_SOURCE], error.phase, error.message, error.span,
                   *details, attempt.calls)

    def render(self) -> str:
        report = ChalkError(self.phase, self.message, self.span).render(self.source, "<console>")
        if self.step is None:
            return report + "\n  stopped before execution"
        lines = [report, f"  #{self.step}  pc={self.pc}  {self.op}  stack={list(self.stack)}"]
        if self.calls:
            lines.append("  calls  " + " -> ".join(self.calls))
        lines.append(f"  entry rolled back  discarded prints={self.discarded_outputs}")
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class _Entry:
    body: str
    before: dict[str, int]
    declarations: int
    instructions: int
    definitions: bool
    constants: frozenset[str]


def _normalize(raw: str) -> tuple[str, int, bool]:
    """Return source, inserted print length and definition-only status."""
    parser = Parser(raw)
    if parser.here.kind == "eof":
        return "", 0, False
    head, second = parser.tokens[:2]
    if head.text == "input" and second.kind == "id":
        raise ChalkError("console", "use let to supply console values", head.span)
    assignment = head.kind == "id" and second.kind == "="
    definitions = head.text == "fn" and second.kind == "id"
    constant = head.text == "const" and second.kind == "id"
    statement = (definitions or assignment or constant
                 or head.kind in ("print", "let", "assert", "{", "if", "while"))
    prefix = "" if statement else "print "
    if not statement:
        parser.expression()
        if parser.here.kind == ";":
            parser.take()
        parser.take("eof")
    last = parser.tokens[-2]
    if last.kind not in (";", "}", "{"):
        end = last.span.end
        raw = raw[:end] + ";" + raw[end:]
    body = prefix + raw.rstrip("\r\n") + "\n"
    if definitions:
        for stmt in Parser(body).parse():
            if not isinstance(stmt, Function):
                raise ChalkError("console", "submit definitions separately from statements", stmt.span)
    return body, len(prefix), definitions


class Console:
    """Commit successful entries and retain a bounded undo log of bindings."""

    def __init__(self, *, limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
                 optimize: bool = False, output_limit: int | None = None):
        require_limit(limit)
        require_limit(total_limit)
        require_output_limit(output_limit)
        self._output_limit = output_limit
        if type(optimize) is not bool:
            raise TypeError("optimize must be a boolean")
        self._limit = limit
        self._total_limit = total_limit
        self._optimize = optimize
        self.reset()

    def reset(self) -> None:
        self._entries: list[_Entry] = []
        self._last_failure: ConsoleFailure | None = None
        self._variables: dict[str, int] = {}
        self._constants: frozenset[str] = frozenset()
        self._remaining = self._total_limit
        self._declarations = self._characters = 0
        self._instructions = 1  # The combined program has one HALT.

    @property
    def source(self) -> str:
        return "".join(e.body for e in self._entries)

    @property
    def variables(self) -> dict[str, int]:
        return dict(self._variables)

    @property
    def last_failure(self) -> ConsoleFailure | None:
        """Most recent failed submission since reset, independent of undo."""
        return self._last_failure

    @property
    def constants(self) -> frozenset[str]:
        """The names of currently committed, read-only top-level bindings."""
        return self._constants

    @property
    def remaining(self) -> int:
        return self._remaining

    @property
    def count(self) -> int:
        return len(self._entries)

    def undo(self) -> None:
        if not self._entries:
            raise ValueError("no committed entry to undo")
        entry = self._entries.pop()
        self._variables = entry.before
        self._constants = entry.constants
        self._characters -= len(entry.body)
        self._declarations -= entry.declarations
        self._instructions -= entry.instructions

    def submit(self, raw: str) -> Result:
        """Evaluate one entry. Changes and output commit together on success."""
        attempt = _Attempt()
        try:
            return self._evaluate(raw, attempt)
        except ChalkError as error:
            self._last_failure = ConsoleFailure._capture(raw, error, attempt)
            raise

    def _evaluate(self, raw: str, attempt: _Attempt) -> Result:
        body, extra, definitions = _normalize(raw)
        if not body:
            return Result((), self.variables, 0)
        if not self.remaining:
            raise ChalkError("limit", "console budget exhausted", Span(0, 0))
        if self.count >= MAX_ENTRIES or self._characters + len(body) > MAX_SOURCE:
            raise ChalkError("limit", "console source history is full", Span(0, 0))

        if definitions and any(not e.definitions for e in self._entries):
            raise ChalkError("console", "define functions before the first value or statement",
                             Span(0, min(2, len(raw))))
        library = "".join(e.body for e in self._entries if e.definitions)
        parameters = sum(e.declarations for e in self._entries if e.definitions)
        # Binding old variables as inputs avoids ever replaying earlier PRINTs.
        prelude = library + "".join(f"input {name};\n" for name in self._variables)
        offset = len(prelude) + extra
        try:
            source = prelude + body
            tree = analyze(source, readonly_inputs=self._constants)
            exported = _lower(tree, source, "<console>", None)
            program = _lower(tree, source, "<console>", []) if self._optimize else exported
            declarations = len(program.slots) - len(self._variables) - parameters
            # Exported source must also fit when compiled with default options.
            instructions = len(exported.code) - 2 * len(self._variables) - 1
            if (self._declarations + declarations > MAX_SLOTS
                    or self._instructions + instructions > MAX_CODE):
                raise ChalkError("limit", "combined program exceeds language limits", Span(0, 0))
            machine = Machine(program, inputs=self._variables, limit=min(self._limit, self.remaining),
                              output_limit=self._output_limit)
            attempt.machine = machine
            try:
                result = machine.run()
            except ChalkError as error:
                attempt.calls = tuple(call.name for call in error.calls)
                raise
            finally:
                self._remaining -= machine.spent
        except ChalkError as exc:
            if library and exc.span.start < len(library) and exc.phase == "runtime":
                line, column = SourceMap(library).location(exc.span.start)
                message = f"{exc.message} in saved definition at {line}:{column} (see :source)"
                raise ChalkError(exc.phase, message, Span(0, min(1, len(raw)))) from None
            start = min(len(raw), max(0, exc.span.start - offset))
            end = min(len(raw), max(0, exc.span.end - offset))
            if isinstance(exc, OutputLimit):
                raise OutputLimit(exc.limit, Span(start, end)) from None
            raise ChalkError(exc.phase, exc.message, Span(start, end)) from None

        self._entries.append(_Entry(body, self._variables, declarations, instructions,
                                    definitions, self._constants))
        self._constants = self._constants.union(
            stmt.name.text for stmt in tree.statements
            if isinstance(stmt, Simple) and stmt.head.kind == "const"
        )
        self._characters += len(body)
        self._declarations += declarations
        self._instructions += instructions
        self._variables = dict(result.globals)
        return result

    def listing(self) -> str:
        """Disassemble the exportable session as a single program."""
        return disassemble(compile_source(self.source, "<console>", optimize=self._optimize))


HELP = """:vars        inspect committed variables and remaining budget
:cancel      discard an unfinished multi-line entry
:undo        remove the last successful entry, retaining work charged
:last        inspect the most recent failed submission
:source      show the program made from committed entries
:save FILE   write that program to a new UTF-8 source file
:disasm      disassemble the combined program
:reset       clear variables and history and start a new budget
:help        list commands
:quit        leave the console"""


def _command(console: Console, raw: str, stream: TextIO) -> bool:
    command, *rest = raw.strip().split(None, 1)
    if command == ":save" and rest:
        with Path(rest[0]).open("x", encoding="utf-8", newline="\n") as output:
            output.write(console.source)
        print("source saved", file=stream)
    elif rest:
        raise ValueError("unexpected argument, type :help")
    elif command == ":vars":
        print(f"{console.variables}  remaining={console.remaining}", file=stream)
        if console.constants:
            print("read-only  " + ", ".join(sorted(console.constants)), file=stream)
    elif command == ":last":
        fault = console.last_failure
        print(fault.render() if fault else "no failed entry since reset", file=stream)
    elif command == ":source":
        for number, line in enumerate(console.source.splitlines(), 1):
            print(f"{number:4}  {display(line)}", file=stream)
    elif command == ":undo":
        console.undo()
    elif command == ":disasm":
        print(console.listing(), file=stream)
    elif command == ":reset":
        console.reset()
    elif command == ":help":
        print(HELP, file=stream)
    elif command == ":quit":
        return False
    else:
        raise ValueError("unknown console command, type :help")
    return True


def repl(console: Console, stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    """Read complete entries, including balanced multi-line blocks."""
    pending = []
    # A group counts open parentheses inside one brace level. We track
    # delimiters even after a lexing error, so a pasted block is one entry.
    groups = [0]
    failed = False
    size = 0
    if stdin.isatty():
        print("Chalkstep console. Type :help for commands.", file=stderr)
    while True:
        if stdin.isatty():
            print("... " if pending else ">>> ", end="", file=stderr, flush=True)
        line = stdin.readline(MAX_SOURCE + 1)
        if not line and not pending:
            return int(failed)
        if size + len(line) > MAX_SOURCE:
            raise ChalkError("limit", "console entry is too long", Span(0, 0))
        try:
            if line.strip() == ":cancel":
                print("entry cancelled" if pending else "no pending entry", file=stderr)
                pending.clear()
                groups[:] = [0]
                size = 0
                continue
            if not pending and line.lstrip().startswith(":"):
                if not _command(console, line, stderr):
                    return int(failed)
                continue
            if line:
                pending.append(line)
                size += len(line)
                for symbol in line.partition("//")[0]:
                    if symbol == "{":
                        groups.append(0)
                    elif symbol == "}" and len(groups) > 1:
                        groups.pop()
                    elif symbol == "(":
                        groups[-1] += 1
                    elif symbol == ")" and groups[-1]:
                        groups[-1] -= 1
                if len(groups) > 1 or groups[0]:
                    continue
            result = console.submit("".join(pending))
            for value in result.output:
                print(value, file=stdout, flush=True)
        except ChalkError as exc:
            failed = True
            text = "".join(pending)
            print(exc.render(text, "<console>"), file=stderr)
        except (ValueError, OSError) as exc:
            failed = True
            print(display(str(exc)), file=stderr)
        pending.clear()
        groups[:] = [0]
        size = 0
        if not line:
            return int(failed)
