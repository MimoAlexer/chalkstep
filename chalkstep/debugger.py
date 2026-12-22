"""A text debugger. The virtual machine owns all execution state."""
from __future__ import annotations

from pathlib import Path
from typing import TextIO

from .addresses import AddressMap
from .case_debug import assess, match_case
from .format import LISTING_HEADER, instruction_row
from .flow import FlowGraph
from .guards import render_routes
from .lessons import Case
from .model import ChalkError, display
from .prediction import question
from .session import save_session
from .verify import stack_effect
from .vm import Machine

HELP = """continue (c)   run to a breakpoint, watchpoint, fault or halt
step (s)       execute one opcode
predict [WORD] ask a one-step question or check your answer without stepping
preview        show the next transition or fault without stepping
tick N         run at most N instructions, respecting stops
save FILE      save a replay session to a new file
next (n)       enter the next statement or function
over (o)       skip inline calls during a statement or finish the active one
finish         pause when the current function returns a result
frames         list active functions and their call sites
history [N]    show the last N retained instructions, default 10
route PC [N]   link recent branch outcomes to actual visits to PC
rewind N       move to just before retained step N
seek N         run or rewind to immediately before step N, ignoring stops
reverse        find the previous matching breakpoint or watchpoint
back (u)       undo one committed opcode
prev (p)       rewind to the last executed statement marker
state          show PC, stack, variables, breakpoints and history
list           show nearby source and breakpoint sites
code [PC]      show verified bytecode near the current or specified address
locate L:C     find instructions, markers and calls mapped to a character
break-pc PC    pause before this instruction
delete-pc PC   remove an instruction breakpoint
output         show the program's current output
until-print    run to the next print or debugger stop
until-branch   run to the next conditional jump or debugger stop
decisions [N]  show the last N retained branches, default 10
why branch N   explain the input of a conditional jump at step N
expect         show the selected case's current assessment
match          run to the first wrong print or debugger stop
break LINE     pause before statements on a source line
when LINE EXPR pause when the expression is nonzero
value EXPR     inspect an expression with no program changes
why NAME       trace the operations that produced a visible variable
why output N   explain the Nth printed value, starting at 1
why slot N     explain slot N, starting at 0
why stack N    explain a stack value, starting at 0 at the bottom
delete LINE    remove a breakpoint
watch NAME     pause after a named slot changes
unwatch NAME   remove a watchpoint
restart        reset the machine, retaining breakpoints and watchpoints
help           show commands
quit (q)       exit the debugger"""


def _number(text: str) -> int:
    if not text.isascii() or not text.isdecimal() or len(text) > 9 or int(text) == 0:
        raise ValueError("expected a positive integer up to 9 digits")
    return int(text)


def _why(machine: Machine, words: list[str]) -> str:
    if len(words) == 2:
        return machine.why(name=words[1]).render()
    if len(words) == 3 and words[1] in ("output", "slot", "stack", "branch"):
        number = words[2]
        if not number.isascii() or not number.isdecimal() or len(number) > 18:
            raise ValueError("expected a nonnegative index up to 18 digits")
        return machine.why(**{words[1]: int(number)}).render()
    raise ValueError("use why NAME, why output N, why slot N, why stack N or why branch N")


def _history(machine: Machine, count: int, stream: TextIO) -> None:
    rows = machine.recent(count)
    if not rows:
        print("no retained instructions", file=stream)
        return
    for row in rows:
        pop, push = stack_effect(row.op)
        consumed = list(row.before[-pop:]) if pop else []
        produced = list(row.after[-push:]) if push else []
        arg = "" if row.arg is None else f" {row.arg}"
        effect = f"  {consumed} -> {produced}" if pop or push else ""
        if row.write:
            index, old, new = row.write
            effect += f"  slot {index} {old} -> {new}"
        if row.printed is not None:
            effect += f"  printed {row.printed}"
        if row.op in ("JZ", "JUMP"):
            effect += f"  next pc={row.next_pc}"
        print(f"#{row.step}  pc={row.pc}  {row.line}:{row.column}  {row.op}{arg}{effect}",
              file=stream)


