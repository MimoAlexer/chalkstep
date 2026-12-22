"""Find concrete test cases for the operator changes that passed a lesson suite."""
from __future__ import annotations

import json

from .batch import TOTAL_LIMIT
from .compare import compare_programs
from .domains import input_grid
from .format import strict_json
from .lessons import MAX_SUITE, MAX_TESTS, load_cases
from .model import DEFAULT_LIMIT, ChalkError, Span, display
from .mutation import DEFAULT_MUTANTS, _Plan, _survey, render_mutations


def _augmented(document: dict, extra: list[dict], exact: bool) -> str:
    """Keep the caller's original assertions and validate the combined suite."""
    if len(document["cases"]) + len(extra) > MAX_TESTS:
        raise ChalkError("strengthen", f"combined suite exceeds {MAX_TESTS} cases", Span(0, 0))
    if exact:
        document["format"] = "chalkstep-tests/2"
    document["cases"].extend(extra)
    text = json.dumps(document, separators=(",", ":"), sort_keys=True, ensure_ascii=False) + "\n"
    if len(text.encode("utf-8")) > MAX_SUITE:
        raise ChalkError("strengthen", "combined suite exceeds 1 MiB", Span(0, 0))
    load_cases(text)
    return text


def _fresh_name(names: set[str], line: int, column: int) -> str:
    stem = f"operator {line}:{column}"
    value, suffix = stem, 1
    while value in names:
        suffix += 1
        value = f"{stem} ({suffix})"
    names.add(value)
    return value


def strengthen(source: str, suite: str, domains: dict[str, tuple[int, int]],
               name: str = "<input>", *, include_globals: bool = False, capture: bool = False,
               limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
               output_limit: int | None = None, max_mutants: int = DEFAULT_MUTANTS) -> dict:
    """Survey one suite, then compare each survivor to the original on a finite grid.

    Each successful search contributes its first disagreement. Identical input
    rows are coalesced. An incomplete analysis never emits a partial suite.
    """
    if type(include_globals) is not bool or type(capture) is not bool:
        raise TypeError("include_globals and capture must be booleans")
    plan = _Plan(source, name)
    # Validate the entire requested domain even if there are no survivors.
    input_grid(plan.program.inputs, domains)
    survey = _survey(plan, suite, limit, total_limit, output_limit, max_mutants)
    document = strict_json(suite, "suite")
    names = {case["name"] for case in document["cases"]}
    spent = survey["summary"]["steps"]
    searches, extra = [], []
    suggestions = {}
    status = survey["status"]
    if status == "complete":
        for op, row in zip(plan.operators, survey["mutants"], strict=True):
            if row["status"] != "survived":
                continue
            if spent == total_limit:
                status = "inconclusive"
                break
            pair = compare_programs(plan.program, plan.variant(op), domains,
                                    include_globals=include_globals, capture=capture,
                                    limit=limit, total_limit=total_limit - spent,
                                    output_limit=output_limit)
            spent += pair["steps"]
            pair.update({key: row[key] for key in ("line", "column", "original", "replacement")})
            searches.append(pair)
            if pair["status"] == "inconclusive":
                status = "inconclusive"
            elif pair["status"] == "different":
                key = tuple(sorted(pair["inputs"].items()))
                witness = pair.pop("suite", None)
                if key not in suggestions:
                    label = _fresh_name(names, row["line"], row["column"])
                    suggestions[key] = {"name": label, "inputs": dict(pair["inputs"]), "sites": []}
                    if capture:
                        case = strict_json(witness, "suite")["cases"][0]
                        case["name"] = label
                        extra.append(case)
                hint = suggestions[key]
                hint["sites"].append({"line": row["line"], "column": row["column"]})
                pair["case"] = hint["name"]

    survivors = survey["summary"]["survived"]
    summary = {
        "survivors": survivors, "searched": len(searches), "unsearched": survivors - len(searches),
        "found": sum(r["status"] == "different" for r in searches),
        "agree": sum(r["status"] == "agree" for r in searches),
        "inconclusive": sum(r["status"] == "inconclusive" for r in searches),
        "suggested": len(suggestions), "steps": spent,
    }
    report = {"status": status, "summary": summary, "survey": survey, "searches": searches,
              "suggestions": list(suggestions.values())}
    if capture and status == "complete" and extra:
        report["suite"] = _augmented(document, extra, include_globals)
    return report


def render_strength(report: dict) -> str:
    if report["survey"]["status"] != "complete":
        return render_mutations(report["survey"]) + "\nSearch skipped until the survey completes"
    lines = []
    for item in report["searches"]:
        site = f"{item['line']}:{item['column']}  {item['original']} -> {item['replacement']}"
        count = item["compared"]
        pairs = f"{count} pair" + ("" if count == 1 else "s")
        if item["status"] == "different":
            inputs = " ".join(f"{k}={v}" for k, v in item["inputs"].items()) or "(no inputs)"
            field = item["difference"]["field"]
            lines.append(f"{site}  {inputs}  differs at {field}  after {pairs}")
        elif item["status"] == "agree":
            lines.append(f"{site}  agrees on {pairs}")
        else:
            lines.append(f"{site}  inconclusive  {item['side']} reached the {item['reason']}")
    s = report["summary"]
    lines.append(f"Witnesses {s['found']}/{s['survivors']}  distinct inputs {s['suggested']}"
                 f"  unsearched {s['unsearched']}  steps {s['steps']}")
    if report["status"] == "inconclusive":
        lines.append("Incomplete search. No suite written.")
    if "saved_suite" in report:
        lines.append("Saved the expanded suite in " + display(report["saved_suite"]))
    return "\n".join(lines)
