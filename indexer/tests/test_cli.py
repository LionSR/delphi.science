"""Every subcommand can call its library function: its options are keyword arguments of the function, and cover the required ones."""

from __future__ import annotations

import argparse
import importlib
import inspect
import unittest

SCRIPTS = ("ai_acknowledgements", "arxiv_citations", "batch_curate", "citations", "code_languages", "data_links", "experiment_links", "lean_links", "note_added", "repo_citations", "tasks")


class Commands(unittest.TestCase):
    def test_options_match_the_function(self) -> None:
        for name in SCRIPTS:
            script = importlib.import_module(name)
            [sub] = [a for a in script.parser()._actions if isinstance(a, argparse._SubParsersAction)]
            self.assertEqual(set(sub.choices), set(script.COMMANDS), name)
            for cmd, parser in sub.choices.items():
                with self.subTest(script=name, cmd=cmd):
                    options = {a.dest: None for a in parser._actions if a.dest != "help"}
                    inspect.signature(script.COMMANDS[cmd]).bind(**options)


if __name__ == "__main__":
    unittest.main()
