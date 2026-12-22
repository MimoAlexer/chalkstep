"""Replay the verifier's diagnostic routes on 25,000 deterministic tiny graphs."""
from collections import Counter
from random import Random

from chalkstep import ChalkError, Instruction, Program, Span, VerificationError, verify


# Keep the test model independent of the production stack-effect table.
OPERATIONS = "PUSH PUSH PUSH STORE CLEAR LOAD PRINT SITE JUMP JZ JZ MARK NEG ADD".split()
POPS = {"STORE": 1, "PRINT": 1, "JZ": 1, "NEG": 1, "ADD": 2}
PRODUCERS = {"PUSH", "LOAD", "NEG", "ADD"}


def graph(random: Random) -> Program:
    n = random.randint(3, 22)
    code = []
    for pc in range(n - 1):
        op = random.choice(OPERATIONS)
        if op in ("JUMP", "JZ"):
            arg = random.randrange(n)
        elif op in ("STORE", "CLEAR", "LOAD"):
            arg = random.randrange(2)
        else:
            arg = 5 if op == "PUSH" else None
        code.append(Instruction(op, arg, Span(pc, pc + 1)))
    code.append(Instruction("HALT", None, Span(n, n)))
    return Program("." * n, tuple(code), ("x", "x"))


def replay(program: Program, error: VerificationError) -> None:
    if error.kind == "merge" and error.paths[0].heights[-1] == error.paths[1].heights[-1]:
        raise AssertionError("merge witness does not disagree")
    for path in error.paths:
        if path.pcs[0] != 0 or path.pcs[-1] != error.pc:
            raise AssertionError("wrong path endpoints")
        height = 0
        live = set()
        for index, pc in enumerate(path.pcs):
            if path.heights[index] != height:
                raise AssertionError("incorrect incoming height")
            if error.slot is not None and (error.slot in live) != path.initialized[index]:
                raise AssertionError("incorrect incoming slot state")
            if index + 1 == len(path.pcs):
                break
            inst = program.code[pc]
            op, arg = inst.op, inst.arg
            needed = POPS.get(op, 0)
            if height < needed or op == "HALT" or (op == "MARK" and height):
                raise AssertionError("illegal stack transition")
            height += int(op in PRODUCERS) - needed
            if op == "STORE":
                live.add(arg)
            if op == "CLEAR":
                live.discard(arg)
            if op == "LOAD" and arg not in live:
                raise AssertionError("path contains an earlier unset read")
            edges = (arg,) if op == "JUMP" else (pc + 1, arg) if op == "JZ" else (pc + 1,)
            if path.pcs[index + 1] not in edges:
                raise AssertionError("path leaves the control-flow graph")
        if error.slot is not None and error.slot in live:
            raise AssertionError("the refused read has a value")


def survey(count: int = 25000) -> Counter:
    random = Random(20261219)
    totals = Counter()
    for _ in range(count):
        program = graph(random)
        try:
            verify(program)
        except VerificationError as exc:
            replay(program, exc)
            totals[exc.kind] += 1
        except ChalkError:
            totals["structural"] += 1
        else:
            totals["valid"] += 1
    return totals


if __name__ == "__main__":
    for outcome, count in sorted(survey().items()):
        print(f"{outcome:16} {count:>6}")
