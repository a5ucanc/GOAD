#!/usr/bin/env bash
# Run goad from WSL with its virtualenv.
#
#   ./goad.sh <goad args>     run goad (runs --setup first when the venv does not exist)
#   ./goad.sh --setup         install everything goad needs, then run goad check:
#                               - detect TLS interception (a corporate proxy re-signing HTTPS)
#                               - Windows side, elevated (one UAC prompt, skipped when nothing to do):
#                                 Packer, 7-Zip, the host-only network, WSL NAT networking, and the
#                                 proxy's root CA exported to the CA folder (setup.ps1)
#                               - WSL side (one sudo prompt, skipped when nothing to do): apt packages,
#                                 the proxy's root CA trusted in WSL
#                               - the venv, goad and the Ansible collections (re-run every time, so an
#                                 upgrade picks up new dependencies)
#                               - ca_certs_dir in ~/.goad/config.yml when a CA was exported
#   ./goad.sh --link          symlink this script to ~/.local/bin/goad
#
# GOAD_VENV overrides the venv location (default ~/.goad/v2).
set -euo pipefail

REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
VENV="${GOAD_VENV:-$HOME/.goad/v2}"
CONFIG="$HOME/.goad/config.yml"
SETUP_WIN='C:\goad\setup'
SETUP_WSL=/mnt/c/goad/setup
CA_STORE=/usr/local/share/ca-certificates
CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

if ! grep -qi microsoft /proc/version 2>/dev/null; then
    echo "goad.sh: not running under WSL; goad drives VMware on the Windows host from WSL" >&2
    exit 1
fi

die() {
    echo "goad.sh: $*" >&2
    exit 1
}

# Value of a top-level key in ~/.goad/config.yml, or the default.
config_value() {
    local value=''
    if [[ -f "$CONFIG" ]]; then
        value="$(sed -n "s/^$1:[[:space:]]*//p" "$CONFIG" | head -n 1 | tr -d "\"'\r" |
            sed -e 's/[[:space:]]\{1,\}#.*$//' -e 's/[[:space:]]*$//')"
    fi
    echo "${value:-$2}"
}

# Append "key: value" to ~/.goad/config.yml unless the key is there. Never changes an existing key.
ensure_config_key() {
    mkdir -p "$(dirname "$CONFIG")"
    touch "$CONFIG"
    if grep -q "^$1:" "$CONFIG"; then
        return 0
    fi
    if [[ -s "$CONFIG" && "$(tail -c 1 "$CONFIG")" != "" ]]; then
        echo >> "$CONFIG"
    fi
    echo "$1: $2" >> "$CONFIG"
    echo "goad.sh: added '$1: $2' to $CONFIG"
}

