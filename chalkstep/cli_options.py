"""Task-based command discovery and argument validation for the offline CLI."""
from __future__ import annotations

import argparse
from pathlib import Path
import re

from . import __version__
from .batch import TOTAL_LIMIT
from .control import MAX_REQUESTS
from .invariant import DEFAULT_CHECKS, MAX_CHECKS
from .lessons import MAX_TESTS
from .model import DEFAULT_LIMIT
from .mutation import DEFAULT_MUTANTS, MAX_MUTANTS
from .practice import DEFAULT_COUNT, FOCUS, MAX_QUESTIONS
from .walk import MAX_ROWS
from .tracediff import MAX_CONTEXT


_GROUPS = (
    ("Start here", (
        ("walk", "follow the stack, one instruction at a time"),
        ("repl", "try an expression or a statement in the console"),
        ("learn", "work through the offline exercises"),
        ("practice", "predict instruction results or grade a worksheet"),
    )),
    ("Run a program", (
        ("run", "execute source with the VM or reference interpreter"),
        ("check", "compile and validate source without running"),
        ("batch", "run JSON Lines input cases with a shared budget"),
        ("profile", "measure statement counts, branches and stack use"),
    )),
    ("Debug and inspect", (
        ("debug", "step, set breakpoints, inspect values and rewind"),
        ("resume", "restore a saved session under a host budget"),
        ("control", "drive the debugger with JSON Lines messages"),
        ("check-trace", "compare recorded events with a fresh execution"),
        ("trace-diff", "find the first step where two runs diverge"),
        ("locate", "map a source character to instructions and calls"),
        ("graph", "inspect basic blocks and control-flow cycles"),
        ("explain", "trace possible operand and variable origins at a PC"),
    )),
    ("Write stronger tests", (
        ("test", "check expected output, bindings and errors"),
        ("record", "make a regression suite from JSON Lines inputs"),
        ("compare", "find a small input where two programs disagree"),
        ("crosscheck", "check both VM modes against the reference interpreter"),
        ("invariant", "test a rule on every line visit across an input grid"),
        ("cover", "choose inputs for statement and branch coverage"),
        ("mutate", "measure which operator changes a suite detects"),
        ("strengthen", "find cases for operator changes missed by a suite"),
    )),
    ("Read and edit source", (
        ("lint", "find suspicious names, assignments and control flow"),
        ("tokens", "inspect tokens, comments and source spans"),
        ("tree", "show expression grouping and declaration links"),
        ("symbols", "list declarations or look up a name"),
        ("rename", "change a binding and verify its references"),
        ("format", "format source while preserving comments and tokens"),
        ("optimize", "inspect safe expression rewrites without running"),
    )),
    ("Work with bytecode", (
        ("compile", "write portable JSON or binary bytecode"),
        ("verify", "validate saved bytecode without running"),
        ("exec", "execute verified bytecode"),
        ("disasm", "show instructions or export editable assembly"),
        ("assemble", "resolve labels and verify assembly"),
        ("convert", "convert verified bytecode between binary and JSON"),
        ("bytes", "inspect binary records by offset or PC"),
    )),
)

_COMMANDS = {name: info for _, group in _GROUPS for name, info in group}


def overview() -> str:
    sections = ["Add 'walk' to this launcher for a short example. No input file is required.\n"
                "From the source directory, run 'python3 -m chalkstep walk'."]
    for heading, group in _GROUPS:
        rows = [f"  {name:<13} {info}" for name, info in group]
        sections.append("\n".join([heading, *rows]))
    return "\n\n".join(sections)


