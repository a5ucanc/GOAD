from goad.shell.bar import PowerFetch, bar_text


class FakeProc:
    def __init__(self, code=None, out=''):
        self.returncode = code
        self.out = out
        self.killed = self.waited = False

    def poll(self):
        return self.returncode

    def communicate(self, timeout=None):
        return self.out, ''

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        self.waited = True
        return self.returncode


def fake_done(code, out):
    return lambda *a, **k: FakeProc(code, out)


def test_no_lab_no_process(settings):
    calls = []
    f = PowerFetch(settings, popen=lambda *a, **k: calls.append(a))
    f.start()
    assert calls == [] and bar_text(settings, f) == 'no lab deployed'


def test_counts_running_hosts(settings, deployed):
    out = ('Total running VMs: 2\n' + deployed.hosts['dc01'].vmx + '\n'
           + deployed.hosts['dc02'].vmx.upper() + '\n')
    f = PowerFetch(settings, popen=fake_done(0, out))
    f.start()
    assert bar_text(settings, f) == f'2domains · 2/{len(deployed.hosts)} running · snapshot base'


def test_pending_then_killed(settings, deployed):
    proc = FakeProc()
    f = PowerFetch(settings, popen=lambda *a, **k: proc)
    f.start()
    assert '…/' in bar_text(settings, f)
    f.kill()
    assert proc.waited and "…/" in bar_text(settings, f)


def test_start_while_running_does_not_start_another(settings, deployed):
    procs = []
    f = PowerFetch(settings, popen=lambda *a, **k: procs.append(FakeProc()) or procs[-1])
    f.start()
    f.start()
    assert len(procs) == 1


def test_failure_is_question_mark(settings, deployed):
    f = PowerFetch(settings, popen=fake_done(0, 'Error: cannot connect'))
    f.start()
    assert '?/' in bar_text(settings, f)
    f = PowerFetch(settings, popen=fake_done(1, ''))
    f.start()
    assert '?/' in bar_text(settings, f)


def test_no_current_snapshot_is_dash(settings, deployed):
    from goad.state import save_state
    deployed.current = None
    save_state(settings, deployed)
    f = PowerFetch(settings, popen=fake_done(0, 'Total running VMs: 0\n'))
    f.start()
    assert bar_text(settings, f) == f'2domains · 0/{len(deployed.hosts)} running · snapshot -'


def test_argv_is_vmrun_list(settings, deployed):
    seen = []
    PowerFetch(settings, popen=lambda argv, **k: seen.append(argv) or FakeProc()).start()
    assert seen[0][-3:] == ['-T', 'ws', 'list'] and seen[0][0].endswith('vmrun.exe')


def test_kill_waits_for_the_fetch_to_finish(settings, deployed):
    # killing the WSL interop stub may not end vmrun.exe on Windows: wait for it instead
    proc = FakeProc()
    f = PowerFetch(settings, popen=lambda *a, **k: proc)
    f.start()
    f.kill()
    assert proc.waited and not proc.killed


def test_kill_kills_a_fetch_that_hangs(settings, deployed):
    import subprocess

    class Hung(FakeProc):
        def wait(self, timeout=None):
            if not self.killed:
                raise subprocess.TimeoutExpired('vmrun', timeout)
            return super().wait()
    proc = Hung()
    f = PowerFetch(settings, popen=lambda *a, **k: proc)
    f.start()
    f.kill()
    assert proc.killed
