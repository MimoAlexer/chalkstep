"""A triangular number grid and an independent check of loop-exit scopes."""

import unittest

from chalkstep import Machine, compile_source, interpret


GRID = """
input rows;
input width;
let r = 0;
let base = 500;
let score = 0;
while r < rows {
    r = r + 1;
    let base = 10 * r;
    let c = 0;
    while c < width {
        c = c + 1;
        let value = base + c;
        if c > r {
            let base = -value;
            { let t = base; break; }
        } else {
            if (r + c) % 2 {
                let base = -value;
                { let t = base; continue; }
            }
        }
        print value;
        score = score + value;
    }
    assert base == 10 * r;
    if r % 2 == 0 { let base = -1; continue; }
    print -base;
    if r == 5 { let base = -2; break; }
}
print base;
print score;
"""


def grid_answer(rows, width):
    # The valid cells form a triangle whose columns have the row's parity.
    # Enumerate that set directly, independent of jumps or a loop stack.
    height = min(rows, 5)
    output = []
    for row in range(1, height + 1):
        first = 2 - row % 2
        columns = range(first, min(width, row) + 1, 2)
        output.extend(10 * row + col for col in columns)
        if row % 2:
            output.append(-10 * row)
    score = sum(cell for cell in output if cell > 0)
    bindings = dict(rows=rows, width=width, r=height, base=500, score=score)
    return (*output, 500, score), bindings


class LoopOracle(unittest.TestCase):
    def test_clipped_triangle(self):
        programs = [compile_source(GRID, optimize=flag) for flag in (False, True)]
        for rows in (0, 1, 2, 4, 5, 8):
            for width in (0, 1, 2, 6):
                with self.subTest(rows=rows, width=width):
                    expected = grid_answer(rows, width)
                    args = dict(rows=rows, width=width)
                    ref = interpret(GRID, inputs=args, limit=3000)
                    self.assertEqual(expected, (ref.output, ref.globals))
                    for program in programs:
                        result = Machine(program, inputs=args, limit=3000).run()
                        self.assertEqual(expected, (result.output, result.globals))

    def test_nested_shadow_cleanup_before_jump(self):
        source = """
        let tag = 900;
        let top = 1;
        while top {
            let tag = 800;
            let n = 2;
            while n {
                let tag = 100 + n;
                {
                    let tag = 200 + n;
                    n = n - 1;
                    if n { let tag = 300 + n; continue; }
                    else { let tag = 400 + n; break; }
                }
            }
            print tag;
            top = 0;
        }
        print tag;
        """
        # Each CLEAR exposes the previous tag. Both jumps keep the outer
        # loop's tag intact. The global tag returns only after that loop exits.
        expected = [
            ("continue", 301, 202), ("continue", 202, 102),
            ("continue", 102, 800), ("continue", "jump", 800),
            ("break", 400, 201), ("break", 201, 101),
            ("break", 101, 800), ("break", "jump", 800),
        ]
        self.assertEqual((800, 900), interpret(source, limit=500).output)
        for optimize in (False, True):
            vm = Machine(compile_source(source, optimize=optimize), limit=500)
            seen = []
            for event in vm.trace():
                keyword = source[event.start:event.end].rstrip(";")
                if keyword not in ("continue", "break"):
                    continue
                if event.op == "CLEAR":
                    self.assertIsNone(event.write[2])
                    seen.append((keyword, event.write[1], vm.variables["tag"]))
                if event.op == "JUMP":
                    seen.append((keyword, "jump", vm.variables["tag"]))
            self.assertEqual(expected, seen)
            self.assertEqual((800, 900), vm.output)
