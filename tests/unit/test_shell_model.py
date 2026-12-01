from goad.cli import build_parser
from goad.shell.model import build_model, lab_actions, resolve_alias


def test_every_command_path_present():
    root = build_model(build_parser())
    assert set(root.children) == {'check', 'template', 'lab', 'snapshot', 'scenario', 'extension', 'vm'}
    node, used = root.find(['scenario', 'enable', 'esc1'])
    assert used == 2 and [p.dest for p in node.positionals] == ['name']
    assert [o.flags for o in node.options] == [('--target',), ('--group',), ('--all',)]
    assert node.options[0].takes_value is True


def test_choices_and_flags():
    root = build_model(build_parser())
    deploy, _ = root.find(['lab', 'deploy'])
    assert deploy.positionals[0].choices == ('1domain', '2domains', '2forests')
    stop, _ = root.find(['vm', 'stop'])
    hard = [o for o in stop.options if o.flags == ('--hard',)][0]
    assert hard.takes_value is False and 'guest shutdown' in hard.help
    assert all(o.flags != ('-h', '--help') for o in stop.options)


def test_help_strings_kept():
    root = build_model(build_parser())
    assert root.children['lab'].children['creds'].help == 'show lab accounts and passwords'
    assert root.children['lab'].help == 'deploy, start, stop, provision, reset and destroy the lab'


def test_lab_alias():
    root = build_model(build_parser())
    assert 'creds' in lab_actions(root) and 'tree' in lab_actions(root)
    assert resolve_alias(['creds'], root) == ['lab', 'creds']
    assert resolve_alias(['reset', 'base'], root) == ['lab', 'reset', 'base']
    assert resolve_alias(['vm', 'start', 'dc01'], root) == ['vm', 'start', 'dc01']
    assert resolve_alias([], root) == []


def test_model_shape_guard():
    # fails loudly if argparse internals change shape
    root = build_model(build_parser())
    assert sum(1 for g in root.children.values() for _ in g.children) >= 25
