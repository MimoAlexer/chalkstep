"""Forward reachability oracle for the linter's unused-value diagnostics."""

from itertools import product
import re
import unittest

from chalkstep import compile_source, verify


# Each @ marks exactly one expected diagnostic on the following name.
MARKED = (
    "input @n; n = 4; let visible = 7;",
    "input c; let @v = 0; if c { v = 1; } else { v = 2; }",
    "input c; let v = 9; if c { @v = 4; } else { print v; } v = 7;",
    "let x = 1; { let @x = 4; { let x = 5; print x; } } print x;",
    "let @x = 1; { let x = 10; print x; } x = 2;",
    "input k; { let @never = 1; while k { k = k - 1; } }",
    "input c; { let x = 4; print c || x; @x = 8; }",
    "{ let x = 4; if 0 { print x; } }",  # Structural paths include both edges.
    "let x = 3; x = x + 1;",
    """input k; { let value = 0; while k {
        print value; @value = -1; value = k; k = k - 1; continue;
    } }""",
    """input k; while k {
        let local = k; k = k - 1;
        if k { @local = 1; continue; }
        print local; @local = 2; break;
    }""",
    """input a; input b; { let x = 0; while a {
        while b { print x; @x = -1; break; }
        x = a; a = a - 1; continue;
    } }""",
)


def unused_writes(source):
    program = compile_source(source)
    successors = verify(program).successors

    def reaches_use(writer):
        slot = program.code[writer].arg
        pending = list(successors[writer])
        visited = set()
        while pending:
            pc = pending.pop()
            if pc in visited:
                continue
            visited.add(pc)
            ins = program.code[pc]
            if ins.op == "HALT":
                # Compiled blocks CLEAR their locals before scope exit.
                # A surviving value at HALT is in the host's globals.
                return True
            if ins.arg == slot:
                if ins.op == "LOAD":
                    return True
                if ins.op in ("STORE", "INPUT", "CLEAR"):
                    continue  # Only this path has lost the original value.
            pending.extend(successors[pc])
        return False

    return [
        (ins.span.start, ins.span.end)
        for pc, ins in enumerate(program.code)
        if ins.op in ("STORE", "INPUT") and not reaches_use(pc)
    ]


def sources():
    for marked in MARKED:
        yield marked.replace("@", "")
    branches = ("", "print x;", "x = n;")
    for left, right, tail in product(branches, branches, ("break;", "continue;", "print x;")):
        yield f"""input n; {{ let x = 0; while n {{
            n = n - 1;
            if n % 2 {{ {left} }} else {{ {right} }}
            {tail}
        }} }}"""


class LintOracle(unittest.TestCase):
    def test_forward_search_against_hand_marked_names(self):
        for marked in MARKED:
            with self.subTest(marked=marked):
                expected = [
                    (match.start() - i, match.end() - i - 1)
                    for i, match in enumerate(re.finditer(r"@\w+", marked))
                ]
                self.assertCountEqual(expected, unused_writes(marked.replace("@", "")))

    def test_linter_matches_individual_path_searches(self):
        from chalkstep import lint

        for source in sources():
            with self.subTest(source=source):
                found = [(d.span.start, d.span.end) for d in lint(source)
                         if d.code == "unused-value"]
                self.assertCountEqual(unused_writes(source), found)
