"""Argument parser for the documented companion commands."""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="companion", description="A local project sweep and one-quest companion.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("providers", help="Show known coding-agent CLI paths without running them.")
    handoff = sub.add_parser("handoff", help="Print a reviewable context bundle for manual copy/paste.")
    handoff.add_argument("--workspace", help="Project directory to use (defaults to the current directory).")
    handoff.add_argument("--provider", choices=("claude", "codex", "opencode", "kiro"), default="generic")
    for name in ("init", "sweep", "status", "next-quest", "export", "history"):
        item = sub.add_parser(name)
        item.add_argument("--workspace", help="Project directory to use (defaults to the current directory).")
    sub.choices["export"].add_argument("--format", choices=("json",), default="json")
    for name in ("accept", "skip", "complete"):
        item = sub.add_parser(name)
        item.add_argument("quest_id")
        item.add_argument("--workspace", help="Project directory to use (defaults to the current directory).")
    edit = sub.add_parser("edit")
    edit.add_argument("quest_id")
    edit.add_argument("--title")
    edit.add_argument("--description")
    edit.add_argument("--completion-criterion", action="append")
    edit.add_argument("--workspace", help="Project directory to use (defaults to the current directory).")
    block = sub.add_parser("block")
    block.add_argument("quest_id")
    block.add_argument("--reason", required=True, help="Short explanation of the current blocker.")
    block.add_argument("--workspace", help="Project directory to use (defaults to the current directory).")
    return parser

