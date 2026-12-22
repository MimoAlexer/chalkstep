"""Build a reproducible source zip and exercise it in a fresh extraction.

Run from the project root with: python3 -m tools.release DIRECTORY
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from chalkstep import __version__

ROOT = Path(__file__).resolve().parents[1]


def members():
    paths = [ROOT / "README.md", ROOT / ".gitignore", ROOT / "pyproject.toml"]
    for folder in ("chalkstep", "tests", "docs", "examples", "tools"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.suffix in {".py", ".chalk", ".csa", ".repl", ".md", ".txt", ".json", ".jsonl"}:
                if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                    raise ValueError(f"unexpected link at {path}")
                paths.append(path)
    return sorted(paths)


def build(destination: Path) -> None:
    with ZipFile(destination, "x") as output:
        for path in members():
            name = "chalkstep/" + path.relative_to(ROOT).as_posix()
            info = ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            output.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)


def check_contents(bundle: ZipFile) -> None:
    """Require exactly the source members, including their lengths and bytes."""
    expected = {"chalkstep/" + p.relative_to(ROOT).as_posix(): p for p in members()}
    if sorted(bundle.namelist()) != sorted(expected):
        raise RuntimeError("archive membership differs from the source tree")
    for name, path in expected.items():
        if bundle.getinfo(name).file_size != path.stat().st_size or bundle.read(name) != path.read_bytes():
            raise RuntimeError(f"bytes differ for {name}")


def exercise(archive: Path, interpreter: str = sys.executable, *, install: bool = False) -> None:
    with tempfile.TemporaryDirectory(prefix="clean Chalkstep ", dir=archive.parent) as folder:
        work = Path(folder) / "chalkstep"
        with ZipFile(archive) as bundle:
            check_contents(bundle)
            bundle.extractall(folder)

        def call(module, *args, stdin="", status=0):
            command = [interpreter, "-E", "-s", "-B", "-m", module, *args]
            proc = subprocess.run(command, cwd=work, text=True, input=stdin, capture_output=True,
                                  timeout=600 if module == "unittest" else 120, encoding="utf-8")
            if proc.returncode != status:
                raise RuntimeError(f"{command} returned {proc.returncode}\n"
                                   f"{proc.stdout}\n{proc.stderr}")
            return proc

        def expect(actual, expected):
            if actual != expected:
                raise AssertionError(f"expected {expected!r}, got {actual!r}")

        print(call("chalkstep", "--version").stdout.strip(), flush=True)
        print(call("unittest", "discover", "-s", "tests").stderr.strip(), flush=True)
        expect("python3 -m chalkstep walk" in call("chalkstep").stdout, True)
        expect("2 * 3 = 6" in call("chalkstep", "walk").stdout, True)
        attempts = call("chalkstep", "learn", "1", "--try", "--json", "--case",
                        "One of each unit", status=1)
        expect(json.loads(attempts.stdout)["cases"][0]["difference"],
               {"field": "output[0]", "expected": 1, "actual": 0})
        guided = call("chalkstep", "walk", "examples/gcd.chalk", "--start", "12",
                      "--count", "5", "--json")
        lesson_page = json.loads(guided.stdout)
        expect(lesson_page["rows"][3]["note"], "1071 % 462 = 147")
        expect(lesson_page["next_step"], 17)
        guards = call("chalkstep", "explain", "examples/buggy_award.chalk", "19",
                      "--guards", "--branch", "16", "--json")
        guard = json.loads(guards.stdout)
        expect(guard["selected"]["guaranteed_by"], "nonzero")
        expect(guard["paths"]["zero"]["avoid"], [16, 20, 21, 22, 23])
        expect(guard["paths"]["nonzero"]["visit"], list(range(16, 24)))
        facts = json.loads(call("chalkstep", "optimize", "examples/tiles.chalk", "--json").stdout)
        expect(any(r["rule"] == "propagate" and r["operator"] == "edge"
                   for r in facts["rewrites"]), True)
        tiles = call("chalkstep", "run", "examples/tiles.chalk", "--input", "rows=10", "--optimize")
        expect(tiles.stdout, "750\n")
        overflow = ["examples/functions.chalk", "--input", "x=3", "--input", "y=3037000500"]
        traced = call("chalkstep", "run", *overflow, status=1)
        expect("square  called at 3:50  defined at 2:1" in traced.stderr, True)
        reference = call("chalkstep", "run", *overflow, "--reference", status=1)
        expect(traced.stderr, reference.stderr)
        stack = json.loads(call("chalkstep", "walk", *overflow, "--json",
                                "--count", "64", status=1).stdout)
        expect(stack["fault"]["calls"][1]["call"]["column"], 50)
        grouped = call("chalkstep", "walk", "examples/gcd.chalk", "--statements",
                       "--start", "4", "--count", "3", "--json")
        page = json.loads(grouped.stdout)
        expect(page["next_statement"], 7)
        expect(page["rows"][0]["writes"][0]["new"], 147)
        expect(page["rows"][-1]["last_step"], 24)
        failure = call("chalkstep", "check", "examples/bad_join.csa", "--asm", "--json", status=1)
        paths = json.loads(failure.stdout)["evidence"]["paths"]
        expect([route["heights"][-1] for route in paths], [0, 1])
        bad_load = call("chalkstep", "check", "examples/bad_scope.csa", "--asm", status=1)
        expect("slot 0 unset after CLEAR at pc 5" in bad_load.stderr, True)
        for mode in ([], ["--reference"], ["--optimize"]):
            totals = call("chalkstep", "run", "examples/receipts.chalk", *mode,
                          "--input", "units=4", "--input", "price=7")
            expect(totals.stdout, "7\n14\n21\n28\n70\n")
        locked = call("chalkstep", "run", "-", stdin="const n=1; if 0 { n=2; }", status=1)
        expect("cannot assign to constant 'n'" in locked.stderr, True)
        typo = call("chalkstep", "check", "examples/typo.txt", "--suggest",
                    "--json", status=1)
        hint = json.loads(typo.stdout)["suggestion"]
        expect((hint["line"], hint["column"], hint["original"], hint["replacement"]),
               (3, 7, "toatl", "total"))
        starter = ("--lesson", "clock", "--case", "One of each unit")
        direct = call("chalkstep", "debug", *starter, "--start-step", "10", status=3,
                      stdin="preview\nmatch\nback\nexpect\nquit\n")
        expect("expected 1, got 0" in direct.stderr, True)
        expect("PENDING  One of each unit" in direct.stderr, True)
        practice = call("chalkstep", "walk", "--example", "practice", "--start", "30",
                        "--count", "1", "--json")
        expect(json.loads(practice.stdout)["rows"][0]["op"], "JZ")
        needs = "examples/gcd_inputs.chalk"
        expect("inputs  a, b" in call("chalkstep", "check", needs).stdout, True)
        missed = call("chalkstep", "run", needs, "--reference", status=1)
        expect("--input a=0 --input b=0" in missed.stderr, True)
        expect(call("chalkstep", "run", needs, "--input", "a=270",
                    "--input", "b=192").stdout, "6\n")
        postmortem = (work / "examples/postmortem.repl").read_text(encoding="utf-8")
        failed = call("chalkstep", "repl", stdin=postmortem, status=1)
        expect(failed.stdout, "7\n")
        expect("DIV  stack=[7, 0]" in failed.stderr, True)
        expect("discarded prints=1" in failed.stderr, True)
        table = call("chalkstep", "walk", "examples/gcd.chalk", "--at", "4", "--value",
                     "a", "--value", "b", "--value", "a%b", "--json")
        series = json.loads(table.stdout)
        expect([row["values"] for row in series["rows"]],
               [[1071, 462, 147], [462, 147, 21], [147, 21, 0], [21, 0, None]])
        expect((series["status"], series["last_output"]), ("halt", 21))
        tiles = ("invariant", "examples/tiles.chalk", "8")
        proof = call("chalkstep", *tiles, "total == row * 75", "--range", "rows=0..10", "--json")
        expect(json.loads(proof.stdout)["checks"], 66)
        failed = call("chalkstep", *tiles, "row < rows", "--range", "rows=1..10",
                      "--save-session", "witness.json", "--json", status=1)
        expect(json.loads(failed.stdout)["witness"]["inputs"], {"rows": 1})
        restored = call("chalkstep", "resume", "witness.json", stdin="value row < rows\ncontinue\nquit\n")
        expect(restored.stdout, "75\n")
        audit = call("chalkstep", "check", "examples/bad_scope.csa", "--asm", "--worklist",
                     "--json", status=1)
        queue = json.loads(audit.stdout)["worklist"]
        expect(queue["edges"]["narrow"], 2)
        expect([r["pc"] for r in queue["rows"]][-2:], [2, 3])
        expect(queue["rows"][-1]["after"], None)
        shares = "examples/shares.chalk"
        for mode in ([], ["--reference"], ["--optimize"]):
            expect(call("chalkstep", "run", shares, *mode, "--input", "amount=17",
                        "--input", "parts=0").stdout, "0\n0\n")
        share_report = call("chalkstep", "test", shares, "examples/shares.tests.json",
                            "--require-complete", "--json")
        expect(json.loads(share_report.stdout)["summary"]["passed"], 6)
        three = call("chalkstep", "crosscheck", shares, "--range", "amount=-20..20",
                     "--range", "parts=-3..3", "--json")
        expect(json.loads(three.stdout)["matched"], 287)
        short = call("chalkstep", "crosscheck", "examples/stack.chalk", "--total-limit", "17", status=3)
        expect("optimized reached the shared limit" in short.stdout, True)
        split = call("chalkstep", "trace-diff", "examples/award.chalk", "examples/buggy_award.chalk",
                     "--input", "score=75", "--input", "completed=1", "--json", status=1)
        witness = json.loads(split.stdout)
        expect(witness["step"], 13)
        expect(witness["fields"], ["after"])
        expect(witness["current"]["left"]["after"], [1])
        expect(witness["current"]["right"]["after"], [0])
        bad = call("chalkstep", "lint", "examples/stalled.chalk", "--json", "--strict", status=3)
        expect([d["code"] for d in json.loads(bad.stdout)["diagnostics"]],
               ["invariant-loop", "shadowed-name"])
        call("chalkstep", "lint", "examples/count.chalk", "--strict")
        expect(call("chalkstep", "run", "examples/count.chalk", "--input", "limit=4").stdout, "10\n")
        messages = (work / "examples/control.jsonl").read_text(encoding="utf-8")
        exchange = call("chalkstep", "control", "examples/gcd.chalk", stdin=messages)
        replies = [json.loads(line) for line in exchange.stdout.splitlines()]
        expect([r["ok"] for r in replies], [True] * 9)
        expect(replies[2]["state"]["variables"], {"a": 1071, "b": 462})
        expect(replies[3]["value"], 147)
        expect(replies[6]["values"], [21])
        expect(replies[-1]["state"]["spent"], 74)
        history = (work / "examples/control_history.jsonl").read_text(encoding="utf-8")
        backward = call("chalkstep", "control", "examples/gcd.chalk", stdin=history)
        responses = [json.loads(line) for line in backward.stdout.splitlines()]
        expect(responses[1]["explanation"]["value"], 21)
        expect(responses[6]["state"]["variables"], {"a": 147, "b": 21})
        expect(responses[7]["instructions"][3]["op"], "MOD")
        workshop = "examples/workshop.course.json"
        starters = "My first answers"
        call("chalkstep", "learn", "--course", workshop, "--init-all", starters)
        call("chalkstep", "learn", "--course", workshop, "--init-all", starters, status=2)
        progress = call("chalkstep", "learn", "--course", workshop, "--progress", starters,
                        "--json", status=1)
        expect(json.loads(progress.stdout)["summary"]["failed"], 2)
        expect("1/2 solved" in call("examples.progress").stdout, True)
        checks = call("chalkstep", "learn", "--course", workshop, "--self-check", "--json")
        expect(json.loads(checks.stdout)["summary"]["steps"], 144)
        edge = call("chalkstep", "learn", "--course", workshop, "double", "--self-check",
                    "--total-limit", "27", "--json", status=3)
        expect(json.loads(edge.stdout)["status"], "inconclusive")
        student = "student copy.json"
        call("chalkstep", "learn", "--course", workshop, "--student", "--export", student)
        student_checks = call("chalkstep", "learn", "--course", student, "--self-check",
                              "--json", status=3)
        expect(json.loads(student_checks.stdout)["summary"]["unverified"], 2)
        data = json.loads((work / student).read_text(encoding="utf-8"))
        expect([row["id"] for row in data["lessons"]], ["double", "clamp"])
        expect(any("solution" in row for row in data["lessons"]), False)
        solved = call("chalkstep", "learn", "--course", workshop, "double", "--solution").stdout
        grade = call("chalkstep", "learn", "--course", student, "double", "--check", "-", "--json",
                     stdin=solved)
        expect(json.loads(grade.stdout)["summary"]["passed"], 2)
        sheet = call("chalkstep", "practice", "--sheet", "--json")
        expect(json.loads(sheet.stdout)["count"], 10)
        practice = call("chalkstep", "practice", "--answers", "examples/practice.txt", "--json")
        expect(json.loads(practice.stdout)["summary"]["correct"], 10)
        interactive = call("chalkstep", "practice", "--count", "2", stdin="2\n1\n")
        expect("2/2 correct" in interactive.stdout, True)
        source = "examples/gcd.chalk"
        call("chalkstep", "check", source)
        expect(call("chalkstep", "run", source).stdout, "21\n")
        expect(call("chalkstep", "run", source, "--reference").stdout, "21\n")
        expect(call("chalkstep", "run", "examples/primes.chalk").stdout,
               "2\n3\n5\n7\n11\n13\n17\n19\n23\n29\n")
        for mode in ([], ["--reference"], ["--optimize"]):
            rejected = call("chalkstep", "run", "examples/countdown.chalk", "--input", "n=4",
                            "--output-limit", "2", *mode, status=1)
            expect(rejected.stdout, "")
            expect("3:5: limit: output limit 2 reached" in rejected.stderr, True)
        fn = "examples/functions.chalk"
        xy = ["--input", "x=3", "--input", "y=4"]
        for mode in ([], ["--reference"], ["--optimize"]):
            expect(call("chalkstep", "run", fn, *xy, *mode).stdout, "25\n")
        call("chalkstep", "compile", fn, "-o", "function calls.chb")
        call("chalkstep", "compile", fn, "--binary", "-o", "function calls.csb")
        call("chalkstep", "verify", "function calls.csb")
        byte_row = json.loads(call("chalkstep", "bytes", "function calls.csb",
                                   "--pc", "21", "--json").stdout)["records"][0]
        expect([byte_row[k] for k in ("start", "end", "op", "hex")], [332, 335, "MUL", "10 3e 01"])
        expect("pc=21  MUL" in call("chalkstep", "bytes", "function calls.csb",
                                    "--offset", "333").stdout, True)
        expect(call("chalkstep", "exec", "function calls.csb", *xy).stdout, "25\n")
        call("chalkstep", "convert", "function calls.csb", "--to", "json", "-o", "back.chb")
        expect((work / "function calls.chb").read_bytes(), (work / "back.chb").read_bytes())
        call("chalkstep", "compare", "function calls.chb", "function calls.csb", "--bytecode",
             "--range", "x=-2..2", "--range", "y=-2..2")
        location = call("chalkstep", "locate", "function calls.chb", "2:18", "--bytecode", "--json")
        expect([(r["pc"], r["frame"]) for r in json.loads(location.stdout)["instructions"]],
               [(21, 18), (30, 27)])
        script = (work / "examples/locate.txt").read_text(encoding="utf-8")
        lookup = call("chalkstep", "debug", fn, *xy, stdin=script)
        expect(lookup.stdout, "25\n")
        expect(lookup.stderr.count("breakpoint  pc="), 2)
        expect("pc=30  MUL  stack=3  frame=27" in lookup.stderr, True)
        script = (work / "examples/functions.txt").read_text(encoding="utf-8")
        paused = call("chalkstep", "debug", "function calls.chb", "--bytecode", *xy, stdin=script)
        expect(paused.stdout, "25\n")
        expect(paused.stderr.count("breakpoint  pc="), 2)
        expect("stack=[9]" in paused.stderr and "output 1 = 25" in paused.stderr, True)
        frame_script = (work / "examples/frames.txt").read_text(encoding="utf-8")
        returns = call("chalkstep", "debug", "function calls.chb", "--bytecode", *xy, stdin=frame_script)
        expect(returns.stdout, "25\n")
        expect("square  called at 3:50" in returns.stderr, True)
        expect("stack=[9, 16]" in returns.stderr, True)
        program = (work / "examples/functions.repl").read_text(encoding="utf-8")
        expect(call("chalkstep", "repl", stdin=program).stdout, "25\n16\n")
        grouping = "examples/grouping.chalk"
        path = call("chalkstep", "tree", grouping, "4:14", "--json")
        expect([r["value"] for r in json.loads(path.stdout)["nodes"]], [None, None, "-", "*"])
        expect("inside binary -" in call("chalkstep", "tree", grouping, "5:11").stdout, True)
        expect(call("chalkstep", "run", grouping, "--input", "x=2").stdout, "8\n68\n")
        rough = "examples/rough.chalk"
        tokens = call("chalkstep", "tokens", rough, "--json")
        expect(json.loads(tokens.stdout)["tokens"][0]["kind"], "comment")
        call("chalkstep", "format", rough, "--check", status=3)
        call("chalkstep", "format", rough, "-o", "neat.chalk")
        call("chalkstep", "format", "neat.chalk", "--check")
        expect(call("chalkstep", "run", "neat.chalk").stdout, "30\n")
        scope = "examples/scopes.chalk"
        target = call("chalkstep", "symbols", scope, "4:17", "--json")
        expect(json.loads(target.stdout)["symbols"][0]["slot"], 0)
        call("chalkstep", "rename", scope, "4:9", "units", "-o", "new price.chalk", status=1)
        expect((work / "new price.chalk").exists(), False)
        call("chalkstep", "rename", scope, "4:9", "sale_price", "-o", "new price.chalk")
        expect(call("chalkstep", "run", "new price.chalk").stdout, "18\n24\n")
        skip = "examples/skip.chalk"
        expect(call("chalkstep", "run", skip, "--optimize").stdout, "25\n")
        expect(call("chalkstep", "run", skip, "--reference").stdout, "25\n")
        script = (work / "examples/skip.txt").read_text(encoding="utf-8")
        transfer = call("chalkstep", "debug", skip, stdin=script)
        expect(transfer.stdout, "25\n")
        expect(transfer.stderr.count("breakpoint  pc="), 2)
        expect("rewound statement" in transfer.stderr, True)
        call("chalkstep", "compile", source, "-o", "saved program.chb")
        call("chalkstep", "verify", "saved program.chb")
        expect(call("chalkstep", "disasm", source).stdout,
               call("chalkstep", "disasm", "saved program.chb", "--bytecode").stdout)
        trace = call("chalkstep", "exec", "saved program.chb", "--trace")
        expect(trace.stdout, "21\n")
        rows = [json.loads(line) for line in trace.stderr.splitlines()]
        expect((len(rows), rows[-1]["op"]), (74, "HALT"))
        checked = call("chalkstep", "check-trace", "saved program.chb", "-", "--bytecode",
                       "--json", stdin=trace.stderr)
        expect((json.loads(checked.stdout)["termination"], json.loads(checked.stdout)["steps"]),
               ("halt", 74))
        wrong_trace = call("chalkstep", "check-trace", "examples/stack.chalk",
                           "examples/stack_mistake.jsonl", status=1)
        expect("after[1]  expected 6, got 5" in wrong_trace.stdout, True)
        script = (work / "examples/predict.txt").read_text(encoding="utf-8")
        forecast = call("chalkstep", "debug", source, stdin=script)
        expect(forecast.stdout, "21\n")
        expect(forecast.stderr.count("Correct."), 3)
        expect("steps=74  spent=74" in forecast.stderr, True)
        script = (work / "examples/session.txt").read_text(encoding="utf-8")
        debug = call("chalkstep", "debug", source, stdin=script)
        expect(debug.stdout, "21\n")
        expect(debug.stderr.count("breakpoint  pc="), 2)
        expect("3:9" in call("chalkstep", "run", "examples/fault.chalk", status=1).stderr, True)
        expect(call("examples.embed").stdout.splitlines()[-1], "gcd=21 in 74 instructions")
        raw = call("chalkstep", "batch", "examples/gcd_inputs.chalk", "examples/pairs.jsonl")
        expect([json.loads(row)["output"] for row in raw.stdout.splitlines()],
               [[21], [6], [13], [1]])
        script = (work / "examples/rewind.txt").read_text(encoding="utf-8")
        rewind = call("chalkstep", "debug", source, stdin=script)
        expect(rewind.stdout, "21\n21\n")
        expect("changed at pc=15 from None to 147" in rewind.stderr, True)
        expect("steps=74  spent=79" in rewind.stderr, True)
        jumping = (work / "examples/seek.txt").read_text(encoding="utf-8")
        direct = call("chalkstep", "debug", source, "--start-step", "33", stdin=jumping)
        expect(direct.stdout, "21\n")
        for marker in ("before #33  pc=14", "stack=[462, 147]", "before #51  pc=14",
                       "stack=[147, 21]", "before #15  pc=14", "steps=74  spent=110"):
            expect(marker in direct.stderr, True)
        detail = call("chalkstep", "test", "examples/buggy_award.chalk", "examples/award.tests.json",
                      "--explain", "--case", "threshold", "--json", status=1)
        evidence = json.loads(detail.stdout)["cases"][0]["explanation"]
        expect((evidence["step"], evidence["pc"], evidence["op"]), (19, 22, "PRINT"))
        expect(evidence["last_branch"]["decision"]["step"], 16)
        expect("GT" in [n["op"] for n in evidence["last_branch"]["origin"]["nodes"]], True)
        routes = (work / "examples/routes.txt").read_text(encoding="utf-8")
        observed = call("chalkstep", "debug", source, stdin=routes)
        expect("Retained visits  3  #15, #33, #51" in observed.stderr, True)
        expect("zero -> pc=24  bypassed  (HALT paths never)" in observed.stderr, True)
        expect("zero -> pc=24  pending  (HALT paths never)" in observed.stderr, True)
        timeline = (work / "examples/timeline.txt").read_text(encoding="utf-8")
        previous = call("chalkstep", "debug", source, stdin=timeline)
        expect(previous.stdout, "21\n21\n")
        expect(previous.stderr.count("reversed to earlier stop"), 3)
        expect("rewound before #15  pc=14" in previous.stderr, True)
        expect("steps=74  spent=134" in previous.stderr, True)
        script = (work / "examples/why.txt").read_text(encoding="utf-8")
        origins = call("chalkstep", "debug", source, stdin=script)
        expect(origins.stdout, "21\n")
        expect("MOD = 147  <- #13, #14" in origins.stderr, True)
        expect("PRINT = 21  <- #72" in origins.stderr, True)
        explain_fault = call("chalkstep", "debug", "examples/fault.chalk",
                             stdin="continue\nwhy stack 1\nquit\n", status=1)
        expect("LOAD 0 = 0  <- #3" in explain_fault.stderr, True)
        profile = call("chalkstep", "profile", "examples/award.chalk", "--cases",
                       "examples/awards.jsonl", "--require-complete", "--json")
        expect(json.loads(profile.stdout)["summary"]["outcomes_covered"], 4)
        script = (work / "examples/addresses.txt").read_text(encoding="utf-8")
        at = call("chalkstep", "debug", "examples/sum.csa", "--asm", "--input", "n=10",
                  "--break-pc", "13", stdin=script)
        expect(at.stdout, "55\n")
        expect(at.stderr.count("breakpoint  pc=13"), 2)
        expect("stack=[0, 10]" in at.stderr and "stack=[10, 9]" in at.stderr, True)
        call("chalkstep", "assemble", "examples/sum.csa", "-o", "assembled.chb")
        expect(call("chalkstep", "exec", "assembled.chb", "--input", "n=10").stdout, "55\n")
        stopped = call("chalkstep", "debug", "assembled.chb", "--bytecode", "--input",
                       "n=10", "--break", "12", stdin="continue\nquit\n")
        expect("12:1  MARK" in stopped.stderr, True)
        call("chalkstep", "assemble", "examples/bad_join.csa", "-o", "bad.chb", status=1)
        expect((work / "bad.chb").exists(), False)
        fact = call("chalkstep", "explain", "examples/join.csa", "9", "--asm", "--json")
        expect(json.loads(fact.stdout)["operands"], [[5, 7], [8]])
        graph = call("chalkstep", "graph", source, "--json")
        expect(json.loads(graph.stdout)["cycles"], [[6, 11]])
        first = call("chalkstep", "debug", source, "--break", "5",
                     stdin="tick 2\ncontinue\nsave demo.chs\nquit\n")
        expect("session saved" in first.stderr, True)
        resumed = call("chalkstep", "resume", "demo.chs", stdin="delete 5\ncontinue\nquit\n")
        expect(resumed.stdout, "21\n")
        slices = call("examples.slices").stdout.splitlines()
        expect(slices[0], "gcd(0,13) = 13 after 38 instructions")
        inspection = (work / "examples/conditions.txt").read_text(encoding="utf-8")
        conditional = call("chalkstep", "debug", source, stdin=inspection)
        expect(conditional.stdout, "21\n")
        expect("value = 21" in conditional.stderr and "'b': 147" in conditional.stderr, True)
        discount = "examples/discount.chalk"
        rewrite = json.loads(call("chalkstep", "optimize", discount, "--json").stdout)
        expect((rewrite["instructions_before"], rewrite["instructions_after"]), (55, 38))
        expect(call("chalkstep", "run", discount, "--optimize", "--input", "items=1000").stdout,
               "7507500\n")
        search = ["compare", "examples/award.chalk", "examples/buggy_award.chalk",
                  "--range", "score=0..100", "--range", "completed=0..1", "--json"]
        picked_rows = "covered rows.jsonl"
        cover = call("chalkstep", "cover", "examples/buggy_award.chalk",
                     "--range", "score=0..100", "--range", "completed=0..1",
                     "-o", picked_rows, "--json")
        choice = json.loads(cover.stdout)
        expect(choice["rows"], [{"completed": 1, "score": 76}, {"completed": 0, "score": 0}])
        expect(choice["summary"]["steps"], 39)
        call("chalkstep", "profile", "examples/buggy_award.chalk", "--cases", picked_rows,
             "--require-complete")
        reference = call("chalkstep", "record", "examples/award.chalk", picked_rows)
        call("chalkstep", "test", "examples/buggy_award.chalk", "-", "--require-complete",
             stdin=reference.stdout)
        saved = "threshold.tests.json"
        witness = json.loads(call("chalkstep", *search, "--save-case", saved, status=1).stdout)
        expect(witness["saved_case"], saved)
        call("chalkstep", "test", "examples/award.chalk", saved)
        call("chalkstep", "test", "examples/buggy_award.chalk", saved, status=1)
        picked = call("chalkstep", "debug", "examples/award.chalk", "--suite", saved,
                      stdin="match\n")
        expect(picked.stdout, "1\n")
        expect("PASS  counterexample" in picked.stderr, True)
        script = (work / "examples/case.txt").read_text(encoding="utf-8")
        wrong = call("chalkstep", "debug", "examples/buggy_award.chalk", "--suite", saved,
                     stdin=script, status=1)
        expect(wrong.stdout, "0\n0\n")
        expect(wrong.stderr.count("FAIL  counterexample"), 2)
        expect("PRINT = 0" in wrong.stderr, True)
        decisions = (work / "examples/decisions.txt").read_text(encoding="utf-8")
        reasons = call("chalkstep", "debug", "examples/buggy_award.chalk", "--suite", saved,
                       stdin=decisions, status=1)
        expect(reasons.stdout, "0\n")
        expect("branch #16 (zero -> pc=20) = 0" in reasons.stderr, True)
        expect("GT = 0  <- #11, #12" in reasons.stderr, True)
        for source, inputs, count in (("gcd_inputs", "pairs", 4), ("divide", "divisions", 3)):
            example = f"examples/{source}.chalk"
            recorded = call("chalkstep", "record", example, f"examples/{inputs}.jsonl", "--globals")
            checked = call("chalkstep", "test", example, "-", "--json", stdin=recorded.stdout)
            expect(json.loads(checked.stdout)["summary"]["passed"], count)
        expect(witness["inputs"], {"score": 75, "completed": 1})
        expect((witness["compared"], witness["steps"]), (153, 5507))
        partial = call("chalkstep", *search, "--total-limit", "100", status=3)
        expect(json.loads(partial.stdout)["status"], "inconclusive")
        suite = "examples/award.tests.json"
        expanded = "expanded cases.json"
        search_report = call("chalkstep", "strengthen", "examples/award.chalk",
                             "examples/award_small.tests.json", "--range", "score=0..100",
                             "--range", "completed=0..1", "--strict", "--json", "-o", expanded)
        expect([row["inputs"] for row in json.loads(search_report.stdout)["suggestions"]],
               [{"completed": 1, "score": 0}, {"completed": 1, "score": 75}])
        call("chalkstep", "test", "examples/award.chalk", expanded, "--require-complete")
        call("chalkstep", "mutate", "examples/award.chalk", expanded, "--strict")
        weak = call("chalkstep", "mutate", "examples/award.chalk", "examples/award_small.tests.json",
                    "--strict", "--json", status=3)
        expect(json.loads(weak.stdout)["summary"]["survived"], 2)
        strong = call("chalkstep", "mutate", "examples/award.chalk", suite, "--strict", "--json")
        expect([row["case"] for row in json.loads(strong.stdout)["mutants"]], ["unfinished", "threshold"])
        baseline = call("chalkstep", "mutate", "examples/buggy_award.chalk", suite, "--json", status=1)
        expect(json.loads(baseline.stdout)["mutants"], [])
        passed = call("chalkstep", "test", "examples/award.chalk", suite, "--require-complete")
        expect("5/5 passed" in passed.stdout, True)
        failed = call("chalkstep", "test", "examples/buggy_award.chalk", suite, "--case",
                      "threshold", status=1)
        expect("output[0]  expected 1, got 0" in failed.stdout, True)
        call("chalkstep", "learn", "multiples", "--init", "my sum.chalk")
        trial = call("chalkstep", "learn", "multiples", "--check", "my sum.chalk",
                     "--case", "First overlap", status=1)
        expect("expected 60, got 75" in trial.stdout, True)
        script = (work / "examples/overlap.txt").read_text(encoding="utf-8")
        dbg = call("chalkstep", "debug", "my sum.chalk", "--lesson", "multiples",
                   "--case", "First overlap", stdin=script, status=1)
        expect(dbg.stdout, "75\n")
        expect("value = 15" in dbg.stderr, True)
        expect("from 45 to 60" in dbg.stderr, True)
        expect("from 60 to 75" in dbg.stderr, True)
        grid = call("chalkstep", "learn", "table", "--solution")
        replay = call("chalkstep", "run", "-", "--input", "rows=4", "--input", "columns=5",
                      "--input", "cap=8", stdin=grid.stdout)
        expect(replay.stdout, "6\n20\n6\n12\n")
        script = (work / "examples/factorial.repl").read_text(encoding="utf-8")
        expect(call("chalkstep", "repl", stdin=script).stdout, "720\n120\n")
        engine = Path(folder) / "just the engine.zip"
        core = call("tools.core", str(engine))
        expect("Verified chalkstep_core" in core.stdout, True)
        demo = subprocess.run([interpreter, "-I", "-S", "-B", "examples/core_host.py", str(engine)],
                              cwd=work, capture_output=True, text=True, timeout=60, check=True)
        expect(json.loads(demo.stdout)["output"], [25])
        launcher = Path(folder) / "chalkstep.pyz"
        portable = call("tools.portable", str(launcher))
        expect("in isolated mode" in portable.stdout, True)
        wheel = call("tools.wheel", "dist")
        expect(f"chalkstep-{__version__}-py3-none-any.whl" in wheel.stdout, True)
        if install:
            check = [sys.executable, "-B", "-E", "-s", "-m", "tools.install_check",
                     "--python", interpreter]
            subprocess.run(check, cwd=work, check=True, timeout=240)
        print("Clean extraction passed CLI, bytecode, debugging, lessons, console, engine, wheel and portable checks.")


def checked_archive(directory: Path, interpreters: list[str], *,
                    install: bool = False, verify_only: bool = False) -> Path:
    """Keep a failed candidate out of the versioned release directory."""
    if not interpreters:
        raise ValueError("provide at least one Python interpreter")
    target = directory.resolve() / f"chalkstep-{__version__}-source.zip"

    def confirm(path: Path) -> None:
        for interpreter in interpreters:
            print("Testing with", interpreter, flush=True)
            exercise(path, interpreter, install=install)
        # Catch any source edits that landed during the last test process.
        with ZipFile(path) as bundle:
            check_contents(bundle)

    if verify_only:
        if target.is_symlink() or not target.is_file():
            raise FileNotFoundError(f"expected a regular source archive at {target}")
        confirm(target)
        return target
    directory.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"{target} exists. Use --verify-only to check it again.")
    with tempfile.TemporaryDirectory(prefix="Chalkstep candidate ", dir=target.parent) as folder:
        candidate = Path(folder) / "candidate.zip"
        build(candidate)
        confirm(candidate)
        payload = candidate.read_bytes()
        # Exclusive creation also covers a competing build finishing first.
        with target.open("xb") as out:
            out.write(payload)
        if target.read_bytes() != payload:
            raise RuntimeError("saved archive differs from its tested candidate")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--also", action="append", default=[], metavar="PYTHON",
                        help="also test with another Python executable")
    parser.add_argument("--check-install", action="store_true",
                        help="also check installation in an empty venv using local pip")
    parser.add_argument("--verify-only", action="store_true",
                        help="repeat all checks on the existing source archive without replacing it")
    args = parser.parse_args()
    archive = checked_archive(args.directory, [sys.executable, *args.also],
                              install=args.check_install, verify_only=args.verify_only)
    print(f"{len(members())} files, {archive.stat().st_size} bytes")
    print(hashlib.sha256(archive.read_bytes()).hexdigest(), archive.name)


if __name__ == "__main__":
    main()
