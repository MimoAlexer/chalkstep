# Pause a program and resume later

## Give the host a turn

Many embedders want a program to do a little work, then let the host run another task. `run_for(n)` commits at most n virtual instructions and returns a stop reason. The host decides when to call it again.

```python
from chalkstep import Machine, compile_source, restore_session, save_session

vm = Machine(compile_source("let a = 2; print a;"), history=20, limit=50)
assert vm.run_for(2) == "yield"
assert vm.stack == (2,)
text = save_session(vm)
continued = restore_session(text, max_limit=50)
assert continued.run_for(5) == "halt"
assert continued.output == (2,)
```

The stop reason is `yield`, `breakpoint`, `watchpoint`, `condition-error` or `halt`. A [condition error](conditions.md) pauses before the statement and leaves the program state unchanged. A breakpoint reached at the end of a slice still stops before its statement. A watched write or HALT on the last instruction takes priority over a yield. An arithmetic fault or exhausted hard budget raises ChalkError. A slice never increases the hard budget.

Run `python3 -m examples.slices` to see a [round-robin host loop](../examples/slices.py) interleave three GCD computations in ten-instruction slices. It restores one machine in the middle. The tasks finish after 38, 70 and 86 instructions.

## Save a debugger session

Run `python3 -m chalkstep debug examples/gcd.chalk --break 5`. Enter these four commands.

```text
tick 2
continue
save lesson.chs
quit
```

Start a fresh process with `python3 -m chalkstep resume lesson.chs`. The machine is still paused just before the first remainder calculation. Type `state`, `delete 5`, `continue` and `quit`. The result is 21.

The debugger treats everything after `save` as a literal filename, including spaces. It creates a new file and refuses overwrites. Earlier program output remains visible through `output`. Restoring does not send earlier print values to stdout again. If you save at a fault, the bookmark points to the last committed instruction boundary. Continuing retries the faulty opcode.

## What gets saved

A `.chs` file is a data-only JSON record. A session with an explicit [printed-value limit](output.md) uses `chalkstep-session/4`, which includes the cap and both arrays of breakpoint settings. Without a printed-value limit, sessions with [instruction breakpoints](addresses.md) use `chalkstep-session/3` and include validated instruction addresses and optional line conditions. Sessions with only line conditions use `chalkstep-session/2`. Other sessions keep the original `chalkstep-session/1` format. It contains the verified program with source text, all input values, logical progress, charged work, history capacity and retained length, breakpoints, watchpoints and pause flags. Treat it as a copy of your code and input data. It is neither encrypted nor authenticated.

On restore, the loader validates the record and embedded bytecode, constructs a fresh machine, then silently replays exactly the recorded number of logical steps. The replay rebuilds the stack, variables, program output, history and program counter. Those fields cannot be installed from the file. A timeline that crosses a fault or continues beyond HALT is rejected. Previously charged work and evicted undo entries remain accounted for.

Replay takes time proportional to logical progress. Files are capped at 8 MiB. The caller supplies `max_limit` in Python, or `--limit` on the resume command. Its default is 100,000. A saved hard budget greater than this host cap is rejected **before** any replay. Lowering the cap does not silently shorten the saved run.

To bound the integers buffered during replay and future execution, pass `max_output` to `restore_session` or use `resume --output-limit N`. The smaller of the saved and supplied caps applies. A timeline that already printed too many values fails replay. This works for old files too.

A bookmark is editable data. These checks establish a replayable state for its embedded program. They do not identify who made the file or enforce spending across separate processes. A host that needs a cumulative quota must count its own work across sessions, including replay.
