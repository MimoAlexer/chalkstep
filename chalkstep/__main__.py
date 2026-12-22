"""The source-tree entry point: python3 -m chalkstep --help."""
from __future__ import annotations

import json
import re
import sys
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

from . import compile_source, disassemble, dumps, interpret
from .cli_options import parser
from .binary import decode_program, pack
from .binarymap import BinaryMap, render_bytes
from .addresses import locate
from .assembly import assemble, to_assembly
from .case_debug import assess_fault
from .compiler import compare_optimization
from .compare import compare_programs, render_comparison
from .batch import TOTAL_LIMIT, Batch, records
from .console import Console, repl
from .control import control_session, startup_error, write_reply
from .course import MAX_COURSE, dump_course, load_course
from .coursecheck import check_course, render_check
from .crosscheck import crosscheck, render_crosscheck
from .cover import cover_inputs, render_cover, rows_text
from .debugger import debug_session
from .flow import FlowGraph
from .guards import render_guards
from .inputs import InputMismatch
from .invariant import check_invariant, render_invariant
from .lint import lint
from .layout import format_source, scan
from .format import MAX_FILE
from .lessons import MAX_SUITE, Case, load_cases, render_suite, run_suite
from .model import (
    DEFAULT_LIMIT, MAX_INT, MAX_SOURCE, MIN_INT, ChalkError, SourceMap, Span, display,
)
from .mutation import mutate, render_mutations
from .practice import (
    DEMO, interact, practice, render_grade, render_sheet, replies,
)
from .profile import Profile
from .progress import course_progress, read_answers, render_progress, write_starters
from .record import input_rows, record_suite
from .session import MAX_SESSION, restore_session
from .strengthen import render_strength, strengthen
from .suggestions import checked_edit
from .symbols import SourceIndex
from .table import render_table, trace_table
from .tracecheck import check_trace, error_record, trace_record
from .tracediff import render_diff, trace_diff
from .tree import SyntaxTree
from .verify import VerificationError, verify
from .vm import Machine
from .walk import EXAMPLE, render_walk, walk
from .statementwalk import render_statements, statement_walk
from .workbook import Lesson, lesson, workbook
from .worklist import VerificationLog


def _ranges(values: list[str]) -> dict[str, tuple[int, int]]:
    ranges = {}
    pattern = r"([a-zA-Z_][a-zA-Z0-9_]{0,63})=([+-]?[0-9]{1,19})(?:\.\.([+-]?[0-9]{1,19}))?"
    for raw in values:
        match = re.fullmatch(pattern, raw)
        if not match:
            raise ValueError("--range expects NAME=FIRST..LAST or NAME=VALUE")
        key, lo, hi = match.groups()
        if key in ranges:
            raise ValueError(f"duplicate --range for '{key}'")
        ranges[key] = (int(lo), int(hi if hi is not None else lo))
    return ranges


def _bindings(values: list[str]) -> dict[str, int]:
    inputs = {}
    for item in values:
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}=[+-]?[0-9]{1,19}", item):
            raise ValueError("--input expects NAME=INTEGER")
        name, raw = item.split("=")
        if name in inputs:
            raise ValueError(f"duplicate --input for '{name}'")
        if not MIN_INT <= int(raw) <= MAX_INT:
            raise ValueError(f"input '{name}' is outside the signed 64-bit range")
        inputs[name] = int(raw)
    return inputs


def _read_bytes(path: str, bytecode: bool) -> bytes:
    # Bound reads even when consuming a pipe or a misleadingly small file.
    cap = MAX_FILE if bytecode else 4 * MAX_SOURCE
    if path == "-":
        raw = sys.stdin.buffer.read(cap + 1)
    else:
        with open(path, "rb") as stream:
            raw = stream.read(cap + 1)
    if len(raw) > cap:
        message = "bytecode exceeds 4 MiB" if bytecode else f"source exceeds {MAX_SOURCE} characters"
        raise ChalkError("limit", message, Span(0, 0))
    return raw


