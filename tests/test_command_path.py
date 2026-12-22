"""A single command should describe and parse the same way as the full catalog."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import unittest

from chalkstep.cli_options import _COMMANDS, parser


def outcome(cli, args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            return vars(cli.parse_args(args))
        except SystemExit as exc:
            return exc.code, out.getvalue(), err.getvalue()


class CommandPath(unittest.TestCase):
    def test_all_help_pages_and_errors_match_full_parser(self):
        complete = parser()
        for command in (*_COMMANDS, "no-such-command", "--help", "--version"):
            selected = parser(command)
            with self.subTest(command=command):
                self.assertEqual(outcome(complete, [command, "--help"]),
                                 outcome(selected, [command, "--help"]))
                self.assertEqual(outcome(complete, [command, "--not-an-option"]),
                                 outcome(selected, [command, "--not-an-option"]))

    def test_repeated_bindings_and_choices(self):
        all_commands = parser()
        for args in [
            ["run", "-", "--input", "a=270", "--input", "b=192", "--trace"],
            ["debug", "p.chalk", "--break", "2", "--break", "3"],
            ["debug", "p.chalk"],
            ["learn", "1", "--try", "--case", "Zero time"],
            ["verify", "program.json", "--worklist", "--count", "3"],
            ["repl", "--limit", "300"],
        ]:
            with self.subTest(args=args):
                expected = outcome(all_commands, args)
                self.assertIsInstance(expected, dict)
                self.assertEqual(outcome(parser(args[0]), args), expected)
