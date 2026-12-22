# Where did that value come from?

A disassembly shows one instruction per row. A control-flow graph groups instructions into straight-line blocks. An explanation connects a stack operand or variable read to the instructions that could have supplied it.

At a debugger stop, [why](why.md) shows the concrete operations that contributed to a value in that execution.

## Follow a loop without running it

```sh
python3 -m chalkstep graph examples/gcd.chalk
python3 -m chalkstep explain examples/gcd.chalk 7
```

The graph has four blocks. B0 initializes the variables, B6 tests the condition, B11 computes a remainder and jumps back to B6, and B24 checks and prints the result. B6 and B11 form a cycle.

The LOAD at PC 7 reads slot 1, named b. Its possible writers are PC 5, the initializer, and PC 21, the assignment in the preceding iteration. Both can reach that read without another write. The verifier proves b has been set on every incoming path.

## Follow an operand across a branch

```sh
python3 -m chalkstep explain examples/join.csa 9 --asm
```

In the [join example](../examples/join.csa), one branch pushes 10 and the other pushes 20. After the join, PUSH 3 supplies the right operand of SUB. The explanation lists both possible left operands.

```text
Operand 1 can come from
  PC 5 PUSH 10 at 8:1
  PC 7 PUSH 20 at 11:1
Operand 2 can come from
  PC 8 PUSH 3 at 13:1
```

Assemble this file and run with `--input choose=1` and `--input choose=0`. The first prints 7 and the second prints 17. No input values are needed to build the graph.

To study the jumps that control whether an instruction runs, ask for [its guards and example paths](guards.md).

## How the analysis works

Leaders are the entry PC, jump targets and instructions following jumps or HALT. Each block extends to the next leader. Outgoing edges distinguish a nonzero fallthrough, a zero branch, an unconditional jump and an ordinary next block. Even if both conditional outcomes have the same destination, the graph retains both labels.

Two iterative depth-first traversals identify strongly connected components. A cycle group is a component of several blocks or one block with an edge to itself. Nested loops can share a group. The report describes cycles without assuming a particular source-level loop structure.

To trace a consumed operand, use its index counted from the **bottom** of the stack. The verifier guarantees a single stack height at each PC. For each predecessor, subtract the consumed count from its entry height. Values below that boundary survive unchanged. A requested value at or above the boundary came from that predecessor's produced result. Otherwise keep walking backward.

A variable read follows the same backward search until the first write to the relevant slot on each path. Visited-PC sets make both searches terminate on loops. The analysis includes all structural paths. A constant condition can leave a structurally possible assignment unobserved at runtime. Compare these results with [coverage](coverage.md).

## Data formats

Use `--bytecode` for saved programs or `--asm` for assembly source. The default is language source. Both `graph` and `explain` accept `--json`. Graph JSON uses half-open block ranges. The text view prints inclusive ranges for readability. The optional `graph --dot` emits Graphviz text with instruction labels and edge kinds. Rendering DOT is optional and requires a separate viewer.

In Python, `FlowGraph(program)` exposes `blocks`, `cycles`, `predecessors`, `proof`, `report()` and `explain(pc)`. Each explanation includes stack heights, initialized slot indices, incoming and outgoing PCs, possible operand sources from left to right and possible last writers for a LOAD. The graph is computed once and each origin query walks only the necessary predecessors.
