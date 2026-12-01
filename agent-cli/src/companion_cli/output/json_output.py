"""UTF-8 JSON process output for CLI and local app consumers."""

from __future__ import annotations

import json
from typing import Any


def emit_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))

