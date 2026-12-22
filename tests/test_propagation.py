"""Conservative constant propagation across scopes, branches and loop entries."""
from pathlib import Path
import random
import unittest

import chalkstep as c


SOURCE = (Path(__file__).resolve().parents[1] / "examples/tiles.chalk").read_text(encoding="utf-8")


class ConstantPropagationTests(unittest.TestCase):
    def test_tiles_static_dynamic_and_globals(self):
        pair = c.compare_optimization(SOURCE)
        left, right = pair.original, pair.optimized
        self.assertEqual((len(left.code),len(right.code)),(49,43))
        self.assertEqual((c.verify(left).max_stack,c.verify(right).max_stack),(3,2))
        self.assertEqual([r.operator for r in pair.rewrites if r.rule == "propagate"],
                         ["edge","edge","area","across"])
        for row in pair.rewrites:
            self.assertEqual(SOURCE[row.span.start:row.span.end],row.operator)
        for op in ("MARK","STORE","CLEAR","INPUT"):
            events = lambda p: [i for i in p.code if i.op == op]
            self.assertEqual(events(left),events(right))
        for rows in (0,1,2,1000):
            a,b = (c.Machine(p,inputs={"rows":rows}).run() for p in (left,right))
            self.assertEqual(a.output,b.output)
            self.assertEqual(a.globals,b.globals)
            self.assertEqual(a.output,(75*rows,))
            self.assertEqual((a.steps,b.steps),(24*rows+30,20*rows+28))
        report = c.crosscheck(SOURCE,{"rows":(-2,100)})
        self.assertEqual((report["matched"],report["faults"]),(103,2))

    def test_literal_span_after_substitution_and_nonpropagated_assignment(self):
        source = "let fixed=0; print fixed; let x=3; if 0 {x=9;} print x;"
        pair = c.compare_optimization(source)
        item, = pair.rewrites
        self.assertEqual((item.rule,item.operator,item.replacement),("propagate","fixed","0"))
        self.assertEqual(item.span.start,source.index("fixed;"))
        code = pair.optimized.code
        self.assertTrue(any(i.op=="PUSH" and i.span==item.span for i in code))
        self.assertTrue(any(i.op=="LOAD" and i.arg==1 for i in code))
        self.assertEqual(c.run(source,optimize=True).output,(0,3))

    def test_unchosen_branch_still_resolves_eager_fault_preserved(self):
        broken = "let flag=1; print flag ? 4 : missing;"
        with self.assertRaises(c.ChalkError) as caught:
            c.compile_source(broken,optimize=True)
        self.assertEqual(caught.exception.phase,"resolve")
        source = "fn first(a,b)=a; let f=0; print f ? 6 : first(5,4/f);"
        pair = c.compare_optimization(source)
        for program in (pair.original,pair.optimized):
            with self.assertRaises(c.ChalkError) as fault:
                c.Machine(program).run()
            self.assertEqual(fault.exception.span.start,source.index("/"))
            self.assertEqual(fault.exception.calls,())
        self.assertEqual(c.crosscheck(source,{})["faults"],1)

    def test_generated_lexical_aliases_and_mutable_backedges(self):
        rng = random.Random(7125)
        for _ in range(80):
            a,b = rng.randint(-4,4),rng.randint(-4,4)
            count = rng.randint(0,9)
            source = f"""
            let x={a}; let inc={b}; let n={count}; let total=0;
            while n {{
                let x = x + inc;
                n=n-1;
                if n%2 {{total=total+x;continue;}}
                {{let inc=x*2; total=total+inc;}}
            }}
            print x; print total;"""
            expected = (a, (a+b)*(count+((count+1)//2)))
            self.assertEqual(c.interpret(source).output,expected)
            self.assertEqual(c.run(source,optimize=True).output,expected)
            self.assertEqual(c.crosscheck(source,{})["status"],"agree")
