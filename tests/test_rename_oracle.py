"""Rename by lexical identity, checked against hand-marked token ranges."""

import re
import unittest

from chalkstep import ChalkError, compile_source, interpret, run


# Only occurrences prefixed with @ belong to the symbol being renamed.
SAFE = (
    (
        "// π rate stays in this comment\r\nlet @rate = 8;\t// rate\r\n"
        "{\r\n\tlet rate = @rate + 1;\r\n\trate = rate + 1; print rate;\r\n}\r\n"
        "@rate = @rate + 3;\r\nprint @rate;\r\n",
        "unit_cost", (10, 11),
    ),
    # A binding starts after its initializer, even if it shadows a name.
    ("let a = 4; { let @item = a + 1; print @item; } print a;", "a", (5, 4)),
    ("let @old = 2; { let x = @old + 7; print x; } print @old;", "x", (9, 2)),
    ("{ let @i = 1; print @i; } { let j = 2; print j; }", "j", (1, 2)),
    (
        "let @index = 0; while @index < 4 { @index = @index + 1; "
        "if @index % 2 { continue; } print @index; }",
        "k", (2, 4),
    ),
    (
        "fn @scale(scale) = scale * 2; fn apply(twice) = @scale(twice) + 1; "
        "fn unused(x) = @scale(x); let scale = 4; let twice = 7; "
        "print @scale(scale); print apply(twice);",
        "twice", (8, 15),
    ),
    (
        "fn inc(i) = i + 1; fn f(@value) = inc(@value) * @value; "
        "let value = 3; print f(value);",
        "inc", (12,),
    ),
)

# All proposed edits below still parse and run. The slot numbers expose
# changed bindings, even in the equal-value case where output is identical.
CAPTURE = (
    ("let @outer = 1; { let inner = 1; print @outer; }", "inner"),
    ("let outer = 1; { let @inner = 2; print outer; }", "outer"),
    ("let @x = 1; { let y = 2; @x = 9; } print @x;", "y"),
    ("let x = 1; { let @y = 2; x = 9; } print x;", "x"),
    ("let a = 1; { let @b = 2; { let c = a; print c; } }", "a"),
    ("let @a = 1; { let b = 2; { let c = @a; print c; } }", "b"),
)

COLLISION = (
    ("let a = 1; let @b = 2;", "a"),
    ("fn add(a, @b) = a + @b; print add(1, 2);", "a"),
    ("fn f() = 1; fn @g() = 2; print @g();", "f"),
)


def fixture(marked, new_name):
    source = marked.replace("@", "")
    edited = re.sub(r"@\w+", new_name, marked)
    locations = []
    for i, token in enumerate(re.finditer(r"@\w+", marked)):
        for pos in range(token.start() - i, token.end() - i - 1):
            line = source.count("\n", 0, pos) + 1
            column = pos - source.rfind("\n", 0, pos)
            locations.append((line, column))
    return source, edited, locations


def instructions(source, optimize=False):
    program = compile_source(source, optimize=optimize)
    return [(ins.op, ins.arg) for ins in program.code]


class RenameOracle(unittest.TestCase):
    def test_fixture_semantics(self):
        for marked, new_name, expected in SAFE:
            before, after, _ = fixture(marked, new_name)
            with self.subTest(before=before):
                for source in (before, after):
                    self.assertEqual(expected, run(source).output)
                    self.assertEqual(expected, interpret(source).output)
                for flag in (False, True):
                    self.assertEqual(instructions(before, flag), instructions(after, flag))
        for marked, new_name in CAPTURE:
            before, after, _ = fixture(marked, new_name)
            self.assertNotEqual(instructions(before), instructions(after))

    def test_exact_edit_from_any_identifier_character(self):
        from chalkstep import rename

        for marked, new_name, _ in SAFE:
            before, after, locations = fixture(marked, new_name)
            for line, column in locations:
                with self.subTest(source=before, line=line, column=column):
                    self.assertEqual(after, rename(before, line, column, new_name))

    def test_reject_capture_in_either_direction_and_collisions(self):
        from chalkstep import rename

        for marked, new_name in CAPTURE + COLLISION:
            before, _, locations = fixture(marked, new_name)
            for line, column in locations:
                with self.subTest(source=before, line=line, column=column):
                    with self.assertRaises(ChalkError):
                        rename(before, line, column, new_name)
