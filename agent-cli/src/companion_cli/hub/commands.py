"""Parse hub slash commands without treating input as shell code."""
from __future__ import annotations

import shlex
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    arguments: tuple[str, ...]


def parse(line: str) -> Command | None:
    """Return None for an ordinary provider message, including escaped //text."""
    if not line.startswith("/") or line.startswith("//"):
        return None
    try:
        lexer = shlex.shlex(line[1:], posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        # Windows paths must keep backslashes, including at the end of a
        # quoted directory. Use the other quote style for literal quotes.
        lexer.escape = ""
        words = list(lexer)
    except ValueError as error:
        raise ValueError(f"Invalid command: {error}") from error
    if not words:
        raise ValueError("Enter a command after /")
    name = words[0].casefold()
    arguments = words[1:]
    if name == "new" and arguments and arguments[0].casefold() == "agent":
        name = "agent"
        arguments = ["new", *arguments[1:]]
    return Command(name, tuple(arguments))
