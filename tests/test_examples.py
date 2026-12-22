"""Keep the published walkthroughs synchronized with their source artifacts."""
from pathlib import Path
import re
import unittest

from chalkstep import Batch, Machine, Profile, compile_source, interpret, loads, run


ROOT = Path(__file__).resolve().parents[1]


class DocumentationTests(unittest.TestCase):
    def test_links_and_example_in_readme(self):
        for path in [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]:
            text = path.read_text(encoding="utf-8")
            for link in re.findall(r"\[[^]\n]+\]\(([^)\n]+)\)", text):
                target = (path.parent / link.split("#", 1)[0]).resolve()
                self.assertTrue(target.is_relative_to(ROOT), link)
                self.assertTrue(target.is_file(), (path.name, link))
        demo = (ROOT / "examples/gcd.chalk").read_text(encoding="utf-8")
        self.assertIn(demo, (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_documented_json_program(self):
        document = (ROOT / "docs/bytecode.md").read_text(encoding="utf-8")
        sample = document.split("```json\n", 1)[1].split("```", 1)[0]
        program = loads(sample)
        self.assertEqual(compile_source(program.source, program.name), program)
        self.assertEqual(Machine(program).run().output, (5,))

    def test_advanced_host_examples(self):
        source = "let x = 7;\nprint x * 6;"
        vm = Machine(compile_source(source, "answer.chalk"), limit=100)
        vm.add_breakpoint(2)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.variables, {"x": 7})
        self.assertEqual(vm.step().op, "MARK")
        self.assertEqual(vm.run().output, interpret(source).output)
        self.assertEqual(run(source).output, (42,))
        program = compile_source("input n; if n { print n; }")
        profile = Profile(program)
        batch = Batch(program, profile=profile)
        self.assertEqual(batch.execute({"n": 0}).output, ())
        self.assertFalse(profile.report()["summary"]["complete"])
        self.assertEqual(batch.execute({"n": 8}).output, (8,))
        self.assertTrue(profile.report()["summary"]["complete"])
