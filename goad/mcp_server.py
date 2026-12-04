"""goad mcp: serve the deployed lab to an agent over MCP (stdio).

Four tools: the lab VMs, its architecture, its credentials, and a reset to the current snapshot. The reset
target is always state.current, the snapshot the user took before handing the lab over; the agent cannot
pick another one.
"""
import threading
from dataclasses import asdict
from typing import Any, Callable, Dict, Optional

from goad import GoadError
from goad.lab import lifecycle, snapshots
from goad.lab.context import open_lab
from goad.state import load_state

# Sync tools run in worker threads, and a client that times out and retries would start a second reset on
# the same VMs while the first still runs.
_resetting = threading.Lock()


def vms(settings, runner) -> Dict[str, Any]:
    lab = open_lab(settings, runner, need_definition=False)
    return {'lab': lab.state.lab, 'snapshot': lab.state.current,
            'vms': [asdict(row) for row in lifecycle.status(lab)]}


def architecture(settings, runner) -> Dict[str, Any]:
    lab = open_lab(settings, runner)
    forests, standalone = lifecycle.layout(lab.definition, lab.state.ip_range)
    return {'lab': lab.state.lab, 'ip_range': lab.state.ip_range,
            'forests': [asdict(f) for f in forests], 'standalone': [asdict(h) for h in standalone]}


def credentials(settings, runner, creds_fn: Callable = lifecycle.creds) -> Dict[str, Any]:
    return {'credentials': [asdict(row) for row in creds_fn(open_lab(settings, runner))]}


def reset(settings, runner, reset_fn: Optional[Callable] = None) -> Dict[str, Any]:
    if not _resetting.acquire(blocking=False):
        raise GoadError('a reset is already running: wait for it')
    try:
        return _reset(settings, runner, reset_fn or snapshots.reset)
    finally:
        _resetting.release()


def _reset(settings, runner, reset_fn: Callable) -> Dict[str, Any]:
    from goad.host.awake import keep_host_awake
    state = load_state(settings)
    if state is None:
        raise GoadError('no lab deployed: run goad lab deploy <lab>')
    name = state.current
    if not name:
        raise GoadError('no current snapshot: take one with goad snapshot take')
    record = state.snapshot(name)
    if record is None:
        raise GoadError(f'unknown snapshot {name}')
    lab = open_lab(settings, runner, lab_yml=record.lab_yml)
    with keep_host_awake():
        seconds = reset_fn(lab, name)
    return {'snapshot': name, 'seconds': int(seconds)}


DESCRIPTIONS = {
    'lab_vms': 'List the lab VMs: host, hostname, IP, template, power state, and the current snapshot.',
    'lab_architecture': "Show the lab layout: forests, trusts, domains, and each host's IP, role, OS, features, "
                        'services and enabled scenarios.',
    'lab_creds': 'List lab accounts and passwords: domain admins, users, local admins (LAPS read live), scenario '
                 'and extension accounts.',
    'lab_reset': 'Reset every lab VM to the current snapshot (the one the user took before handing over the lab) '
                 'and wait until the lab is ready. Undoes all changes made inside the VMs. Takes minutes.',
}


def build_server(settings_factory: Optional[Callable] = None, runner_factory: Optional[Callable] = None):
    """The MCP server. Each call loads settings and opens the lab fresh, so changes between calls are seen."""
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    from goad import __version__
    from goad.host.runner import Runner
    from goad.settings import load_settings
    settings_factory = settings_factory or load_settings
    runner_factory = runner_factory or Runner
    server = MCPServer('goad', version=__version__,
                       instructions='The GOAD Active Directory lab on VMware Workstation. Read the lab with '
                                    'lab_vms, lab_architecture and lab_creds; after a test run, call lab_reset '
                                    'to put the lab back as it was handed over.')
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    resetting = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)

    def add(name: str, fn: Callable, annotations) -> None:
        def tool() -> dict[str, Any]:
            try:
                return fn(settings_factory(), runner_factory())
            except GoadError as e:
                raise ToolError(str(e)) from e
            except Exception as e:   # the SDK would hide the message: the agent must see what went wrong
                raise ToolError(f'{type(e).__name__}: {e}') from e
        server.add_tool(tool, name=name, description=DESCRIPTIONS[name], annotations=annotations,
                        structured_output=True)

    add('lab_vms', vms, read_only)
    add('lab_architecture', architecture, read_only)
    add('lab_creds', credentials, read_only)
    add('lab_reset', reset, resetting)
    return server


def serve() -> int:
    """Serve over stdio until the client closes. The SDK points fd 1 at stderr meanwhile, so GOAD's prints
    never reach the protocol stream."""
    build_server().run('stdio')
    return 0
