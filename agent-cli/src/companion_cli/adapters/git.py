"""Read-only, bounded Git metadata adapter."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path


def git_counts(workspace: Path) -> tuple[int, int, list[str]]:
    """Return staged/unstaged file counts and recent commit count without paths/messages."""
    try:
        unstaged = subprocess.run(
            ["git", "-C", str(workspace), "diff", "--shortstat"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
            check=False,
        )
        staged = subprocess.run(
            ["git", "-C", str(workspace), "diff", "--cached", "--shortstat"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
            check=False,
        )
        if unstaged.returncode != 0 or staged.returncode != 0:
            return 0, 0, ["Git status unavailable; sweep continued without Git signals"]
        changed = _shortstat_file_count(unstaged.stdout) + _shortstat_file_count(staged.stdout)
    except (OSError, subprocess.TimeoutExpired):
        return 0, 0, ["Git status unavailable; sweep continued without Git signals"]
    try:
        recent = subprocess.run(
            ["git", "-C", str(workspace), "log", "--since=7 days ago", "--format=%H", "-n", "50"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
            check=False,
        )
        recent_count = len([line for line in recent.stdout.splitlines() if line]) if recent.returncode == 0 else 0
    except (OSError, subprocess.TimeoutExpired):
        recent_count = 0
    evidence = ["Counted staged and unstaged Git file changes (path names omitted)", "Counted commits from the last 7 days"]
    return changed, recent_count, evidence


def _shortstat_file_count(output: str) -> int:
    match = re.search(r"(\d+) files? changed", output)
    return int(match.group(1)) if match else 0

