"""Deterministic, evidence-linked one-quest planner."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any


def create_quest(
    project_state: dict[str, Any],
    existing: dict[str, Any] | None = None,
    terminal_quest_ids: set[str] | None = None,
) -> dict[str, Any]:
    if existing and existing.get("status") in {"proposed", "accepted", "blocked"}:
        return existing
    terminal_quest_ids = terminal_quest_ids or set()
    tasks = [
        task for task in project_state.get("openTasks", [])
        if _quest_id(project_state, str(task)) not in terminal_quest_ids
    ]
    if tasks:
        title = str(tasks[0])
        reason = "This is the first unfinished checklist item found in the scanned task files."
        criteria = [f"Mark or verify this checklist item as complete: {title}"]
        source = [f"Open task: {title}"]
    elif project_state["signals"].get("uncommittedChanges", 0):
        title = "Review the current working changes"
        reason = "The sweep found tracked changes but no conventional open checklist item."
        criteria = ["Review the tracked changes and decide the next action."]
        source = ["Counted staged and unstaged Git file changes (path names omitted)"]
    else:
        title = "Write down the next small project task"
        reason = "The sweep found no open checklist item, so the next useful step is to name one."
        criteria = ["Add one concrete, verifiable task to TODO.md or TASKS.md."]
        source = ["No conventional unfinished checklist items found"]
    identity = str(project_state.get("workspacePath", "")) + title
    if not tasks:
        identity += str(project_state.get("scannedAt", ""))
    digest = sha256(identity.encode("utf-8")).hexdigest()[:10]
    sequence = 1
    while f"quest-{digest}" in terminal_quest_ids:
        digest = sha256(f"{identity}:{sequence}".encode("utf-8")).hexdigest()[:10]
        sequence += 1
    return {
        "id": f"quest-{digest}",
        "title": title[:120],
        "description": "Take one small step, then return here to record what happened.",
        "reason": reason,
        "completionCriteria": criteria,
        "estimatedEffort": "small",
        "status": "proposed",
        "sourceEvidence": source,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "completedAt": None,
    }


def _quest_id(project_state: dict[str, Any], title: str) -> str:
    digest = sha256((str(project_state.get("workspacePath", "")) + title).encode("utf-8")).hexdigest()[:10]
    return f"quest-{digest}"

