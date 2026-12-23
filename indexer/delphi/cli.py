"""How the command-line scripts run a subcommand: its options are the keyword arguments of one library function."""

from __future__ import annotations

import argparse
import os
from typing import Callable, Container, Iterable, Mapping

Commands = Mapping[str, Callable[..., int]]


def run(
    parser: argparse.ArgumentParser,
    commands: Commands,
    argv: Iterable[str] | None = None,
    *,
    needs_database: Container[str] = (),
) -> int:
    """Parses argv and calls the function of the subcommand it names (`cmd`) with that subcommand's options.

    A subcommand in `needs_database` is skipped, with a note, when no database is configured.
    """
    options = vars(parser.parse_args(list(argv) if argv is not None else None))
    cmd = options.pop("cmd")
    if cmd in needs_database and not (os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")):
        print(f"{parser.prog} {cmd}: SUPABASE_DB_URL / DATABASE_URL not set; skipping.")
        return 0
    return commands[cmd](**options)


def csv_list(raw: str | None) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]
