import pytest

from goad import GoadError
from goad import mcp_server
from goad.state import SnapshotRecord, save_state


@pytest.fixture(autouse=True)
def awake(monkeypatch):
    """No helper powershell.exe from a unit test."""
    from contextlib import nullcontext
    monkeypatch.setattr('goad.host.awake.keep_host_awake', nullcontext)


def _no_laps(lab):
    from goad.lab.lifecycle import creds
    return creds(lab, laps=lambda *a: 'x')


def test_vms_lists_every_host(settings, fake, deployed):
    out = mcp_server.vms(settings, fake)
    assert out['lab'] == '2domains' and out['snapshot'] == 'base'
    assert {v['host'] for v in out['vms']} == set(deployed.hosts)
    assert all(v['power'] == 'off' for v in out['vms'])
    assert set(out['vms'][0]) == {'host', 'hostname', 'ip', 'template', 'power'}


def test_architecture_has_forests_and_hosts(settings, fake, deployed):
    out = mcp_server.architecture(settings, fake)
    hosts = [h['host'] for f in out['forests'] for d in f['domains'] for h in d['hosts']]
    hosts += [h['host'] for h in out['standalone']]
    assert sorted(hosts) == sorted(deployed.hosts)
    assert out['lab'] == '2domains' and out['ip_range'] == '192.168.56'
    assert {'name', 'trust', 'domains'} <= set(out['forests'][0])


def test_credentials_rows(settings, fake, deployed):
    rows = mcp_server.credentials(settings, fake, creds_fn=_no_laps)['credentials']
    assert any(r['account'].endswith('\\Administrator') for r in rows)
    assert set(rows[0]) == {'account', 'password', 'scope'}


def _add_ready(settings, state):
    state.snapshots.append(SnapshotRecord('ready', '2026-12-04T00:00:00Z', 'ready', state.snapshots[0].lab_yml))
    state.current = 'ready'
    save_state(settings, state)


def test_reset_targets_current(settings, fake, deployed):
    _add_ready(settings, deployed)
    calls = []
    out = mcp_server.reset(settings, fake, reset_fn=lambda lab, name: calls.append(name) or 42.4)
    assert calls == ['ready'] and out == {'snapshot': 'ready', 'seconds': 42}


def test_reset_rereads_state_each_call(settings, fake, deployed):
    calls = []
    record = lambda lab, name: calls.append(name) or 1.0
    mcp_server.reset(settings, fake, reset_fn=record)
    _add_ready(settings, deployed)
    mcp_server.reset(settings, fake, reset_fn=record)
    assert calls == ['base', 'ready']


def test_reset_without_current_changes_nothing(settings, fake, deployed):
    deployed.current = None
    save_state(settings, deployed)
    with pytest.raises(GoadError, match='no current snapshot: take one with goad snapshot take'):
        mcp_server.reset(settings, fake, reset_fn=lambda *a: pytest.fail('reset called'))


def test_reset_unknown_current(settings, fake, deployed):
    deployed.current = 'gone'
    save_state(settings, deployed)
    with pytest.raises(GoadError, match='unknown snapshot gone'):
        mcp_server.reset(settings, fake, reset_fn=lambda *a: pytest.fail('reset called'))


@pytest.mark.parametrize('tool', ['vms', 'architecture', 'credentials'])
def test_no_lab_deployed(settings, fake, tool):
    with pytest.raises(GoadError, match='no lab deployed'):
        getattr(mcp_server, tool)(settings, fake)


def test_reset_no_lab_deployed(settings, fake):
    with pytest.raises(GoadError, match='no lab deployed'):
        mcp_server.reset(settings, fake, reset_fn=lambda *a: pytest.fail('reset called'))
