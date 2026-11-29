import pytest

from goad import GoadError
from goad.cli import NeedsConfirmation
from goad.host.runner import Result
from goad.lab import lifecycle as lifecycle_module
from goad.lab.lifecycle import Credential, Machine, creds, destroy, layout, status, vm_console, vm_start, vm_stop
from goad.state import HostState, LabState, load_state, save_state


@pytest.fixture(autouse=True)
def local_paths(monkeypatch, tmp_path):
    """Map C:\\ paths under tmp_path so no test touches the real /mnt/c."""
    def local(path):
        text = str(path)
        if len(text) > 2 and text[1] == ':':
            return tmp_path / 'wsl' / text[3:].replace('\\', '/')
        return tmp_path / 'wsl' / text.lstrip('/')
    monkeypatch.setattr(lifecycle_module, 'to_wsl', local)
    return local


@pytest.fixture(autouse=True)
def library(monkeypatch):
    """Records each VMware library folder removal instead of editing inventory.vmls."""
    removed = []
    monkeypatch.setattr(lifecycle_module, 'remove_lab_folder', lambda runner, lab, vmxs: removed.append((lab, list(vmxs))))
    return removed


def test_status_power(lab, fake):
    fake.respond(lambda a: a[3] == 'list', Result(0, f'Total running VMs: 1\n{lab.vms()["dc01"]}\n', ''))
    rows = {r.host: r for r in status(lab)}
    assert rows['dc01'].power == 'running' and rows['srv02'].power == 'off'
    assert rows['srv02'].ip == '192.168.56.22'


def test_destroy_half_deployed(settings, fake, library):
    save_state(settings, LabState(lab='2domains', ip_range='192.168.56', step='check',
                                  hosts={'dc01': HostState(r'C:\goad\lab\dc01\dc01.vmx', 'win2025-v1', 'dc01', '192.168.56.10')}))
    fake.respond(lambda a: a[3] == 'deleteVM', Result(1, 'Error: The file does not exist', ''))
    destroy(settings, fake, yes=True)
    assert any(a[3] == 'deleteVM' for a in fake.calls)
    assert load_state(settings) is None
    assert library == [('2domains', [r'C:\goad\lab\dc01\dc01.vmx'])]


def test_destroy_empty_hosts(settings, fake):
    save_state(settings, LabState(lab='2domains', ip_range='192.168.56', step='check'))
    destroy(settings, fake, yes=True)
    assert load_state(settings) is None


def test_destroy_rmtree_failure_keeps_state(settings, fake, deployed, local_paths, monkeypatch):
    folders = [local_paths(rf'C:\goad\lab\{h}') for h in ('dc01', 'dc02')]
    for folder in folders:
        folder.mkdir(parents=True)
    tried = []

    def rmtree(path):
        tried.append(path)
        if path == folders[0]:
            raise PermissionError('locked')

    monkeypatch.setattr(lifecycle_module.shutil, 'rmtree', rmtree)
    with pytest.raises(GoadError, match='close VMware and retry') as err:
        destroy(settings, fake, yes=True)
    assert str(folders[0]) in str(err.value)
    assert folders[1] in tried
    assert load_state(settings) is not None


def test_destroy_removes_folders(settings, fake, deployed, local_paths):
    folder = local_paths(r'C:\goad\lab\dc01')
    folder.mkdir(parents=True)
    (folder / 'dc01.vmx').write_text('x')
    destroy(settings, fake, yes=True)
    assert not folder.exists()
    assert load_state(settings) is None


def test_destroy_no_lab(settings, fake):
    with pytest.raises(GoadError, match='no lab deployed'):
        destroy(settings, fake, yes=True)


def test_destroy_non_tty_needs_yes(settings, fake, deployed, monkeypatch):
    monkeypatch.setattr('sys.stdin.isatty', lambda: False)
    with pytest.raises(NeedsConfirmation):
        destroy(settings, fake, yes=False)
    assert load_state(settings) is not None


