"""Pre-instruction snapshots by manual stepping, cell values from hand calculations."""
import unittest

import chalkstep as c


LOOP = """input n;
let acc = 0;
while n >= 0 {
    let doubled = n * 2; print doubled;
    acc = acc + n;
    n = n - 1;
}
print acc;"""

EXPRESSIONS = ("n", "doubled", "12 / n", "n ? 12 / n : -7", "acc",
               "9223372036854775807 + n", "!!n", "n+1")


def cell_error(index, expr):
    if expr == "12 / n":
        message, start, end = "division by zero", 3, 4
    elif expr.startswith("922337"):
        message, start, end = "signed 64-bit integer overflow", 20, 21
    else:
        name = expr.split()[0]
        message, start, end = f"'{name}' is not bound at this stop", 0, len(name)
    return dict(index=index, message=message, start=start, end=end)


def stops(program, line, options):
    vm = c.Machine(program, **options)
    visits = []
    try:
        while not vm.halted:
            ins = vm.instruction
            pos = ins.span.start
            if ins.op in ("SITE", "MARK") and program.source.count("\n", 0, pos) + 1 == line:
                column = pos - program.source.rfind("\n", 0, pos)
                visits.append((vm.steps, vm.pc, column, vm.output))
            vm.step()
    except c.ChalkError:
        pass
    return visits, vm


class TraceTableOracleTests(unittest.TestCase):
    def pages(self, program, line, expressions, values, **options):
        visits, vm = stops(program, line, options)
        self.assertEqual(len(visits), len(values))
        for start, count in ((1, 20), (1, 1), (1, 2), (2, 2), (4, 3), (7, 2), (10, 1)):
            with self.subTest(start=start, count=count, options=options):
                report = c.trace_table(program, line, expressions, start=start, count=count, **options)
                end = start - 1 + count
                if end < len(visits):
                    steps, _, _, output = visits[end]
                    status, following = "more", end + 1
                else:
                    steps, output = vm.steps, vm.output
                    status, following = ("halt" if vm.halted else "fault"), None
                summary = dict(status=status, next_hit=following, hits=min(end + 1, len(visits)),
                               steps=steps, output_count=len(output),
                               last_output=output[-1] if output else None)
                self.assertEqual({k: report[k] for k in summary}, summary)
                wanted = values[start - 1:end]
                self.assertEqual(len(report["rows"]), len(wanted))
                for hit, cells in enumerate(wanted, start):
                    before, pc, column, _ = visits[hit - 1]
                    row = report["rows"][hit - start]
                    errors = [cell_error(i, expressions[i]) for i, x in enumerate(cells) if x is None]
                    expected = dict(hit=hit, step=before + 1, pc=pc, line=line,
                                    column=column, values=cells, errors=errors)
                    self.assertEqual({k: row[k] for k in expected}, expected)

    def test_scope_reentry_multiple_marks_and_simultaneous_cell_errors(self):
        rows = []
        for n in (3, 2, 1, 0):
            for doubled in (None, 2 * n):
                rows.append([n, doubled, 12 // n if n else None, 12 // n if n else -7,
                             sum(range(n + 1, 4)), None if n else (1 << 63) - 1, int(bool(n)), n + 1])
        p = c.compile_source(LOOP)
        self.pages(p, 4, EXPRESSIONS, rows, inputs={"n": 3})
        self.pages(p, 4, EXPRESSIONS, rows[:4], inputs={"n": 3}, output_limit=1)
        self.pages(p, 4, EXPRESSIONS, [], inputs={"n": -1})

    def test_inline_calls_and_shadowed_bindings_on_one_line(self):
        source = ("fn id(x)=x; fn pair(x)=id(x+1)+id(x+2); input x; "
                  "print pair(x+3)+id(0); {let x=x+2; print x;} print x;")
        rows = [[None, None]] + [[x, x or -4] for x in (2, 5, 6, 7, 0, 2, 4, 2)]
        for optimize in (False, True):
            self.pages(c.compile_source(source, optimize=optimize), 1, ("x", "x ? x : -4"),
                       rows, inputs={"x": 2})

    def test_program_faults_after_a_full_page_and_during_skips(self):
        p = c.compile_source("print 0;\nprint 8 / 0;\nprint 1;")
        self.pages(p, 1, ("42",), [[42]])
        self.pages(p, 3, ("42",), [])
        loop = c.compile_source("while 1 {\nprint 7;\n}")
        # After 14 commits the third MARK is visible before the next budget check.
        for limit in (14, 16):
            self.pages(loop, 1, ("-1",), [[-1]] * 3, limit=limit)


if __name__ == "__main__":
    unittest.main()
