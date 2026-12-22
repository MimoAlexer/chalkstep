"""Build a portable Python zip application, then exercise its real entry point."""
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
LAUNCH = b"from chalkstep.__main__ import main\nraise SystemExit(main())\n"


def runtime_files() -> dict[str, bytes]:
    """Files shared by the wheel and the portable CLI."""
    files = {}
    package = ROOT / "chalkstep"
    for path in sorted(package.rglob("*")):
        if path.is_file() and path.suffix in (".py", ".json"):
            if path.is_symlink() or not path.resolve().is_relative_to(package):
                raise ValueError("unexpected link in the runtime package")
            files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    return files


def application_files() -> dict[str, bytes]:
    return {"__main__.py": LAUNCH, **runtime_files()}


def write_archive(destination: Path, entries: dict[str, bytes]) -> None:
    """Write a deterministic source ZIP and check every stored member."""
    with ZipFile(destination, "x") as archive:
        for name, data in entries.items():
            record = ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            record.create_system = 3
            record.external_attr = 0o100644 << 16
            archive.writestr(record, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(destination) as archive:
        if sorted(archive.namelist()) != sorted(entries):
            raise RuntimeError("unexpected source archive members")
        for name, data in entries.items():
            if archive.read(name) != data:
                raise RuntimeError(f"archive entry differs from its source: {name}")


def build(destination: Path) -> None:
    write_archive(destination, application_files())


def check(destination: Path) -> None:
    """No source tree, user site, PYTHONPATH or current-directory imports."""
    archive = destination.resolve()
    with tempfile.TemporaryDirectory(prefix="Chalkstep portable ") as folder:
        cwd = Path(folder)

        def call(*args, stdin="", status=0):
            proc = subprocess.run([sys.executable, "-I", archive, *args],
                                  cwd=cwd, text=True, encoding="utf-8", input=stdin,
                                  capture_output=True, timeout=30)
            if proc.returncode != status:
                raise RuntimeError(f"portable command failed: {args}\n{proc.stderr}")
            return proc

        def expect(actual, expected):
            if actual != expected:
                raise AssertionError(f"expected {expected!r}, received {actual!r}")

        expect(call("--version").stdout.strip(), f"Chalkstep {__version__}")
        expect("Start here" in call("--help").stdout, True)
        expect("Start here" in call().stdout, True)
        attempt = call("learn", "1", "--try", "--case", "Zero time", "--json")
        expect(json.loads(attempt.stdout)["summary"]["passed"], 1)
        expect(json.loads(call("walk", "--json").stdout)["last_output"], 1)
        grouped = json.loads(call("walk", "--statements", "--json").stdout)
        expect(grouped["rows"][0]["prints"], [1])
        guarded = "input d; print d ? 10 / d : -7;"
        expect(call("run", "-", "--input", "d=0", stdin=guarded).stdout, "-7\n")
        same = call("crosscheck", "-", "--range", "d=-3..3", "--json", stdin=guarded)
        expect(json.loads(same.stdout)["matched"], 7)
        guided = cwd / "guided.chalk"
        guided.write_text("print 7 - 1;", encoding="utf-8")
        diff = call("trace-diff", str(guided), "-", "--json", stdin="print 7 + 1;", status=1)
        expect(json.loads(diff.stdout)["fields"], ["after"])
        example = "input n;\nlet total = 0;\nwhile n > 0 { total = total + n; n = n - 1; }\nprint total;"
        args = ["--input", "n=6"]
        for mode in ([], ["--reference"], ["--optimize"]):
            expect(call("run", "-", *args, *mode, stdin=example).stdout, "21\n")
        call("compile", "-", "-o", "saved file.chb", stdin=example)
        call("verify", "saved file.chb")
        call("convert", "saved file.chb", "--to", "binary", "-o", "small.csb")
        expect(call("exec", "small.csb", *args).stdout, "21\n")
        head = json.loads(call("bytes", "small.csb", "--offset", "0", "--json").stdout)
        expect(head["records"][0]["kind"], "magic")
        exchange = call("control", "small.csb", "--bytecode", *args,
                        stdin='{"op":"continue"}\n{"op":"output"}\n')
        expect(json.loads(exchange.stdout.splitlines()[1])["values"], [21])
        trace = call("exec", "saved file.chb", *args, "--trace")
        expect(trace.stdout, "21\n")
        expect(json.loads(trace.stderr.splitlines()[-1])["op"], "HALT")
        checked = call("check-trace", "saved file.chb", "-", "--bytecode", *args, "--json",
                       stdin=trace.stderr)
        expect(json.loads(checked.stdout)["termination"], "halt")
        first = call("debug", "saved file.chb", "--bytecode", *args,
                     stdin="when 3 n == 2\ncontinue\nsave checkpoint.chs\nquit\n")
        expect("breakpoint  pc=" in first.stderr, True)
        # Line 3 contains both the loop header and its assignments. The first
        # continue after restore must pause at the next MARK on the same line.
        resumed = call("resume", "checkpoint.chs", stdin="continue\ndelete 3\ncontinue\nquit\n")
        expect("breakpoint  pc=" in resumed.stderr, True)
        expect(resumed.stdout, "21\n")
        expect(call("repl", stdin="let a = 7\na * 6\n").stdout, "42\n")
        changed = call("rename", "-", "1:5", "cost", stdin="let x=7; print x;")
        expect(changed.stdout, "let cost=7; print cost;")
        fn = "fn square(x)=x*x; print square(3)+square(4);"
        expect(call("run", "-", stdin=fn).stdout, "25\n")
        tree = json.loads(call("tree", "-", "--json", stdin=fn).stdout)
        expect(sum(n["kind"] == "call" for n in tree["nodes"]), 2)
        call("cover", "saved file.chb", "--bytecode", "--range", "n=0..2", "-o", "grid.jsonl")
        call("record", "saved file.chb", "--bytecode", "grid.jsonl", "-o", "checks.json")
        graded = call("debug", "saved file.chb", "--bytecode", "--suite", "checks.json",
                      "--case", "case 1", stdin="match\n")
        expect("PASS  case 1" in graded.stderr, True)
        broken = "let x=1\nif 0 {\n x=@;\n x=99;\n}\nx\n"
        expect(call("repl", stdin=broken, status=1).stdout, "1\n")
        scored = call("practice", "--answers", "-", "--count", "3", "--json", stdin="2\n1\n6\n")
        expect(json.loads(scored.stdout)["summary"]["correct"], 3)
        audited = call("learn", "clock", "--self-check", "--json")
        expect(json.loads(audited.stdout)["status"], "verified")
        call("learn", "clock", "--student", "--export", "custom.json")
        call("learn", "--course", "custom.json", "--init-all", "My draft")
        graded = call("learn", "--course", "custom.json", "--progress", "My draft", "--json", status=1)
        expect(json.loads(graded.stdout)["summary"]["failed"], 1)
        solution = call("learn", "clock", "--solution").stdout
        custom = call("learn", "--course", "custom.json", "clock", "--check", "-", "--json", stdin=solution)
        expect(json.loads(custom.stdout)["summary"]["passed"], 10)
        lesson = call("learn", "clock", "--check", "-", "--json", stdin=solution)
        expect(json.loads(lesson.stdout)["summary"]["passed"], 10)
        example = call("learn", "packs", "--solution")
        packed = call("learn", "packs", "--check", "-", "--case", "Two sevens",
                      "--json", stdin=example.stdout)
        expect(json.loads(packed.stdout)["summary"]["passed"], 1)
        fault = call("run", "-", stdin="print 1 / 0;", status=1)
        expect("division by zero" in fault.stderr, True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new .pyz file, never overwritten")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="Chalkstep candidate ") as folder:
            candidate = Path(folder) / "candidate.pyz"
            build(candidate)
            check(candidate)
            content = candidate.read_bytes()
        with args.output.open("xb") as artifact:
            artifact.write(content)
        if args.output.read_bytes() != content:
            raise RuntimeError("output differs from the verified candidate")
    except OSError as exc:
        parser.error(str(exc))
    print(f"Verified Chalkstep {__version__} in isolated mode, {len(content)} bytes")
    print(hashlib.sha256(content).hexdigest(), args.output.name)


if __name__ == "__main__":
    main()
