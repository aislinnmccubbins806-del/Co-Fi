"""Command-line entry point for the local companion."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from companion_cli.adapters.providers import discover_providers
from companion_cli.commands.parser import build_parser
from companion_cli.context.handoff import render_handoff
from companion_cli.output.json_output import emit_json
from companion_cli.planning.planner import create_quest
from companion_cli.storage.store import CompanionError, canonical_workspace, read_json, workspace_data_dir, write_json
from companion_cli.sweep.scanner import scan


def _location(raw: str | None) -> tuple[Path, Path]:
    workspace = canonical_workspace(raw)
    return workspace, workspace_data_dir(workspace)


def _load_record(data_dir: Path, filename: str) -> dict[str, Any]:
    return read_json(data_dir / filename)


def _save_state(data_dir: Path, name: str, value: dict[str, Any]) -> None:
    write_json(data_dir / name, value)


def run(args: argparse.Namespace) -> Any:
    if args.command == "providers":
        return {"providers": discover_providers(), "executed": False}
    workspace, data_dir = _location(args.workspace)
    command = args.command
    if command == "init":
        config = {"version": 1, "workspacePath": str(workspace), "initializedAt": datetime.now(timezone.utc).isoformat()}
        _save_state(data_dir, "config.json", config)
        return {"ok": True, "message": "Workspace initialized. No project files were changed.", "workspacePath": str(workspace), "dataDirectory": str(data_dir)}
    _load_record(data_dir, "config.json")
    if command == "sweep":
        state = scan(workspace)
        _save_state(data_dir, "project-state.json", state)
        return {key: value for key, value in state.items() if key != "openTasks"}
    if command == "history":
        history_path = data_dir / "quest-history.json"
        return read_json(history_path) if history_path.exists() else {"version": 1, "events": []}
    if command in {"status", "export", "handoff"}:
        state = _load_record(data_dir, "project-state.json")
        quest_path = data_dir / "quest.json"
        quest = read_json(quest_path) if quest_path.exists() else None
        if command == "handoff":
            return render_handoff(state, quest, args.provider)
        return {"projectState": state, "quest": quest} if command == "export" else {"projectState": state, "quest": quest}
    if command == "next-quest":
        state = _load_record(data_dir, "project-state.json")
        existing_path = data_dir / "quest.json"
        existing = read_json(existing_path) if existing_path.exists() else None
        history_path = data_dir / "quest-history.json"
        history = read_json(history_path) if history_path.exists() else {"version": 1, "events": []}
        terminal_ids = {str(event.get("questId")) for event in history.get("events", []) if event.get("status") in {"completed", "skipped"}}
        quest = create_quest(state, existing, terminal_ids)
        _save_state(data_dir, "quest.json", quest)
        state["recommendedQuestId"] = quest["id"]
        _save_state(data_dir, "project-state.json", state)
        return quest
    quest = _load_record(data_dir, "quest.json")
    if quest.get("id") != args.quest_id:
        raise CompanionError("Quest ID does not match the current quest for this workspace.")
    if command == "edit":
        if quest.get("status") not in {"proposed", "accepted", "blocked"}:
            raise CompanionError(f"Cannot edit a quest with status '{quest.get('status')}'.")
        changed = False
        if args.title is not None:
            title = args.title.strip()
            if not title or len(title) > 120:
                raise CompanionError("Quest title must be 1 to 120 characters.")
            quest["title"] = title
            changed = True
        if args.description is not None:
            description = args.description.strip()
            if len(description) > 500:
                raise CompanionError("Quest description must be at most 500 characters.")
            quest["description"] = description
            changed = True
        if args.completion_criterion is not None:
            criteria = [item.strip() for item in args.completion_criterion if item.strip()]
            if not criteria or any(len(item) > 300 for item in criteria):
                raise CompanionError("Provide at least one completion criterion, each at most 300 characters.")
            quest["completionCriteria"] = criteria[:10]
            changed = True
        if not changed:
            raise CompanionError("Supply --title, --description, or --completion-criterion to edit the quest.")
        quest["editedAt"] = datetime.now(timezone.utc).isoformat()
        _save_state(data_dir, "quest.json", quest)
        return quest
    now = datetime.now(timezone.utc).isoformat()
    if command == "accept":
        if quest["status"] not in {"proposed", "accepted"}:
            raise CompanionError(f"Cannot accept a quest with status '{quest['status']}'.")
        quest["status"] = "accepted"
    elif command == "skip":
        if quest["status"] not in {"proposed", "accepted", "blocked"}:
            raise CompanionError(f"Cannot skip a quest with status '{quest['status']}'.")
        quest["status"] = "skipped"
    elif command == "complete":
        if quest["status"] not in {"proposed", "accepted"}:
            raise CompanionError(f"Cannot complete a quest with status '{quest['status']}'.")
        quest["status"] = "completed"
        quest["completedAt"] = now
    elif command == "block":
        if not args.reason.strip():
            raise CompanionError("Block reason must contain non-whitespace text.")
        if quest["status"] not in {"proposed", "accepted", "blocked"}:
            raise CompanionError(f"Cannot block a quest with status '{quest['status']}'.")
        quest["status"] = "blocked"
        quest["blockReason"] = args.reason[:500]
    if command in {"skip", "complete"}:
        _record_terminal_event(data_dir, quest, now)
    _save_state(data_dir, "quest.json", quest)
    if command in {"skip", "complete"}:
        state = _load_record(data_dir, "project-state.json")
        state["recommendedQuestId"] = None
        _save_state(data_dir, "project-state.json", state)
    return quest


def _record_terminal_event(data_dir: Path, quest: dict[str, Any], timestamp: str) -> None:
    path = data_dir / "quest-history.json"
    history = read_json(path) if path.exists() else {"version": 1, "events": []}
    event = {"questId": quest["id"], "title": quest["title"], "status": quest["status"], "at": timestamp}
    if not any(item.get("questId") == event["questId"] and item.get("status") == event["status"] for item in history.get("events", [])):
        history.setdefault("events", []).append(event)
        _save_state(data_dir, "quest-history.json", history)


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        emit_json(run(args))
    except CompanionError as exc:
        print(f"companion: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()

