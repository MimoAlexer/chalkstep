"""Choose a small reproducible set of inputs that exercises the most source paths."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import json

from .batch import TOTAL_LIMIT
from .domains import input_grid
from .lessons import MAX_TESTS
from .model import DEFAULT_LIMIT, STOP_OPS, ChalkError, Program, SourceMap, require_limit
from .verify import verify
from .vm import Machine


@dataclass(frozen=True, slots=True)
class _Run:
    coordinates: tuple[int, ...]
    facts: frozenset[int]
    steps: int


def _select(runs: list[_Run], bound: int) -> list[_Run]:
    """Largest marginal coverage first. Equal gains retain the input-grid order."""
    if not runs:
        return []
    by_fact = defaultdict(list)
    gains = []
    for i, run in enumerate(runs):
        gains.append(len(run.facts))
        for fact in run.facts:
            by_fact[fact].append(i)

    selected = []
    covered = set()
    for _ in range(min(bound, len(runs))):
        index = max(range(len(runs)), key=gains.__getitem__)
        if gains[index] == 0:
            break
        run = runs[index]
        selected.append(run)
        for fact in run.facts - covered:
            # Each incidence is processed once across the entire search.
            for other in by_fact[fact]:
                gains[other] -= 1
        covered.update(run.facts)

    if not selected:
        # HALT by itself has no source statements or outcomes. Keep one witness.
        return runs[:1]

    # Later selections can make an early choice redundant. Remove such rows
    # without changing the union, retaining earlier rows on ties.
    counts = Counter(f for run in selected for f in run.facts)
    kept = []
    for run in reversed(selected):
        if all(counts[fact] > 1 for fact in run.facts):
            counts.subtract(run.facts)
        else:
            kept.append(run)
    return list(reversed(kept))


def _summarize(program: Program, runs: list[_Run], selected: list[_Run]) -> tuple[dict, list]:
    available = {f for run in runs for f in run.facts}
    covered = {f for run in selected for f in run.facts}
    missing = []
    totals = Counter()
    hits = Counter()
    source = SourceMap(program.source)
    for pc, ins in enumerate(program.code):
        if ins.op in STOP_OPS:
            kinds = ("statement",)
            group = "statements"
        elif ins.op == "JZ":
            kinds = ("zero", "nonzero")
            group = "outcomes"
        else:
            continue
        for side, kind in enumerate(kinds):
            fact = 2 * pc + side
            totals[group] += 1
            if fact in covered:
                hits[group] += 1
            else:
                line, column = source.location(ins.span.start)
                missing.append({"pc": pc, "line": line, "column": column, "kind": kind,
                                "reason": "case limit" if fact in available else "unobserved"})
    summary = {
        "runs": len(selected), "completed": len(selected), "steps": sum(r.steps for r in selected),
        "statements_total": totals["statements"], "statements_covered": hits["statements"],
        "outcomes_total": totals["outcomes"], "outcomes_covered": hits["outcomes"],
        "complete": bool(selected and not missing),
    }
    return summary, missing


def cover_inputs(program: Program, domains: dict[str, tuple[int, int]], *,
                 limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
                 max_cases: int = MAX_TESTS, output_limit: int | None = None) -> dict:
    """Explore a finite domain. Only completed, nonfaulting rows are eligible.

    One bit of the fact ID distinguishes both outcomes of JZ even when the
    branch and fallthrough target the very same instruction. STOP_OPS occupy
    the even fact for their PC. Failed prefixes never enter the candidate set.
    """
    require_limit(limit)
    require_limit(total_limit)
    if type(max_cases) is not int or not 1 <= max_cases <= MAX_TESTS:
        raise ValueError(f"max_cases must be an integer from 1 to {MAX_TESTS}")
    verify(program)
    base, names, ordered = input_grid(program.inputs, domains)
    machine = Machine(program, inputs=base, output_limit=output_limit)
    runs = []
    seen = set()
    spent = attempted = successes = faults = limited = 0
    for coordinates in ordered:
        if spent == total_limit:
            break
        attempted += 1
        row = base | dict(zip(names, coordinates))
        machine.restart(inputs=row, limit=min(limit, total_limit - spent))
        facts = set()
        try:
            for event in machine.trace():
                if event.op in STOP_OPS:
                    facts.add(2 * event.pc)
                elif event.op == "JZ":
                    facts.add(2 * event.pc + int(event.before[-1] != 0))
        except ChalkError as exc:
            if exc.phase == "limit":
                limited += 1
            elif exc.phase == "runtime":
                faults += 1
            else:
                raise
        else:
            successes += 1
            key = frozenset(facts)
            if key not in seen:
                seen.add(key)
                runs.append(_Run(coordinates, key, machine.steps))
        spent += machine.steps

    selected = _select(runs, max_cases)
    summary, missing = _summarize(program, runs, selected)
    return {
        "search": {
            "cases": len(ordered), "attempted": attempted, "completed": successes,
            "faults": faults, "limited": limited, "skipped": len(ordered) - attempted,
            "steps": spent, "distinct": len(runs), "max_cases": max_cases,
        },
        "summary": summary,
        "rows": [base | dict(zip(names, r.coordinates)) for r in selected],
        "missing": missing,
    }


def rows_text(report: dict) -> str:
    return "".join(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n"
                   for row in report["rows"])


def render_cover(report: dict) -> str:
    search, summary = report["search"], report["summary"]
    lines = [
        f"Search  {search['attempted']}/{search['cases']} inputs  {search['steps']} instructions",
        f"Completed {search['completed']}  faults {search['faults']}  "
        f"limited {search['limited']}  skipped {search['skipped']}",
        f"Selected {summary['runs']}  {summary['steps']} instructions",
        f"Statements {summary['statements_covered']}/{summary['statements_total']}  "
        f"branch outcomes {summary['outcomes_covered']}/{summary['outcomes_total']}",
    ]
    if report["rows"]:
        lines.append(rows_text(report).rstrip())
    else:
        lines.append("No input completed successfully.")
    for miss in report["missing"]:
        lines.append(f"Missing {miss['kind']}  pc={miss['pc']}  {miss['line']}:{miss['column']}"
                     f"  {miss['reason']}")
    return "\n".join(lines)
