#!/usr/bin/env bash
# Run goad from WSL with its virtualenv.
#
#   ./goad.sh <goad args>     run goad (creates the venv on first use)
#   ./goad.sh --setup         (re)install goad and the Ansible collections into the venv
#   ./goad.sh --link          symlink this script to ~/.local/bin/goad
#
# GOAD_VENV overrides the venv location (default ~/.goad/v2).
set -euo pipefail

REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
VENV="${GOAD_VENV:-$HOME/.goad/v2}"

if ! grep -qi microsoft /proc/version 2>/dev/null; then
    echo "goad.sh: not running under WSL; goad drives VMware on the Windows host from WSL" >&2
    exit 1
fi

setup() {
    if [[ ! -x "$VENV/bin/python" ]]; then
        echo "goad.sh: creating venv at $VENV" >&2
        python3 -m venv "$VENV"
    fi
    "$VENV/bin/pip" install -q -e "$REPO"
    "$VENV/bin/ansible-galaxy" collection install -r "$REPO/ansible/requirements.yml"
}

case "${1:-}" in
    --setup)
        setup
        exit 0
        ;;
    --link)
        mkdir -p "$HOME/.local/bin"
        ln -sf "$REPO/goad.sh" "$HOME/.local/bin/goad"
        echo "linked $HOME/.local/bin/goad -> $REPO/goad.sh"
        exit 0
        ;;
esac

[[ -x "$VENV/bin/goad" ]] || setup

# goad and Ansible shell out to ansible-* by name: keep the venv first on PATH.
export PATH="$VENV/bin:$PATH"
export VIRTUAL_ENV="$VENV"
exec "$VENV/bin/goad" "$@"
