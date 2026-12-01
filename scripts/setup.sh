#!/usr/bin/env sh
set -eu
project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
python3 -m venv "$project_root/.venv"
"$project_root/.venv/bin/python" -m pip install -e "$project_root/agent-cli[test]"

