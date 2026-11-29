import ast
import base64
import ssl
import sys
from pathlib import Path

import pytest

from goad.host import tls
from goad.host.tls import Probe, detect, main, mozilla_cadata, probe

# throwaway self-signed cert (CN=test), DER
LEAF_DER = base64.b64decode(
    'MIIC/zCCAeegAwIBAgIUBYRLvnObNBhdbvOzst4tOll0Zn0wDQYJKoZIhvcNAQELBQAwDzENMAsGA1UEAwwEdGVzdDAeFw0yNjEx'
    'MjkxNzA2MjNaFw0zNjExMjYxNzA2MjNaMA8xDTALBgNVBAMMBHRlc3QwggEiMA0GCSqGSIb3DQEBAQUAA4IBDwAwggEKAoIBAQCF'
    'L7jNVPs1xeldOgsPkkgRQlPNI4wIbiGWnuCEEn8ZzljEiZsTwDqhbd5gbIJUb17WgIs7n0K0w2fxzbUtIyQ1WitjrqTGx4J1xV0/'
    'N7q9/0s+d5PEV5NDqAnB+T18DBR8gIkIj/x0ny4LHi5YLrE1nc4UKYECdeoEU1IqkfW9WYfxFn6+K27gIKz6cHCVVEg6fNdqeTLr'
    'sQ7NP9rdWnravDDvnri9xtGg0sSyDzVdCexfEhHGpqoY/DIEmeWQli2HaTSaIAKF5UcNePUfcFGAXkuLMDsv6jgf0g2QYDa/pC4g'
    'jOJD+F9EVcURrUJm0l1fMzdd4k4bs9ipXIJly3tRAgMBAAGjUzBRMB0GA1UdDgQWBBQBrpFA0xS4qY0bzw87AOJN8tUbrjAfBgNV'
    'HSMEGDAWgBQBrpFA0xS4qY0bzw87AOJN8tUbrjAPBgNVHRMBAf8EBTADAQH/MA0GCSqGSIb3DQEBCwUAA4IBAQAJClhcdK3eBTnS'
    'VJZrnguPHJc4aJdiBfLVEpGmEZedArcwnBGU2XifVHafuZqWKFy7Ttb65zNkJs+YgiYq9nkXquceuLZYjBbZCZQCWtZoqEnQjbON'
    'b4jAnbXt0exXJzcSvZ5iKEiQcxOo2SA3HxvIwJ8fnIVEFjv873yaPnoI4n3rrENm79IdiCHIaAtN64xJnFv09o3VK7IdEI7t3zJf'
    'mgkeXvaWCwS+KQtdlUEPN+QzZcn4wA4ZXAAfcXRXoVrok72D5l5wBCXcJgDdTQdCrG19R+ypLK7iBeGm4g1dXWAuD+qyrBRmXhXR'
    'cgxu4u1ap0WACaNCB3KwFZqSHJkW')
CTX = ssl.create_default_context()


def _verify_error():
    err = ssl.SSLCertVerificationError('certificate verify failed')
    err.verify_message = 'self-signed certificate in certificate chain'
    return err


def _handshake(behaviour):
    """behaviour: host -> 'ok' | 'intercepted' | an OSError to raise."""
    def handshake(host, context):
        what = behaviour[host]
        if isinstance(what, OSError):
            raise what
        if what == 'intercepted' and context is not None:
            raise _verify_error()
        return LEAF_DER
    return handshake


def test_probe_ok():
    result = probe('a', CTX, handshake=_handshake({'a': 'ok'}))
    assert result.status == 'ok' and result.leaf_pem is None


def test_probe_intercepted_returns_leaf_pem():
    result = probe('a', CTX, handshake=_handshake({'a': 'intercepted'}))
    assert result.status == 'intercepted'
    assert result.leaf_pem.startswith('-----BEGIN CERTIFICATE-----')
    assert 'self-signed certificate' in result.detail


def test_probe_network_error():
    result = probe('a', CTX, handshake=_handshake({'a': OSError('Name or service not known')}))
    assert result.status == 'error' and 'Name or service not known' in result.detail


def test_detect_mixed_error_and_intercepted():
    behaviour = {'a': OSError('unreachable'), 'b': 'intercepted', 'c': 'ok'}
    results = detect(CTX, hosts=('a', 'b', 'c'), handshake=_handshake(behaviour))
    assert [r.status for r in results] == ['error', 'intercepted', 'ok']
    assert [r.host for r in results] == ['a', 'b', 'c']


def test_main_detect_writes_leaves(monkeypatch, tmp_path):
    (tmp_path / 'leaf-old.pem').write_text('stale')
    monkeypatch.setattr(tls, 'mozilla_cadata', lambda: '')
    monkeypatch.setattr(tls, '_context', lambda cadata=None: CTX)
    monkeypatch.setattr(tls, 'detect', lambda context: [
        Probe('a', 'error', 'unreachable'), Probe('b', 'intercepted', 'x', ssl.DER_cert_to_PEM_cert(LEAF_DER))])
    assert main(['detect', '--out', str(tmp_path / 'sub')]) == 0
    assert (tmp_path / 'sub' / 'leaf-b.pem').read_text().startswith('-----BEGIN CERTIFICATE-----')
    assert main(['detect', '--out', str(tmp_path)]) == 0
    assert not (tmp_path / 'leaf-old.pem').exists()


def test_main_detect_all_errors_exit_2(monkeypatch, tmp_path):
    monkeypatch.setattr(tls, 'mozilla_cadata', lambda: '')
    monkeypatch.setattr(tls, '_context', lambda cadata=None: CTX)
    monkeypatch.setattr(tls, 'detect', lambda context: [Probe('a', 'error', 'x'), Probe('b', 'error', 'y')])
    assert main(['detect', '--out', str(tmp_path)]) == 2


def test_main_check_fails_on_intercepted(monkeypatch, capsys):
    monkeypatch.setattr(tls, 'detect', lambda context: [Probe('a', 'ok', ''), Probe('b', 'intercepted', 'x')])
    assert main(['check']) == 1
    assert 'b: intercepted x' in capsys.readouterr().out


def test_mozilla_cadata_concatenates(tmp_path):
    (tmp_path / 'one.crt').write_text('ONE\n')
    (tmp_path / 'two.crt').write_text('TWO\n')
    (tmp_path / 'skip.txt').write_text('NO\n')
    text = mozilla_cadata(str(tmp_path))
    assert 'ONE' in text and 'TWO' in text and 'NO' not in text


def test_mozilla_cadata_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        mozilla_cadata(str(tmp_path / 'nothing'))


def test_module_imports_only_stdlib():
    tree = ast.parse(Path(tls.__file__).read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or '').split('.')[0])
    assert names and names <= set(sys.stdlib_module_names) and 'goad' not in names
