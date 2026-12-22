# Create a course file

A course is a self-contained UTF-8 JSON file. It includes instructions, two hints, starter code and a [test suite](lessons-runner.md) for each exercise. A worked solution is optional. Try the two lessons in [workshop.course.json](../examples/workshop.course.json).

```sh
python3 -m chalkstep learn --course examples/workshop.course.json
python3 -m chalkstep learn --course examples/workshop.course.json double --hint 1
python3 -m chalkstep learn --course examples/workshop.course.json --student --export class.json
python3 -m chalkstep learn --course class.json double --init double.chalk
python3 -m chalkstep learn --course class.json double --check double.chalk
```

The starter leaves the wrong result for x = 1. It should print 2 and leave only the original input in the final globals. Debug the failing case.

```sh
python3 -m chalkstep debug double.chalk --course class.json --lesson double --case One
```

Type `match`, then `why output 1`. Change the starter to `input x; print x + x;` and run the check again. Both cases should pass. When resuming a saved session, supply the same course, lesson and case explicitly to reattach its expectations.

Before sharing a lesson, [run the instructor checks](course-check.md) with `python3 -m chalkstep learn --course examples/workshop.course.json --self-check`. This explicitly runs each starter and available worked solution.

## Share just the intended material

```sh
python3 -m chalkstep learn clock --export clock.json --student
python3 -m chalkstep learn --export complete.json
python3 -m chalkstep learn --course clock.json clock --list-cases
```

The first command exports one exercise. The second exports the entire built-in workbook, **including solutions**. Use `--student` to omit every solution field. Test cases, expected outputs, hints, comments and any other information in the remaining fields stay readable. Review a file before sharing it. A course is a teaching aid with visible tests.

Export and starter creation refuse to overwrite an existing destination. Use `--export -` for stdout. The course option takes a filename. A custom catalog replaces the built-in selection for that invocation, including in the debugger. The portable application and installed CLI accept the same data.

## Format

```json
{
  "format": "chalkstep-course/1",
  "lessons": [
    {
      "id": "double",
      "title": "Twice the input",
      "prompt": "Print twice the value of x.",
      "hints": ["Use addition.", "Add x to itself."],
      "starter": "input x; print 0;",
      "solution": "input x; print x + x;",
      "suite": {
        "format": "chalkstep-tests/2",
        "cases": [
          {"name": "One", "inputs": {"x": 1}, "output": [2], "globals": {"x": 1}}
        ]
      }
    }
  ]
}
```

All fields shown are required except `solution`. Omit that field entirely when unused. Within each exercise, embed a complete version 1 or version 2 test document. Version 2 supports exact final globals. The file has no path, command or plugin fields.

* The file limit is 1 MiB. It accepts 1 to 32 exercises and up to 512 cases in total, with the ordinary limit of 256 cases per suite.
* IDs use 1 to 32 lowercase ASCII letters, digits and single hyphens. Start with a letter, end with a letter or digit and keep each ID unique.
* The title, prompt and both hints must contain printable text on a single line. Limits are 120 characters for a title, 4,096 for a prompt and 512 for each hint.
* Each source string holds at most 65,536 characters. It can contain printable text, tabs, LF and CRLF. Terminal control sequences, unpaired Unicode surrogates, bare carriage returns and hidden direction controls are rejected.
* Duplicate JSON fields, unknown fields, noninteger numbers and malformed test data invalidate the entire course.

Browsing and importing validate the data without compiling or executing a starter or solution. This allows unfinished starter code. When checking a submission, only the file explicitly passed to `--check` runs.

## Python

```python
from pathlib import Path
from chalkstep import dump_course, lesson, load_course, workbook

items = load_course(Path("examples/workshop.course.json").read_text(encoding="utf-8"))
student = dump_course(items, include_solutions=False)
assert lesson("double", course=load_course(student)).solution is None
clock_only = dump_course([lesson("clock")])
assert len(load_course(clock_only)) == 1
assert len(workbook()) == 12
```

The importer returns an ordered tuple of immutable `Lesson` values. The Python exporter returns JSON text and performs the same validation as the importer.
