# Embed Chalkstep in an offline Python project

You can work directly from the [source archive](../README.md), run the [one-file launcher](portable.md), or install the package in a virtual environment. The package works with Python 3.11 or newer. It has no runtime dependencies outside the standard library.

## Build a wheel

From the extracted project directory, build into a new folder. No build tool download is needed.

```sh
python3 -m tools.wheel wheelhouse
```

The command reports a wheel path, byte count and SHA-256 digest. The wheel contains the compiler, verifier, runtime, debugger, built-in exercises and entry point. Examples, source tests and developer tools remain in the source tree. The builder creates a new file and refuses an existing path.

## Install into a virtual environment

Use a fresh virtual environment with pip available. You can move the wheel to another computer first. Place only the freshly built wheel in the wheelhouse folder.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --no-deps --find-links wheelhouse chalkstep
.venv/bin/chalkstep --version
.venv/bin/chalkstep learn
```

On Windows use `.venv\Scripts\python.exe` and `.venv\Scripts\chalkstep.exe`. With an existing virtual environment, you can also use `python -m pip install --no-index --no-deps --no-build-isolation .` in the extracted project. Its in-tree build backend uses the standard library.

Run from a different directory to make sure your application imports the installed copy. Use the Python executable from the same environment.

```python
from chalkstep import Machine, compile_source

program = compile_source("fn square(n) = n * n; input side; print square(side);")
vm = Machine(program, inputs={"side": 7}, limit=200)
assert vm.run_to_output() == "output"
assert vm.last_output == 49
assert vm.resume() == "halt"
```

## Verify the installation

If your Python installation has pip with the `--python` option and the venv module, `python3 -m tools.install_check` runs a complete local installation check. It creates an empty temporary environment, disables package indexes, builds a wheel from the project, verifies it against the direct builder, installs the local wheel and runs both the console entry point and the module from outside the project. It also imports the embedding API, opens a packaged workbook exercise and grades its solution. All temporary installation files stay under the test directory.

For release checks with a second Python executable, use `python3 -m tools.release ../new-build --also python3.13 --check-install`. The ordinary tests check the metadata and every file in the wheel manifest, plus an isolated import and workbook access without pip.
