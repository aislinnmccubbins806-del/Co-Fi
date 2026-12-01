#!/usr/bin/env sh
set -eu
project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
python="$project_root/.venv/bin/python"
PYTHONPATH="$project_root/agent-cli/src${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
release="$project_root/.tools/cofai-rust-target/release"
if [ -z "${COFAI_RUST_BACKEND_TEST-}" ] && [ -x "$release/cofai-command-core" ]; then
    COFAI_RUST_BACKEND_TEST="$release/cofai-command-core"
    export COFAI_RUST_BACKEND_TEST
fi
if [ -z "${COFAI_RUST_PROVIDER_TEST-}" ] && [ -x "$release/cofai-provider-service" ]; then
    COFAI_RUST_PROVIDER_TEST="$release/cofai-provider-service"
    export COFAI_RUST_PROVIDER_TEST
fi
if [ -z "${COFAI_PIXEL_ART_TEST-}" ] && [ -x "$release/cofai-pixel-art" ]; then
    COFAI_PIXEL_ART_TEST="$release/cofai-pixel-art"
    export COFAI_PIXEL_ART_TEST
fi
report_check() {
    if [ -n "$2" ]; then printf '%s\n' "$1 enabled."
    else printf '%s\n' "$1 not configured; related checks may be skipped."
    fi
}
report_check COFAI_RUST_BACKEND_TEST "${COFAI_RUST_BACKEND_TEST-}"
report_check COFAI_RUST_PROVIDER_TEST "${COFAI_RUST_PROVIDER_TEST-}"
report_check COFAI_PIXEL_ART_TEST "${COFAI_PIXEL_ART_TEST-}"
if [ -n "${COFAI_OPENCODE_TEST-}" ]; then
    printf '%s\n' 'Installed OpenCode startup tests enabled; no model prompt is sent.'
else
    printf '%s\n' 'Installed OpenCode startup tests skipped; set COFAI_OPENCODE_TEST to opt in.'
fi
"$python" -m unittest discover -s "$project_root/agent-cli/tests" -v
"$python" -m unittest discover -s "$project_root/agent-cli/tests" -v

