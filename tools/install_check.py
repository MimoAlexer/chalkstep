"""Optional offline acceptance test using a local pip and a throwaway environment."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from chalkstep import __version__
from .portable import ROOT
from .wheel import FILENAME, wheel_bytes


def exercise(target: str) -> None:
    """Test the PEP 517 build, wheel, import and installed command from outside the tree."""
    with tempfile.TemporaryDirectory(prefix="Chalkstep install ") as raw:
        work = Path(raw)
        home = work / "home"
        home.mkdir()
        env = {k: v for k, v in os.environ.items()
               if k in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "LANG", "LC_ALL")}
        env.update(HOME=str(home), USERPROFILE=str(home), TMPDIR=raw, TEMP=raw, TMP=raw,
                   PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PIP_NO_INDEX="1",
                   PIP_CONFIG_FILE=os.devnull, PIP_NO_INPUT="1",
                   PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_CACHE_DIR="1")

        def call(*args, data=""):
            proc = subprocess.run(args, env=env, cwd=work, text=True, input=data, encoding="utf-8",
                                  capture_output=True, timeout=90)
            if proc.returncode:
                raise RuntimeError(f"{args} exited {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
            return proc.stdout

        def expect(actual, expected):
            if actual != expected:
                raise RuntimeError(f"expected {expected!r}, got {actual!r}")

        venv = work / "fresh environment"
        call(target, "-I", "-B", "-m", "venv", "--without-pip", venv)
        windows = os.name == "nt"
        scripts = venv / ("Scripts" if windows else "bin")
        python = scripts / ("python.exe" if windows else "python")
        command = scripts / ("chalkstep.exe" if windows else "chalkstep")

        # All package arguments are local paths. The virtual environment
        # has no pip, build dependencies or access to system site-packages.
        pip = (sys.executable, "-I", "-B", "-m", "pip", "--disable-pip-version-check",
               "--no-cache-dir", "--no-input", "--python", python)
        call(*pip, "wheel", "--no-index", "--no-deps", "--no-build-isolation",
             "--wheel-dir", work, ROOT)
        artifact = work / FILENAME
        expect(artifact.read_bytes() == wheel_bytes(), True)
        call(*pip, "install", "--no-index", "--no-deps", "--no-compile", artifact)
        probe = (
            "from pathlib import Path\n"
            "import sys, chalkstep\n"
            "from importlib.metadata import version\n"
            "if not Path(chalkstep.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):\n"
            "    raise RuntimeError('package outside the temporary environment')\n"
            "print(version('chalkstep'))\n"
            "print(chalkstep.run('print 6*7;').output[0])\n"
        )
        expect(call(python, "-I", "-B", "-c", probe), f"{__version__}\n42\n")
        expect(call(command, "--version").strip(), f"Chalkstep {__version__}")
        expect("Start here" in call(command), True)
        grouped = json.loads(call(command, "walk", "--statements", "--json"))
        expect(grouped["rows"][0]["prints"], [1])
        trial = json.loads(call(command, "learn", "1", "--try", "--explain",
                                "--case", "Zero time", "--json"))
        expect(trial["summary"]["passed"], 1)
        check = call(command, "crosscheck", "-", "--range", "d=-2..2", "--json",
                     data="input d;print d ? 12/d : 0;")
        expect(json.loads(check)["matched"], 5)
        program = "fn square(x)=x*x; input n; print square(n);"
        expect(call(command, "run", "-", "--input", "n=7", data=program), "49\n")
        expect(call(python, "-I", "-m", "chalkstep", "run", "-", "--input", "n=7",
                    "--reference", data=program), "49\n")
        scored = call(command, "practice", "--answers", "-", "--count", "2", "--json", data="2\n1\n")
        expect(json.loads(scored)["status"], "pass")
        source = call(command, "learn", "table", "--solution")
        report = call(command, "learn", "table", "--check", "-", "--json", data=source)
        summary = json.loads(report)["summary"]
        expect(summary["passed"], summary["total"])
        expect(summary["failed"], 0)
        print(f"Offline install passed with {target} for {FILENAME}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", default=sys.executable, help="Python for the empty environment")
    args = parser.parse_args()
    exercise(args.python)


if __name__ == "__main__":
    main()
