"""Independent edit neighborhoods and compilable controls for source suggestions."""
from itertools import product
import unittest
from unittest.mock import patch

import chalkstep as c


def neighbors(word):
    # Generate edits, so repeated letters with several alignments count only once.
    edits = set()
    for i in range(len(word) + 1):
        left, right = word[:i], word[i:]
        for ch in "ab":
            edits.add(left + ch + right)
            edits.add(left + ch + right[1:])
        edits.add(left + right[1:])
        edits.add(left + right[:2][::-1] + right[2:])
    return edits - {word, ""}


class SuggestOracleTests(unittest.TestCase):
    def edit(self, marked, replacement, *, optimize=False):
        prefix, tail = marked.split("[")
        original, suffix = tail.split("]")
        source = prefix + original + suffix
        corrected = prefix + replacement + suffix
        with self.assertRaises(c.ChalkError):
            c.compile_source(source, optimize=optimize)
        c.compile_source(corrected, optimize=optimize)
        hint = c.suggest(source, optimize=optimize)
        self.assertIsNotNone(hint)
        self.assertEqual(hint.span, c.Span(len(prefix), len(prefix) + len(original)))
        self.assertEqual((hint.original, hint.replacement), (original, replacement))
        self.assertEqual(hint.apply(source), corrected)

    def test_all_short_identifier_pairs(self):
        words = ["".join(w) for n in (1, 2, 3) for w in product("ab", repeat=n)]
        for known, typo in product(words, repeat=2):
            with self.subTest(known=known, typo=typo):
                prefix = f"let {known} = 1; print "
                if typo in neighbors(known):
                    self.edit(prefix + f"[{typo}];", known)
                else:
                    self.assertIsNone(c.suggest(prefix + typo + ";"))

    def test_visibility_at_the_exact_use(self):
        cases = (
            ("let cat=1; {let car=2;} print [cap];", "cat"),
            ("let cat=1; print [cap]; let car=2;", "cat"),
            ("let cat=1; {let car=[cap]; print car;}", "cat"),
            ("let cat=1; {let cat=2; [cap]=9;}", "cat"),
            ("input cat; if cat {let car=1;} else {print [cap];}", "cat"),
            ("fn cat(x)=x; let car=1; print [cap];", "car"),
            ("fn cat(x)=x; let car=1; print [cap](car);", "cat"),
            ("input cat; fn f(car)=[cap]; print f(cat);", "car"),
            ("fn cat(x)=x; fn via(t)=[cap](t); fn car(x)=x;", "cat"),
            ("fn cat(x)=x; fn car(t)=[cap](t);", "cat"),
        )
        for marked, name in cases:
            with self.subTest(marked=marked):
                self.edit(marked, name)

    def test_ambiguity_unavailable_names_and_second_errors(self):
        for source in (
            "let cat=1; {let car=2; print cap;}",
            "fn cat()=1; fn car()=2; print cap();",
            "fn f(cat,car)=cap;",
            "input cat; fn f(x)=cap;",
            "fn f(cat)=cat; print cap;",
            "fn first()=cap(); fn cat()=1;",
            "fn cat()=cap();",
            "let abc=1; print cba;",
            "let cat=1; print cap; print cap;",
            "let cat=1; print cap; let cat=2;",
            "fn cat(x)=x; print cap();",
        ):
            with self.subTest(source=source):
                with self.assertRaises(c.ChalkError):
                    c.compile_source(source)
                self.assertIsNone(c.suggest(source))

    def test_comment_offsets_and_no_guest_execution(self):
        with patch.object(c.Machine, "_advance", side_effect=AssertionError("ran VM")), \
             patch("chalkstep.reference._evaluate", side_effect=AssertionError("ran tree")):
            self.edit("// π🦊 cap\r\nlet cat=0; print 1/[cap]; // cap\r\n", "cat")
            self.edit("let cat=9[]  // ; stays here\r\nprint cat;", ";")
            self.edit("input count; if count [=] 1 {print count;}", "==")
            self.assertIsNone(c.suggest("assert 0;"))

    def test_identifier_and_source_boundaries(self):
        self.edit("let " + "x"*63 + "y=0; print [" + "x"*64 + "];", "x"*63 + "y")
        tail = "\nlet cart=0; print cat;"
        prefix = "//" + "π" * (65536 - len(tail) - 2)
        self.edit(prefix[:-1] + "\nlet cart=0; print [cat];", "cart")
        self.assertIsNone(c.suggest(prefix + tail))  # The edit would exceed 65,536.

    def test_recheck_uses_the_requested_compilation_mode(self):
        defs = "fn f0()=0;" + "".join(f"fn f{i}()=f{i-1}()+f{i-1}();" for i in range(1, 14))
        base = defs + "let cat=1; print 1?2:f13(); print 1?3:f13(); print "
        with self.assertRaises(c.ChalkError) as caught:
            c.compile_source(base + "cat;")
        self.assertEqual(caught.exception.phase, "limit")
        self.assertIsNone(c.suggest(base + "cap;"))
        self.edit(base + "[cap];", "cat", optimize=True)


if __name__ == "__main__":
    unittest.main()