def _address(text: str) -> int:
    if not text.isascii() or not text.isdecimal() or len(text) > 9:
        raise ValueError("expected a zero-based instruction address")
    return int(text)


def _code(machine: Machine, center: int, stream: TextIO) -> None:
    size = len(machine.program.code)
    if not 0 <= center < size:
        raise ValueError("instruction address outside the program")
    marks = machine.pc_breakpoints
    print("   " + LISTING_HEADER, file=stream)
    for pc in range(max(0, center - 3), min(size, center + 4)):
        arrow = ">" if pc == machine.pc else " "
        marked = "*" if pc in marks else " "
        row = instruction_row(machine.program, machine.verification, machine.source_map, pc)
        print(f"{arrow}{marked} {row}", file=stream)


def _source(machine: Machine, stream: TextIO) -> None:
    source = machine.source_map
    current, _ = source.location(machine.instruction.span.start)
    for line in range(max(1, current - 3), min(len(source.starts), current + 3) + 1):
        arrow = ">" if line == current else " "
        marker = "*" if line in machine.breakpoints else " "
        print(f"{arrow}{marker} {line:5}  {display(source.line(line)[:120])}", file=stream)


def _status(machine: Machine, reason: str, stream: TextIO) -> None:
    ins = machine.instruction
    line, column = machine.source_map.location(ins.span.start)
    arg = "" if ins.arg is None else f" {ins.arg}"
    print(f"{reason}  pc={machine.pc}  {line}:{column}  {ins.op}{arg}  steps={machine.steps}"
          f"  spent={machine.spent}  history={machine.history_size}", file=stream)
    excerpt = machine.source_map.line(line)
    start = max(0, column - 50)
    print(f"  {display(excerpt[start:start + 110])}", file=stream)
    print(f"  stack={list(machine.stack)}  names={machine.variables}  "
          f"breaks={sorted(machine.breakpoints)}  watches={sorted(machine.watchpoints)}",
          file=stream)
    if machine.pc_breakpoints:
        print(f"  pc breaks={sorted(machine.pc_breakpoints)}", file=stream)
    if machine.conditions:
        print(f"  conditions={machine.conditions!r}", file=stream)
    if reason == "condition-error" and machine.last_condition_error:
        expression = machine.conditions.get(line, "")
        print(machine.last_condition_error.render(expression, "<condition>"), file=stream)
    change = machine.last_watch
    if reason == "watchpoint" and change:
        print(f"  {change.name} (slot {change.slot}) changed at pc={change.pc}"
              f" from {change.old} to {change.new}", file=stream)


def _frames(machine: Machine, stream: TextIO) -> None:
    calls = machine.frames
    if not calls:
        print("no active functions", file=stream)
        return
    for depth, frame in enumerate(calls, 1):
        name = machine.program.source[frame.call.start:frame.call.end]
        line, column = machine.source_map.location(frame.call.start)
        definition = machine.program.code[frame.site].span
        row, col = machine.source_map.location(definition.start)
        print(f"  {depth}  {name}  called at {line}:{column}  defined at {row}:{col}"
              f"  return pc={frame.end}", file=stream)


def _execute(machine: Machine, cmd: str) -> str:
    if cmd in ("step", "s"):
        event = machine.step()
        return "halt" if machine.halted else f"stepped {event.op}"
    if cmd in ("next", "n"):
        return machine.next_statement()
    if cmd in ("over", "o"):
        return machine.step_over()
    if cmd == "finish":
        return machine.finish()
    return machine.resume()


