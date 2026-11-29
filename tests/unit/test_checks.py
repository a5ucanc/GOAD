import json
from collections import namedtuple

from goad.cli import Context, main
from goad.host.checks import Check, run_checks
from goad.host.runner import FakeRunner, Result

IPCONFIG = '''Windows IP Configuration\r
\r
Ethernet adapter VMware Network Adapter VMnet2:\r
\r
   Connection-specific DNS Suffix  . : \r
   IPv4 Address. . . . . . . . . . . : {ip}\r
   Subnet Mask . . . . . . . . . . . : 255.255.255.0\r
\r
Ethernet adapter VMware Network Adapter VMnet8:\r
\r
   IPv4 Address. . . . . . . . . . . : 192.168.77.1\r
'''
Usage = namedtuple('Usage', 'total used free')
GB = 1024 ** 3


def _checks(fake, settings, ip='192.168.56.1', packer='Packer v1.16.2', free=500 * GB, need_packer=True,
            need_ansible=False):
    fake.respond(lambda a: a[0].endswith('ipconfig.exe'), Result(0, IPCONFIG.format(ip=ip), ''))
    fake.respond(lambda a: a[-1] == 'version', Result(0, packer + '\n', ''))
    return {c.name: c for c in run_checks(fake, settings, need_packer, need_ansible=need_ansible,
                                           exists=lambda p: True, disk_usage=lambda p: Usage(0, 0, free),
                                           packer_path=lambda s: '/w/packer.exe')}


def test_vmnet_found(fake, settings):
    assert _checks(fake, settings)['vmnet'].ok


def test_vmnet_missing_gives_fix_hint(fake, settings):
    settings.vmnet = 'VMnet5'
    check = _checks(fake, settings)['vmnet']
    assert not check.ok and 'Virtual Network Editor' in check.detail and 'VMnet5' in check.detail


def test_vmnet_wrong_subnet_fails(fake, settings):
    assert not _checks(fake, settings, ip='192.168.57.1')['vmnet'].ok


def test_packer_too_old(fake, settings):
    assert not _checks(fake, settings, packer='Packer v1.9.4')['packer'].ok


def test_packer_ok_and_skipped(fake, settings):
    assert _checks(fake, settings)['packer'].ok
    assert 'packer' not in _checks(fake, settings, need_packer=False)


def test_disk_too_small(fake, settings):
    assert not _checks(fake, settings, free=50 * GB)['disk'].ok


def _ca_check(fake, settings, files):
    settings.ca_certs_dir = r'C:\certs'
    results = run_checks(fake, settings, False, exists=lambda p: True, disk_usage=lambda p: Usage(0, 0, 500 * GB),
                         packer_path=lambda s: None, cert_files=lambda d: files)
    return {c.name: c for c in results}['ca_certs']


def test_ca_certs_skipped_when_unset(fake, settings):
    assert 'ca_certs' not in _checks(fake, settings)


def test_ca_certs_empty_folder_fails(fake, settings):
    assert not _ca_check(fake, settings, []).ok


def test_ca_certs_found(fake, settings):
    assert _ca_check(fake, settings, ['cato.cer']).ok


def test_check_command_exit_code(monkeypatch):
    from goad.host.checks import Check
    monkeypatch.setattr('goad.cli.make_context', lambda: Context(settings=None, runner=None))
    monkeypatch.setattr('goad.host.checks.wsl_checks', lambda *a, **k: [])
    monkeypatch.setattr('goad.host.checks.run_checks', lambda *a, **k: [Check('vmrun', True, 'ok')])
    assert main(['check']) == 0
    monkeypatch.setattr('goad.host.checks.run_checks', lambda *a, **k: [Check('vmnet', False, 'missing')])
    assert main(['check']) == 1


GALAXY = json.dumps({'/x': {'ansible.windows': {'version': '2.5.0'}, 'microsoft.ad': {'version': '1.7.1'},
                            'ansible.posix': {'version': '1.6.2'}}})


def test_ansible_checks_pass(fake, settings):
    fake.respond(lambda a: a[-1] == '--version', Result(0, 'ansible-playbook [core 2.17.4]\n', ''))
    fake.respond(lambda a: 'collection' in a, Result(0, GALAXY, ''))
    checks = _checks(fake, settings, need_packer=False, need_ansible=True)
    assert checks['ansible'].ok and checks['collections'].ok


def test_ansible_too_old(fake, settings):
    fake.respond(lambda a: a[-1] == '--version', Result(0, 'ansible-playbook [core 2.14.1]\n', ''))
    checks = _checks(fake, settings, need_packer=False, need_ansible=True)
    assert not checks['ansible'].ok and 'need ansible-core >= 2.16' in checks['ansible'].detail
    assert 'collections' not in checks


def test_ansible_not_found(fake, settings):
    fake.respond(lambda a: a[-1] == '--version', Result(127, '', 'not found'))
    checks = _checks(fake, settings, need_packer=False, need_ansible=True)
    assert not checks['ansible'].ok and 'pip install -e .' in checks['ansible'].detail


