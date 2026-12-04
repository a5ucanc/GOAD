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


# ---- the MCP server ----

TOOLS = {'lab_vms', 'lab_architecture', 'lab_creds', 'lab_reset'}


def _call(server, *calls):
    """Run tool calls in order on one in-process client; returns their results."""
    import anyio
    from mcp import Client

    async def run():
        async with Client(server) as client:
            return [await client.call_tool(name, args) for name, args in calls]
    return anyio.run(run)


def _tools(server):
    import anyio
    from mcp import Client

    async def run():
        async with Client(server) as client:
            return (await client.list_tools()).tools
    return anyio.run(run)


def test_server_lists_four_tools(settings, fake):
    server = mcp_server.build_server(lambda: settings, lambda: fake)
    assert {t.name for t in _tools(server)} == TOOLS


def test_reset_tool_has_no_arguments_and_is_destructive(settings, fake):
    tool = next(t for t in _tools(mcp_server.build_server(lambda: settings, lambda: fake)) if t.name == 'lab_reset')
    assert not tool.input_schema.get('properties')
    assert tool.annotations.destructive_hint is True


def test_vms_tool_returns_structured_content(settings, fake, deployed):
    [result] = _call(mcp_server.build_server(lambda: settings, lambda: fake), ('lab_vms', {}))
    assert not result.is_error
    assert {v['host'] for v in result.structured_content['vms']} == set(deployed.hosts)


def test_goad_error_is_tool_error_and_server_lives(settings, fake):
    server = mcp_server.build_server(lambda: settings, lambda: fake)
    first, second = _call(server, ('lab_vms', {}), ('lab_reset', {}))
    assert first.is_error and 'no lab deployed' in first.content[0].text
    assert second.is_error and 'no lab deployed' in second.content[0].text


def test_reset_tool_resets_to_current(settings, fake, deployed, monkeypatch):
    calls = []
    monkeypatch.setattr('goad.lab.snapshots.reset', lambda lab, name: calls.append(name) or 3.0)
    [result] = _call(mcp_server.build_server(lambda: settings, lambda: fake), ('lab_reset', {}))
    assert calls == ['base'] and result.structured_content == {'snapshot': 'base', 'seconds': 3}


def test_stdout_carries_only_protocol(tmp_path):
    """A tool that prints through Rich, served over a real stdio subprocess: the client still parses every reply."""
    import os
    import sys

    import anyio
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    script = tmp_path / 'noisy_server.py'
    script.write_text(
        'from rich.console import Console\n'
        'from goad import mcp_server\n'
        'server = mcp_server.build_server(lambda: None, lambda: None)\n'
        '@server.tool()\n'
        'def noisy() -> dict:\n'
        '    Console().print("rich noise on stdout")\n'
        '    print("plain noise on stdout")\n'
        '    return {"ok": True}\n'
        'server.run("stdio")\n')
    params = StdioServerParameters(command=sys.executable, args=[str(script)],
                                   env={**os.environ, 'HOME': str(tmp_path)})

    async def run():
        async with Client(params) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            return names, await client.call_tool('noisy', {})
    names, result = anyio.run(run)
    assert TOOLS | {'noisy'} == names
    assert not result.is_error and '"ok": true' in result.content[0].text


def test_second_reset_while_one_runs_is_refused(settings, fake, deployed, monkeypatch):
    import threading
    started, release = threading.Event(), threading.Event()
    calls = []

    def slow(lab, name):
        calls.append(name)
        started.set()
        release.wait(5)
        return 1.0
    monkeypatch.setattr('goad.lab.snapshots.reset', slow)
    first = threading.Thread(target=mcp_server.reset, args=(settings, fake))
    first.start()
    assert started.wait(5)
    try:
        with pytest.raises(GoadError, match='a reset is already running: wait for it'):
            mcp_server.reset(settings, fake)
    finally:
        release.set()
        first.join(5)
    assert calls == ['base']
    mcp_server.reset(settings, fake)   # the lock is released afterwards
    assert calls == ['base', 'base']


def test_unexpected_error_reaches_agent_with_its_message(settings, fake, deployed, monkeypatch):
    def boom(lab, name):
        raise FileNotFoundError('lab.yml is gone')
    monkeypatch.setattr('goad.lab.snapshots.reset', boom)
    [result] = _call(mcp_server.build_server(lambda: settings, lambda: fake), ('lab_reset', {}))
    assert result.is_error and 'FileNotFoundError: lab.yml is gone' in result.content[0].text
