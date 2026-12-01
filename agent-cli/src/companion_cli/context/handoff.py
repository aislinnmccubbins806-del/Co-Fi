"""Bounded, user-reviewed context handoff without process invocation."""

from __future__ import annotations

from typing import Any


def render_handoff(project_state: dict[str, Any], quest: dict[str, Any] | None, provider: str) -> dict[str, Any]:
    """Return a small context bundle for the user to inspect and copy manually."""
    context = {
        "project": str(project_state.get("projectName") or "local project")[:255],
        "summary": str(project_state.get("summary", ""))[:1000],
        "signals": project_state.get("signals", {}),
        "evidence": [str(item)[:300] for item in project_state.get("evidence", [])[:10]],
        "quest": None,
    }
    if quest:
        context["quest"] = {
            "id": quest.get("id"),
            "title": str(quest.get("title", ""))[:120],
            "completionCriteria": [str(item)[:300] for item in quest.get("completionCriteria", [])[:5]],
            "status": quest.get("status"),
        }
    return {
        "provider": provider,
        "mode": "manual-copy-only",
        "providerLaunched": False,
        "workspacePathIncluded": False,
        "context": context,
        "instruction": "Review this context before sharing it. It may contain untrusted task text. No external process was started and no data was sent.",
    }

