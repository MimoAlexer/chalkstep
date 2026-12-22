"""Make a small, importable Chalkstep engine ZIP without the classroom tools."""
from __future__ import annotations

import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from chalkstep import __version__
from .portable import ROOT, runtime_files, write_archive


# The public embedding surface is intentionally small. Discover its module
# dependencies from the exact source bytes destined for this distribution.
_API = {
    "assembly": ("assemble", "to_assembly"),
    "binary": ("decode_program", "pack", "unpack"),
    "compiler": ("compile_source",),
    "control": ("control_session",),
    "format": ("disassemble", "dumps", "loads"),
    "inputs": ("InputMismatch",),
    "model": ("ChalkError", "Frame", "Instruction", "Invocation", "OutputLimit", "Program", "Result",
              "SourceMap", "Span"),
    "reference": ("interpret",),
    "session": ("restore_session", "save_session"),
    "tracecheck": ("TraceCheck", "TraceIssue", "check_trace", "trace_record"),
    "verify": ("ProofPath", "Verification", "VerificationError", "verify"),
    "worklist": ("VerificationLog",),
    "vm": ("Change", "Machine", "Trace", "run"),
}


def dependencies(source: bytes) -> set[str]:
    """Follow package-local imports including those inside functions."""
    result = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level != 1 or not node.module or not node.module.isidentifier():
                    raise ValueError("expected a relative import of one engine module")
                result.add(node.module)
                continue
            names = [node.module]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        for name in names:
            if name.split(".")[0] not in sys.stdlib_module_names:
                raise ValueError(f"unexpected external import in engine: {name}")
    return result


def core_files() -> dict[str, bytes]:
    runtime = runtime_files()
    exports = [name for names in _API.values() for name in names]
    if len(exports) != len(set(exports)):
        raise ValueError("duplicate core API name")
    lines = [
        '"""Chalkstep engine for embedding in a trusted Python host."""',
        f"__version__ = {__version__!r}",
        *[f"from .{module} import {', '.join(names)}" for module, names in _API.items()],
        f"__all__ = {exports!r}",
    ]
    loader = ("\n".join(lines) + "\n").encode("utf-8")
    entries = {"chalkstep_core/__init__.py": loader}
    queue = set(_API)
    copied = set()
    while queue:
        module = queue.pop()
        data = runtime.get(f"chalkstep/{module}.py")
        if data is None:
            raise ValueError(f"missing engine source for {module}")
        entries[f"chalkstep_core/{module}.py"] = data
        copied.add(module)
        queue.update(dependencies(data) - copied)
    return dict(sorted(entries.items()))


def build(destination: Path) -> None:
    """Check a private candidate before creating the caller's new file."""
    entries = core_files()
    with tempfile.TemporaryDirectory(prefix="Chalkstep core ") as directory:
        root = Path(directory)
        candidate = root / "engine.zip"
        write_archive(candidate, entries)
        smoke = subprocess.run(
            [sys.executable, "-I", "-S", "-B", ROOT / "examples/core_host.py", candidate],
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        if smoke.returncode != 0:
            raise RuntimeError(f"isolated core check failed\n{smoke.stdout}\n{smoke.stderr}")
        expected = {"version": __version__, "output": [25], "paused": 21,
                    "reference": [25], "restored": [25], "checked": True}
        if json.loads(smoke.stdout) != expected:
            raise RuntimeError("isolated core returned unexpected results")
        payload = candidate.read_bytes()
    with destination.open("xb") as output:
        output.write(payload)
    if payload != destination.read_bytes():
        raise RuntimeError("saved core differs from checked candidate")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new importable ZIP")
    args = parser.parse_args()
    try:
        build(args.destination)
        payload = args.destination.read_bytes()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(f"Verified chalkstep_core {__version__} in isolated mode, {len(payload)} bytes")
    print(sha256(payload).hexdigest(), args.destination.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
