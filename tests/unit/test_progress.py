import io
import json
import sys

from rich.console import Console

from goad.host.runner import Runner
from goad.lab.definition import load_lab
from goad.lab.progress import MARKER, Progress, ProgressView, parse_event
from goad.lab.provision import CALLBACKS, provision
from goad.state import working_lab_path


def line(**event) -> str:
    return MARKER + json.dumps(event) + '\n'


def test_marker_matches_callback_plugin():
    assert f"MARKER = {MARKER!r}" in (CALLBACKS / 'goad_events.py').read_text()


def test_parse_event_ignores_plain_and_broken_lines():
    assert parse_event('TASK [x] ****\n') is None
    assert parse_event(MARKER + '{not json\n') is None
    assert parse_event(MARKER + '[1]\n') is None
    assert parse_event(line(e='end')) == {'e': 'end'}


def test_progress_counts_plays_hosts_and_failures():
    p = Progress()
    for event in [dict(e='start', plays=2), dict(e='play', name='common'), dict(e='task', name='t1'),
                  dict(e='result', status='changed', host='dc01', task='t1'),
                  dict(e='result', status='ok', host='dc02', task='t1'),
                  dict(e='result', status='skipped', host='srv02', task='t1'),
                  dict(e='play', name='forest'),
                  dict(e='result', status='failed', host='dc01', task='t2', msg='boom'),
                  dict(e='result', status='unreachable', host='srv02', task='t2', msg='gone'),
                  dict(e='end')]:
        p.apply(event)
    assert (p.plays, p.play_index, p.play, p.finished) == (2, 2, 'forest', True)
    assert (p.hosts['dc01'].ok, p.hosts['dc01'].changed, p.hosts['dc01'].failed) == (1, 1, True)
    assert (p.hosts['dc02'].ok, p.hosts['dc02'].failed) == (1, False)
    assert p.hosts['srv02'].ok == 0 and p.hosts['srv02'].failed
    assert [(f.host, f.task, f.msg) for f in p.failures] == [('dc01', 't2', 'boom'), ('srv02', 't2', 'gone')]


def test_view_renders_and_reports_failures():
    out = io.StringIO()
    console = Console(file=out, width=100, force_terminal=False)
    view = ProgressView('provision', console=console, clock=lambda: 65.0)
    assert view.handle('PLAY [x]\n') is False
    for event in [dict(e='start', plays=3), dict(e='play', name='common'), dict(e='task', name='Join domain'),
                  dict(e='result', status='failed', host='dc01', task='Join domain', msg='access denied')]:
        assert view.handle(line(**event)) is True
    console.print(view.render())
    view.report_failures()
    text = out.getvalue()
    assert 'play 1/3: common' in text and 'Join domain' in text and 'dc01' in text
    assert 'failed dc01: Join domain' in text and 'access denied' in text


def test_stream_sink_takes_lines_and_filters_log(tmp_path, capsys):
    log = tmp_path / 'run.log'
    seen = []
    script = f'print({MARKER!r} + "{{}}"); print("plain")'
    code = Runner().stream([sys.executable, '-c', script], log,
                           sink=lambda text: seen.append(text) or text.startswith(MARKER))
    assert code == 0
    assert seen == [MARKER + '{}\n', 'plain\n']
    assert log.read_text() == 'plain\n'
    assert capsys.readouterr().out == ''


def _capture(fake, monkeypatch):
    seen = {}
    monkeypatch.setattr(fake, 'stream', lambda argv, log, env=None, sink=None: seen.update(env=env, sink=sink) or 0)
    return seen


def test_provision_progress_enables_callback(settings, fake, deployed, tmp_path, monkeypatch):
    seen = _capture(fake, monkeypatch)
    playbook = tmp_path / 'site.yml'; playbook.write_text('[]')
    provision(settings, fake, load_lab(working_lab_path(settings)), deployed, playbook=playbook, progress=True)
    assert seen['env']['ANSIBLE_CALLBACKS_ENABLED'] == 'ansible.posix.profile_roles,goad_events'
    assert seen['env']['ANSIBLE_CALLBACK_PLUGINS'] == str(CALLBACKS)
    assert seen['sink'] is not None


def test_provision_raw_without_progress(settings, fake, deployed, tmp_path, monkeypatch):
    seen = _capture(fake, monkeypatch)
    playbook = tmp_path / 'site.yml'; playbook.write_text('[]')
    provision(settings, fake, load_lab(working_lab_path(settings)), deployed, playbook=playbook, progress=False)
    assert 'goad_events' not in seen['env']['ANSIBLE_CALLBACKS_ENABLED']
    assert seen['sink'] is None


def test_verbose_env_turns_progress_off(monkeypatch):
    from goad.lab import provision as provisioning
    monkeypatch.setattr(sys.stdout, 'isatty', lambda: True)
    monkeypatch.delenv('GOAD_VERBOSE', raising=False)
    assert provisioning.show_progress() is True
    monkeypatch.setenv('GOAD_VERBOSE', '1')
    assert provisioning.show_progress() is False
