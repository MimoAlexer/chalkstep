"""Import a trusted, locally generated engine ZIP with no installed packages."""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import sys


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 -I -S examples/core_host.py YOUR_TRUSTED_ENGINE.zip")
    archive = Path(sys.argv[1]).resolve(strict=True)
    if not archive.is_file():
        raise SystemExit("expected an engine zip file")
    # This is trusted host software. Never place guest-provided files on sys.path.
    sys.path.insert(0, str(archive))
    import chalkstep_core as engine
    if Path(engine.__file__).parents[1] != archive:
        raise RuntimeError("engine was loaded from somewhere else")
    source = """fn square(x) = x * x;
fn distance2(ax, ay, bx, by) = square(bx - ax) + square(by - ay);
input x;
input y;
let d = distance2(0, 0, x, y);
print d;
"""
    inputs = {"x": 3, "y": 4}
    compiled = engine.compile_source(source, "distance.chalk")
    program = engine.unpack(engine.pack(compiled))
    host = engine.Machine(program, limit=100, history=64, inputs=inputs, output_limit=1)
    host.add_pc_breakpoint(21)
    if host.resume() != "breakpoint" or host.instruction.op != "MUL":
        raise RuntimeError("expected the first multiplication")
    paused = host.pc
    saved = engine.save_session(host)
    restored = engine.restore_session(saved, max_limit=100, max_output=1)
    result = host.run()
    reference = engine.interpret(source, inputs=inputs)
    replay = restored.run()
    request = BytesIO(b'{"op":"continue"}\n{"op":"output"}\n')
    replies = BytesIO()
    status = engine.control_session(program, request, replies, inputs=inputs, limit=100, output_limit=1)
    messages = [json.loads(row) for row in replies.getvalue().splitlines()]
    print(json.dumps({
        "version": engine.__version__, "paused": paused, "output": result.output,
        "reference": reference.output, "restored": replay.output,
        "checked": status == 0 and messages[-1]["values"] == list(result.output),
    }))


if __name__ == "__main__":
    main()
