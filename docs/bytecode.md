# Bytecode and verification

By default, `compile` and `assemble` produce UTF-8 JSON, usually saved as `.chb`. Use `--binary` for [compact binary bytecode](binary.md). Both formats use the same verifier. The first three formats require all five top-level fields. The fourth adds a frame table. This is a complete program that prints `5`.

```json
{
  "format": "chalkstep/1",
  "name": "five.chalk",
  "source": "print 2 + 3;",
  "slots": [],
  "code": [
    ["MARK", null, 0, 12],
    ["PUSH", 2, 6, 7],
    ["PUSH", 3, 10, 11],
    ["ADD", null, 8, 9],
    ["PRINT", null, 0, 5],
    ["HALT", null, 12, 12]
  ]
}
```

The encoder chooses the earliest required format. Plain programs use `chalkstep/1`. INPUT requires `chalkstep/2` or newer. A bare SITE requires `chalkstep/3` or newer. Compiled [function calls](functions.md) with return ranges use `chalkstep/4`. The decoder accepts all four versions. Each INPUT takes a slot index and refers to that slot's name. The host supplies every statically listed name once, even if hand-authored control flow skips a particular INPUT. Repeated visits to one INPUT instruction restore the original input value. Two different INPUT sites cannot request the same name. The compiler emits input declarations as a straight-line prefix.

The version 4 `frames` array is nonempty. Each row is `[site_pc, end_pc, call_name_start, call_name_length]`. These are integers. PCs describe a half-open range and the name length counts source characters. Earlier versions omit `frames`. The verifier [checks region boundaries and stack effects](frames.md) before the VM uses this metadata for debugging.

Each instruction is `[opcode, argument, start, end]`. Offsets are zero-based Unicode character positions, with the end excluded. A zero-width span can mark the end of the file. Each position in the code array is a program counter (PC). Jump operands are absolute PCs. The initial PC is zero.

The operand stack starts empty. The right operand of a binary operation is on top. Statement markers have no effect on values. They give each source statement a single breakpoint site, including each evaluation of a loop guard.

| Opcode | Argument | Consumed → produced | Meaning |
| --- | --- | --- | --- |
| PUSH | signed integer | 0 → 1 | Push a literal |
| INPUT | slot index | 0 → 0 | Write a host-provided integer snapshot to the slot |
| LOAD | slot index | 0 → 1 | Push the value in an initialized slot |
| STORE | slot index | 1 → 0 | Bind the popped value |
| CLEAR | slot index | 0 → 0 | Remove a local at scope exit |
| NEG, NOT, BOOL | null | 1 → 1 | Checked negation, logical inversion, truth normalization |
| ADD, SUB, MUL, DIV, MOD | null | 2 → 1 | Checked integer arithmetic |
| EQ, NE, LT, LE, GT, GE | null | 2 → 1 | Compare and produce zero or one |
| JUMP | target PC | 0 → 0 | Always branch |
| JZ | target PC | 1 → 0 | Branch when the popped value is zero |
| PRINT | null | 1 → 0 | Append to program output |
| ASSERT | null | 1 → 0 | Fault if zero |
| MARK | null | 0 → 0 | Statement start, requires an empty stack |
| SITE | null | 0 → 0 | Inlined function entry, preserves a possible caller stack prefix |
| HALT | null | 0 → 0 | Terminate, requires an empty stack |

## Why a verifier needs to revisit a loop

Follow each update with the [verifier worklist](worklist.md), including a failed read on the second pass through a loop.

Imagine a variable initialized before a loop, read at its head and cleared in its body. On the first visit, the read looks valid. When the verifier follows the jump back to the loop head, it learns that the variable might have been cleared. That loss of information must propagate to the read.

`verify(program)` first checks every instruction's shape and operands and constructs successor lists. Every PC must be reachable from entry in this graph. The scan treats both outcomes of a conditional jump as possible even if the preceding instruction pushed a constant. At least one HALT is required. The final instruction may jump, halt or otherwise prevent fallthrough.

A worklist then tracks two facts at every instruction entry.

- The operand stack **height** must agree across all incoming edges. Each operation needs its full operand count. A net stack change of zero still requires an operand for NEG.
- A bit mask records **definitely initialized slots**. STORE or INPUT sets a bit and CLEAR removes it. The verifier intersects incoming masks and revisits a PC if it loses a bit. Each bit can be lost only once per PC, so the analysis terminates.

The returned `Verification` exposes `heights`, `initialized`, `successors` and `max_stack`. Successors of JZ are listed in fallthrough, target order with duplicates removed. A test enumerates all concrete initialization states in 64 tiny loop graphs independently of the worklist.

When a dataflow check fails, a [`VerificationError`](failures.md) carries one or two static paths explaining the rejection. Structural failures still use `ChalkError`.

## Trust and limits

Files contain data only. The decoder rejects duplicate fields, unexpected keys, floats, non-finite numbers, giant integers, bad spans, unknown operations, wrong operand types and invalid control flow. The VM verifies again at construction, even when passed a manually built Program.

Validation establishes structural facts about the code. It cannot prove termination, rule out arithmetic errors or authenticate the source label. A person editing a file can replace source text while retaining valid instructions. Recompile trusted source when its exact correspondence matters.

JSON files are capped at 4 MiB and binary files at 2 MiB. Starting with version 1.1, the operand stack is capped at 256 entries to bound trace snapshots. Older hand-written programs with deeper stacks are rejected. Compiler-produced v1 programs already fit within this limit. Source is limited to 65,536 characters, code to 65,536 instructions and slot tables to 256 names. Source labels are at most 1,024 characters and exclude control characters. Use an execution budget and stream traces. Full stack snapshots can be large. For an untrusted workload, also impose process-level time, memory and output limits in the host.