pick_python() {
    local candidate
    for candidate in python3 python3.13 python3.12 python3.11; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

apt_missing() {
    local pkg
    for pkg in "$@"; do
        dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q 'ok installed' || echo "$pkg"
    done
}

# Install the packages that are missing (one sudo prompt; none when nothing is missing).
apt_install() {
    local -a missing
    mapfile -t missing < <(apt_missing "$@")
    [[ ${#missing[@]} -eq 0 ]] && return 0
    echo "goad.sh: installing ${missing[*]} (sudo)"
    sudo apt-get install -y "${missing[@]}" ||
        { sudo apt-get update && sudo apt-get install -y "${missing[@]}"; } ||
        die "apt-get install ${missing[*]} failed"
}

ca_env() {
    export PIP_CERT="$CA_BUNDLE" REQUESTS_CA_BUNDLE="$CA_BUNDLE" SSL_CERT_FILE="$CA_BUNDLE"
}

# Windows side: run setup.ps1 -Check, and elevated only when it reports something to do.
# Sets WSL_CHANGED=1 when it switched .wslconfig to NAT.
windows_setup() {
    local hosts="$1" ca_win="$2" vmnet="$3" ip_range="$4" code=0
    mkdir -p "$SETUP_WSL"
    cp "$REPO/setup.ps1" "$SETUP_WSL/setup.ps1"
    local args=(-CaDir "$ca_win" -VmNet "$vmnet" -IpRange "$ip_range")
    [[ -n "$hosts" ]] && args+=(-Hosts "$hosts")

    (cd "$SETUP_WSL" && powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$SETUP_WIN\\setup.ps1" -Check \
        "${args[@]}" -Log "$SETUP_WIN\\check.log" | tr -d '\r') || code=$?
    case "$code" in
        0) echo "goad.sh: Windows side already set up"; return 0 ;;
        10) ;;
        *) die "Windows checks failed (see above and $SETUP_WIN\\check.log)" ;;
    esac

    echo "goad.sh: Windows setup needs admin rights: accept the UAC prompt"
    # arguments for the elevated powershell, as one string; double quotes survive the single-quoted PS string
    local ps_args="-NoProfile -ExecutionPolicy Bypass -File \"$SETUP_WIN\\setup.ps1\""
    local i
    for ((i = 0; i < ${#args[@]}; i += 2)); do
        ps_args+=" ${args[i]} \"${args[i+1]}\""
    done
    rm -f "$SETUP_WSL/setup.log"
    code=0
    # a declined UAC prompt makes Start-Process fail: -ErrorAction Stop turns that into exit 1.
    # Run from C:\goad\setup: an elevated process may not see the \\wsl.localhost share of a repo in WSL.
    (cd "$SETUP_WSL" && powershell.exe -NoProfile -Command \
        "try { \$p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ErrorAction Stop -WorkingDirectory '$SETUP_WIN' -ArgumentList '$ps_args' } catch { Write-Host \$_.Exception.Message; exit 1 }; if (-not \$p) { exit 1 }; exit \$p.ExitCode" \
        | tr -d '\r') || code=$?
    if [[ -f "$SETUP_WSL/setup.log" ]]; then
        tr -d '\r' < "$SETUP_WSL/setup.log"
    else
        code=1
    fi
    if [[ "$code" -ne 0 ]]; then
        die "Windows setup did not finish (UAC declined or a step failed): see $SETUP_WIN\\setup.log"
    fi
    if grep -q '^wsl network: changed' "$SETUP_WSL/setup.log"; then
        WSL_CHANGED=1
    fi
}

# Trust every certificate of the CA folder in WSL. Sets CA_IMPORTED=1 when the folder has any.
wsl_ca_trust() {
    local ca_wsl="$1" file name pem tmp
    local -a new=()
    CA_IMPORTED=0
    [[ -d "$ca_wsl" ]] || return 0
    tmp="$(mktemp -d)"
    for file in "$ca_wsl"/*.cer "$ca_wsl"/*.crt; do
        [[ -f "$file" ]] || continue
        CA_IMPORTED=1
        name="$(basename "${file%.*}")"
        pem="$tmp/goad-$name.crt"
        openssl x509 -inform DER -in "$file" -out "$pem" 2>/dev/null ||
            openssl x509 -inform PEM -in "$file" -out "$pem" ||
            die "cannot read certificate $file"
        # already trusted (by goad, or imported by hand under another name): nothing to do
        openssl verify -CAfile "$CA_BUNDLE" "$pem" >/dev/null 2>&1 || new+=("$pem")
    done
    if [[ ${#new[@]} -gt 0 ]]; then
        echo "goad.sh: trusting ${#new[@]} CA certificate(s) from $ca_wsl in WSL (sudo)"
        sudo install -m 644 "${new[@]}" "$CA_STORE/"
        sudo update-ca-certificates
    fi
    rm -rf "$tmp"
}

setup() {
    # 1. preflight and apt packages (before detection: it needs python3 and the Mozilla roots of
    #    ca-certificates). apt uses plain HTTP mirrors, so it works before any CA is trusted.
    command -v apt-get >/dev/null 2>&1 || die "goad.sh --setup supports Debian and Ubuntu (apt)"
    apt_install python3 python3-venv sshpass ca-certificates openssl
    local py
    py="$(pick_python)" || die "goad needs Python >= 3.11. Use Ubuntu 24.04 or Debian 13 as the WSL distro."
    [[ "$py" != python3 ]] && apt_install "$py-venv"

    # 2. config values
    local ca_win vmnet ip_range ca_wsl
    ca_win="$(config_value ca_certs_dir 'C:\goad\certs')"
    vmnet="$(config_value vmnet VMnet2)"
    ip_range="$(config_value ip_range 192.168.56)"
    ca_wsl="$(wslpath -u "$ca_win")"

    # 3. TLS interception
    local detected code=0 hosts
    detected="$("$py" -I "$REPO/goad/host/tls.py" detect)" || code=$?
    echo "$detected"
    [[ "$code" -eq 2 ]] && die "no download host answered: setup needs the network"
    [[ "$code" -ne 0 ]] && die "TLS detection failed"
    hosts="$(echo "$detected" | sed -n 's/^\([^:]*\): intercepted.*/\1/p' | paste -sd, -)"

    # 4. Windows side
    WSL_CHANGED=0
    windows_setup "$hosts" "$ca_win" "$vmnet" "$ip_range"

    # 5. CA trust in WSL
    wsl_ca_trust "$ca_wsl"

    # 6. venv
    [[ "$CA_IMPORTED" -eq 1 ]] && ca_env
    if [[ ! -x "$VENV/bin/python" ]]; then
        echo "goad.sh: creating venv at $VENV" >&2
        "$py" -m venv "$VENV"
    fi
    "$VENV/bin/pip" install -q -e "$REPO"
    "$VENV/bin/ansible-galaxy" collection install -r "$REPO/ansible/requirements.yml"

    # 7. config.yml
    [[ "$CA_IMPORTED" -eq 1 ]] && ensure_config_key ca_certs_dir "$ca_win"

    # 8. finish
    if [[ "$WSL_CHANGED" -eq 1 ]]; then
        echo
        echo "WSL networking was switched to NAT. Run 'wsl --shutdown' from Windows (PowerShell or cmd),"
        echo "reopen your WSL terminal, and then run 'goad check'."
        exit 0
    fi
    export PATH="$VENV/bin:$PATH" VIRTUAL_ENV="$VENV"
    exec "$VENV/bin/goad" check
}

case "${1:-}" in
    --setup)
        setup
        ;;
    --link)
        mkdir -p "$HOME/.local/bin"
        ln -sf "$REPO/goad.sh" "$HOME/.local/bin/goad"
        echo "linked $HOME/.local/bin/goad -> $REPO/goad.sh"
        exit 0
        ;;
esac

if [[ ! -x "$VENV/bin/goad" ]]; then
    echo "goad.sh: first run, running setup" >&2
    setup
fi

# goad and Ansible shell out to ansible-* by name: keep the venv first on PATH.
export PATH="$VENV/bin:$PATH"
export VIRTUAL_ENV="$VENV"
ca_folder="$(wslpath -u "$(config_value ca_certs_dir '')" 2>/dev/null || true)"
if compgen -G "$CA_STORE/goad-*.crt" >/dev/null || compgen -G "${ca_folder:-/nonexistent}/*.c[er][rt]" >/dev/null; then
    ca_env
fi
exec "$VENV/bin/goad" "$@"