def _read_source(path: str) -> str:
    return _read_bytes(path, False).decode("utf-8")


def _read_suite(path: str) -> str:
    stream = nullcontext(sys.stdin.buffer) if path == "-" else open(path, "rb")
    with stream as document:
        raw = document.read(MAX_SUITE + 1)
    if len(raw) > MAX_SUITE:
        raise ChalkError("limit", "suite exceeds 1 MiB", Span(0, 0))
    return raw.decode("utf-8")


def _catalog(path: str | None):
    if path is None:
        return workbook()
    if path == "-":
        raise ValueError("--course requires a filename")
    with open(path, "rb") as stream:
        raw = stream.read(MAX_COURSE + 1)
    if len(raw) > MAX_COURSE:
        raise ChalkError("course", "course exceeds 1 MiB", Span(0, 0))
    return load_course(raw.decode("utf-8"))


def _choose_case(args) -> tuple[Case | None, Lesson | None]:
    """Read the exercise once, pairing any starter with that exact suite."""
    if args.course is not None and args.lesson is None:
        raise ValueError("--course requires --lesson")
    if args.suite is None and args.lesson is None:
        if args.case is not None:
            raise ValueError("--case requires --suite or --lesson")
        return None, None
    if args.suite == "-":
        raise ValueError("--suite requires a file, use a saved suite")
    if getattr(args, "input", []):
        raise ValueError("use either case inputs or --input")
    exercise = (lesson(args.lesson, course=_catalog(args.course))
                if args.lesson is not None else None)
    cases = load_cases(exercise.suite if exercise else _read_suite(args.suite))
    if args.case is None:
        if len(cases) == 1:
            return cases[0], exercise
        raise ValueError("select a test using --case NAME")
    for item in cases:
        if item.name == args.case:
            return item, exercise
    raise ValueError("no case with that name")


def _write_source(source: str, output: Path | None) -> None:
    encoded = source.encode("utf-8")
    if output is None:
        sys.stdout.buffer.write(encoded)
    else:
        with output.open("xb") as stream:
            stream.write(encoded)


def _profile(program, args, inputs: dict[str, int]) -> int:
    profile = Profile(program)
    errors = []
    if args.cases is not None:
        if inputs:
            raise ValueError("choose either --cases or --input")
        batch = Batch(program, limit=args.limit, total_limit=args.total_limit, profile=profile,
                      output_limit=args.output_limit)
        cases = nullcontext(sys.stdin.buffer) if args.cases == "-" else open(args.cases, "rb")
        with cases as stream:
            for row in records(batch, stream):
                if "error" in row:
                    errors.append({"case": row["case"], **row["error"]})
    else:
        try:
            profile.run(inputs=inputs, limit=min(args.limit, args.total_limit),
                        output_limit=args.output_limit)
        except ChalkError as exc:
            errors.append({"case": 1, "phase": exc.phase, "message": exc.message,
                           "start": exc.span.start, "end": exc.span.end})
    report = profile.report()
    if args.json:
        print(json.dumps(report | {"errors": errors}, separators=(",", ":")))
    else:
        print(profile.render())
        for error in errors:
            print(f"case {error['case']}  {error['phase']}  {display(error['message'])}",
                  file=sys.stderr)
    if errors:
        return 1
    if args.require_complete and not report["summary"]["complete"]:
        return 3
    return 0


def _control_stream():
    # A buffered writer can retry a broken pipe during interpreter shutdown,
    # overriding the documented exit status. The controller handles short writes.
    stream = sys.stdout.buffer
    return getattr(stream, "raw", stream)


