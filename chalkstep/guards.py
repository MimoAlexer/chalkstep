"""Control dependence for a single target, restricted to finite HALT paths."""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable

from .model import Program, SourceMap
from .provenance import Decision
from .vm import Machine


def _routes(parents: tuple[tuple[int, ...], ...], ends: Iterable[int],
            blocked: int | None = None) -> list[int]:
    """Reverse breadth-first search. Each reachable PC gets a next hop."""
    hops = [-1] * len(parents)
    queue = deque()
    for end in ends:
        if end != blocked:
            hops[end] = end
            queue.append(end)
    while queue:
        here = queue.popleft()
        for earlier in parents[here]:
            if earlier != blocked and hops[earlier] < 0:
                hops[earlier] = here
                queue.append(earlier)
    return hops


def _path(hops: list[int], start: int) -> list[int] | None:
    if hops[start] < 0:
        return None
    path = [start]
    while hops[start] != start:
        start = hops[start]
        path.append(start)
    return path


def guard_report(program: Program, parents: tuple[tuple[int, ...], ...], source: SourceMap,
                 target: int, branch: int | None) -> dict:
    code = program.code
    if type(target) is not int or not 0 <= target < len(code):
        raise ValueError(f"PC must be in 0..{len(code) - 1}")
    if branch is not None and (type(branch) is not int or not 0 <= branch < len(code)
                               or code[branch].op != "JZ"):
        raise ValueError("select a JZ instruction as the branch")
    halts = [pc for pc, ins in enumerate(code) if ins.op == "HALT"]
    exits = _routes(parents, halts)
    through = _routes(parents, [target])
    bypass = _routes(parents, halts, target)

    def classify(pc: int) -> str:
        if exits[pc] < 0:
            return "no-exit"
        if through[pc] < 0 or exits[target] < 0:
            return "never"
        if bypass[pc] < 0:
            return "always"
        return "sometimes"

    def evidence(start: int) -> dict:
        # Start with the chosen edge. If branch == target the initial PC
        # is context. Only a later return counts as a visit.
        prefix = _path(through, start)
        suffix = _path(exits, target)
        skip = _path(bypass, start)
        return {"visit": [branch, *prefix, *suffix[1:]] if prefix and suffix else None,
                "avoid": [branch, *skip] if skip else None}

    guards = []
    selected = paths = None
    for pc, ins in enumerate(code):
        if ins.op != "JZ":
            continue
        zero, nonzero = classify(ins.arg), classify(pc + 1)
        guarantees = None
        if zero == "always" and nonzero in ("sometimes", "never"):
            guarantees = "zero"
        elif nonzero == "always" and zero in ("sometimes", "never"):
            guarantees = "nonzero"
        if guarantees is None and pc != branch:
            continue
        line, column = source.location(ins.span.start)
        row = {"pc": pc, "line": line, "column": column,
               "zero": zero, "nonzero": nonzero, "zero_pc": ins.arg,
               "nonzero_pc": pc + 1, "guaranteed_by": guarantees}
        if guarantees:
            guards.append(row)
        if pc == branch:
            selected = row.copy()
            paths = {"zero": evidence(ins.arg), "nonzero": evidence(pc + 1)}
    line, column = source.location(code[target].span.start)
    return {"pc": target, "op": code[target].op, "line": line, "column": column,
            "entry": classify(0), "guards": guards, "selected": selected, "paths": paths}


def _brief(route: list[int]) -> str:
    if len(route) <= 16:
        return " -> ".join(map(str, route))
    return " -> ".join([*map(str, route[:6]), "...", *map(str, route[-6:])])


def render_guards(report: dict) -> str:
    rows = report["guards"]
    lines = [f"PC {report['pc']} {report['op']} at {report['line']}:{report['column']}",
             f"Visits on paths to HALT from entry  {report['entry']}",
             f"Direct guards  {len(rows)}"]
    for row in rows[:20]:
        lines.append(f"  PC {row['pc']} JZ at {row['line']}:{row['column']}  "
                     f"zero {row['zero']}  nonzero {row['nonzero']}")
    if len(rows) > 20:
        lines.append(f"  {len(rows) - 20} more guards available with --json")
    if report["selected"]:
        row = report["selected"]
        lines.append(f"From JZ at PC {row['pc']}")
        for outcome, options in report["paths"].items():
            lines.append(f"  {outcome} -> PC {row[outcome + '_pc']}  {row[outcome]}")
            for kind, path in options.items():
                if path:
                    lines.append(f"    {kind}  {_brief(path)}")
    lines.append("These are static routes. Conditions and runtime faults can rule out a route.")
    return "\n".join(lines)


def observed_routes(vm: Machine, facts: dict, count: int) -> dict:
    """Scan compact undo deltas once. Later events survive for every retained step."""
    guards = {guard["pc"]: guard for guard in facts["guards"]}
    pc = facts["pc"]
    target_count = decision_count = 0
    target_steps, decisions = [], []
    following = None
    for offset, entry in enumerate(reversed(vm._history)):
        step = vm.steps - offset
        guard = guards.get(entry.pc)
        # Process a guard before counting this visit. A backedge can make
        # the target itself a guard for its *next* dynamic occurrence.
        if guard is not None:
            decision_count += 1
            if len(decisions) < count:
                ins = vm.program.code[entry.pc]
                event = Decision(step, entry.pc, ins.span, guard["line"], guard["column"],
                                 entry.operands[0], ins.arg)
                status = "visited" if following is not None else "bypassed" if vm.halted else "pending"
                decisions.append({"decision": event.report(), "classification": guard[event.outcome],
                                  "next_visit": following, "status": status})
        if entry.pc == pc:
            target_count += 1
            following = step
            if len(target_steps) < count:
                target_steps.append(step)
    return {"pc": pc, "op": facts["op"], "line": facts["line"], "column": facts["column"],
            "steps": vm.steps, "halted": vm.halted, "from_entry": vm.steps == vm.history_size,
            "history_start": vm.steps - vm.history_size + 1 if vm.history_size else None,
            "target_count": target_count, "target_steps": target_steps[::-1],
            "guard_count": len(guards), "decision_count": decision_count,
            "decisions": decisions[::-1]}


def render_routes(report: dict) -> str:
    steps = ", ".join(f"#{n}" for n in report["target_steps"])
    lines = [f"PC {report['pc']} {report['op']} at {report['line']}:{report['column']}",
             f"Retained visits  {report['target_count']}" + (f"  {steps}" if steps else ""),
             f"Direct guards  {report['guard_count']}  retained decisions  {report['decision_count']}"]
    for row in report["decisions"]:
        event = row["decision"]
        result = f"visit #{row['next_visit']}" if row["next_visit"] is not None else row["status"]
        lines.append(f"  #{event['step']}  JZ at pc={event['pc']}  test={event['value']}  "
                     f"{event['outcome']} -> pc={event['next_pc']}  {result}  "
                     f"(HALT paths {row['classification']})")
    if not report["from_entry"]:
        lines.append("Earlier history is unavailable. Counts cover retained instructions only.")
    if report["decisions"]:
        lines.append("Use why branch N to inspect a decision, or seek N to revisit it.")
    return "\n".join(lines)
