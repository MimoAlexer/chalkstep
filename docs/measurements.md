# Validation and timing

Run the checks from the directory containing README.md. They use the Python standard library.

```sh
python3 -m unittest discover -s tests -v
python3 -m tools.benchmark
python3 -m tools.release ../new-release-directory
```

The release command builds a temporary candidate, compares its members byte for byte with the originals and unpacks into a temporary directory containing a space. It runs the test suite and calls the CLI in new Python processes from that extraction. To test two installed Python versions, add `--also python3.13`. Only after every interpreter succeeds does it create the versioned ZIP and compare it with the tested candidate. Existing archive names are never overwritten.

Use `python3 -m tools.release ../new-release-directory --verify-only` to repeat the checks on an existing source archive. Run this from the same source version. Add the same `--also` or `--check-install` flags to include those checks. The command compares member names, lengths and bytes against the current tree before extracting. A changed source file will fail the comparison. The final line gives the SHA-256 digest for your own release notes.

The [optional installation check](install.md) builds a wheel with package indexes disabled and installs it into an empty virtual environment. The installed command and Python import both run outside the source tree. Use `--check-install` on the release command when local pip is available.

## What the tests cover

- An independent oracle checks 636 unique source programs against both engines. It covers all pairs of binary operators at three operand choices, exact rational division, GCD, divisors, lexical shadowing and exact error offsets.
- The [conditional expression](conditional.md) oracle checks 127 inputs on the reference interpreter and both VM modes. Another 120 generated choice trees use a separate integer result as the oracle. The [crosscheck command](crosscheck.md) makes a similar comparison available on custom programs.
- A separate generator uses seed 734121 and creates 500 bounded programs with nested expressions, loops, branches and local variables. The tree walker, direct VM and serialized-then-loaded VM agreed on 264 results and 236 faults. The comparison includes final globals and error spans.
- A concrete producer stack and slot writer table check static explanations against dynamic traces for 88 sets of inputs, including nested shadowing and stack values crossing loop edges.
- The optional optimizer is checked against the same 500-program differential corpus, a second seed of 500 programs with bytecode and marker checks, plus 31 hand-selected cases that stress fault ordering and checked arithmetic.
- The assembler round-trips 100 generated programs. It checks instructions, slots, verification results, canonical listings, runtime values and exact fault states.
- Verifier tests use manually constructed graphs. A small exhaustive test compares initialization masks to concrete paths for 64 branch-and-loop graphs. Other cases cover inconsistent stack heights, underflow, invalid jumps, unreachable instructions, a late loss of initialization and the maximum code length.
- A separate forward trace tracks the producer of every stack entry and checks 129 branch explanations. It includes repeated loop tests, both outcomes going to the same PC, history eviction, session replay and a later fault.
- A history-free forward recording checks reconstructed traces at 855 execution states across five history capacities. A separate model checks reverse stops, including overlapping watchpoints and lexical shadows.
- A forward-only debugger oracle captures every public state, then checks 7,445 seeded forward, backward and statement-rewind actions across different history capacities. It checks output, slots, PC, stack, replayed events and spent budget.
- Saved sessions round-trip at every instruction boundary of the parameterized GCD example. A further 2,400 seeded combinations of stepping, replays, breakpoints, watches, restarts and partial undo check all public state and byte-stable saves.
- Independent arithmetic checks cover 26 sets of function inputs and seven fault locations, including eager unused arguments and nested parameter shadowing. Expansion checks exercise the instruction, stack, slot and depth limits.
- Hand-written control-flow examples test call ranges independently of code generation. They cover 96 nested calls, 100 siblings, illegal entries, out-of-range exits and attempts to consume a caller operand.
- An independent coverage oracle enumerates every successful input in small domains and compares its full set of statement and branch identities with the selected rows. It verifies that no selected row can be removed without losing coverage.
- The workbook includes 130 cases. The five follow-up solutions have 573 additional checks, including dynamic programming for all 501 valid packing orders and a separate arithmetic series formula for row totals.
- An independent grid model exercises nested formulas, shadowed bindings, early loop exits and runtime faults. Across six rule sets and ten input vectors, original and formatted programs are checked in three execution modes, for 360 comparisons.
- A search oracle derives the first differing input for 21 arithmetic checks over a 120-row domain. Additional cases cover exactly 4,096 combinations, signed endpoints, transactional errors and a budget that ends one instruction before the second HALT.
- Nine independently tokenized layouts place comments across all 159 boundaries of a 158-token example. The checks preserve every operator and operand in ordinary and optimized code, including the minimum signed integer.
- The rename oracle tests 104 valid cursor positions, 22 places where variable references could silently bind to another declaration and five declaration collisions. It compares ordinary and optimized opcode operands independently of the source index.
- A triangular grid fixture checks 24 pairs of inputs with nested breaks and continues. A second fixture follows every scope cleanup through three shadowed names.
- The debugger's value explanations are compared with a separately constructed forward graph including 525 original queries and additional function calls. They cover repeated outputs, history eviction, replay, optimized instructions and stack values crossing a loop.
- A forward search from every write checks the linter's backwards liveness result on 39 programs with 141 writes.
- A hand-calculated 11-record trace at the signed 64-bit minimum checks trace emission and replay. Mutations include a boolean substituted for 1, an altered assignment and a one-unit error in a large printed value.
- The source lookup is checked at every character and the end of eight programs, including overlapping records and multiple inlined copies. Hand-labeled debugger transitions cover all 26 opcodes in the preview tests.
- An independent arithmetic example checks all 13 binary substitutions against 42 reference runs. A separate 25-point grid derives six distinguishing inputs, four distinct suggestions, one finite-domain agreement and exactly 5,623 committed instructions including the initial survey.
- The practice grader checks questions from assembly loops and arithmetic with a second stack value beneath the operands. Course round trips preserve every built-in test case and omit solutions when requested.
- Run `python3 -m tools.check_paths` for a larger diagnostic exercise. Seed 20261219 produces 25,000 tiny graphs. On Python 3.12, 248 passed verification, 941 received structural errors and 23,811 received dataflow errors. The independent replay checks edge choices, stack heights and slot states at every address on those routes.
- The isolated engine ZIP exchanges all 130 workbook cases with the full package. The [controller](control.md) also has a live pipe test that waits for each JSON reply before sending the next request. An independent bytecode fixture checks every byte of the binary layout across two records.
- CLI tests use subprocesses, temporary files, paths with spaces and scripted debugger input. Format and VM tests cover strict decoding, fault atomicity, breakpoint rearming, exact step limits and trace continuity.

## One measurement

Measured on Chalkstep 1.37.0 with CPython 3.12.16 on a shared Linux x86-64 cloud computer. The workload was [primes.chalk](../examples/primes.chalk), which prints the first ten primes. Its 64 instructions executed 1,619 times in total, with peak stack height 2. The JSON bytecode using the default source label occupied 1,638 bytes.

Each row measures 11 batches of 25 operations after a warm-up. Values are microseconds per operation, from a single run. Startup and file I/O are excluded. The execution row reuses a verified machine. The reference row includes frontend work, so these figures do not establish a general speed ratio.

| Operation | Median µs | Batch range µs |
| --- | ---: | ---: |
| Compile and verify | 769.2 | 620.0–1,393.4 |
| Verify an existing program | 52.3 | 47.9–656.4 |
| Decode and verify | 358.6 | 295.7–660.7 |
| Restart and execute | 1,212.4 | 936.0–2,217.2 |
| Parse, resolve and interpret | 1,354.7 | 1,239.2–1,982.1 |

Timing varies with CPU scheduling, Python version, workload and tracing. The benchmark checks the result before reporting measurements.