def test_creds(lab):
    rows = creds(lab)
    accounts = {c.account: c.scope for c in rows}
    assert accounts['NORTH\\Administrator'] == 'domain north.sevenkingdoms.local'
    assert accounts['.\\Administrator'].startswith('local')
    assert [c.account for c in rows].count('.\\Administrator') == 3
    assert {c.password for c in rows} == {'Aa1234567890!'}


def test_creds_lists_domain_users(lab_2forests):
    rows = creds(lab_2forests, laps=lambda *a: 'x')
    assert Credential('NORTH\\arya.stark', 'Aa1234567890!', 'user north.sevenkingdoms.local') in rows
    assert Credential('ESSOS\\drogon', 'Aa1234567890!', 'user essos.local') in rows
    users = [r for r in rows if r.scope.startswith('user ')]
    assert len(users) == sum(len(d.users) for d in lab_2forests.definition.domains.values())


def test_creds_user_password_override(lab_2forests):
    from dataclasses import replace
    north = lab_2forests.definition.domains['north.sevenkingdoms.local']
    north.users['hodor'] = replace(north.users['hodor'], password='Hodor!1')
    rows = creds(lab_2forests, laps=lambda *a: 'x')
    assert Credential('NORTH\\hodor', 'Hodor!1', 'user north.sevenkingdoms.local') in rows


