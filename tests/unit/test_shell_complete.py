from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from goad.cli import build_parser
from goad.settings import Settings
from goad.shell.complete import GoadCompleter
from goad.shell.model import build_model

ROOT = build_model(build_parser())


def no_values(*args):
    return []


def complete(text, values=no_values):
    completer = GoadCompleter(ROOT, Settings(), values=values)
    return [(c.text, c.display_meta_text) for c in completer.get_completions(Document(text, len(text)), CompleteEvent())]


def names(text, values=no_values):
    return [t for t, _ in complete(text, values)]


def test_root_offers_groups_aliases_builtins():
    assert {'lab', 'scenario', 'creds', 'tree', 'help', 'exit'} <= set(names(''))


def test_mid_word_vs_trailing_space():
    assert set(names('lab sta')) == {'start', 'status'}
    assert 'creds' in names('lab ')


def test_meta_is_help():
    assert dict(complete('lab cre'))['creds'] == 'show lab accounts and passwords'


def test_alias_reaches_arguments():
    def src(s, p, d, w):
        return [('base', '')] if (p, d) == (('lab', 'reset'), 'snapshot') else []
    assert names('reset ', values=src) == ['base']


def test_choices_without_values():
    assert names('lab deploy 2') == ['2domains', '2forests']


def test_option_value_uses_source_with_words():
    seen = []

    def src(s, p, d, w):
        seen.append((p, d, list(w)))
        return [('dc01', '')]
    assert names('scenario enable esc1 --target ', values=src) == ['dc01']
    assert seen[-1] == (('scenario', 'enable'), 'target', ['esc1', '--target'])


def test_options_after_positionals():
    assert names('scenario disable esc1 -') == ['--target', '--group', '--all', '--yes']
    assert names('scenario disable esc1 --yes -') == ['--target', '--group', '--all']
    assert names('scenario disable esc1 ') == ['--target', '--group', '--all', '--yes']


def test_open_quote_does_not_raise():
    assert names('scenario enable "es', values=lambda *a: [('esc1', '')]) is not None


def test_help_completes_paths_only():
    assert set(names('help lab sta')) == {'start', 'status'}
    assert names('help lab creds ') == []


def test_source_failure_is_empty():
    def boom(*a):
        raise RuntimeError
    assert names('vm start ', values=boom) == []
