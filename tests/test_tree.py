"""Check grouping, declaration identity and unexpanded source locations."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chalkstep import ChalkError, SourceIndex, Span, SyntaxTree, compile_source, run, workbook


def select(view, kind):
    return [node for node in view.nodes if node.kind == kind]


class TreeTests(unittest.TestCase):
    def test_grouping_and_left_associativity(self):
        source = "print ((1+2))*((3)); print 8-3-2; print 1+2*3;"
        view = SyntaxTree(source)
        text = lambda node: source[node.span.start:node.span.end]
        self.assertEqual([text(n) for n in select(view, "group")], ["((1+2))", "(1+2)", "((3))", "(3)"])
        self.assertEqual([text(n) for n in select(view, "binary")],
                         ["((1+2))*((3))", "1+2", "8-3-2", "8-3", "1+2*3", "2*3"])
        self.assertEqual([row.kind for row in view.path(1, source.index("+")+1)],
                         ["program", "print", "binary", "group", "group", "binary"])
        self.assertEqual(run(source).output, (9, 3, 7))
        for node in view.nodes:
            self.assertIs(view.nodes[node.id], node)
            if node.parent is None:
                continue
            parent = view.nodes[node.parent]
            self.assertLess(node.parent, node.id)
            self.assertEqual(node.depth, parent.depth + 1)
            self.assertLessEqual(parent.span.start, node.span.start)
            self.assertLessEqual(node.span.end, parent.span.end)
            self.assertLessEqual(node.span.start, node.focus.start)
            self.assertLessEqual(node.focus.end, node.span.end)
            if node.kind == "binary":
                self.assertEqual(source[node.focus.start:node.focus.end], node.value)

    def test_mixed_scopes_calls_and_interleaved_declarations(self):
        source = ("fn f(x)=((x)); input f; fn g(f)=f((f)); "
                  "if ((f)) {let f=g((f)); f=f+1;} else {print f;}")
        view = SyntaxTree(source)
        roots = [node.kind for node in view.nodes if node.parent == 0]
        self.assertEqual(roots, ["function", "input", "function", "if"])
        self.assertEqual([n.slot for n in select(view, "parameter")], [3, 2])
        self.assertEqual([n.slot for n in select(view, "read")], [3, 2, 0, 0, 1, 0])
        self.assertEqual([n.slot for n in select(view, "assign")], [1])
        self.assertEqual([n.declaration for n in select(view, "call")],
                         [n.id for n in select(view, "function")])
        index = SourceIndex(source)
        for node in view.nodes:
            if node.declaration is None:
                continue
            decl = view.nodes[node.declaration]
            self.assertEqual(decl.value, node.value)
            self.assertEqual(decl.slot, node.slot)
            self.assertEqual(index.find(node.line, node.column).declaration.span, decl.focus)
        control, = select(view, "if")
        self.assertEqual(source[control.span.start:control.span.end], source[source.index("if"):])
        self.assertEqual([n.role for n in select(view, "block")], ["then", "else"])

    def test_unicode_and_minimum_integer_focus(self):
        source = "// λ😀\r\nprint - //π\n 9223372036854775808; print -0007;"
        tree = SyntaxTree(source)
        smallest, seven = select(tree, "literal")
        self.assertEqual(smallest.value, -(1 << 63))
        self.assertEqual(smallest.focus, Span(source.index("-"), source.index(";")))
        self.assertEqual((smallest.line, smallest.column), (2, 7))
        self.assertEqual(tree.path(3, 5)[-1], smallest)
        self.assertEqual([n.value for n in select(tree, "unary")], ["-"])
        self.assertEqual(seven.value, 7)
        self.assertEqual(tree.path(1, 5), (tree.nodes[0],))
        self.assertEqual(tree.path(2, 8)[-1], smallest)
        self.assertNotIn("π", tree.render())

    def test_nested_unary_logic_and_loop_transfer(self):
        code = ("fn f(x)=!x; input x; while !-x*2 || 0 && f(x) {"
                "if x {break;} else {continue;} }")
        tree = SyntaxTree(code)
        self.assertEqual([n.value for n in select(tree, "binary")], ["||", "*", "&&"])
        self.assertEqual([n.value for n in select(tree, "unary")], ["!", "!", "-"])
        self.assertEqual(len(select(tree, "break")), 1)
        self.assertEqual(len(select(tree, "continue")), 1)
        self.assertEqual([n.role for n in select(tree, "block")], ["body", "then", "else"])
        self.assertIn("argument[0]", tree.render())

    def test_legal_depth_is_flat_and_excess_fails_in_the_language(self):
        source = ("if 1 {" * 96 + "print " + "(" * 95 + "1+" * 96 + "1" + ")" * 95 + ";"
                  + "}" * 96)
        tree = SyntaxTree(source)
        self.assertGreater(max(n.depth for n in tree.nodes), 375)
        document = json.loads(json.dumps(tree.report()))
        self.assertEqual(len(document["nodes"]), len(tree.nodes))
        bad = ["1+" * 10000 + "1", "!" * 97 + "1", "(" * 97 + "1" + ")" * 97]
        for expr in bad:
            with self.assertRaises(ChalkError) as caught:
                SyntaxTree("print " + expr + ";")
            self.assertEqual(caught.exception.phase, "limit")

    def test_large_calls_are_not_inlined(self):
        calls = "".join(f"fn f{i}()=f{i-1}()+f{i-1}();" for i in range(1, 14))
        code = "fn f0()=1;" + calls + "print f13();print f13();"
        with self.assertRaises(ChalkError) as too_big:
            compile_source(code)
        self.assertEqual(too_big.exception.phase, "limit")
        tree = SyntaxTree(code)
        self.assertEqual(len(select(tree, "function")), 14)
        self.assertEqual(len(select(tree, "call")), 28)
        self.assertLess(len(tree.nodes), 64)

    def test_every_example_and_workbook_focus_selects_its_own_node(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        sources = [p.read_text(encoding="utf-8") for p in sorted(examples.glob("*.chalk"))]
        sources.extend(s for item in workbook() for s in (item.starter, item.solution))
        for source in sources:
            tree = SyntaxTree(source)
            index = SourceIndex(source)
            for node in tree.nodes[1:]:
                self.assertEqual(tree.path(node.line, node.column)[-1], node)
                if node.declaration is not None:
                    decl = tree.nodes[node.declaration]
                    self.assertEqual(index.find(node.line, node.column).declaration.span, decl.focus)

    def test_cursor_whitespace_eof_and_invalid_name(self):
        tree = SyntaxTree("print  3;\n")
        self.assertEqual(tree.path(1, 7)[-1].kind, "print")
        self.assertEqual(tree.path(1, 9)[-1].kind, "print")
        self.assertEqual(tree.path(1, 8)[-1].value, 3)
        for line, col in ((1, 10), (2, 1), (3, 1)):
            with self.assertRaises(ChalkError):
                tree.path(line, col)
        for line, col in ((0, 1), (True, 2), (1, -5), (1, "1")):
            with self.assertRaises(ValueError):
                tree.path(line, col)
        self.assertEqual(len(SyntaxTree("").nodes), 1)
        with self.assertRaisesRegex(ChalkError, "unknown name"):
            SyntaxTree("print nope;")

    def test_tree_cli_and_character_selection(self):
        def cli(*args, stdin="", code=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "tree", *args],
                                    capture_output=True, text=True, input=stdin, timeout=15)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            return result.stdout
        example = "examples/grouping.chalk"
        source = Path(example).read_text(encoding="utf-8")
        self.assertEqual(cli(example).strip(), SyntaxTree(source).render())
        self.assertEqual(json.loads(cli("-", "--json", stdin=source)), SyntaxTree(source).report())
        path = json.loads(cli(example, "4:14", "--json"))["nodes"]
        self.assertEqual([n["kind"] for n in path], ["program", "print", "binary", "binary"])
        self.assertEqual([n["value"] for n in path[-2:]], ["-", "*"])
        self.assertEqual(run(source, inputs={"x": 2}).output, (8, 68))
        self.assertEqual(json.loads(cli(example, "9:1", "--json", code=1))["error"]["phase"], "tree")
        cli(example, "0:0", code=2)
