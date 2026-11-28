"""Lab status, destroy, credentials and single-VM control."""
import shutil
from dataclasses import dataclass
from typing import Callable, Dict, List

from goad import GoadError
from goad.host.paths import to_wsl
from goad.lab.context import Lab, vm_folder
from goad.lab.power import start_all, stop_all
from goad.lab.remote import laps_password
from goad.lab.scenario_ops import scenario_accounts
from goad.settings import Settings
from goad.state import delete_state, load_state, working_lab_path
from goad.vmware.parallel import run_parallel
from goad.vmware.vmrun import Vmrun, VmrunError, norm_vmx


@dataclass
class HostStatus:
    host: str
    hostname: str
    ip: str
    template: str
    power: str


@dataclass
class Credential:
    account: str
    password: str
    scope: str


def status(lab: Lab) -> List[HostStatus]:
    up = set(lab.vmrun.running())
    return [HostStatus(name, host.hostname, host.ip, host.template,
                       'running' if norm_vmx(host.vmx) in up else 'off')
            for name, host in lab.state.hosts.items()]


def destroy(settings: Settings, runner, yes: bool) -> None:
    from goad.cli import confirm
    state = load_state(settings)
    if state is None:
        raise GoadError('no lab deployed')
    if not confirm(f'Destroy lab {state.lab} and delete its VMs?', yes):
        raise GoadError('cancelled')
    delete_vms(settings, Vmrun(runner, settings), {name: host.vmx for name, host in state.hosts.items()})
    delete_state(settings)


def delete_vms(settings: Settings, vmrun: Vmrun, vms: Dict[str, str]) -> None:
    """Hard-stop and delete the VMs, then remove their folders."""
    try:
        stop_all(vmrun, vms, hard=True)
    except GoadError:
        pass

    def delete(name: str, vmx: str) -> None:
        try:
            vmrun.delete_vm(vmx)
        except VmrunError:
            pass

    run_parallel(vms, delete, 'delete')
    failed = []
    for name in vms:
        folder = to_wsl(vm_folder(settings, name))
        if folder.exists():
            try:
                shutil.rmtree(folder)
            except OSError as exc:
                failed.append(f'{folder} ({exc})')
    if failed:
        raise GoadError(f'cannot remove {"; ".join(failed)}: close VMware and retry')


def creds(lab: Lab, laps: Callable[[str, str, str], str] = laps_password) -> List[Credential]:
    password = lab.definition.password
    rows = [Credential(f'{d.netbios}\\Administrator', password, f'domain {d.name}')
            for d in lab.definition.domains.values()]
    # The definition is expanded, so it holds scenario users too: those get a scenario row below instead.
    users = [Credential(f'{d.netbios}\\{u.name}', u.password or password, f'user {d.name}')
             for d in lab.definition.domains.values() for u in d.users.values()]
    extra = []
    for name in lab.state.hosts:
        if lab.family(name) == 'windows':
            host = lab.definition.hosts.get(name)
            if host is not None and host.laps and host.domain in lab.definition.domains:
                dc = lab.definition.domains[host.domain].dc
                hostname = lab.state.hosts[name].hostname
                try:
                    value = laps(lab.state.hosts[dc].ip, password, hostname)
                except Exception as exc:
                    value = f'unavailable: {exc}'
                rows.append(Credential('.\\Administrator', value, f'local {name} (LAPS)'))
            else:
                rows.append(Credential('.\\Administrator', password, f'local {name}'))
        else:
            rows.append(Credential('goad', password, f'ssh {name}'))
    path = working_lab_path(lab.settings)
    if path.is_file():
        try:
            extra.extend(Credential(*row) for row in scenario_accounts(path.read_text()))
        except GoadError:
            pass  # a scenario in lab.yml may have left the catalogue: show the rest of the credentials
        try:
            extra.extend(_extension_credentials(path.read_text(), lab.state.ip_range))
        except GoadError:
            pass  # an extension in lab.yml may have left the catalogue: show the rest of the credentials
    listed = {c.account for c in extra}
    rows.extend(u for u in users if u.account not in listed)
    return rows + extra


def _extension_credentials(text: str, ip_range: str) -> List[Credential]:
    import yaml

    from goad.lab import extensions
    raw = yaml.safe_load(text)
    names = extensions.entries(raw) if isinstance(raw, dict) else []
    if not names:
        return []
    catalogue = extensions.load_catalogue()
    missing = [n for n in names if n not in catalogue]
    if missing:
        raise GoadError(f'unknown extension {", ".join(missing)}')
    return [Credential(account, password, scope.replace('{range}', ip_range))
            for n in names for account, password, scope in catalogue[n].credentials]


def _vmx(lab: Lab, host: str) -> str:
    vms = lab.vms()
    if host not in vms:
        raise GoadError(f'no VM named {host}: see goad lab status')
    return vms[host]


def vm_start(lab: Lab, host: str) -> None:
    start_all(lab.vmrun, {host: _vmx(lab, host)})


def vm_stop(lab: Lab, host: str, hard: bool = False) -> None:
    stop_all(lab.vmrun, {host: _vmx(lab, host)}, hard=hard)


def vm_console(lab: Lab, host: str) -> None:
    vmx = _vmx(lab, host)
    lab.runner.spawn([str(to_wsl(lab.settings.vmware_dir) / 'vmware.exe'), vmx])
