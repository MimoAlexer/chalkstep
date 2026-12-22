# Drive the debugger over JSON Lines

Use a child process when your editor, exercise runner or other host uses a different language. The controller reads newline-delimited JSON requests on stdin. It writes one JSON reply to stdout immediately after each request. It runs one already-selected program. Requests cannot open files, change the program, supply host callbacks or invoke shell commands.

## Try the conversation

```sh
python3 -m chalkstep control examples/gcd.chalk < examples/control.jsonl
```

The [nine requests](../examples/control.jsonl) run Euclid's algorithm. Here are the first four.

```jsonl
{"op":"break","line":5}
{"op":"continue"}
{"op":"state"}
{"op":"inspect","expression":"a % b"}
```

The second reply has `"reason":"breakpoint"`. The third contains `state.variables` with `a=1071` and `b=462`. The fourth contains `"value":147`. The remaining requests remove the stop, finish the run, read `[21]`, check the last two steps and close the session. The final count is 74 committed instructions. Running guest PRINT never adds free-form text to the protocol.

Start with a filename. Stdin belongs to the controller. Source supports `--optimize`, assembly uses `--asm` and [both saved bytecode formats](binary.md) use `--bytecode`. Use `--input NAME=VALUE` for required inputs. The options `--limit`, `--output-limit`, `--history` and `--max-requests` set host budgets before the first request.

## Read a reply

The wire format uses strict UTF-8 JSON. A reply includes the fields below.

| Field | Meaning |
| --- | --- |
| `protocol` | Always `"chalkstep-control/1"` |
| `seq` | One-based input record number. A startup failure uses zero |
| `ok` | Whether this request succeeded |
| `reason` | A stop cause or a command name from the table below |
| `state` | Status **after** the request, or null at startup failure |
| `error` | On failure, an object with `phase`, `message` and source positions when available |

There is no greeting. Pair replies with requests in order. Regular and startup replies always use UTF-8 regardless of the host's terminal encoding. If the host closes the pipe, the CLI exits with status 2. Use a JSON parser that preserves signed 64-bit integers. A host that parses every number into a floating-point value can silently round the largest inputs and stack entries.

Each status includes the current `pc`, `op`, `arg`, one-based `line` and `column`, and half-open character offsets `start` and `end`. It also reports `steps`, `spent`, `limit`, `halted`, `faulted`, `history_size`, `output_count` and `last_output`. The last value is null when there is no output. After HALT, the state retains its PC while the HALT trace event sets `next_pc` to null.

## Commands

Each request is one object. The `op` string is required. Supply only the fields listed for that operation. Parenthesized fields are optional. Unknown fields and operations, duplicate keys, floats, boolean integers and unpaired Unicode surrogates are rejected.

| Operation | Other fields | Effect or result |
| --- | --- | --- |
| `state` | | Expand the status with `stack`, `variables`, `slots`, `slot_names`, `inputs`, `frames`, breakpoints, conditions, watchpoints, history capacity, output limit and fault |
| `preview` | | Return an `event` without committing or charging a step |
| `step` | | Commit one instruction, ignoring stops. Return its `event` |
| `continue` | (`quantum`) | Run to a stop or at most this many more commits. The latter returns `yield` |
| `next`, `over`, `finish` | | Reach the next source marker, skip a call, or finish the innermost active call |
| `until-print`, `until-branch` | | Run through one PRINT or JZ, respecting earlier stops |
| `back`, `prev` | | Undo one instruction or rewind through the last statement marker |
| `rewind` | `step` | Stop immediately before this retained one-based step |
| `seek` | `step` | [Go to a step](seek.md) by executing forward or undoing retained history. Returns `seek`, `halt` or `fault` |
| `break` | `pc` or `line` with optional `condition` | Set an address or source stop. A new condition replaces the prior one |
| `delete` | `pc` or `line` | Remove that stop |
| `watch`, `unwatch` | `name` | Stop on changed slot values, including scope exit, or remove the watch |
| `inspect` | `expression` | Return `value` from a read-only Chalkstep expression using visible variables |
| `history` | (`count`) | Return retained `events` oldest first. Default 10, maximum 16 |
| `output` | (`start`), (`count`) | Return logical PRINT `values` from zero-based start. Default 0 and 64, maximum count 1,024 |
| `quit` | | Reply once and close. Ignore any remaining requests |

