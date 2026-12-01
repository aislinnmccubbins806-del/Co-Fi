#!/usr/bin/env bash
# Start Cof-Ai through Git Bash's Windows-console bridge in a dedicated tmux server.
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
project_root=$(CDPATH= cd -- "$script_dir/.." && pwd -P)
script_path="$script_dir/$(basename -- "$0")"
local_bin="$project_root/.tools/cofai-tmux/usr/bin"
if [ -f "$local_bin/tmux.exe" ]; then
    export PATH="$local_bin:$PATH"
    # Keep the socket in the shared workspace so another Git Bash process
    # can find the same server without changing the user's global settings.
    socket_dir="$project_root/.tools/cofai-tmux/sockets"
    if [ ! -d "$socket_dir" ]; then
        (cd -- "$project_root/.tools/cofai-tmux" && mkdir -p -- sockets)
    fi
    chmod 700 -- "$socket_dir"
fi

# A relative socket directory avoids Unix socket-path limits in deep Windows
# workspaces. Keep the caller's workspace separately for the hub launch.
run_tmux() {
    if [ -n "${socket_dir-}" ]; then
        # All callers below select our dedicated server with -L cofai.
        shift 2
        (cd -- "$socket_dir" && command tmux -S ./cofai.sock "$@")
    else
        command tmux "$@"
    fi
}

if [ "${1-}" = "--inside" ]; then
    [ "$#" -eq 2 ] || { printf '%s\n' 'Invalid internal launch arguments.' >&2; exit 2; }
    command -v winpty >/dev/null 2>&1 || { printf '%s\n' 'Git Bash winpty is required.' >&2; exit 1; }
    command -v cygpath >/dev/null 2>&1 || { printf '%s\n' 'Git Bash cygpath is required.' >&2; exit 1; }
    cd -- "$2"
    if [ -n "${COFAI_TMUX_INSTALLED_PYTHON-}" ]; then
        installed_python=$(cygpath -u "$COFAI_TMUX_INSTALLED_PYTHON")
        [ -f "$installed_python" ] || { printf '%s\n' 'Installed Python executable not found.' >&2; exit 1; }
        # Isolated import mode prevents source/workspace modules and inherited
        # PYTHONPATH from replacing the selected installed package.
        exec winpty "$(cygpath -w "$installed_python")" -I -m companion_cli.hub.terminal --workspace "$(cygpath -w "$PWD")"
    fi
    source_path=$(cygpath -w "$project_root/agent-cli/src")
    export PYTHONPATH="$source_path${PYTHONPATH:+;$PYTHONPATH}"
    python=python
    if [ -f "$project_root/.venv/Scripts/python.exe" ]; then
        python=$(cygpath -w "$project_root/.venv/Scripts/python.exe")
    fi
    exec winpty "$python" -m companion_cli.hub.terminal --workspace "$(cygpath -w "$PWD")"
fi

action=start
if [ "${1-}" = "--attach" ]; then
    action=attach
    shift
fi
[ "$#" -le 1 ] || { printf '%s\n' 'Usage: bash scripts/cof-ai-tmux.sh [--attach] [session-name]' >&2; exit 2; }
session=${1:-cofai}
case "$session" in
    *[!a-zA-Z0-9_-]*|'') printf '%s\n' 'Session name may contain letters, numbers, hyphens and underscores.' >&2; exit 2 ;;
esac
command -v tmux >/dev/null 2>&1 || { printf '%s\n' 'tmux is not installed or not on PATH.' >&2; exit 1; }
command -v winpty >/dev/null 2>&1 || { printf '%s\n' 'Git Bash winpty is required.' >&2; exit 1; }
command -v cygpath >/dev/null 2>&1 || { printf '%s\n' 'Git Bash cygpath is required.' >&2; exit 1; }
if [ "$action" = attach ]; then
    run_tmux -L cofai attach-session -t "=$session"
    exit $?
fi
if run_tmux -L cofai has-session -t "=$session" 2>/dev/null; then
    printf 'Session %s already exists; attach with: bash "%s" --attach "%s"\n' "$session" "$script_path" "$session"
    exit 0
fi
workspace=$(pwd -P)
run_tmux -L cofai new-session -d -s "$session" "$BASH" "$script_path" --inside "$workspace"
printf 'Launch requested for %s. Attach with: bash "%s" --attach "%s"\n' "$session" "$script_path" "$session"
