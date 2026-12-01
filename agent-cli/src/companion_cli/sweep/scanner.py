"""Bounded, read-only collection of conventional project signals."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from companion_cli.adapters.git import git_counts


TASK_FILES = ("TODO.md", "TASKS.md")
MAX_TASK_BYTES = 128_000
MAX_TASK_ITEMS = 100
MAX_EVIDENCE = 20


def _task_lines(workspace: Path) -> tuple[list[str], int, int, list[str]]:
    tasks: list[str] = []
    blocked = 0
    evidence: list[str] = []
    for filename in TASK_FILES:
        path = workspace / filename
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_TASK_BYTES:
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        evidence.append(f"Read {filename} (task checklist)")
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("- [ ] ") or stripped.startswith("* [ ] "):
                tasks.append(_clean_excerpt(stripped[6:]))
            if "blocked" in stripped.lower() and ("[ ]" in stripped or "[x]" in stripped):
                blocked += 1
            if len(tasks) >= MAX_TASK_ITEMS:
                break
    return tasks, blocked, len(tasks), evidence


def _clean_excerpt(value: str) -> str:
    printable = "".join(char for char in value if char.isprintable() or char == "\t")
    return " ".join(printable.split())[:240]


def scan(workspace: Path) -> dict[str, Any]:
    tasks, blocked, unfinished, evidence = _task_lines(workspace)
    changed, recent, git_evidence = git_counts(workspace)
    evidence.extend(git_evidence)
    signals = {
        "unfinishedTasks": unfinished,
        "blockedTasks": blocked,
        "recentChanges": recent,
        "uncommittedChanges": changed,
        "contextSwitchSignals": 0,
    }
    if unfinished:
        summary = f"Found {unfinished} unfinished checklist item(s), {changed} tracked change(s), and {recent} recent commit(s)."
    else:
        summary = f"No conventional unfinished checklist items found; detected {changed} tracked change(s) and {recent} recent commit(s)."
    evidence.extend([f"Open task: {task}" for task in tasks[: max(0, MAX_EVIDENCE - len(evidence))]])
    return {
        "projectId": "workspace-local",
        "projectName": workspace.name or "local project",
        "workspacePath": str(workspace),
        "scannedAt": datetime.now(timezone.utc).isoformat(),
        "summary": summary,
        "signals": signals,
        "evidence": evidence[:MAX_EVIDENCE],
        "recommendedQuestId": None,
        "openTasks": tasks,
    }