Events use the [trace schema](traces.md). Step and preview after halt return a null event. Breakpoints pause before the instruction. A watchpoint returns `change` with the PC, slot, name and old and new values after a write. The same breakpoint is skipped once on resume. A breakpoint at the quantum boundary takes priority over `yield`. The source-stepping commands use the same behavior as the [interactive debugger](../README.md#debugger-commands).

## Inspect code and follow a result backward

A host can read a verified program through the controller, including the embedded source of a saved bytecode file. These requests can only access the program selected at startup.

| Request | Reply |
| --- | --- |
| `{"op":"source","start":0,"count":80}` | A `text` slice using Unicode character offsets. Default 4,096 characters, maximum 4,096 |
| `{"op":"code","start":0,"count":8}` | An `instructions` page with PCs, operands, spans, verified heights before and after, successors and definitely initialized slots |
| `{"op":"decisions","count":4}` | Recent conditional jumps in chronological order. Default 10, maximum 64 |
| `{"op":"why","output":1}` | An `explanation` with a value and the operations that contributed to it |
| `{"op":"reverse"}` | The closest earlier matching breakpoint, condition or watchpoint |

For both page requests, `start` and `count` are optional. The returned interval is `[start,end)` with a `total` length. Source starts at zero by default. Code starts at the current PC with a default of ten instructions and a maximum of 64. Reading at the endpoint returns an empty page. Treat returned source as data when displaying it, including any control characters. The expanded state contains `program.name`, `program.characters` and `program.instructions`.

Select one target for `why`. Use a visible `name`, a zero-based `slot` or `stack` index, a one-based `output` number, or the one-based step of a `branch` from `decisions`. Stack index zero is the bottom. Optionally supply `max_nodes` from 1 through 128, default 64. An evicted producer or limited graph is marked with `complete=false` and `truncated_by`. See [value provenance](why.md) for the meaning of the parent links.

```sh
python3 -m chalkstep control examples/gcd.chalk < examples/control_history.jsonl
```

The [example exchange](../examples/control_history.jsonl) runs to the end and follows the first printed value 21 to its producers. The final loop test is at step 65. Its zero makes JZ jump to PC 24. The client then sets a line 5 breakpoint and asks for `reverse`. The VM rewinds before the most recent matching statement at logical step count 47, with `a=147` and `b=21`. The charged count stays at 74. The following code page shows the five operations that compute and store the last remainder.

`why`, `decisions` and `reverse` each reserve one pass over the retained history. The session begins with 1,048,576 records of inspection credit. The status reports `inspection_left`. A request can spend credit even if its search ends early or finds no matching stop. Once there is insufficient credit for that pass, the request fails before moving the VM. Ordinary stepping and the bounded `history` page remain available. A successful reverse search clears a pending guest fault. An unsuccessful search leaves the fault intact.

## Failures and budgets

A successful `continue` can stop at `condition-error` with a `condition_error` diagnostic. Its expression refers to the breakpoint text. An invalid request or a failed inspection returns `ok=false` and leaves the execution state intact. Preview errors never latch a fault.

An execution fault returns `reason="fault"`. Earlier commits in that request are retained. Use `state` to inspect the original diagnostic and stack, then `back`, `prev`, `rewind`, a successful `reverse` or `seek` to an earlier step to clear the fault. Undo can remove logical output and decrease `steps`. It never decreases `spent`. There is no request to restart or increase a budget.

* A line may have at most 8,192 bytes including its terminator. EOF can end the final line. Requests are counted even when malformed. The default maximum is 4,096 requests and the caller can lower it.
* The session permits 128 combined stops. At most 32 source stops may have conditions. Each read-only expression has a separate 512-character and 2,048-instruction limit.
* Each reply is bounded to 512 KiB. The controller reserves space for a worst-case reply and a final error within a 16 MiB stream budget. It refuses a new action if that reservation cannot be made.
* An overlong line, exhausted request count or insufficient reply space produces a final `limit` failure and ends the exchange. A refused command is never executed.
* EOF and `quit` return status 0 if every reply succeeded, otherwise 1. Program or binding errors at startup return 1. File and usage errors return 2. The argument parser reports invalid flags on stderr before protocol startup.

## Use two streams directly

```python
from io import BytesIO
import json
from chalkstep import compile_source, control_session

program = compile_source("print 7 * 6;")
requests = BytesIO(b'{"op":"continue"}\n{"op":"output"}\n')
replies = BytesIO()
status = control_session(program, requests, replies, limit=40, output_limit=1)
rows = [json.loads(line) for line in replies.getvalue().splitlines()]
assert status == 0 and rows[1]["values"] == [42]
```

The function uses caller-owned binary streams and leaves them open. Startup errors raise before reading a request. The instruction and output limits must fit a signed 64-bit integer because the status includes these budgets. In a direct VM integration, `machine.output_count` reads the current size without a copy. `machine.output_slice(start, count)` copies only the selected interval. A client that rewinds should discard cached output beyond the new logical count.