def _control_failure(error: dict, status: int) -> int:
    try:
        write_reply(_control_stream(), startup_error(error))
    except OSError:
        return 2
    return status


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    cli = parser(arguments[0] if arguments else None)
    if not arguments:
        cli.print_help()
        return 0
    args = cli.parse_args(arguments)
    action = args.command
    path = getattr(args, "file", None) or getattr(args, "check", None)
    name = "<console>" if path is None else (path if path != "-" else "<stdin>")
    source = ""
    log = None
    try:
        if action in ("verify", "check"):
            if args.worklist:
                log = VerificationLog(start=args.start or 1, count=args.count or 20)
            elif args.start is not None or args.count is not None:
                raise ValueError("--start and --count require --worklist")
        if action == "learn":
            grading = args.trial or args.check is not None
            if args.explain and not grading:
                raise ValueError("--explain requires --check or --try")
            reviewing = args.progress is not None
            if args.exercise is not None and (reviewing or args.init_all is not None):
                raise ValueError("--init-all and --progress use the whole catalog, omit the exercise")
            if args.json and not (grading or reviewing or args.list_cases or args.self_check):
                raise ValueError("--json requires --check, --try, --progress, --self-check or --list-cases")
            if (args.limit or args.total_limit or args.output_limit is not None) and not (
                    args.self_check or grading or reviewing):
                raise ValueError("budgets require --check, --try, --progress or --self-check")
            budgets = dict(limit=args.limit or DEFAULT_LIMIT, total_limit=args.total_limit or TOTAL_LIMIT,
                           output_limit=args.output_limit)
            if args.case is not None and not grading:
                raise ValueError("--case requires --check or --try")
            if args.student and args.export is None:
                raise ValueError("--student requires --export")
            name = args.course or "<workbook>"
            items = _catalog(args.course)
            if args.init_all is not None:
                write_starters(args.init_all, items)
                print(f"Created {len(items)} starter files in {display(str(args.init_all))}")
                return 0
            if reviewing:
                answers = read_answers(args.progress, items)
                report = course_progress(answers, course=items, **budgets)
                print(json.dumps(report) if args.json else render_progress(report))
                return {"solved": 0, "failed": 1, "incomplete": 3}[report["status"]]
            if args.self_check:
                selected = items if args.exercise is None else (lesson(args.exercise, course=items),)
                report = check_course(selected, **budgets)
                print(json.dumps(report) if args.json else render_check(report))
                return {"verified": 0, "failed": 1, "inconclusive": 3, "unverified": 3}[report["status"]]
            if args.export is not None:
                selected = items if args.exercise is None else (lesson(args.exercise, course=items),)
                content = dump_course(selected, include_solutions=not args.student)
                _write_source(content, None if args.export == Path("-") else args.export)
                return 0
            if args.exercise is None:
                if any((args.init, grading, args.starter, args.solution, args.cases, args.hint,
                        args.list_cases)):
                    raise ValueError("provide an exercise ID or number, use learn to list exercises")
                for index, item in enumerate(items, 1):
                    print(f"{index}. {item.id:12} {item.title}")
                command = "learn --course COURSE" if args.course else "learn"
                print(f"\nUse the same launcher with '{command} 1' or '{command} {items[0].id}'.")
                if args.course:
                    print("Replace COURSE with your course filename.")
                return 0
            item = lesson(args.exercise, course=items)
            if args.list_cases:
                rows = [{"name": c.name, "inputs": c.inputs} for c in load_cases(item.suite)]
                if args.json:
                    print(json.dumps({"exercise": item.id, "cases": rows}))
                else:
                    for row in rows:
                        values = " ".join(f"{k}={v}" for k, v in row["inputs"].items())
                        print(f"{row['name']}  {values}".rstrip())
                return 0
            if grading:
                if args.trial:
                    name, source = f"<{item.id} starter>", item.starter
                else:
                    name = args.check if args.check != "-" else "<stdin>"
                    source = _read_source(args.check)
                program = compile_source(source, name)
                source, name = "", args.course or "<workbook>"
                report = run_suite(program, item.suite, case=args.case, explain=args.explain, **budgets)
                print(json.dumps(report) if args.json else render_suite(report))
                failed = report["summary"]["passed"] != report["summary"]["total"]
                if args.trial and failed and not args.json:
                    command = "learn --course COURSE" if args.course else "learn"
                    print(f"\nThis is the starter. Try '{command} {item.id} --hint 1'.")
                    if args.course:
                        print("Replace COURSE with your course filename.")
                return int(failed)
            if args.init is not None:
                with args.init.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(item.starter)
            elif args.hint:
                print(item.hints[args.hint - 1])
            elif args.starter or args.solution or args.cases:
                if args.solution and item.solution is None:
                    raise ValueError("this exercise does not include a worked solution")
                content = item.starter if args.starter else item.solution if args.solution else item.suite
                print(content, end="")
            else:
                print(item.describe(custom=args.course is not None))
            return 0
        if action == "repl":
            console = Console(limit=args.limit, total_limit=args.total_limit, optimize=args.optimize,
                              output_limit=args.output_limit)
            return repl(console, sys.stdin, sys.stdout, sys.stderr)
        if action in ("debug", "resume", "control") and args.file == "-":
            raise ValueError(f"{action} requires a file, stdin is reserved for commands")
        selected = exercise = None
        if action in ("debug", "walk", "resume"):
            if getattr(args, "example", None) and args.file is not None:
                raise ValueError("use either a file or --example")
            if args.file is None and args.suite is not None:
                raise ValueError("--suite requires a program file")
            if action == "debug" and args.file is None and not (args.lesson or args.example):
                raise ValueError("debug requires a file, --lesson or --example")
            program_name = name
            name = args.suite or args.course or "<workbook>"
            selected, exercise = _choose_case(args)
            name = program_name
        if action == "resume":
            with open(args.file, "rb") as stream:
                raw = stream.read(MAX_SESSION + 1)
            if len(raw) > MAX_SESSION:
                raise ChalkError("limit", "session exceeds 8 MiB", Span(0, 0))
            restored = restore_session(raw.decode("utf-8"), max_limit=args.limit,
                                       max_output=args.output_limit)
            return debug_session(restored, sys.stdin, sys.stdout, sys.stderr, case=selected,
                                 start_step=args.start_step)
        if action == "bytes":
            index = BinaryMap(_read_bytes(args.file, True))
            report = index.report(offset=args.offset, pc=args.pc, include_all=args.all)
            print(json.dumps(report, separators=(",", ":")) if args.json else render_bytes(report))
            return 0
        if action in ("compare", "trace-diff") and args.file == args.other == "-":
            raise ValueError("the two programs cannot both use stdin")
        if action == "check-trace" and args.file == args.recording == "-":
            raise ValueError("program and recording cannot both use stdin")
        if action in ("test", "mutate", "strengthen") and args.file == args.suite == "-":
            raise ValueError("source and suite cannot both use stdin")
        if action in ("batch", "profile", "record") and args.file == args.cases == "-":
            raise ValueError("source and cases cannot both use stdin")
        inputs = selected.inputs if selected else _bindings(getattr(args, "input", []))
        bytecode = action in ("exec", "verify", "convert") or getattr(args, "bytecode", False)
        optimize = getattr(args, "optimize", False)
        reading_asm = action in ("trace-diff", "check", "walk", "graph", "explain", "locate", "practice", "debug", "control") and args.asm
        if action == "check" and args.suggest and reading_asm:
            raise ValueError("--suggest requires language source")
        if optimize and (bytecode or reading_asm or getattr(args, "reference", False)):
            raise ValueError("--optimize requires language source and the compiler")
        if action == "practice":
            if args.json and not (args.sheet or args.answers is not None):
                raise ValueError("--json requires --sheet or --answers")
            if args.file == "-" and not args.sheet and args.answers in (None, "-"):
                raise ValueError("stdin cannot carry both a program and answers")
        if action in ("walk", "practice", "debug"):
            if args.file is None and (bytecode or reading_asm):
                raise ValueError("--bytecode and --asm require a program file")
        if bytecode:
            program = decode_program(_read_bytes(args.file, True), log=log)
            source = program.source
            name = program.name
        else:
            if action in ("walk", "practice", "debug") and args.file is None:
                if exercise is not None:
                    text, name = exercise.starter, f"<{exercise.id} starter>"
                else:
                    example = getattr(args, "example", None) or action
                    text, name = (DEMO if example == "practice" else EXAMPLE), f"<{example}>"
            else:
                text = _read_source(args.file)
            source = text
            if action == "crosscheck":
                report = crosscheck(source, _ranges(args.ranges), name, limit=args.limit,
                                    total_limit=args.total_limit, output_limit=args.output_limit)
                print(json.dumps(report) if args.json else render_crosscheck(report))
                return {"agree": 0, "different": 1, "inconclusive": 3}[report["status"]]
            if action in ("mutate", "strengthen"):
                source, name = "", args.suite
                suite = _read_suite(args.suite)
                source, name = text, args.file if args.file != "-" else "<stdin>"
                budgets = dict(limit=args.limit, total_limit=args.total_limit,
                               output_limit=args.output_limit, max_mutants=args.max_mutants)
                try:
                    if action == "strengthen":
                        report = strengthen(source, suite, _ranges(args.ranges), name, **budgets,
                                            include_globals=args.globals, capture=args.output is not None)
                        if "suite" in report:
                            _write_source(report.pop("suite"), args.output)
                            report["saved_suite"] = str(args.output)
                        render = render_strength
                        missed = report["summary"]["agree"]
                    else:
                        report = mutate(source, suite, name, **budgets)
                        render = render_mutations
                        missed = report["summary"]["survived"]
                except ChalkError as error:
                    if error.phase == "suite":
                        source, name = "", args.suite
                    raise
                print(json.dumps(report) if args.json else render(report))
                if report["status"] == "baseline-failed":
                    return 1
                return 3 if report["status"] != "complete" or args.strict and missed else 0
            if action == "tree":
                tree = SyntaxTree(source)
                print(json.dumps(tree.report(args.location)) if args.json else tree.render(args.location))
                return 0
            if action == "tokens":
                mapping = SourceMap(source)
                rows = []
                for token in scan(source):
                    line, column = mapping.location(token.span.start)
                    if args.json:
                        rows.append(asdict(token) | {"line": line, "column": column})
                    else:
                        where = f"{line}:{column}"
                        limits = f"[{token.span.start},{token.span.end})"
                        print(f"{where:10} {limits:14} {token.kind:10} {token.text!r}")
                if args.json:
                    print(json.dumps({"tokens": rows}))
                return 0
            if action == "format":
                result = format_source(source)
                if args.check:
                    print("formatted" if result == source else "would format")
                    return 0 if result == source else 3
                _write_source(result, args.output)
                return 0
            if action == "symbols":
                index = SourceIndex(source)
                selection = (index.find(*args.location),) if args.location else index.symbols
                if args.json:
                    print(json.dumps({"symbols": [asdict(symbol) for symbol in selection]}))
                else:
                    for symbol in selection:
                        print(symbol.render(details=bool(args.location)))
                return 0
            if action == "rename":
                result = SourceIndex(source).rename(*args.location, args.replacement)
                _write_source(result, args.output)
                return 0
            if action == "lint":
                warnings = lint(source, name)
                if args.json:
                    print(json.dumps({"count": len(warnings),
                                      "diagnostics": [asdict(d) for d in warnings]}))
                else:
                    mapping = SourceMap(source)
                    for warning in warnings:
                        print(warning.render(mapping, name))
                    print(f"{len(warnings)} warning" + ("" if len(warnings) == 1 else "s"))
                return 3 if warnings and args.strict else 0
            if action == "optimize":
                comparison = compare_optimization(source, name)
                print(json.dumps(comparison.report()) if args.json else comparison.render())
                return 0
            if action == "run" and args.reference:
                for value in interpret(source, limit=args.limit, inputs=inputs,
                                       output_limit=args.output_limit).output:
                    print(value)
                return 0
            if action == "assemble" or reading_asm:
                program = assemble(source, name, log=log)
            else:
                program = compile_source(source, name, optimize=optimize)

        if action == "invariant":
            report = check_invariant(program, args.line, args.predicate, _ranges(args.ranges),
                                     limit=args.limit, total_limit=args.total_limit,
                                     output_limit=args.output_limit, max_checks=args.max_checks,
                                     session=args.save_session is not None)
            if "session" in report:
                with args.save_session.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(report.pop("session"))
                report["saved"] = str(args.save_session)
            print(json.dumps(report) if args.json else render_invariant(report))
            if report["status"] in ("inconclusive", "unreached"):
                return 3
            return 0 if report["status"] == "holds" else 1
        if action == "walk":
            options = dict(inputs=inputs, start=args.start, count=args.count,
                           limit=args.limit, output_limit=args.output_limit)
            if args.at is not None:
                report = trace_table(program, args.at, args.value or [], **options)
                render = render_table
            else:
                if args.value:
                    raise ValueError("--value requires --at LINE")
                collect = statement_walk if args.statements else walk
                render = render_statements if args.statements else render_walk
                report = collect(program, **options)
            print(json.dumps(report) if args.json else render(report))
            return 1 if report["status"] == "fault" else 0
        if action == "practice":
            deck = practice(program, inputs=inputs, focus=args.focus, count=args.count,
                            limit=args.limit, output_limit=args.output_limit)
            if args.sheet:
                print(json.dumps(deck.sheet()) if args.json else render_sheet(deck))
                return 0 if deck.questions else 3
            if args.answers is None:
                report = interact(deck, sys.stdin, sys.stdout)
            else:
                stream = (nullcontext(sys.stdin) if args.answers == "-"
                          else open(args.answers, "r", encoding="utf-8"))
                with stream as lines:
                    report = deck.grade(replies(lines))
                print(json.dumps(report) if args.json else render_grade(report))
            return {"pass": 0, "fail": 1, "incomplete": 3, "empty": 3}[report["status"]]
        if action == "cover":
            report = cover_inputs(program, _ranges(args.ranges), limit=args.limit,
                                  total_limit=args.total_limit, max_cases=args.max_cases,
                                  output_limit=args.output_limit)
            if args.output is not None and report["rows"]:
                _write_source(rows_text(report), args.output)
            print(json.dumps(report) if args.json else render_cover(report))
            return 0 if report["summary"]["complete"] else 3
        if action == "record":
            source, name = "", args.cases
            rows = nullcontext(sys.stdin.buffer) if args.cases == "-" else open(args.cases, "rb")
            with rows as stream:
                suite = record_suite(program, input_rows(stream), include_globals=args.globals,
                                     limit=args.limit, total_limit=args.total_limit,
                                     output_limit=args.output_limit)
            _write_source(suite, args.output)
            return 0
        if action in ("compare", "trace-diff"):
            name = args.other if args.other != "-" else "<stdin>"
            source = ""
            if bytecode:
                other = decode_program(_read_bytes(args.other, True))
            else:
                source = _read_source(args.other)
                other = (assemble(source, name) if reading_asm else
                         compile_source(source, name, optimize=optimize))
            if action == "trace-diff":
                if set(program.inputs) != set(other.inputs):
                    raise ValueError("programs must declare the same input names")
                name, source = program.name, program.source
                report = trace_diff(program, other, inputs=inputs, instructions=args.instructions,
                                    context=args.context, limit=args.limit, output_limit=args.output_limit)
                print(json.dumps(report) if args.json else render_diff(report))
                return {"agree": 0, "different": 1, "inconclusive": 3}[report["status"]]
            report = compare_programs(program, other, _ranges(args.ranges),
                                      include_globals=args.globals, capture=args.save_case is not None,
                                      limit=args.limit, total_limit=args.total_limit,
                                      output_limit=args.output_limit)
            if "suite" in report:
                _write_source(report.pop("suite"), args.save_case)
                report["saved_case"] = str(args.save_case)
            print(json.dumps(report) if args.json else render_comparison(report))
            return {"agree": 0, "different": 1, "inconclusive": 3}[report["status"]]
        if action == "check-trace":
            stream = (nullcontext(sys.stdin.buffer) if args.recording == "-"
                      else open(args.recording, "rb"))
            with stream as recording:
                match = check_trace(program, recording, inputs=inputs, limit=args.limit,
                                    allow_prefix=args.prefix, output_limit=args.output_limit)
            print(json.dumps(match.report()) if args.json else match.render())
            return int(not match.ok)
        if action == "locate":
            location = locate(program, *args.location)
            print(json.dumps(location.report()) if args.json else location.render())
            return 0
        if action in ("graph", "explain"):
            graph = FlowGraph(program)
            if action == "explain" and (args.guards or args.branch is not None):
                report = graph.guards(args.pc, branch=args.branch)
                print(json.dumps(report) if args.json else render_guards(report))
            elif action == "explain":
                print(json.dumps(graph.explain(args.pc)) if args.json else graph.describe(args.pc))
            elif args.json:
                print(json.dumps(graph.report()))
            else:
                print(graph.dot() if args.dot else graph.render())
            return 0
        if action == "test":
            # Suite structure errors point to the suite, never an unrelated program line.
            source, name = "", args.suite
            report = run_suite(program, _read_suite(args.suite), case=args.case,
                               limit=args.limit, total_limit=args.total_limit,
                               output_limit=args.output_limit, explain=args.explain)
            print(json.dumps(report) if args.json else render_suite(report))
            if report["summary"]["passed"] != report["summary"]["total"]:
                return 1
            if args.require_complete and not report["coverage"]["complete"]:
                return 3
            return 0
        if action == "profile":
            return _profile(program, args, inputs)
        if action == "batch":
            batch = Batch(program, limit=args.limit, total_limit=args.total_limit,
                          output_limit=args.output_limit)
            cases = nullcontext(sys.stdin.buffer) if args.cases == "-" else open(args.cases, "rb")
            failed = False
            with cases as stream:
                for row in records(batch, stream):
                    print(json.dumps(row, separators=(",", ":")), flush=True)
                    failed |= "error" in row
            return int(failed)
        if action in ("compile", "assemble", "convert"):
            binary = args.to == "binary" if action == "convert" else args.binary
            artifact = pack(program) if binary else dumps(program).encode("utf-8")
            with args.output.open("xb") as stream:
                stream.write(artifact)
        elif action == "disasm":
            if args.asm:
                print(to_assembly(program), end="")
            else:
                print(disassemble(program))
        elif action in ("verify", "check"):
            # Decoding and assembly can fail before returning a program.
            # For compiled source the requested proof is collected here.
            if args.json or (log is not None and not log.started):
                proof = verify(program, log=log if log is not None and not log.started else None)
            if args.json:
                facts = {"ok": True, "instructions": len(program.code), "slots": len(program.slots),
                         "inputs": list(program.inputs), "max_stack": proof.max_stack,
                         "frames": len(program.frames)}
                if log is not None:
                    facts["worklist"] = log.report()
                print(json.dumps(facts))
            else:
                print(f"ok  {len(program.code)} instructions  {len(program.slots)} slots")
                if program.inputs:
                    print("inputs  " + ", ".join(program.inputs))
                if log is not None:
                    print(log.render())
        elif action == "control":
            try:
                return control_session(program, sys.stdin.buffer, _control_stream(), inputs=inputs,
                                       history=args.history, limit=args.limit,
                                       output_limit=args.output_limit, max_requests=args.max_requests)
            except OSError:
                # The stream is unavailable. A new startup reply would be misleading.
                return 2
        elif action == "debug":
            try:
                machine = Machine(program, limit=args.limit, inputs=inputs, history=args.history,
                                  output_limit=args.output_limit)
            except ChalkError as exc:
                if selected is None or exc.phase != "input":
                    raise
                verdict = assess_fault(selected, exc, SourceMap(program.source))
                print(exc.render(program.source, program.name), file=sys.stderr)
                print(verdict.render(selected), file=sys.stderr)
                return verdict.exit_code
            for pc in args.break_pc:
                machine.add_pc_breakpoint(pc)
            for line in args.breaks:
                machine.add_breakpoint(line)
            for name in args.watch:
                machine.watch(name)
            for specification in args.when:
                line, separator, expression = specification.partition("=")
                if not separator or not re.fullmatch(r"[0-9]{1,9}", line):
                    raise ValueError("--when expects LINE=EXPRESSION")
                try:
                    machine.add_breakpoint(int(line), condition=expression)
                except ChalkError as exc:
                    raise ValueError(f"--when column {exc.span.start + 1}: {exc.message}") from None
            return debug_session(machine, sys.stdin, sys.stdout, sys.stderr, case=selected,
                                 start_step=args.start_step)
        else:
            machine = Machine(program, limit=args.limit, inputs=inputs, output_limit=args.output_limit)
            if args.trace:
                for event in machine.trace():
                    print(json.dumps(trace_record(event), separators=(",", ":")), file=sys.stderr)
            for value in machine.run().output:
                print(value)
        return 0
    except ChalkError as exc:
        requested = action == "check" and args.suggest
        edit = checked_edit(source, exc, optimize=args.optimize) if requested else None
        if action == "control":
            return _control_failure(error_record(exc, SourceMap(source), name)["error"], 1)
        elif getattr(args, "trace", False) or getattr(args, "json", False):
            stream = sys.stderr if getattr(args, "trace", False) else sys.stdout
            diagnostic = error_record(exc, SourceMap(source), name)
            if action in ("verify", "check"):
                diagnostic["ok"] = False
                if requested:
                    diagnostic["suggestion"] = edit.report() if edit else None
                if log is not None and log.started:
                    diagnostic["worklist"] = log.report()
                if isinstance(exc, VerificationError):
                    diagnostic["evidence"] = exc.evidence()
            print(json.dumps(diagnostic), file=stream)
        else:
            print(exc.render(source, name), file=sys.stderr)
            if log is not None and log.started:
                print(log.render(), file=sys.stderr)
            if edit:
                print(edit.render(), file=sys.stderr)
            if isinstance(exc, InputMismatch) and hasattr(args, "input"):
                if exc.missing:
                    print("  required values  " + ", ".join(exc.missing), file=sys.stderr)
                    flags = " ".join(f"--input {key}=0" for key in exc.missing)
                    print(f"  example flags  {flags}", file=sys.stderr)
                if exc.unexpected:
                    names = ", ".join(ascii(key[:64]) for key in exc.unexpected)
                    print("  remove unexpected inputs  " + names, file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        if action == "control":
            phase = "io" if isinstance(exc, (OSError, UnicodeError)) else "usage"
            return _control_failure({"phase": phase, "message": str(exc)}, 2)
        elif getattr(args, "trace", False):
            phase = "io" if isinstance(exc, (OSError, UnicodeError)) else "usage"
            print(json.dumps({"error": {"phase": phase, "message": str(exc)}}), file=sys.stderr)
        else:
            print("chalkstep:", display(str(exc)), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
