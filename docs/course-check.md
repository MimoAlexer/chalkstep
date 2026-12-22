# Check an instructor's course

A starter that already passes every test provides little guidance. A worked solution that fails a test leaves a learner with an impossible target or a misleading example. The instructor check looks for both problems.

```sh
python3 -m chalkstep learn --course examples/workshop.course.json --self-check
python3 -m chalkstep learn --course examples/workshop.course.json double --self-check --json
python3 -m chalkstep learn --self-check
```

The [sample course](../examples/workshop.course.json) gives this result.

```text
VERIFIED  double  starter mismatches 1  solution 2/2  28 steps
VERIFIED  clamp  starter mismatches 2  solution 5/5  116 steps
Verified 2/2  failed 0  inconclusive 0  unverified 0  144 steps
```

Opening a [course file](course.md) to browse its contents never runs programs. The explicit `--self-check` action runs the starter and available worked solution for each selected lesson. Use `learn ID --check FILE` to assess an individual submission.

## Reading the result

| Outcome | Meaning |
| --- | --- |
| Verified | At least one meaningful starter mismatch and every solution case passed |
| Failed | An invalid exercise, an ineffective starter, an incorrect solution or a mismatched input diagnostic |
| Inconclusive | An instruction cap, printed-value cap, skipped run or limit expectation prevents a complete check |
| Unverified | The starter exposed a gap but the course has no worked solution |

The checker compiles both programs and compares their declared input names, allowing a different declaration order. A case intended to exercise ordinary execution must provide exactly those names. Only cases explicitly expecting input errors may supply other sets of names. Input-error tests must match their declared diagnostic. Each lesson also needs at least one expected success.

A wrong integer, a missing output, a wrong binding, an unexpected runtime fault or a missing expected fault can demonstrate unfinished work. A missing input, parse error or timeout cannot. For example, the built-in `average` starter overflows on three large inputs. Those genuine runtime failures demonstrate why the starter needs to change. The solution passes all its cases.

The JSON report includes each stage's first definite mismatch and its statement and branch coverage. Verification means the provided cases agree with the worked solution. To investigate gaps in a suite that already passes, use [operator mutation](mutation.md).

## A reproducible budget boundary

```sh
python3 -m chalkstep learn --course examples/workshop.course.json double --self-check --total-limit 27
python3 -m chalkstep learn --course examples/workshop.course.json double --self-check --total-limit 28
```

The starter spends 12 instructions on its two cases. The worked solution needs 16 more. With a total of 27, its last HALT is still pending. At 28 the check completes.

A failed instruction costs no committed step, but it still needs permission to be attempted. The entire built-in workbook commits 123,212 steps. Its final case expects an assertion failure. With `--total-limit 123212` the budget stops that last attempt. With `--total-limit 123213` all 130 solution checks pass and one step remains.

The default limits are 100,000 instructions per case and 1,000,000 shared across every selected starter and solution. Adjust them with `--limit` and `--total-limit`. Add `--output-limit` to cap the number of integers each case can print. All three options also work with `learn --check`. A test expecting a resource interruption remains inconclusive during instructor checks. Use the [ordinary suite runner](lessons-runner.md) to test exact resource behavior.

For a group of lessons the result prioritizes failed, inconclusive, unverified and verified, in that order. Exit codes are 0 for verified, 1 for a failed check or invalid course, 2 for command or file errors and 3 for inconclusive or unverified.

## Python

```python
from pathlib import Path
from chalkstep import check_course, load_course

items = load_course(Path("examples/workshop.course.json").read_text(encoding="utf-8"))
report = check_course(items, total_limit=144)
assert report["status"] == "verified"
assert report["summary"]["starter_mismatches"] == 3
assert report["summary"]["solution_passes"] == 7
assert report["summary"]["remaining"] == 0
```

Call `check_course()` for the built-in catalog. Pass a tuple or list of lessons to select a custom group. The host interface validates the same course size and content restrictions as the CLI.
