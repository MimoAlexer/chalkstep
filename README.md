# Chalkstep

Chalkstep is a tiny integer language with a compiler, a bytecode verifier and a debugger. Pause on a line of source, step through the instructions that implement it and inspect exactly what moved on and off the stack.

The host is Python 3.11 or newer. Everything runs offline with the standard library. Programs can define pure arithmetic functions. Faults inside a function include [the active calls](docs/faults.md). The language has no imports, native calls, file access, networking or way to execute host code.

## Run it

Extract the archive and change into the directory containing this README. No installation is needed.

```sh
python3 -m chalkstep run examples/gcd.chalk
python3 -m chalkstep disasm examples/gcd.chalk
python3 -m chalkstep debug examples/gcd.chalk < examples/session.txt
python3 -m unittest discover -s tests
```

The first command prints `21`. Run `python3 -m chalkstep` by itself to browse commands. The debugger stops before the first two remainder calculations, then finishes after 74 instructions. On Windows, use `py -3` in place of `python3`. The commands with input redirection use a POSIX shell or Command Prompt.

To see where each number goes, try `python3 -m chalkstep walk`. The [eight-step walkthrough](docs/walk.md) follows `print 7 - 2 * 3;` through the stack. Run `python3 -m chalkstep --help` to browse commands by task.

For a [single-file CLI](docs/portable.md), run `python3 -m tools.portable chalkstep.pyz`. The builder tests the launcher outside the project tree before reporting success.

For a ten-question [prediction exercise](docs/practice.md), run `python3 -m chalkstep practice`. No example files are required. Type an answer or `skip` to see the effect of each instruction.

For an interactive session, run `python3 -m chalkstep repl`. Type `let x = 7` and then `x * 6` on the next line. The [console](docs/console.md) prints 42, retains successful changes and lets you undo or export the session. Type [`:last`](docs/postmortem.md) to inspect a failed instruction.

Use a [trace table](docs/table.md) to compare `a` and `b` on each visit to the loop. Here is the program in [examples/gcd.chalk](examples/gcd.chalk).

```text
// Euclid's algorithm. Break on line 5 to inspect each pair.
let a = 1071;
let b = 462;
while b != 0 {
    let remainder = a % b;
    a = b;
    b = remainder;
}
assert a == 21;
print a;
```

At the first breakpoint, `a` is 1071 and `b` is 462. The compiler emits a MARK at the start of the statement, then two LOADs, MOD and STORE. Here is what the first visit does.

| PC | Operation | Stack before | Stack after |
| ---: | --- | --- | --- |
| 11 | MARK | [] | [] |
| 12 | LOAD 0 | [] | [1071] |
| 13 | LOAD 1 | [1071] | [1071, 462] |
| 14 | MOD | [1071, 462] | [147] |
| 15 | STORE 2 | [147] | [] |

To [predict a step](docs/predict.md), start `python3 -m chalkstep debug examples/gcd.chalk --break-pc 14`. Type `continue`, `predict`, `predict 147`, `preview` and `step`. Only `step` commits the remainder calculation after the stop.

Follow the same steps yourself with the [three debugger exercises](docs/lessons.md). For other examples, try [trial division](examples/primes.chalk), [loop exits and skipped iterations](docs/loops.md), [name shadowing](examples/scopes.chalk), [read-only bindings](docs/constants.md) and [a deliberate fault](examples/fault.chalk).

## Try a programming exercise

```sh
python3 -m chalkstep learn
python3 -m chalkstep learn clock --init answer.chalk
python3 -m chalkstep learn clock --check answer.chalk
```

Try `python3 -m chalkstep learn 1 --try` to run the starter checks before creating a file. The starter deliberately fails some examples. [Open the failing case in the debugger](docs/starter.md) without saving a file. Add [`--explain`](docs/feedback.md) to `--try`, `--check` or `test` to trace the first wrong value in each failing case. Edit it, request a hint with `learn clock --hint 1`, and run the checks again. The [offline workbook](docs/workbook.md) includes twelve exercises and 130 checks. The [five follow-up challenges](docs/advanced.md) cover functions, signed integer limits, overlaps, early exits and nested loops.

