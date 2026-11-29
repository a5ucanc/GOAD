"""Detect TLS interception (a corporate proxy re-signing HTTPS) from WSL.

Standard library only, and no goad imports: goad.sh runs this file as
`python3 -I goad/host/tls.py detect` before the venv exists.

    detect   verify against the Mozilla roots only; print `<host>: <status> <detail>` per host.
             Exit 2 if no host answered. setup.ps1 then finds the root of each intercepted host
             with its own handshake on Windows (the proxy's intermediate is only sent by the server).
    check    verify against the system store. Exit 1 unless every host verifies.
"""
import argparse
import socket
import ssl
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

# Hosts goad and the lab download from. Interception is selective (a proxy may re-sign
# github.com but not pypi.org), so one host is not enough.
HOSTS: Tuple[str, ...] = ('pypi.org', 'files.pythonhosted.org', 'galaxy.ansible.com', 'github.com',
                          'www.powershellgallery.com')
MOZILLA_DIR = '/usr/share/ca-certificates/mozilla'
TIMEOUT = 10

# (host, context) -> leaf certificate DER; raises on a verify or network error
Handshake = Callable[[str, ssl.SSLContext], bytes]


@dataclass(frozen=True)
class Probe:
    host: str
    status: str   # 'ok' | 'intercepted' | 'error'
    detail: str


def real_handshake(host: str, context: ssl.SSLContext) -> bytes:
    with socket.create_connection((host, 443), timeout=TIMEOUT) as sock:
        with context.wrap_socket(sock, server_hostname=host) as tls:
            return tls.getpeercert(binary_form=True)


def mozilla_cadata(folder: str = MOZILLA_DIR) -> str:
    """The stock Mozilla roots as one PEM text (never the roots a user imported)."""
    path = Path(folder)
    files = sorted(path.glob('*.crt')) if path.is_dir() else []
    if not files:
        raise FileNotFoundError(f'no .crt files in {folder} (install ca-certificates)')
    return ''.join(f.read_text() for f in files)


def _context(cadata: Optional[str] = None) -> ssl.SSLContext:
    if cadata is None:
        return ssl.create_default_context()
    return ssl.create_default_context(cadata=cadata)


def probe(host: str, context: ssl.SSLContext, handshake: Handshake = real_handshake) -> Probe:
    try:
        handshake(host, context)
        return Probe(host, 'ok', '')
    except ssl.SSLCertVerificationError as e:
        return Probe(host, 'intercepted', getattr(e, 'verify_message', None) or str(e))
    except OSError as e:
        return Probe(host, 'error', str(e))


def detect(context: ssl.SSLContext, hosts: Sequence[str] = HOSTS,
           handshake: Handshake = real_handshake) -> List[Probe]:
    return [probe(host, context, handshake) for host in hosts]


def _print(results: List[Probe]) -> None:
    for result in results:
        print(f'{result.host}: {result.status} {result.detail}'.rstrip())


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog='tls.py')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('detect')
    sub.add_parser('check')
    args = parser.parse_args(argv)

    if args.command == 'check':
        results = detect(_context())
        _print(results)
        return 0 if all(r.status == 'ok' for r in results) else 1

    results = detect(_context(mozilla_cadata()))
    _print(results)
    return 2 if all(r.status == 'error' for r in results) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
