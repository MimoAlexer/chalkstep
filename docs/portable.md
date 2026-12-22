# Carry the command line in one file

Run this command from the extracted project directory. Choose a new destination filename.

```sh
python3 -m tools.portable chalkstep.pyz
```

Move the resulting file to a directory of your choice. It contains the Python source of the Chalkstep runtime, the offline workbook and the same CLI entry point as `python3 -m chalkstep`. It requires a Python 3.11 or newer interpreter with standard-library ZIP support. It has no package installation or network step.

```sh
python3 -I chalkstep.pyz --version
printf 'print 6 * 7;\n' | python3 -I chalkstep.pyz run -
python3 -I chalkstep.pyz learn
python3 -I chalkstep.pyz practice
python3 -I chalkstep.pyz repl
```

The [practice command](practice.md) includes ten questions and runs with only the zip application.

The `-I` switch puts Python in isolated mode. Files such as your programs, lesson suites and saved sessions remain separate. Paths passed to the CLI are resolved from the directory where you run the command. Use a full path to the zip application if it is elsewhere.

## Verification

The builder writes a deterministic ZIP with a fixed timestamp, compares the source bytes of every included file, and checks the application from a separate temporary working directory. It tries the source compiler, reference interpreter, optional optimizer, saved bytecode, JSON trace, conditional breakpoint, cross-process session resume, console and an intentional runtime failure.

The `.pyz` is an application that runs trusted Python code. Use the builder from a trusted copy of this repository. Use `.chalk` for source, `.chb` for JSON bytecode or [`.csb`](binary.md) for binary bytecode. A third-party Python zip application has the normal permissions of a Python program.

To embed the runtime, import from the source tree as described in the [README](../README.md) or [install an offline wheel](install.md).