def debug_session(machine: Machine, commands: TextIO, stdout: TextIO, stderr: TextIO,
                  *, case: Case | None = None, start_step: int | None = None) -> int:
    """Keep program output and debugger messages on separate streams."""
    emitted = machine.output_count
    addresses = None
    graph = None
    fault: ChalkError | None = None

    def ending() -> int:
        if case is None:
            return int(fault is not None)
        return assess(case, machine, fault).exit_code

    def publish(reason: str) -> None:
        nonlocal emitted
        size = machine.output_count
        if size < emitted:
            print(f"  output rewound to {size} values, terminal text is retained", file=stderr)
        elif size > emitted:
            for value in machine.output_slice(emitted, size - emitted):
                print(value, file=stdout, flush=True)
        emitted = size
        _status(machine, reason, stderr)

    def seek(step: int) -> str:
        nonlocal fault
        if fault is not None and step > machine.steps:
            raise ValueError("execution faulted, rewind before continuing")
        reason = machine.seek(step)
        fault = None
        return "halt" if reason == "halt" else f"before #{step}"

    if case is not None and case.inputs != machine.inputs:
        raise ValueError("case inputs do not match the machine")
    reason = "entry"
    if start_step is not None:
        try:
            reason = seek(start_step)
        except ChalkError as exc:
            print(exc.render(machine.program.source, machine.program.name), file=stderr)
            fault = exc
            reason = "fault"
    if case is not None:
        print(assess(case, machine, fault).render(case), file=stderr)
    publish(reason)
    while True:
        if commands.isatty():
            print("chalk> ", file=stderr, end="", flush=True)
        raw = commands.readline(4097)
        if not raw:
            return ending()
        if len(raw) > 4096:
            raise ValueError("debugger command exceeds 4096 characters")
        words = raw.split()
        if not words:
            continue
        cmd = words[0]
        try:
            if cmd == "save" and len(words) >= 2:
                destination = Path(raw.strip().split(None, 1)[1])
                snapshot = save_session(machine)
                with destination.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(snapshot)
                print("session saved", file=stderr)
                continue
            if cmd == "preview" and len(words) == 1:
                print(question(machine).explanation, file=stderr)
                continue
            if cmd == "predict" and len(words) in (1, 2):
                task = question(machine)
                if len(words) == 1:
                    print(task.prompt, file=stderr)
                elif task.check(words[1]):
                    print("Correct. Use step to commit the instruction.", file=stderr)
                else:
                    print("Try again, or type preview to see the effect.", file=stderr)
                continue
            if cmd == "locate":
                parts = words[1].split(":") if len(words) == 2 else []
                if len(parts) != 2:
                    raise ValueError("expected locate LINE:COLUMN")
                line, column = map(_number, parts)
                if addresses is None:
                    addresses = AddressMap(machine.program)
                try:
                    print(addresses.locate(line, column).render(), file=stderr)
                except ChalkError as error:
                    # Inspection failures must never replace a pending language fault.
                    print(error.render(machine.program.source, machine.program.name), file=stderr)
                continue
            if cmd == "code" and len(words) in (1, 2):
                _code(machine, _address(words[1]) if len(words) == 2 else machine.pc, stderr)
                continue
            if cmd == "route" and len(words) in (2, 3):
                pc = _address(words[1])
                count = _number(words[2]) if len(words) == 3 else 10
                if graph is None:
                    graph = FlowGraph(machine.program)
                print(render_routes(graph.routes(machine, pc, count=count)), file=stderr)
                continue
            if cmd == "history" and len(words) in (1, 2):
                _history(machine, _number(words[1]) if len(words) == 2 else 10, stderr)
                continue
            if cmd == "decisions" and len(words) in (1, 2):
                count = _number(words[1]) if len(words) == 2 else 10
                rows = machine.decisions(count)
                if not rows:
                    print("no retained branch decisions", file=stderr)
                for decision in rows:
                    print(decision.render(), file=stderr)
                continue
            if cmd == "why":
                print(_why(machine, words), file=stderr)
                continue
            if cmd == "value" and len(words) >= 2:
                expression = raw.strip().split(None, 1)[1]
                print(f"value = {machine.inspect(expression)}", file=stderr)
                continue
            if cmd == "when" and len(words) >= 3:
                expression = raw.strip().split(None, 2)[2]
                machine.add_breakpoint(_number(words[1]), condition=expression)
                reason = "breakpoints updated"
            elif len(words) == 2 and cmd in ("rewind", "seek"):
                text = words[1]
                if not text.isascii() or not text.isdecimal() or len(text) > 18:
                    raise ValueError("expected a positive step number up to 18 digits")
                step = int(text)
                if cmd == "seek":
                    reason = seek(step)
                else:
                    machine.rewind(step)
                    fault = None
                    reason = f"rewound before #{step}"
            elif len(words) == 2 and cmd == "tick":
                if fault is not None or machine.halted:
                    raise ValueError("execution stopped, use back, prev, restart or quit")
                reason = machine.run_for(_number(words[1]))
            elif len(words) == 2 and cmd in ("break-pc", "delete-pc"):
                pc = _address(words[1])
                if cmd == "break-pc":
                    machine.add_pc_breakpoint(pc)
                else:
                    machine.remove_pc_breakpoint(pc)
                reason = "instruction breakpoints updated"
            elif len(words) == 2 and cmd in ("break", "delete"):
                line = _number(words[1])
                if cmd == "break":
                    machine.add_breakpoint(line)
                else:
                    machine.remove_breakpoint(line)
                reason = "breakpoints updated"
            elif len(words) == 2 and cmd in ("watch", "unwatch"):
                if cmd == "watch":
                    machine.watch(words[1])
                else:
                    machine.unwatch(words[1])
                reason = "watchpoints updated"
            elif len(words) != 1:
                raise ValueError("invalid command, type help")
            elif cmd in ("quit", "q"):
                return ending()
            elif cmd in ("help", "h"):
                print(HELP, file=stderr)
                continue
            elif cmd == "frames":
                _frames(machine, stderr)
                continue
            elif cmd == "list":
                _source(machine, stderr)
                continue
            elif cmd == "output":
                print(f"output={list(machine.output)}", file=stderr)
                continue
            elif cmd == "expect":
                if case is None:
                    raise ValueError("select a case using --suite or --lesson")
                print(assess(case, machine, fault).render(case), file=stderr)
                continue
            elif cmd in ("match", "until-print", "until-branch"):
                if fault is not None or machine.halted:
                    raise ValueError("execution stopped, use back, prev, restart or quit")
                if cmd == "match":
                    if case is None:
                        raise ValueError("select a case using --suite or --lesson")
                    reason = match_case(machine, case)
                elif cmd == "until-branch":
                    reason = machine.run_to_branch()
                    if reason == "branch" and machine.history_size:
                        print(machine.decisions(1)[0].render(), file=stderr)
                else:
                    reason = machine.run_to_output()
            elif cmd == "restart":
                machine.restart()
                fault = None
                emitted = 0
                reason = "entry"
            elif cmd == "state":
                reason = "state"
            elif cmd == "reverse":
                reason = machine.reverse_continue()
                fault = None
                print("reversed to earlier stop", file=stderr)
            elif cmd in ("back", "u", "prev", "p"):
                unit = machine.back() if cmd in ("back", "u") else machine.previous_statement()
                fault = None
                reason = f"rewound {unit}"
            elif cmd in ("step", "s", "next", "n", "over", "o", "finish", "continue", "c"):
                if fault is not None or machine.halted:
                    raise ValueError("execution stopped, use back, prev, restart or quit")
                reason = _execute(machine, cmd)
            else:
                raise ValueError("unknown command, type help")
        except (ValueError, OSError) as exc:
            print(display(str(exc)), file=stderr)
            continue
        except ChalkError as exc:
            if exc.phase == "condition":
                print(exc.render(expression, "<condition>"), file=stderr)
                continue
            print(exc.render(machine.program.source, machine.program.name), file=stderr)
            fault = exc
            reason = "fault"

        publish(reason)
        if case is not None and (cmd in ("match", "until-print") or reason in ("fault", "halt")):
            print(assess(case, machine, fault).render(case), file=stderr)