def test_missing_collection_named(fake, settings):
    fake.respond(lambda a: a[-1] == '--version', Result(0, 'ansible-playbook [core 2.17.4]\n', ''))
    fake.respond(lambda a: 'collection' in a, Result(0, json.dumps({'/x': {'ansible.windows': {}}}), ''))
    checks = _checks(fake, settings, need_packer=False, need_ansible=True)
    assert 'ansible.posix, microsoft.ad' in checks['collections'].detail


def test_ansible_skipped_by_default(fake, settings):
    checks = _checks(fake, settings, need_packer=False)
    assert 'ansible' not in checks and 'collections' not in checks


def test_7zip_only_reported_when_asked(fake, settings):
    assert '7zip' not in _checks(fake, settings, need_packer=False)
    found = run_checks(fake, settings, False, need_7zip=True, exists=lambda p: True,
                       disk_usage=lambda p: Usage(0, 0, 500 * GB), sevenzip_path=lambda: '/w/7z.exe')
    assert [c for c in found if c.name == '7zip'] == [Check('7zip', True, '/w/7z.exe')]
    missing = run_checks(fake, settings, False, need_7zip=True, exists=lambda p: True,
                         disk_usage=lambda p: Usage(0, 0, 500 * GB), sevenzip_path=lambda: None)
    assert [c for c in missing if c.name == '7zip'] == [Check('7zip', False, '7-Zip not found: winget install 7zip.7zip')]


def _wsl(fake, version=(3, 12), which=lambda name: '/usr/bin/' + name, wslinfo=None, wslconfig=None,
         probes=()):
    from goad.host.checks import wsl_checks
    if wslinfo is None:
        fake.respond(lambda a: a[0] == 'wslinfo', Result(127, '', 'not found'))
    else:
        fake.respond(lambda a: a[0] == 'wslinfo', Result(0, wslinfo + '\n', ''))
    return {c.name: c for c in wsl_checks(fake, version=version, which=which, wslconfig=lambda: wslconfig,
                                          tls_probes=lambda: list(probes))}


def test_python_too_old(fake):
    check = _wsl(fake, version=(3, 10))['python']
    assert not check.ok and '3.11' in check.detail


def test_python_ok(fake):
    assert _wsl(fake)['python'].ok


def test_sshpass_missing_hint(fake):
    check = _wsl(fake, which=lambda name: None)['sshpass']
    assert not check.ok and './goad.sh --setup' in check.detail


def test_wsl_network_from_wslinfo_mirrored(fake):
    check = _wsl(fake, wslinfo='mirrored')['wsl network']
    assert not check.ok and 'mirrored' in check.detail


def test_wsl_network_wslinfo_nat(fake):
    assert _wsl(fake, wslinfo='nat')['wsl network'].ok


def test_wsl_network_wslconfig_fallback(fake):
    assert not _wsl(fake, wslconfig='[wsl2]\nnetworkingMode=mirrored\n')['wsl network'].ok
    assert _wsl(FakeRunner(), wslconfig=None)['wsl network'].ok
    assert _wsl(FakeRunner(), wslconfig='[wsl2]\nmemory=8GB\n')['wsl network'].ok


def test_wsl_network_from_wslconfig_bom_crlf(fake):
    assert not _wsl(fake, wslconfig='﻿[wsl2]\r\nnetworkingmode=Mirrored\r\n')['wsl network'].ok


def test_https_intercepted_names_hosts(fake):
    from goad.host.tls import Probe
    check = _wsl(fake, probes=[Probe('pypi.org', 'ok', ''), Probe('github.com', 'intercepted', 'self-signed')])['https']
    assert not check.ok and 'github.com' in check.detail and 'pypi.org' not in check.detail


def test_https_all_hosts_unreachable_fails(fake):
    from goad.host.tls import Probe
    check = _wsl(fake, probes=[Probe('github.com', 'error', 'timed out')])['https']
    assert not check.ok and 'github.com' in check.detail and 'timed out' in check.detail


def test_https_ok(fake):
    from goad.host.tls import Probe
    assert _wsl(fake, probes=[Probe('pypi.org', 'ok', '')])['https'].ok


def test_check_command_includes_wsl_checks(monkeypatch):
    from goad.host.checks import Check
    monkeypatch.setattr('goad.cli.make_context', lambda: Context(settings=None, runner=None))
    monkeypatch.setattr('goad.host.checks.run_checks', lambda *a, **k: [Check('vmrun', True, 'ok')])
    monkeypatch.setattr('goad.host.checks.wsl_checks', lambda *a, **k: [Check('sshpass', False, 'missing')])
    assert main(['check']) == 1
    monkeypatch.setattr('goad.host.checks.wsl_checks', lambda *a, **k: [Check('sshpass', True, 'ok')])
    assert main(['check']) == 0


def test_https_one_host_unreachable_still_ok(fake):
    from goad.host.tls import Probe
    check = _wsl(fake, probes=[Probe('pypi.org', 'ok', ''), Probe('www.powershellgallery.com', 'error', 'timed out')])['https']
    assert check.ok and 'www.powershellgallery.com' in check.detail
