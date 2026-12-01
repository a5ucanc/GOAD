from goad.shell.values import values


def test_vm_names(settings, deployed):
    assert ('dc01', deployed.hosts['dc01'].hostname) in values(settings, ('vm', 'start'), 'vm', [])


def test_snapshots(settings, deployed):
    assert [v for v, _ in values(settings, ('lab', 'reset'), 'snapshot', [])] == ['base']
    assert [v for v, _ in values(settings, ('snapshot', 'delete'), 'name', [])] == ['base']


def test_scenario_names(settings, deployed):
    names = [v for v, _ in values(settings, ('scenario', 'enable'), 'name', [])]
    assert 'esc1' in names and 'kerberoast' in names


def test_scenario_groups(settings, deployed):
    got = dict(values(settings, ('scenario', 'enable'), 'group', []))
    assert 'adcs' in got and got['adcs'].endswith('scenarios')


def test_scenario_target_follows_name(settings, deployed):
    got = [v for v, _ in values(settings, ('scenario', 'enable'), 'target', ['esc1', '--target'])]
    assert got and set(got) <= set(deployed.hosts)


def test_disable_offers_enabled_only(settings, deployed):
    from goad.state import working_lab_path
    p = working_lab_path(settings)
    p.write_text(p.read_text() + '\nscenarios:\n- name: kerberoast\n  target: dc01\n')
    assert values(settings, ('scenario', 'disable'), 'name', []) == [('kerberoast', 'dc01')]
    assert values(settings, ('scenario', 'disable'), 'target', ['kerberoast']) == [('dc01', '')]
    assert values(settings, ('scenario', 'disable'), 'group', []) == [('kerberos', '1 enabled')]


def test_extension_add_and_remove(settings, deployed):
    add = [v for v, _ in values(settings, ('extension', 'add'), 'name', [])]
    assert 'mssql' in add
    assert values(settings, ('extension', 'remove'), 'name', []) == []


def test_template_names(settings, tmp_path, monkeypatch):
    from goad.templates.store import Template, TemplateStore
    root = tmp_path / 'templates'
    (root / 'win2022-v3').mkdir(parents=True)
    Template('win2022-v3', 'win2022', 3, 'x.vmx', 'now', 'sha').write(root / 'win2022-v3')
    monkeypatch.setattr('goad.shell.values.TemplateStore',
                        lambda s, vmrun: TemplateStore(s, vmrun, root=root))
    assert values(settings, ('template', 'delete'), 'name', []) == [('win2022-v3', 'win2022')]


def test_no_lab_means_no_values(settings):
    assert values(settings, ('vm', 'start'), 'vm', []) == []
    assert values(settings, ('scenario', 'enable'), 'target', ['esc1']) == []


def test_broken_files_mean_no_values(settings, deployed):
    from goad.state import state_path, working_lab_path
    working_lab_path(settings).write_text('scenarios: [unclosed')
    assert values(settings, ('scenario', 'disable'), 'name', []) == []
    state_path(settings).write_text('{not json')
    assert values(settings, ('vm', 'stop'), 'vm', []) == []


def test_unknown_argument(settings, deployed):
    assert values(settings, ('lab', 'deploy'), 'lab', []) == []
