"""Non-executing discovery and user-reviewed context handoff."""

from __future__ import annotations

import shutil
from typing import Any


PROVIDER_COMMANDS = {
    "claude": "claude",
    "codex": "codex",
    "opencode": "opencode",
    "kiro": "kiro-cli",
}


def discover_providers() -> list[dict[str, Any]]:
    """Report executable paths only; never invoke a provider command."""
    providers = []
    for name, command in PROVIDER_COMMANDS.items():
        path = shutil.which(command)
        providers.append({"name": name, "command": command, "path": path, "available": path is not None})
    return providers

