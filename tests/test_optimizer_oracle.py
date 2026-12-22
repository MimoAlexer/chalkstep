"""External expectations for optimizations that can change observable semantics."""

import unittest

from chalkstep import ChalkError, Machine, compile_source, interpret


MIN = -(2**63)
MAX = 2**63 - 1


class OptimizerOracle(unittest.TestCase):
    def check_values(self, body, cases):
        source = "input x;\n" + body
        program = compile_source(source, optimize=True)
        for x, expected in cases:
            with self.subTest(x=x, body=body):
                vm = Machine(program, inputs={"x": x}).run()
                reference = interpret(source, inputs={"x": x})
                for result in (vm, reference):
                    self.assertEqual(expected, result.output)
                    self.assertEqual({"x": x}, result.globals)
                    for number in result.output:
                        self.assertIs(type(number), int)
        return program

    def test_checked_folding_and_signed_remainders(self):
        body = """
            print -9223372036854775808 / 3;
            print -9223372036854775808 % -1;
            print -7 % 3;
            print 7 % -3;
            print x % -1;
            print x / 1;
        """
        expected = (-3074457345618258602, 0, -1, 1, 0, MIN)
        folded = self.check_values(body, [(MIN, expected)])
        plain = compile_source("input x;\n" + body)
        self.assertLess(len(folded.code), len(plain.code))

    def test_logical_identities_still_normalize(self):
        self.check_values(
            "print !!x; print x && 1; print 1 && x; print x || 0; print 0 || x;",
            [(0, (0,) * 5), (MIN, (1,) * 5), (37, (1,) * 5)],
        )

    def test_dead_faults_and_runtime_guards(self):
        self.check_values(
            """
            print (3 - 3) && (x / 0);
            print -2 || (9223372036854775807 + 1);
            print x && (21 / x);
            print !x || (21 / x);
            """,
            [(0, (0, 1, 0, 1)), (-7, (0, 1, 1, 1)), (50, (0, 1, 0, 0))],
        )

    def test_initializer_reads_outer_binding(self):
        self.check_values(
            """
            if x {
                let x = x + (3 - 3);
                x = x + 2 * 3;
                print x;
            } else {
                let x = x - 5;
                print x;
            }
            print x;
            """,
            [(4, (10, 4)), (0, (-5, 0))],
        )

    def test_dead_names_still_resolve(self):
        for condition in ("0 &&", "(9 - 9) &&", "-1 ||"):
            source = f"print {condition} absent;"
            with self.subTest(condition=condition):
                with self.assertRaises(ChalkError) as caught:
                    compile_source(source, optimize=True)
                error = caught.exception
                self.assertEqual("resolve", error.phase)
                self.assertEqual(source.index("absent"), error.span.start)
                self.assertEqual(source.index(";"), error.span.end)

    def test_first_runtime_fault_and_exact_span(self):
        # Brackets identify the faulting token, even when several operators
        # have the same spelling. They are removed before parsing.
        cases = (
            ("0 * (9 [/] 0)", 1),
            ("(1 [/] x) * 0", 0),
            ("(1 [/] x) % 1", 0),
            ("(1 [/] x) || 1", 0),
            ("(1 [/] x) && 0", 0),
            ("0 [/] x", 0),
            ("0 [%] x", 0),
            ("x [/] x", 0),
            ("(9 [/] x) - (9 / x)", 0),
            ("(7 [/] 0) + (9223372036854775807 + 1)", 3),
            ("(x [+] 1) - (2 / 0)", MAX),
            ("x && (4 [%] 0)", 1),
            ("x || (4 [/] 0)", 0),
            ("(x [+] 1) - 1", MAX),
            ("(x [*] 2) / 2", MAX),
            ("x [/] -1", MIN),
            ("-([-]x)", MIN),
            ("[-](-9223372036854775808)", 0),
            ("-9223372036854775808 [/] -1", 0),
        )
        for expression, x in cases:
            with self.subTest(expression=expression):
                marked = f"// π\ninput x;\nprint {expression};"
                start = marked.index("[")
                source = marked.replace("[", "").replace("]", "")
                # A definite fault is still a runtime error, never a compile error.
                program = compile_source(source, optimize=True)
                vm = Machine(program, inputs={"x": x})
                for execute in (vm.run, lambda: interpret(source, inputs={"x": x})):
                    with self.assertRaises(ChalkError) as caught:
                        execute()
                    error = caught.exception
                    self.assertEqual("runtime", error.phase)
                    self.assertEqual((start, start + 1), (error.span.start, error.span.end))