Build a [practice folder](docs/progress.md) with `python3 -m chalkstep learn --init-all answers`. Run `python3 -m chalkstep learn --progress answers` as you work through the exercises.

Instructors can [bring a custom course](docs/course.md). Run `python3 -m chalkstep learn --course examples/workshop.course.json` to try two more lessons, or export a copy without worked solutions. Use `python3 -m chalkstep learn --self-check` to [check the instructor materials](docs/course-check.md).

## Compile once and supply different inputs

A program can declare named integer inputs at its start. [This version of Euclid's algorithm](examples/gcd_inputs.chalk) begins with `input a;` and `input b;`. Feed it one pair or a [file of four pairs](examples/pairs.jsonl).

```sh
python3 -m chalkstep run examples/gcd_inputs.chalk --input a=1071 --input b=462
python3 -m chalkstep batch examples/gcd_inputs.chalk examples/pairs.jsonl
```

The single run prints 21. The batch emits four JSON records with outputs 21, 6, 13 and 1. Each row starts with fresh variables and output. A rejected row produces a structured error and the next valid row can still run. See [host inputs and batches](docs/inputs.md) for validation, budgets and Python usage.

## Step into a formula

```text
fn square(x) = x * x;
fn distance2(x, y) = square(x) + square(y);
print distance2(3, 4);
```

This prints 25. In the [worked distance example](docs/functions.md), the debugger pauses twice on the definition of square. The second stop shows 9 waiting on the operand stack. Use [frames and finish](docs/frames.md) to see the caller and the result of each call.

```sh
python3 -m chalkstep debug examples/functions.chalk --input x=3 --input y=4 < examples/functions.txt
```

## See which paths the tests took

```sh
python3 -m chalkstep profile examples/award.chalk --cases examples/awards.jsonl --require-complete
```

The [award exercise](docs/coverage.md) starts with a skipped comparison. Three inputs cover all six statement sites and four conditional outcomes in 59 instructions. The report shows where short-circuit evaluation happened. Add `--json` for per-PC and per-slot counts.

The [coverage search](docs/cover.md) picks two inputs from 202 possibilities and replays all six statements and four outcomes in 39 instructions. Try it on the buggy program to see why a fully covered suite can still miss a boundary error.

To see which mistakes those two cases would catch, run `python3 -m chalkstep mutate examples/award.chalk examples/award_small.tests.json`. Both operator changes survive. Repeat with `examples/award.tests.json` to [see which cases detect both mistakes](docs/mutation.md).

`python3 -m chalkstep strengthen examples/award.chalk examples/award_small.tests.json --range score=0..100 --range completed=0..1 -o expanded.tests.json` [finds two additional cases](docs/strengthen.md) and saves a new four-case suite.

## Find a loop that cannot finish

Run `python3 -m chalkstep lint examples/stalled.chalk`. A local declaration hides the variable read by the loop guard. Compare [the diagnosis and repair](docs/lint.md) with `examples/count.chalk`. The optional `--strict` flag returns status 3 for warnings.

To investigate a typo, try `python3 -m chalkstep check examples/typo.txt --suggest`. It [checks a proposed edit](docs/suggestions.md) and leaves the file untouched.

To see which declaration a name uses, try `python3 -m chalkstep symbols examples/scopes.chalk 4:17`. The [scope and rename exercise](docs/symbols.md) compares two occurrences of `price` on the same line.

## Check a solution

```sh
python3 -m chalkstep test examples/award.chalk examples/award.tests.json --require-complete
```

The [lesson runner](docs/lessons-runner.md) checks named examples and tells you which output, variable or expected error differs. Try the same command with `examples/buggy_award.chalk`. The threshold case fails even though every statement and branch has been exercised.

Use the [case debugger](docs/case-debug.md) to pause on the first incorrect print. The included script follows the value back to its original assignment. It ends with the expected status 1.

```sh
python3 -m chalkstep debug examples/buggy_award.chalk --suite examples/award.tests.json --case threshold < examples/case.txt
```

## Check a loop rule

Run `python3 -m chalkstep invariant examples/tiles.chalk 8 "total == row * 75" --range rows=0..10` to test a proposed relationship on 66 line visits. [Inspect a counterexample](docs/invariant.md) by changing the expression to `row < rows`.

## Find a boundary case

```sh
python3 -m chalkstep compare examples/award.chalk examples/buggy_award.chalk --range score=0..100 --range completed=0..1
```

The first mismatch occurs at a score of 75 on a completed assignment. The [finite-domain comparison](docs/compare.md) checks 153 pairs before showing the input and the first differing output. It stops with status 3 if the instruction budget runs out. Add `--save-case threshold.tests.json` to [keep the first mismatch as a regression test](docs/record.md).

## Use the CLI

Prefix the commands below with `python3 -m chalkstep`. Use `-` to read stdin, including binary data for bytecode commands. `debug`, `control` and `resume` require a filename because stdin carries debugger commands.

| Command | What happens |
| --- | --- |
| `practice [FILE] [--sheet or --answers FILE]` | Predict stack results and branches from an actual execution |
| `learn [ID or NUMBER] [--course FILE]` | Choose a challenge, test its starter with `--try` or check a solution |
| `learn [ID] --self-check [--course FILE]` | Check that starters need work and worked solutions pass |
| `learn [ID] --export NEW [--student]` | Export a course or one lesson, optionally omitting solutions |
| `repl [--limit N] [--total-limit N]` | Try expressions, edit variables and export a runnable session |
| `batch FILE CASES [--bytecode] [--total-limit N]` | Feed JSON Lines to one compiled program |
| `cover FILE [--range NAME=A..B] [-o NEW]` | Choose a small set of inputs and list missed sites |
| `profile FILE [--cases CASES] [--json]` | Report statement, branch, slot and stack usage |
| `locate FILE LINE:COLUMN [--asm or --bytecode] [--json]` | Map one character to every matching instruction, marker and call site |
| `graph FILE [--asm or --bytecode] [--json or --dot]` | Group instructions into blocks and identify cycles |
| `explain FILE PC [--asm or --bytecode] [--json]` | Trace possible providers for operands and variable reads |
| `explain FILE PC --guards [--branch JZ_PC]` | Inspect [which choices skip an instruction](docs/guards.md) and see both routes |
| `record FILE ROWS [-o NEW] [--globals]` | Save observed outputs and runtime faults as a test suite |
| `strengthen FILE SUITE [--range NAME=A..B] [-o NEW]` | Find concrete cases to expose operator changes that survived the original suite |
| `mutate FILE SUITE [--strict] [--json]` | Check which one-operator changes the suite detects |
| `test FILE SUITE [--case NAME] [--json]` | Check expected results and report aggregate coverage |
| `tree FILE [LINE:COLUMN] [--json]` | Inspect expression grouping and exact declaration links |
| `tokens FILE [--json]` | Inspect tokens and comments, including in unfinished code |
| `format FILE [--check or -o NEW]` | Apply four-space indentation and preserve the token sequence |
| `symbols FILE [LINE:COLUMN] [--json]` | Find declarations and the references that use each one |
| `rename FILE LINE:COLUMN NAME [-o NEW]` | Rename a binding and reject changes to what any reference means |
| `lint FILE [--strict] [--json]` | Find unused assignments, shadowing and suspicious control flow |
| `check FILE [--asm] [--json]` | Check source or assembly and [explain stack failures](docs/failures.md) |
| `compare LEFT RIGHT [--range NAME=A..B] [--globals]` | Find a small input where two programs disagree |
| `trace-diff LEFT RIGHT [--input NAME=VALUE]` | [Find the first divergent transition](docs/trace-diff.md) for one chosen input |
| `crosscheck FILE [--range NAME=A..B]` | [Compare both VM modes with the reference interpreter](docs/crosscheck.md) |
| `check-trace FILE TRACE [--prefix] [--json]` | Match recorded instruction events and locate the first difference |
| `run FILE [--limit N]` | Run verified stack instructions |
| `walk [FILE] [--start STEP] [--count N]` | Narrate stack changes one page at a time |
| `walk FILE --statements [--start VISIT]` | [Follow statements](docs/statements.md), variable changes, branches and prints |
| `run FILE --reference` | Run the independent tree walker |
| `optimize examples/tiles.chalk` | Inspect [constant propagation](docs/propagation.md) across declarations |
| `assemble LISTING.csa [--binary] -o NEW` | Resolve labels and validate stack code |
| `optimize FILE [--json]` | Compare two verified compilations and explain local rewrites |
| `compile FILE [--binary] -o NEW` | Create a verified JSON or compact binary program, refusing to overwrite |
| `convert FILE --to binary -o NEW` | Convert saved bytecode in either direction with `--to json` or `--to binary` |
| `verify FILE [--json]` | Check saved instructions and report failing dataflow paths |
| `bytes FILE [--pc PC or --offset N or --all]` | [Match binary bytes](docs/binary.md#find-an-instruction-in-the-file) to instructions and source positions |
| `exec FILE [--limit N]` | Load, verify and execute bytecode |
| `disasm FILE [--bytecode] [--asm]` | Show annotated instructions or emit editable assembly |
| `resume FILE.chs [--limit N]` | Rebuild a saved session and resume debugging |
| `control FILE [--bytecode or --asm]` | [Control the debugger](docs/control.md) with strict JSON Lines requests and flushed replies |
| `debug FILE [--bytecode or --asm] [--break LINE] [--break-pc PC]` | Step through source, saved bytecode or assembly |
| `debug FILE --suite FILE --case NAME` | Bind inputs and expectations, or use `--lesson ID` for a workbook case |

```sh
python3 -m chalkstep compile examples/gcd.chalk -o demo.chb
python3 -m chalkstep verify demo.chb
python3 -m chalkstep exec demo.chb --trace 2> demo.jsonl
python3 -m chalkstep check-trace demo.chb demo.jsonl --bytecode
python3 -m chalkstep run examples/gcd.chalk --reference
```

An embedding application can [limit printed values](docs/output.md) independently of execution time. Try `python3 -m chalkstep run examples/countdown.chalk --input n=4 --output-limit 2` to see the third print refused at line 3. Omit the cap for the full countdown.

Use `--input NAME=INTEGER` once per declared name with `run`, `exec`, `profile` or `debug`. The VM's `run` and `exec` accept `--trace`. Each committed instruction produces one JSON line on stderr with a step number, PC, opcode, argument, source span and position, stack before and after, next PC, optional slot write and printed value. The write tuple is `[slot, old, new]`, where null means unset. HALT has no next PC. A failed run appends an `error` object. Parse with a JSON reader that preserves 64-bit integers.

Try [checking an intentionally incorrect trace](docs/traces.md) with `python3 -m chalkstep check-trace examples/stack.chalk examples/stack_mistake.jsonl`. The checker points to record 5 and the specific stack entry where the calculation went wrong.

Normal execution prints one integer per line on stdout **only on success**. The trace still records earlier PRINT operations if a later instruction fails. In debug mode, output is released whenever the debugger stops. Status, prompts and diagnostics use stderr. Exit codes are 0 for success, 1 for language or validation failures and 2 for usage or I/O errors. Status 3 means an unmet coverage, mutation or lint requirement, a formatting difference under `--check`, a pending debugger case or an inconclusive result. With `--json`, a language or validation failure before a report can be built produces an `error` object on stdout. Usage and I/O diagnostics go to stderr.

### Debugger commands

The same operator can compile to several PCs. Run `python3 -m chalkstep locate examples/functions.chalk 2:18` to [find both copies of a multiplication](docs/locate.md) and inspect their callers.

Try `python3 -m chalkstep debug examples/gcd.chalk --watch remainder`. Type `continue` and then `back` to undo the assignment. The value 147 moves from the local slot back to the stack. See [reverse execution and watchpoints](docs/rewind.md) for a replayable session and the Python interface.

Run `python3 -m chalkstep debug examples/gcd.chalk --break 5` and type `continue`. A breakpoint stops **before** a statement executes or at the entry to an inlined function after its parameters are bound. Continuing skips that stop once, so the same site can break again on the next iteration. Several statements on one line have separate stops. Blank lines and lines containing only braces cannot be breakpoint targets.

| Command | Action |
| --- | --- |
| `step` or `s` | Commit one instruction |
| `predict [ANSWER]`, `preview` | Check a one-step prediction or inspect its effect without changing the machine |
| `tick N`, `save FILE` | Run a bounded slice or save a replay session |
| `next` or `n` | Move to the next statement, function entry or halt |
| `over` or `o`, `finish`, `frames` | Skip a formula, pause on a return or list active calls |
| `continue` or `c` | Run to a breakpoint, watchpoint, fault or halt |
| `until-print` | Run to the next printed value or earlier debugger stop |
| `until-branch`, `decisions [N]`, `why branch N` | Stop on a conditional jump, list decisions and trace one condition |
| `expect`, `match` | Check a selected case or run to its first unexpected print |
| `seek N`, `--start-step N` | [Go straight to a step](docs/seek.md), including a particular trip through a loop |
| `route PC [N]` | [Link actual branch outcomes](docs/routes.md) to visits or skipped instructions |
| `history [N]`, `rewind N`, `reverse` | List recent instructions, rewind to a step or find a prior matching stop |
| `back` or `u` | Undo one committed instruction |
| `prev` or `p` | Rewind to the most recently executed statement start |
| `when LINE EXPR`, `value EXPR` | Stop on a condition or inspect one read-only expression |
| `why NAME`, `why output N`, `why slot N`, `why stack N` | Trace a value back through the operations that produced it |
| `watch NAME`, `unwatch NAME` | Pause on changes to slots with this name |
| `list`, `output` | Show nearby source or current output |
| `state` | Show the current instruction, location, stack and visible bindings |
| `break N`, `delete N` | Add or remove a source breakpoint |
| `locate LINE:COLUMN` | Show every mapped instruction, statement stop and call at a source position |
| `code [PC]`, `break-pc PC`, `delete-pc PC` | List verified instructions and manage [address stops](docs/addresses.md) |
| `restart` | Reset the machine, retaining breakpoints |
| `help`, `quit` | List commands or leave the debugger |

You can also set a condition after a run has finished. Type `when 5 b > 100` and `reverse` to [search the retained timeline](docs/timeline.md) for the last qualifying divisor.

At the first watchpoint on `remainder`, type `why remainder` to trace 147 to the original values 1071 and 462. After a fault, `why stack 1` can identify a zero divisor. See [tracing a computed value](docs/why.md) for the script and Python interface.

Type `continue`, `decisions` and `why branch 65` in a fresh GCD session to [explain the final loop condition](docs/decisions.md).

Set `when 5 b < 200` and `continue` in the GCD example. Then `value a % b` computes the next remainder without changing the program. See [conditional breakpoints and expressions](docs/conditions.md).

The debugger stays open after a fault or HALT. Inspect the stack with `state`, rewind, restart or use `quit`. Without a selected case, quitting while faulted exits with status 1. With a selected case, the current verdict controls the exit status. A pass returns 0, a mismatch returns 1 and a pending or inconclusive case returns 3. The CLI retains 4,096 undo entries by default. Set `--history N` to choose a capacity from 0 to 65,536. Rewinding affects logical output and steps. It cannot erase terminal text or refund the instruction budget.

## Embed it

For a small host-only package, run `python3 -m tools.core chalkstep-core.zip` and `python3 -I -S examples/core_host.py chalkstep-core.zip`. The [embedding guide](docs/core.md) shows how to import the verified archive with no installation.

Import from the extracted project directory or [build a local wheel](docs/install.md) with `python3 -m tools.wheel wheelhouse`. The wheel also installs a `chalkstep` command.

```python
from chalkstep import Machine, compile_source, interpret, run

source = "let x = 7;\nprint x * 6;"
program = compile_source(source, "answer.chalk")
vm = Machine(program, limit=100)
vm.add_breakpoint(2)
assert vm.resume() == "breakpoint"
assert vm.variables == {"x": 7}
event = vm.step()
assert event.op == "MARK"
assert vm.run().output == interpret(source).output == run(source).output == (42,)
```

`Machine` verifies its input and owns its stack, values, output and budget. A single immutable `Program` can be reused by many machines. `vm.step()` returns a Trace or None after halt. `vm.trace()` streams committed instructions. `vm.resume()` respects breakpoints and watchpoints. Set `history=N` on the machine to enable `vm.back()` and `vm.previous_statement()`. `vm.next_statement()` advances at least once while execution is active. `vm.step_over()` skips nested calls. `vm.frames` and `vm.finish()` expose the active calls and let you pause on a result. `vm.run()` and `vm.trace()` ignore breakpoints. The completed Result exposes `output`, `globals` and `steps`.

For a host in another language, run `python3 -m chalkstep control examples/gcd.chalk < examples/control.jsonl`. The [nine-message walkthrough](docs/control.md) pauses at a breakpoint, reads the first remainder and retrieves the final output. The [second exchange](examples/control_history.jsonl) explains the output, finds the final branch and reverses to the last iteration. The guide shows how to use `control_session` with binary streams directly.

For a cooperative host loop, call `vm.run_for(10)` and reschedule the machine when it yields. `save_session(vm)` and `restore_session(text)` carry a paused program across processes. See [execution slices and saved sessions](docs/sessions.md) or run `python3 -m examples.slices`.

`dumps` and `loads` exchange verified programs as JSON. `pack` and `unpack` use the [compact binary format](docs/binary.md), and `decode_program` accepts either representation as bytes. `verify` returns control-flow, stack and initialization facts. `ChalkError` exposes `phase`, `message`, `span` and `render(source, name)`. Run `python3 -m examples.embed` to see a complete [host loop](examples/embed.py).

## Learn the implementation

- [Language reference](docs/language.md) covers grammar, precedence, scope, checked arithmetic and execution limits.
- [Guard a division](docs/conditional.md) with `d ? n / d : 0`. Try `python3 -m chalkstep run examples/shares.chalk --input amount=17 --input parts=0`.
- The [syntax tree exercise](docs/tree.md) shows the difference a single pair of parentheses makes. Inspect the multiplication with `python3 -m chalkstep tree examples/grouping.chalk 4:14`.
- [Tokens and formatting](docs/layout.md) follows a short program from individual words and operators to readable source. Try `python3 -m chalkstep format examples/rough.chalk`.
- [Optional optimizations](docs/optimization.md) shows how checked constant evaluation changes the stack and instruction count. Compare the results with `python3 -m tools.compare`.
- [Control flow and value origins](docs/flow.md) explains the current stack. Try `python3 -m chalkstep explain examples/gcd.chalk 7` to see which two assignments can supply b.
- [Assembly workshop](docs/assembly.md) turns a compiler listing into editable stack code and shows how to repair a bad branch. Try `python3 -m chalkstep disasm examples/gcd.chalk --asm`.
- The [bytecode reference](docs/bytecode.md) covers the portable file format and trust boundary. Follow the [verifier worklist](docs/worklist.md) to see which instructions must be checked again.
- [Verification and timings](docs/measurements.md) covers the independent oracle, differential testing, release checks, rechecking an existing ZIP and reproducible benchmarks.

Try `python3 -m chalkstep crosscheck examples/shares.chalk --range amount=-20..20 --range parts=-3..3`. It checks all 287 combinations on the reference interpreter and both VM modes.

The compiler and reference evaluator share parsing and static name checks. The evaluator resolves values through lexical dictionaries and performs control flow directly. The VM instead follows absolute jumps and numbered slots. Tests compare both with independent expected values, including error spans. This separation lets a learner change code generation and check semantics immediately.
