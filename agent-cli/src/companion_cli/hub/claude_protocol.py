"""Validation helpers for observed Claude stream events."""
from __future__ import annotations

from typing import Any

from .transport import TransportError


def validate_session_init(event: dict[str, Any], expected_session_id: str) -> None:
    """Accept only a provider init event for the explicitly selected session."""
    if (not isinstance(event, dict) or event.get("type") != "system" or event.get("subtype") != "init"
            or not expected_session_id or event.get("session_id") != expected_session_id):
        raise TransportError("Claude did not confirm the selected session ID")


def classify_result(event: dict[str, Any], expected_session_id: str, *, interrupt_requested: bool = False) -> str:
    """Classify a provider result without treating an error as success."""
    if (not isinstance(event, dict) or event.get("type") != "result" or not expected_session_id
            or event.get("session_id") != expected_session_id or type(event.get("is_error")) is not bool
            or not isinstance(event.get("subtype"), str)):
        raise TransportError("Claude returned an invalid or mismatched turn result")
    if interrupt_requested and event.get("terminal_reason") == "aborted_streaming":
        return "stopped"
    if event["is_error"] or event.get("terminal_reason") == "api_error":
        return "error"
    if event["subtype"] == "success":
        return "completed"
    return "stopped"
