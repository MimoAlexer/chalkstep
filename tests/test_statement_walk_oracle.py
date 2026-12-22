"""Partition a completed trace offline, independently of the streaming page builder."""
import unittest

import chalkstep as c


SOURCE = """fn pick(x) = x ? x : 7;
fn pair(x) = pick(x) + pick(x - 1);
input n;
let x = n;
while x {
    let shadow = x;
    x = x - 1;
    if x == 1 { continue; }
    print x && pair(x) ? pair(x) : 0;
}
print n;"""


def expected(program, *, start=1, count=20, **options):
    vm = c.Machine(program, **options)
    events = []
    try:
        events.extend(vm.trace())
    except c.ChalkError:
        pass
    # A fault on an uncommitted MARK leaves the preceding visit complete.
    partial = not vm.halted and vm.instruction.op != "MARK"
    starts = [i for i, e in enumerate(events) if i == 0 or e.op == "MARK"]
    n = len(starts)
    starts.append(len(events))
    stop = start - 1 + count
    more = stop < n or (stop == n and not vm.halted and not partial)
    end = starts[min(stop, n)]
    output = [e.printed for e in events[:end] if e.printed is not None]
    rows = []
    for i in range(start - 1, min(stop, n)):
        group = events[starts[i]:starts[i + 1]]
        first = group[0]
        changes = {}
        for event in group:
            if event.write is not None:
                slot, old, new = event.write
                changes.setdefault(slot, []).append((old, new))
        writes = [dict(slot=k, name=program.slots[k], old=v[0][0], new=v[-1][1], count=len(v))
                  for k, v in changes.items()]
        ops = [e.op for e in group]
        rows.append(dict(visit=i + 1, pc=first.pc, first_step=first.step,
                         last_step=group[-1].step, partial=partial and i == n - 1,
                         line=first.line, column=first.column, marked=first.op == "MARK",
                         peak_stack=max(max(len(e.before), len(e.after)) for e in group),
                         branch_count=ops.count("JZ"), call_count=ops.count("SITE"),
                         print_count=ops.count("PRINT"), writes=writes))
    return dict(status="more" if more else "halt" if vm.halted else "fault",
                steps=end, output_count=len(output), last_output=output[-1] if output else None,
                next_statement=stop + 1 if more else None, rows=rows)


class StatementWalkOracleTests(unittest.TestCase):
    def check_page(self, program, **options):
        oracle = expected(program, **options)
        page = c.statement_walk(program, **options)
        rows = oracle.pop("rows")
        self.assertEqual({key: page[key] for key in oracle}, oracle)
        self.assertEqual(len(page["rows"]), len(rows))
        for actual, wanted in zip(page["rows"], rows):
            self.assertEqual({key: actual[key] for key in wanted}, wanted)
            for key in wanted:
                self.assertIs(type(actual[key]), type(wanted[key]))

    def test_loops_calls_and_skipped_prefixes(self):
        for optimize in (False, True):
            p = c.compile_source(SOURCE, optimize=optimize)
            for n in (0, 1, 4):
                for start, count in ((1, 256), (1, 1), (4, 3), (8, 2), (11, 9), (100, 1)):
                    with self.subTest(optimize=optimize, n=n, start=start, count=count):
                        self.check_page(p, inputs={"n": n}, start=start, count=count)

    def test_unmarked_entry_shadowed_slots_and_adjacent_markers(self):
        p = c.assemble(".slot x\n.slot x\nINPUT 1\nPUSH 3\nSTORE 0\nLOAD 1\nSTORE 1\n"
                       "PUSH 44\nSTORE 0\nCLEAR 0\nMARK\nMARK\nLOAD 1\nSITE\nPRINT\n"
                       "PUSH 0\nPRINT\nCLEAR 1\nHALT")
        for start in (1, 2, 3, 4):
            self.check_page(p, start=start, count=1, inputs={"x": -4})
        self.check_page(p, inputs={"x": -4}, output_limit=1)
        self.check_page(c.compile_source(""))
        self.check_page(c.compile_source("print 0;"), count=1, limit=4)

    def test_faults_during_visits_and_before_the_next_mark(self):
        p = c.compile_source("print 0; print 8 / 0;")
        for limit in range(1, 8):
            for start, count in ((1, 1), (1, 2), (2, 1), (3, 1)):
                with self.subTest(limit=limit, start=start, count=count):
                    self.check_page(p, start=start, count=count, limit=limit)
        self.check_page(c.compile_source("print 1; print 2;"), start=2, output_limit=1)
        self.check_page(c.compile_source("fn fail(x)=1/x; print fail(0);"))
        loop = c.assemble("SITE\nagain:\nPUSH 1\nJZ done\nJUMP again\ndone:\nHALT")
        self.check_page(loop, limit=23)
        self.check_page(c.compile_source("while 1 {}"), start=3, limit=8)


if __name__ == "__main__":
    unittest.main()
