# Check a folder of answers

Start the twelve [workbook exercises](workbook.md) in a new directory. This works from the source tree, a portable app or an installed copy.

```sh
python3 -m chalkstep learn --init-all answers
python3 -m chalkstep learn --progress answers
```

Each exercise gets a UTF-8 source file named after its ID. The folder starts with twelve deliberately unfinished programs. The initial check returns status 1. No worked solution is copied into it. An existing directory is refused, even if empty.

Open `answers/clock.chalk`. Replace the three placeholder prints with calculations for hours, minutes and seconds. Ask for a hint or compare your work against one named case.

```sh
python3 -m chalkstep learn clock --hint 1
python3 -m chalkstep learn clock --check answers/clock.chalk --case "One of each unit" --explain
python3 -m chalkstep learn --progress answers --json
```

The progress command reads the current answers afresh. It saves no settings, scores or hidden files. Continue in the same folder on another computer by copying the answer files and using the same workbook or course.

## A smaller classroom example

```sh
python3 -m chalkstep learn --course examples/workshop.course.json --init-all workshop
python3 -m chalkstep learn --course examples/workshop.course.json --progress workshop
python3 -m examples.progress
```

The workshop has two exercises. In [the Python example](../examples/progress.py) the learner has fixed `double` and left `clamp` unchanged. The result reads `1/2 solved`. The grader needs only test cases. A [course exported for students](course.md) works without any instructor solutions.

## Interpret the report

| Lesson status | Meaning |
| --- | --- |
| `solved` | Every named case passed |
| `failed` | A complete case failed. The first difference is included |
| `invalid` | The program did not compile. Use the reported line and column |
| `missing` | The expected source file was absent |
| `inconclusive` | The shared instruction budget did not cover every case |

The process exits 0 when all lessons are solved, 1 for a failure or invalid answer and 3 for an otherwise incomplete folder. An invalid command or a file access problem exits 2. An earlier failure remains a failure even if later lessons run out of work.

The per-case `--limit` and `--output-limit` behave like [ordinary tests](lessons-runner.md). The single `--total-limit` covers the entire course in catalog order. When that budget interrupts a case, the grader withholds credit even if the last expected PRINT already committed. The `cases` total counts all course cases, including missing or unfinished work.

Use an ordinary local directory you control. Only the named files are opened. Unrelated files are ignored. Matching links, special files, non-UTF-8 data and files exceeding 262,144 bytes are refused. Standard 65,536-character source limits apply after decoding. Folder mode also rejects IDs reserved for Windows devices. Correct an I/O problem before retrying. A write failure such as a full disk may leave a partially initialized new directory. Existing files are never overwritten.

## Embed the review

```python
from chalkstep import course_progress

report = course_progress({"clock": "input seconds; print 0;"})
assert report["summary"]["missing"] == 11
assert report["lessons"][0]["status"] == "failed"
```

Pass a dictionary mapping exact exercise IDs to source strings. Unknown IDs are rejected. Use `course=load_course(text)` to select a different catalog. A host controls storage and decides which answers to supply.