def test_creds_skips_scenario_rows_when_catalogue_fails(lab, monkeypatch):
    from goad.state import working_lab_path
    path = working_lab_path(lab.settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('name: x\n')

    def boom(text):
        raise GoadError('unknown scenario gone')
    monkeypatch.setattr(lifecycle_module, 'scenario_accounts', boom)
    assert [c.account for c in creds(lab)].count('.\\Administrator') == 3


def test_creds_laps_row(lab_2forests):
    rows = creds(lab_2forests, laps=lambda ip, pw, host: f'{ip}/{host}')
    row = next(r for r in rows if r.scope == 'local srv03 (LAPS)')
    assert row.password == '192.168.56.12/srv03'
    assert next(r for r in rows if r.scope == 'local srv02').password == 'Aa1234567890!'


def test_creds_laps_unavailable(lab_2forests):
    def fail(*_):
        raise GoadError('no LAPS password for srv03')
    row = next(r for r in creds(lab_2forests, laps=fail) if r.scope.endswith('(LAPS)'))
    assert row.password == 'unavailable: no LAPS password for srv03'


def test_console_spawns_vmware(lab, fake):
    vm_console(lab, 'dc01')
    assert fake.calls[-1][0].endswith('vmware.exe') and fake.calls[-1][1] == lab.vms()['dc01']


def test_vm_start_off(lab, fake):
    fake.respond(lambda a: a[3] == 'list', Result(0, 'Total running VMs: 0\n', ''))
    vm_start(lab, 'dc01')
    assert any(a[3] == 'start' for a in fake.calls)


def test_vm_start_running_is_noop(lab, fake):
    fake.respond(lambda a: a[3] == 'list', Result(0, f'Total running VMs: 1\n{lab.vms()["dc01"]}\n', ''))
    vm_start(lab, 'dc01')
    assert not any(a[3] == 'start' for a in fake.calls)


def test_vm_stop_running(lab, fake):
    fake.respond(lambda a: a[3] == 'list', Result(0, f'Total running VMs: 1\n{lab.vms()["dc01"]}\n', ''))
    vm_stop(lab, 'dc01')
    stops = [a for a in fake.calls if a[3] == 'stop']
    assert len(stops) == 1 and 'hard' not in stops[0]


def test_vm_stop_hard(lab, fake):
    fake.respond(lambda a: a[3] == 'list', Result(0, f'Total running VMs: 1\n{lab.vms()["dc01"]}\n', ''))
    vm_stop(lab, 'dc01', hard=True)
    assert [a for a in fake.calls if a[3] == 'stop'][0][-1] == 'hard'


def test_vm_stop_off_is_noop(lab, fake):
    fake.respond(lambda a: a[3] == 'list', Result(0, 'Total running VMs: 0\n', ''))
    vm_stop(lab, 'dc01')
    assert not any(a[3] == 'stop' for a in fake.calls)


def test_unknown_vm(lab):
    with pytest.raises(GoadError, match='no VM named dc09'):
        vm_start(lab, 'dc09')


def test_endpoints_and_creds_use_state_when_definition_lacks_a_host(lab):
    import yaml

    from goad.lab.definition import parse_lab
    from goad.state import working_lab_path
    data = yaml.safe_load(working_lab_path(lab.settings).read_text())
    data['hosts'].pop('srv02')
    lab.definition = parse_lab(yaml.safe_dump(data), 'edited')
    assert lab.endpoints()['srv02'] == ('192.168.56.22', 5985)
    assert [c.scope for c in creds(lab)].count('local srv02') == 1


def test_endpoints_without_definition(lab):
    lab.definition = None
    assert lab.endpoints() == {'dc01': ('192.168.56.10', 5985), 'dc02': ('192.168.56.11', 5985),
                               'srv02': ('192.168.56.22', 5985)}


def test_creds_lists_extension_credentials(lab, monkeypatch, tmp_path):
    from goad.lab import extensions
    from goad.state import working_lab_path
    directory = tmp_path / 'extensions'
    directory.mkdir()
    (directory / 'elk.yml').write_text(
        'description: elk\nlabs:\n  2domains: {}\ncredentials:\n'
        '  - {account: elastic, password: "Aa1234567890!", scope: "elk (http://{range}.50:5601)"}\n')
    monkeypatch.setattr(extensions, 'EXTENSION_DIR', directory)
    path = working_lab_path(lab.settings)
    path.write_text(path.read_text() + 'extensions: [elk]\n')
    rows = [(c.account, c.password, c.scope) for c in creds(lab)]
    assert ('elastic', 'Aa1234567890!', 'elk (http://192.168.56.50:5601)') in rows


def test_layout_groups_hosts_by_forest_and_domain(lab_2forests):
    forests, standalone = layout(lab_2forests.definition, '192.168.56')
    assert [(f.name, f.trust) for f in forests] == [('sevenkingdoms.local', 'essos.local'),
                                                     ('essos.local', 'sevenkingdoms.local')]
    seven = forests[0]
    assert [(d.name, d.netbios) for d in seven.domains] == [('sevenkingdoms.local', 'SEVENKINGDOMS'),
                                                            ('north.sevenkingdoms.local', 'NORTH')]
    north = seven.domains[1]
    assert north.hosts == [Machine('dc02', 'dc02', '192.168.56.11', 'dc', 'win2025'),
                           Machine('srv02', 'srv02', '192.168.56.22', 'server', 'win2022')]
    assert [h.host for h in forests[1].domains[0].hosts] == ['dc03', 'srv03']
    assert standalone == []


def test_layout_lists_features_services_and_scenarios(lab_2forests):
    from goad.lab.definition import parse_lab, shipped_lab
    text = shipped_lab('2forests').read_text() + (
        'extensions: [mssql]\n'
        'scenarios:\n- {name: mssql-sysadmin, target: srv02}\n- {name: kerberoast, target: dc02}\n')
    forests, _ = layout(parse_lab(text, 'lab.yml'), '192.168.56')
    hosts = {h.host: h for f in forests for d in f.domains for h in d.hosts}
    assert (hosts['dc01'].features, hosts['dc01'].services, hosts['dc01'].scenarios) == (['ca'], [], [])
    assert hosts['srv03'].features == ['ca', 'laps'] and hosts['srv03'].services == ['mssql']
    assert (hosts['srv02'].services, hosts['srv02'].scenarios) == (['mssql'], ['mssql-sysadmin'])
    assert (hosts['dc02'].features, hosts['dc02'].services, hosts['dc02'].scenarios) == ([], [], ['kerberoast'])


def test_layout_lists_unjoined_hosts_apart(lab):
    from dataclasses import replace
    definition = lab.definition
    definition.hosts['kali'] = replace(definition.hosts['srv02'], name='kali', hostname='kali', os='kali',
                                       role='linux', domain=None, octet=99)
    forests, standalone = layout(definition, '10.0.0')
    assert standalone == [Machine('kali', 'kali', '10.0.0.99', 'linux', 'kali')]
    assert 'kali' not in [h.host for f in forests for d in f.domains for h in d.hosts]
