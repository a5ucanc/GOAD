"""goad mcp: serve the deployed lab to an agent over MCP (stdio).

Four tools: the lab VMs, its architecture, its credentials, and a reset to the current snapshot. The reset
target is always state.current, the snapshot the user took before handing the lab over; the agent cannot
pick another one.
"""
from dataclasses import asdict
from typing import Any, Callable, Dict

from goad import GoadError
from goad.lab import lifecycle, snapshots
from goad.lab.context import open_lab
from goad.state import load_state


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


def reset(settings, runner, reset_fn: Callable = snapshots.reset) -> Dict[str, Any]:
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
