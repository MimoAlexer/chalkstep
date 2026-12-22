"""Offline prediction exercises generated from real, bounded VM execution."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, TextIO

from .arithmetic import BINARY_OPS
from .compiler import compile_source
from .model import DEFAULT_LIMIT, Program, display
from .prediction import Question, _question
from .vm import Machine

DEFAULT_COUNT = 10
MAX_QUESTIONS = 64
DEMO = """let n = 7;
let divisor = 3;
let q = n / divisor;
let r = n % divisor;
assert q * divisor + r == n;
if r > 0 {
    print -(q + r);
}
"""

_STACK = frozenset(BINARY_OPS.values()) | {"NEG", "NOT", "BOOL"}
_BRANCH = frozenset({"JZ", "ASSERT"})
FOCUS = {"mixed": _STACK | _BRANCH, "stack": _STACK, "branch": _BRANCH}


@dataclass(frozen=True, slots=True)
class Practice:
    name: str
    focus: str
    questions: tuple[Question, ...]

    def sheet(self) -> dict:
        """Serializable prompts, without an answer key or future effects."""
        return {
            "name": self.name, "focus": self.focus, "count": len(self.questions),
            "questions": [
                {"number": i, "step": q.step, "pc": q.pc, "op": q.op, "line": q.line,
                 "column": q.column, "stack": list(q.before), "prompt": q.prompt}
                for i, q in enumerate(self.questions, 1)
            ],
        }

    def grade(self, replies: Iterable[str]) -> dict:
        """Read at most one reply beyond the deck. A skipped answer counts as wrong."""
        if isinstance(replies, (str, bytes, dict)):
            raise TypeError("expected a sequence of answer strings")
        records = []
        for i, reply in enumerate(replies, 1):
            if i > len(self.questions):
                raise ValueError(f"extra answer on line {i}")
            q = self.questions[i - 1]
            correct = _check(q, reply, i)
            records.append({"number": i, "step": q.step, "pc": q.pc, "correct": correct,
                            "reply": reply.strip(), "answer": q.answer, "explanation": q.explanation})
        correct = sum(row["correct"] for row in records)
        total, answered = len(self.questions), len(records)
        status = ("empty" if not total else "incomplete" if answered < total else
                  "pass" if correct == total else "fail")
        return {"name": self.name, "status": status, "results": records,
                "summary": {"total": total, "answered": answered, "correct": correct,
                            "wrong": answered - correct, "remaining": total - answered}}


def _check(q: Question, reply: str, i: int) -> bool:
    if type(reply) is str and len(reply) <= 64 and reply.strip() == "skip":
        return False
    try:
        return q.check(reply)
    except ValueError as exc:
        raise ValueError(f"answer {i}  {exc}") from None


def practice(program: Program | None = None, *, inputs: dict[str, int] | None = None,
             focus: str = "mixed", count: int = DEFAULT_COUNT, limit: int = DEFAULT_LIMIT,
             output_limit: int | None = None) -> Practice:
    """Build up to count questions, stopping before an eligible runtime fault.

    A budget interruption always raises. A fault on an unselected opcode also
    raises, so a quiz cannot silently hide a broken program.
    """
    if type(focus) is not str or focus not in FOCUS:
        raise ValueError("focus must be mixed, stack or branch")
    if type(count) is not int or not 1 <= count <= MAX_QUESTIONS:
        raise ValueError(f"count must be an integer from 1 to {MAX_QUESTIONS}")
    if program is None:
        program = compile_source(DEMO, "<practice>")
    vm = Machine(program, inputs=inputs, limit=limit, output_limit=output_limit)
    selected = FOCUS[focus]
    questions = []
    while not vm.halted and len(questions) < count:
        if vm.instruction.op in selected:
            item = _question(vm, include_limits=False)
            if item.answer == "fault":
                questions.append(item)
                break
            vm.step()  # Limits propagate even on the last requested question.
            questions.append(item)
        else:
            vm.step()
    return Practice(program.name, focus, tuple(questions))


def render_sheet(deck: Practice) -> str:
    noun = "question" if len(deck.questions) == 1 else "questions"
    lines = [f"{display(deck.name)}  {len(deck.questions)} {noun}  {deck.focus}"]
    for i, item in enumerate(deck.questions, 1):
        lines.append(f"{i}. {item.prompt}")
    return "\n".join(lines)


def _feedback(record: dict) -> str:
    verdict = "Correct" if record["correct"] else f"Expected {record['answer']}"
    return f"{record['number']}. {verdict}  {record['explanation']}"


def _summary(report: dict) -> str:
    s = report["summary"]
    if report["status"] == "empty":
        return "No matching instructions. Try a different focus or program."
    return f"{s['correct']}/{s['total']} correct  {s['remaining']} unanswered"


def render_grade(report: dict) -> str:
    return "\n".join([*(_feedback(r) for r in report["results"]), _summary(report)])


def replies(stream: TextIO) -> Iterable[str]:
    while True:
        row = stream.readline(67)
        if not row:
            return
        value = row.rstrip("\r\n")
        if len(value) > 64:
            raise ValueError("answer exceeds 64 characters")
        yield value


def interact(deck: Practice, stream: TextIO, output: TextIO) -> dict:
    """Keep interactive feedback separate from the machine-readable grader."""
    answers = []
    if deck.questions:
        print("Enter an integer, ok or fault. Type skip to reveal an answer or quit to stop.",
              file=output)
    reader = iter(replies(stream))
    for i, item in enumerate(deck.questions, 1):
        print(f"{i}. {item.prompt}", file=output, flush=True)
        while True:
            reply = next(reader, None)
            if reply is None or reply.strip() == "quit":
                report = deck.grade(answers)
                print(_summary(report), file=output)
                return report
            try:
                correct = _check(item, reply, i)
            except ValueError as exc:
                print(f"{exc}. Try again.", file=output, flush=True)
                continue
            answers.append(reply)
            print(_feedback({"correct": correct, "answer": item.answer, "number": i,
                             "explanation": item.explanation}), file=output)
            break
    report = deck.grade(answers)
    print(_summary(report), file=output)
    return report