def positive(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 18 or int(value) < 1:
        raise argparse.ArgumentTypeError("expected a positive decimal integer (up to 18 digits)")
    return int(value)


def nonnegative(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 18:
        raise argparse.ArgumentTypeError("expected a nonnegative integer up to 18 digits")
    return int(value)


def _add_output_limit(command: argparse.ArgumentParser) -> None:
    command.add_argument("--output-limit", type=nonnegative, metavar="N",
                         help="allow at most N printed integers per run, including zero")


def position(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-9][0-9]{0,8}):([1-9][0-9]{0,8})", value)
    if not match:
        raise argparse.ArgumentTypeError("expected LINE:COLUMN with positive decimal numbers")
    return int(match[1]), int(match[2])


def parser(selected: str | None = None) -> argparse.ArgumentParser:
    """Keep complete discovery and errors, but skip unrelated argument builders."""
    cli = argparse.ArgumentParser(
        prog="chalkstep", allow_abbrev=False, description=overview(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    cli.add_argument("--version", action="version", version=f"Chalkstep {__version__}")
    commands = cli.add_subparsers(dest="command", required=True, metavar="COMMAND",
                                  help="add COMMAND --help to this launcher for options")
    learn = commands.add_parser("learn", description=_COMMANDS["learn"], allow_abbrev=False)
    learn.add_argument("exercise", nargs="?", help="exercise ID or catalog number, omit to list")
    learn.add_argument("--course", metavar="FILE", help="read an offline course instead of the workbook")
    learn.add_argument("--student", action="store_true", help="omit solutions from --export")
    mode = learn.add_mutually_exclusive_group()
    mode.add_argument("--export", type=Path, metavar="NEW", help="export the catalog or one exercise")
    mode.add_argument("--self-check", action="store_true", help="test the starter and worked solution")
    mode.add_argument("--init-all", type=Path, metavar="NEWDIR", help="create a new folder of starters")
    mode.add_argument("--progress", type=Path, metavar="DIR", help="check the answers in a folder")
    learn.add_argument("--limit", type=positive, metavar="N", help="step budget for each case")
    learn.add_argument("--total-limit", type=positive, metavar="N", help="shared budget for all checks")
    mode.add_argument("--hint", type=int, choices=(1, 2), help="show a hint")
    mode.add_argument("--starter", action="store_true", help="print the starter program")
    mode.add_argument("--try", dest="trial", action="store_true",
                      help="test the starter in memory without creating a file")
    mode.add_argument("--solution", action="store_true", help="print a worked solution")
    mode.add_argument("--cases", action="store_true", help="export the test suite to stdout")
    mode.add_argument("--list-cases", action="store_true", help="show names and inputs only")
    learn.add_argument("--case", metavar="NAME", help="with --check or --try, run one named case")
    mode.add_argument("--init", type=Path, metavar="FILE", help="write the starter to a new file")
    mode.add_argument("--check", metavar="FILE", help="check your source file or - for stdin")
    learn.add_argument("--json", action="store_true", help="report grades, progress, instructor checks or case names as JSON")
    learn.add_argument("--explain", action="store_true",
                       help="with --check or --try, explain the first difference per failed case")
    shell = commands.add_parser("repl", description=_COMMANDS["repl"], allow_abbrev=False)
    _add_output_limit(learn)
    _add_output_limit(shell)
    shell.add_argument("--limit", type=positive, default=DEFAULT_LIMIT, metavar="N",
                       help="maximum instructions per entry")
    shell.add_argument("--total-limit", type=positive, default=TOTAL_LIMIT, metavar="N",
                       help="instruction budget until reset")
    shell.add_argument("--optimize", action="store_true", help="simplify source expressions")
    for action, help_text in _COMMANDS.items():
        if selected in _COMMANDS and action != selected:
            continue
        if action in ("learn", "repl"):
            continue
        sub = commands.add_parser(action, description=help_text, allow_abbrev=False)
        if action in ("debug", "resume", "control"):
            help_file = "filename, stdin carries commands"
        elif action == "bytes":
            help_file = "binary bytecode, or - for stdin"
        elif action in ("exec", "verify", "convert"):
            help_file = "binary or JSON bytecode, or - for stdin"
        else:
            help_file = "input file, or - for stdin"
        if action in ("practice", "walk"):
            sub.add_argument("file", metavar="FILE", nargs="?", help="program, omit for a built-in exercise")
        if action == "practice":
            modes = sub.add_mutually_exclusive_group()
            modes.add_argument("--sheet", action="store_true", help="print prompts only")
            modes.add_argument("--answers", metavar="FILE", help="grade reply lines from a file or -")
            sub.add_argument("--json", action="store_true", help="report --sheet or --answers as JSON")
            sub.add_argument("--focus", choices=tuple(FOCUS), default="mixed")
            sub.add_argument("--count", type=positive, default=DEFAULT_COUNT, metavar="N",
                             help=f"up to N questions (default {DEFAULT_COUNT}, max {MAX_QUESTIONS})")
        elif action == "walk":
            units = sub.add_mutually_exclusive_group()
            units.add_argument("--statements", action="store_true",
                               help="group instructions between visits to statement markers")
            units.add_argument("--at", type=positive, metavar="LINE",
                               help="tabulate the state at each visit to a source line")
            sub.add_argument("--value", action="append", metavar="EXPR",
                             help="read-only column for --at, repeat up to eight times")
            sub.add_argument("--start", type=positive, default=1, metavar="N",
                             help="first one-based step, statement visit or line hit to show")
            sub.add_argument("--count", type=positive, default=20, metavar="N",
                             help=f"show up to N rows (default 20, max {MAX_ROWS})")
            sub.add_argument("--json", action="store_true", help="emit the annotated events as JSON")
        elif action == "debug":
            sub.add_argument("file", metavar="FILE", nargs="?",
                             help="omit with --lesson to load its starter, or choose --example")
        else:
            sub.add_argument("file", metavar="FILE", help=help_file)
        if action in ("trace-diff", "invariant", "walk", "run", "compile", "check", "debug", "control", "profile", "batch", "disasm", "graph", "explain", "locate", "practice", "test", "check-trace", "compare", "record", "cover"):
            sub.add_argument("--optimize", action="store_true", help="simplify source expressions")
        if action == "bytes":
            selector = sub.add_mutually_exclusive_group()
            selector.add_argument("--pc", type=nonnegative, metavar="PC", help="show instruction fields")
            selector.add_argument("--offset", type=nonnegative, metavar="N", help="find the record at byte N")
            selector.add_argument("--all", action="store_true", help="show every record")
            sub.add_argument("--json", action="store_true", help="emit the byte table as JSON")
        if action == "check":
            sub.add_argument("--asm", action="store_true", help="validate an assembly listing")
            sub.add_argument("--suggest", action="store_true",
                             help="offer one checked edit for a source error")
        if action in ("check", "verify"):
            sub.add_argument("--json", action="store_true", help="emit verification facts or failure paths")
            sub.add_argument("--worklist", action="store_true", help="trace the verifier's FIFO queue")
            sub.add_argument("--start", type=positive, metavar="N", help="first worklist visit")
            sub.add_argument("--count", type=positive, metavar="N", help="worklist page size, up to 256")
        if action == "record":
            sub.add_argument("cases", metavar="ROWS", help="JSON Lines of input objects")
            sub.add_argument("-o", "--output", type=Path, help="write a new file instead of stdout")
            sub.add_argument("--globals", action="store_true", help="require exact final bindings")
        if action == "crosscheck":
            sub.add_argument("--json", action="store_true", help="emit the engine comparison as JSON")
        if action == "invariant":
            sub.add_argument("line", type=positive, metavar="LINE", help="line breakpoint to check")
            sub.add_argument("predicate", metavar="EXPR", help="read-only expression that should be nonzero")
            sub.add_argument("--max-checks", type=positive, default=DEFAULT_CHECKS, metavar="N",
                             help=f"predicate budget (default {DEFAULT_CHECKS}, max {MAX_CHECKS})")
            sub.add_argument("--save-session", type=Path, metavar="NEW",
                             help="save a stopped session for a counterexample or fault")
            sub.add_argument("--json", action="store_true", help="emit the grid result as JSON")
        if action in ("invariant", "crosscheck", "compare", "cover", "strengthen"):
            sub.add_argument("--range", action="append", default=[], dest="ranges",
                             metavar="NAME=A..B", help="inclusive range or single value, repeat per input")
        if action == "cover":
            sub.add_argument("-o", "--output", metavar="NEW", type=Path,
                             help="write selected JSON Lines inputs to a new file")
            sub.add_argument("--max-cases", type=positive, default=MAX_TESTS, metavar="N",
                             help=f"select up to {MAX_TESTS} successful input rows")
            sub.add_argument("--json", action="store_true", help="emit the coverage search report")
        if action == "compare":
            sub.add_argument("--save-case", type=Path, metavar="NEW",
                             help="on a difference, record the left result in a new suite")
            sub.add_argument("other", metavar="OTHER", help="second program, or -")
            sub.add_argument("--globals", action="store_true", help="also compare final bindings")
            sub.add_argument("--json", action="store_true", help="emit the comparison as JSON")
        if action == "tree":
            sub.add_argument("location", nargs="?", type=position, metavar="LINE:COLUMN",
                             help="show only nodes enclosing this character")
            sub.add_argument("--json", action="store_true", help="emit flat syntax tree nodes")
        if action == "tokens":
            sub.add_argument("--json", action="store_true", help="emit all tokens as JSON")
        if action == "format":
            dest = sub.add_mutually_exclusive_group()
            dest.add_argument("--check", action="store_true", help="exit 3 if formatting would change")
            dest.add_argument("-o", "--output", type=Path, help="write a new file instead of stdout")
        if action == "symbols":
            sub.add_argument("location", nargs="?", type=position, metavar="LINE:COLUMN")
            sub.add_argument("--json", action="store_true", help="emit declaration and use locations")
        if action == "rename":
            sub.add_argument("location", type=position, metavar="LINE:COLUMN")
            sub.add_argument("replacement", metavar="NAME", help="new name for this declaration")
            sub.add_argument("-o", "--output", type=Path, help="write a new file instead of stdout")
        if action == "trace-diff":
            sub.add_argument("other", metavar="OTHER", help="second program, or -")
            sub.add_argument("--context", metavar="N", type=nonnegative, default=3,
                             help=f"show up to N earlier pairs (default 3, max {MAX_CONTEXT})")
            sub.add_argument("--instructions", action="store_true", help="also compare PC, opcode and operand")
            sub.add_argument("--json", action="store_true", help="emit exact transition pairs")
        if action == "check-trace":
            sub.add_argument("recording", metavar="TRACE", help="JSON Lines recording, or -")
            sub.add_argument("--prefix", action="store_true", help="allow a nonempty matching prefix")
            sub.add_argument("--json", action="store_true", help="emit the comparison as JSON")
        if action == "lint":
            sub.add_argument("--json", action="store_true", help="emit diagnostics as JSON")
            sub.add_argument("--strict", action="store_true", help="exit 3 on warnings")
        if action == "optimize":
            sub.add_argument("--json", action="store_true", help="emit a JSON comparison")
        if action == "resume":
            _add_output_limit(sub)
            sub.add_argument("--limit", type=positive, default=DEFAULT_LIMIT, metavar="N",
                             help="maximum allowed saved instruction budget")
        if action in ("trace-diff", "walk", "graph", "explain", "locate", "practice", "debug", "control"):
            formats = sub.add_mutually_exclusive_group()
            formats.add_argument("--bytecode", action="store_true", help="read verified bytecode")
            formats.add_argument("--asm", action="store_true", help="read assembly")
        if action == "locate":
            sub.add_argument("location", type=position, metavar="LINE:COLUMN")
            sub.add_argument("--json", action="store_true", help="emit matching addresses and frame links")
        if action in ("graph", "explain"):
            output = sub.add_mutually_exclusive_group()
            output.add_argument("--json", action="store_true", help="emit machine-readable facts")
            if action == "graph":
                output.add_argument("--dot", action="store_true", help="emit Graphviz DOT text")
            else:
                sub.add_argument("pc", metavar="PC", type=int, help="zero-based instruction address")
                sub.add_argument("--guards", action="store_true",
                                 help="find the branches controlling this instruction")
                sub.add_argument("--branch", type=nonnegative, metavar="JZ_PC",
                                 help="show example HALT paths for a specific JZ, implies --guards")
        if action in ("disasm", "batch", "profile", "test", "check-trace", "compare", "record", "cover"):
            sub.add_argument("--bytecode", action="store_true", help="open bytecode instead of source")
        if action in ("trace-diff", "walk", "run", "exec", "debug", "control", "profile", "practice", "check-trace"):
            sub.add_argument("--input", action="append", default=[], metavar="NAME=INTEGER",
                             help="bind one declared input (repeatable)")
        if action == "batch":
            sub.add_argument("cases", metavar="CASES", help="UTF-8 JSON Lines file or -")
        if action == "profile":
            sub.add_argument("--cases", metavar="CASES", help="aggregate a JSON Lines batch")
            sub.add_argument("--json", action="store_true", help="emit the full report as JSON")
            sub.add_argument("--require-complete", action="store_true",
                             help="exit 3 if statements or branch outcomes are missing")
        if action == "strengthen":
            sub.add_argument("-o", "--output", type=Path, metavar="NEW",
                             help="save a new expanded suite on a complete search with suggestions")
            sub.add_argument("--globals", action="store_true", help="also compare final bindings")
        if action in ("mutate", "strengthen"):
            sub.add_argument("suite", metavar="SUITE", help="test document or -")
            sub.add_argument("--max-mutants", type=positive, default=DEFAULT_MUTANTS, metavar="N",
                             help=f"try the first N operators (default {DEFAULT_MUTANTS}, max {MAX_MUTANTS})")
            sub.add_argument("--strict", action="store_true", help="exit 3 if any change survives")
            sub.add_argument("--json", action="store_true", help="emit the full trial report")
        if action == "test":
            sub.add_argument("suite", metavar="SUITE", help="test document or -")
            sub.add_argument("--case", metavar="NAME", help="run only the exact named case")
            sub.add_argument("--explain", action="store_true",
                             help="show the operations behind each incorrect value or fault")
            sub.add_argument("--json", action="store_true", help="emit the complete JSON report")
            sub.add_argument("--require-complete", action="store_true",
                             help="exit 3 if a statement or branch outcome was missed")
        if action in ("invariant", "crosscheck", "batch", "profile", "test", "compare", "record", "cover", "mutate", "strengthen"):
            sub.add_argument("--total-limit", type=positive, default=TOTAL_LIMIT, metavar="N",
                             help=f"shared work cap (default {TOTAL_LIMIT})")
        if action in ("trace-diff", "invariant", "crosscheck", "walk", "run", "exec", "debug", "control", "batch", "practice", "profile", "test", "check-trace", "compare", "record", "cover", "mutate", "strengthen"):
            _add_output_limit(sub)
            sub.add_argument("--limit", type=positive, default=DEFAULT_LIMIT, metavar="N",
                             help=f"step budget (default {DEFAULT_LIMIT})")
        if action in ("run", "exec"):
            opts = sub.add_mutually_exclusive_group()
            opts.add_argument("--trace", action="store_true", help="stream instruction JSON to stderr")
            if action == "run":
                opts.add_argument("--reference", action="store_true", help="walk the syntax tree")
        if action == "disasm":
            sub.add_argument("--asm", action="store_true", help="emit reassemblable stack code")
        if action in ("compile", "assemble", "convert"):
            sub.add_argument("-o", "--output", required=True, type=Path, help="new bytecode file")
            if action == "convert":
                sub.add_argument("--to", choices=("json", "binary"), required=True, help="destination format")
            else:
                sub.add_argument("--binary", action="store_true", help="write compact binary instead of JSON")
        if action in ("debug", "resume"):
            sub.add_argument("--start-step", type=positive, metavar="N",
                             help="begin immediately before dynamic step N, ignoring earlier stops")
        if action in ("debug", "walk", "resume"):
            fixture = sub.add_mutually_exclusive_group()
            if action != "resume":
                fixture.add_argument("--example", choices=("walk", "practice"),
                                     help="use a built-in program without a file")
            fixture.add_argument("--suite", metavar="FILE", help="bind inputs from a saved test suite")
            fixture.add_argument("--lesson", metavar="ID", help="select an exercise by ID or catalog number")
            sub.add_argument("--course", metavar="FILE", help="use --lesson from a custom course")
            sub.add_argument("--case", metavar="NAME", help="select one exact case by name")
        if action == "control":
            sub.add_argument("--max-requests", type=positive, metavar="N", default=MAX_REQUESTS,
                             help=f"session request budget, up to {MAX_REQUESTS}")
        if action in ("debug", "control"):
            sub.add_argument("--history", type=nonnegative, metavar="N", default=4096,
                             help="retain up to N undo steps, 0 to 65536 (default 4096)")
        if action == "debug":
            sub.add_argument("--break-pc", action="append", type=int, default=[], metavar="PC",
                             help="pause before an opcode at its zero-based address (repeatable)")
            sub.add_argument("--when", action="append", default=[], metavar="LINE=EXPR",
                             help="conditional source breakpoint (repeatable)")
            sub.add_argument("--watch", action="append", default=[], metavar="NAME",
                             help="stop when a slot with NAME changes (repeatable)")
            sub.add_argument("--break", action="append", type=positive, dest="breaks", default=[],
                             metavar="LINE", help="stop at statement starts on LINE (repeatable)")
    return cli
