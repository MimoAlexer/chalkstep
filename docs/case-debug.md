# Stop at the first wrong answer

Start the [buggy award program](../examples/buggy_award.chalk) with a case from [its lesson](../examples/award.tests.json). The lesson supplies both inputs.

```sh
python3 -m chalkstep debug examples/buggy_award.chalk --suite examples/award.tests.json --case threshold
```

Type these commands.

```text
expect
match
why output 1
back
expect
value awarded
match
quit
```

The first `expect` says that output index 0 should be 1. The first `match` stops immediately after the program prints 0. The following instructions have yet to execute.

```text
FAIL  threshold  output[0]  expected 1, got 0
output 1 = 0
  #6  pc=5  4:15  PUSH 0 = 0
  #7  pc=6  4:5  STORE 2 = 0  <- #6
  #18  pc=21  8:7  LOAD 2 = 0  <- #7
  #19  pc=22  8:1  PRINT = 0  <- #18
```

The first print still uses the zero assigned on line 4. Why did the assignment on line 6 never reach it? Try `restart`, `break 5`, `match`, `value score > 75` and `value score >= 75`.

In the original sequence, `back` places the zero on the stack and removes it from the VM's output. The case becomes pending again. The next `match` prints zero a second time. The terminal retains the first copy. Replay the complete [script](../examples/case.txt) with the same command and `< examples/case.txt`. It intentionally exits 1.

## Select a case

* Supply `--suite FILE --case NAME` for a saved suite. If it contains a single case, such as a [saved comparison](record.md), omit the name.
* Use `--lesson ID --case NAME` for a built-in exercise. Quote names containing spaces. Omit the program filename to [debug the built-in starter](starter.md), or try the commands below with a new starter file.
* The chosen case supplies every input. Use a file for the suite because the debugger reads commands from stdin. For a malformed input expectation, validation can finish the case before the first instruction.
* Reattach a suite or lesson to a [saved session](sessions.md) with the same options on `resume`. Saved sessions contain the original inputs and program. The case must have exactly those inputs. Session files omit the case and report to allow independent grading of the same timeline.

```sh
python3 -m chalkstep learn clock --init clock.chalk
python3 -m chalkstep debug clock.chalk --lesson clock --case "One of each unit"
```

## Commands and verdicts

| Command | Behavior |
| --- | --- |
| `expect` | Report the current assessment without advancing |
| `match` | Continue until a wrong or extra print, ordinary debugger stop, fault or halt |
| `until-print` | Stop immediately after the next print or at an earlier ordinary stop, even without a case |
| `continue` | Follow the normal debugger stops even past a wrong answer |

Matching respects breakpoints, conditional expressions and watchpoints. Repeated `match` on a known bad prefix stays put. Use `back`, `prev` or `restart` to remove the value, or `continue` to see what happens next. The test report numbers output indices from zero. The [provenance command](why.md) numbers printed values from one.

A successful output prefix stays pending until halt. Missing prints and expected final variables can be judged at halt. A case expecting a fault checks its phase and any specified details, even if the program printed earlier. The debugger still displays each print as it happens.

On quit or end of input, a selected case exits 0 for a pass, 1 for a mismatch and 3 for a pending or inconclusive run. A timeout after a rewind can reflect extra work charged to the debugger. That result is inconclusive unless a wrong print already proves failure. Restart for a fresh allowance. Ordinary debugging without a case keeps its original exit behavior.

## Embed the same checks

```python
from chalkstep import Machine, assess, compile_source, load_cases, match_case, lesson

clock = lesson("clock")
case = next(c for c in load_cases(clock.suite) if c.name == "One of each unit")
vm = Machine(compile_source(clock.starter), inputs=case.inputs, history=64)
assert match_case(vm, case) == "mismatch"
assert assess(case, vm).status == "fail"
vm.back()
assert assess(case, vm).status == "pending"
assert vm.run_to_output() == "output"
assert vm.last_output == 0
```

`match_case` and `run_to_output` propagate execution faults as `ChalkError`. Pass a caught error to `assess(case, vm, error)` for the verdict at that stop. A later successful rewind or restart clears the fault in the debugger. Embedding code should also discard a stale error when the machine moves.
