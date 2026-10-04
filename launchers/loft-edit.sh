#!/bin/sh
# Bootstrap LOFT-Edit on macOS and Linux.
#
# This is the POSIX counterpart of loft-edit.cmd, and both platforms share it:
# the macOS .app bundle's executable and the Linux .desktop entry are thin
# wrappers that exec this file. Keeping one script is deliberate -- the macOS
# launcher previously had its own copy of the Python search, which then rotted
# (it looked only in /opt/anaconda3, ignored the override variable and
# runtime/python_environment.json, and was committed with CRLF line endings,
# so macOS refused to run it at all).
#
# Its only job is to find an interpreter good enough to run the launcher
# module. The real environment choice happens in Python, in
# loft_edit.launcher.python_envs.get_preferred_python(), which the JOSM
# launcher uses -- so the search here stays deliberately short and must never
# grow into a second source of truth.
#
# Resolution order, matching the Windows launcher:
#   1. $LOFT_EDIT_PYTHON                explicit override
#      ($LOFT_AIRSPACE_PYTHON is still honoured, with a notice)
#   2. runtime/python_environment.json  the interpreter chosen in the desktop UI
#   3. .venv/bin/python                 a virtualenv in the checkout, then the
#                                       sibling simulator checkout's (also their
#                                       Windows layout, .venv/Scripts/python.exe,
#                                       for Git Bash / MSYS2 / Cygwin)
#   4. common conda locations
#   5. python3, then python, from PATH

set -eu

REPO_ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO_ROOT"

PYTHON=""

try_python() {
    # Accept a candidate only if it is an executable file.
    [ -n "${1:-}" ] && [ -f "$1" ] && [ -x "$1" ] && PYTHON="$1"
}

# 1. Explicit override. One that names no interpreter is reported, not
#    silently replaced by whatever the search below finds.
if [ -n "${LOFT_EDIT_PYTHON:-}" ]; then
    try_python "$LOFT_EDIT_PYTHON" ||
        echo "Warning: LOFT_EDIT_PYTHON=$LOFT_EDIT_PYTHON is not an executable file; ignoring it." >&2
elif [ -n "${LOFT_AIRSPACE_PYTHON:-}" ]; then
    echo "Notice: LOFT_AIRSPACE_PYTHON is deprecated; set LOFT_EDIT_PYTHON instead." >&2
    try_python "$LOFT_AIRSPACE_PYTHON" ||
        echo "Warning: LOFT_AIRSPACE_PYTHON=$LOFT_AIRSPACE_PYTHON is not an executable file; ignoring it." >&2
fi

# 2. The interpreter chosen in the desktop UI. Read with whichever python we can
#    reach, because parsing JSON in POSIX shell is not worth the fragility; if no
#    python is on PATH at all this step simply yields nothing and we fall through.
SELECTED_ENV_JSON="$REPO_ROOT/runtime/python_environment.json"
if [ -z "$PYTHON" ] && [ -f "$SELECTED_ENV_JSON" ]; then
    for bootstrap in python3 python; do
        if command -v "$bootstrap" >/dev/null 2>&1; then
            candidate=$("$bootstrap" - "$SELECTED_ENV_JSON" <<'PYEOF' 2>/dev/null || true
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        print(json.load(handle).get("python", "") or "")
except Exception:
    pass
PYEOF
)
            try_python "$candidate" || true
            break
        fi
    done
fi

# 3. A virtualenv in the checkout, or the sibling simulator's.
for venv in "$REPO_ROOT/.venv" "$REPO_ROOT/../LOFT-Sim/.venv"; do
    [ -z "$PYTHON" ] && try_python "$venv/bin/python" || true
    [ -z "$PYTHON" ] && try_python "$venv/Scripts/python.exe" || true
done

# 4. Common conda locations, macOS first then Linux.
if [ -z "$PYTHON" ]; then
    for candidate in \
        /opt/anaconda3/bin/python3 \
        /opt/anaconda3/bin/python \
        /opt/miniconda3/bin/python3 \
        "$HOME/anaconda3/bin/python3" \
        "$HOME/miniconda3/bin/python3" \
        "$HOME/opt/anaconda3/bin/python3"
    do
        try_python "$candidate" && break || true
    done
fi

# 5. PATH.
if [ -z "$PYTHON" ]; then
    for command_name in python3 python; do
        resolved=$(command -v "$command_name" 2>/dev/null || true)
        if [ -n "$resolved" ]; then
            PYTHON="$resolved"
            break
        fi
    done
fi

if [ -z "$PYTHON" ]; then
    echo "Could not find a Python interpreter." >&2
    echo "Install Python 3.12 or newer, or set LOFT_EDIT_PYTHON to one." >&2
    exit 1
fi

# The package normally comes from `pip install -e .`; putting src/ on the path
# as well lets a fresh clone open the launcher before that step and be told
# what is missing by `loft-edit doctor` instead of by an ImportError.
case "$(uname -s 2>/dev/null || true)" in
    MINGW* | MSYS* | CYGWIN*)
        # A Windows interpreter started from Git Bash / MSYS2 / Cygwin: its
        # PYTHONPATH is a Windows path list, separated by ';'. An inherited
        # Windows-style PYTHONPATH would break a ':'-joined value.
        SRC_DIR=$(cygpath -w "$REPO_ROOT/src" 2>/dev/null || printf '%s' "$REPO_ROOT/src")
        PYTHONPATH="$SRC_DIR${PYTHONPATH:+;$PYTHONPATH}"
        ;;
    *)
        PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
        ;;
esac
export PYTHONPATH
exec "$PYTHON" -m loft_edit.launcher.entry "$@"
