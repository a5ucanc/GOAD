"""Provision: check the working lab.yml against the deployed hosts, then run ansible-playbook."""
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from goad import GoadError
from goad.host.paths import ansible_bin
from goad.host.runner import Runner
from goad.lab.definition import REPO, LabDef
from goad.lab.inventory import write_inventory
from goad.settings import Settings
from goad.state import LabState, log_dir

PLAYBOOK = REPO / 'ansible' / 'site.yml'
CALLBACKS = REPO / 'ansible' / 'callback_plugins'
ANSIBLE_ENV = {'ANSIBLE_CALLBACKS_ENABLED': 'ansible.posix.profile_roles', 'ANSIBLE_HOST_KEY_CHECKING': 'False',
               'ANSIBLE_DISPLAY_SKIPPED_HOSTS': 'False', 'ANSIBLE_RETRY_FILES_ENABLED': 'False'}
_TAIL = 'destroy and redeploy to change hosts'


def _tail(state: LabState) -> str:
    pending = state.pending_extension
    if pending:   # a half added or half removed extension, not a hand edit: finishing it restores the match
        return (f'extension {pending} is half added or half removed: '
                f'run goad extension add {pending} or goad extension remove {pending}')
    return _TAIL


def check_compatible(lab: LabDef, state: LabState) -> None:
    tail = _tail(state)
    for name in state.hosts:
        if name not in lab.hosts:
            raise GoadError(f'host {name} was removed from lab.yml: {tail}')
    for name, h in lab.hosts.items():
        deployed = state.hosts.get(name)
        if deployed is None:
            raise GoadError(f'host {name} was added to lab.yml: {tail}')
        if h.hostname != deployed.hostname:
            raise GoadError(f'host {name}: hostname changed from {deployed.hostname} to {h.hostname}: {tail}')
        ip = lab.ip(name, state.ip_range)
        if ip != deployed.ip:
            raise GoadError(f'host {name}: ip changed from {deployed.ip} to {ip}: {tail}')
        deployed_os = deployed.template.rsplit('-v', 1)[0]
        if h.os != deployed_os:
            raise GoadError(f'host {name}: os changed from {deployed_os} to {h.os}: {tail}')


def show_progress() -> bool:
    """The live view needs a terminal; GOAD_VERBOSE=1 (goad --verbose) asks for the raw Ansible output."""
    return sys.stdout.isatty() and os.environ.get('GOAD_VERBOSE') != '1'


def _run(runner: Runner, argv: List[str], log: Path, title: str, progress: bool) -> int:
    if not progress:
        return runner.stream(argv, log, env=ANSIBLE_ENV)
    from goad.lab.progress import ProgressView
    env = {**ANSIBLE_ENV, 'ANSIBLE_CALLBACKS_ENABLED': ANSIBLE_ENV['ANSIBLE_CALLBACKS_ENABLED'] + ',goad_events',
           'ANSIBLE_CALLBACK_PLUGINS': str(CALLBACKS)}
    with ProgressView(title) as view:
        code = runner.stream(argv, log, env=env, sink=view.handle)
    view.report_failures()
    return code


def provision(settings: Settings, runner: Runner, lab: LabDef, state: LabState,
              tags: Optional[List[str]] = None, playbook: Path = PLAYBOOK, progress: Optional[bool] = None) -> bool:
    if not playbook.exists():
        return False
    check_compatible(lab, state)
    inventory = write_inventory(settings, lab, state.ip_range)
    argv = [ansible_bin('ansible-playbook'), '-i', str(inventory), '-f', str(len(lab.hosts)), str(playbook)]
    if tags:
        argv += ['--tags', ','.join(tags)]
    log = log_dir(settings) / f'provision-{datetime.now().strftime("%Y%m%d-%H%M%S")}.log'
    title = f'provision --tags {",".join(tags)}' if tags else 'provision'
    code = _run(runner, argv, log, title, show_progress() if progress is None else progress)
    if code != 0:
        raise GoadError(f'ansible-playbook failed (exit {code}): see {log}')
    return True
