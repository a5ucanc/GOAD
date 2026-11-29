import io
import signal
import sys

import pytest
from rich.console import Console

from goad.cli import build_parser
from goad.shell.loop import Shell, run_child_argv
from goad.shell.model import build_model


class FakeFetch:
    def __init__(self, log):
        self.log = log

    def kill(self):
        self.log.append('kill')

    def start(self):
        self.log.append('start')


@pytest.fixture
def log():
    return []


@pytest.fixture
def out():
    return io.StringIO()


@pytest.fixture
def shell(log, out):
    def run(words):
        log.append(list(words))
        return shell.run_code
    shell = Shell(build_model(build_parser()), FakeFetch(log), run=run, out=Console(file=out, force_terminal=False))
    shell.run_code = 0
    return shell


def test_alias_and_order(shell, log):
    assert shell.handle('creds') is True
    assert log == ['kill', ['lab', 'creds'], 'start']


def test_nonzero_exit_shown(shell, out):
    shell.run_code = 3
    shell.handle('lab start')
    assert 'exit 3' in out.getvalue()


def test_zero_exit_silent(shell, out):
    shell.handle('lab status')
    assert out.getvalue() == ''


def test_empty_exit_quit(shell, log):
    assert shell.handle('   ') is True and log == []
    assert shell.handle('exit') is False and shell.handle('quit') is False


def test_open_quote(shell, log, out):
    assert shell.handle('scenario enable "esc1') is True
    assert log == [] and 'error:' in out.getvalue()


def test_help_lists_and_delegates(shell, log, out):
    shell.handle('help')
    text = out.getvalue()
    assert 'scenario' in text and 'creds' in text and 'exit' in text and log == []
    shell.handle('help tree')
    assert log == ['kill', ['lab', 'tree', '-h'], 'start']


def test_child_gets_default_sigint():
    code = run_child_argv([sys.executable, '-c',
                           'import signal,sys; sys.exit(0 if signal.getsignal(signal.SIGINT) is signal.default_int_handler else 3)'])
    assert code == 0


def test_parent_handler_restored():
    before = signal.getsignal(signal.SIGINT)
    run_child_argv(['true'])
    assert signal.getsignal(signal.SIGINT) is before


def test_child_argv_uses_goad_module(monkeypatch):
    from goad.shell import loop
    seen = []
    monkeypatch.setattr(loop, 'run_child_argv', lambda argv: seen.append(argv) or 0)
    assert loop.run_child(['lab', 'creds']) == 0
    assert seen == [[sys.executable, '-m', 'goad', 'lab', 'creds']]


def test_leading_goad_word_is_dropped(shell, log):
    shell.handle('goad lab creds')
    assert log == ['kill', ['lab', 'creds'], 'start']
    log.clear()
    shell.handle('goad creds')
    assert log == ['kill', ['lab', 'creds'], 'start']


def test_ctrl_c_between_commands_keeps_the_shell(shell, log):
    def interrupted(words):
        raise KeyboardInterrupt
    shell.run = interrupted
    assert shell.handle('lab status') is True
