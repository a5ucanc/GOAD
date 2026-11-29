"""The shell's bottom bar: lab, running VMs and current snapshot.

The running count comes from `vmrun.exe list` in its own subprocess, so the shell can kill it before it
starts a command: concurrent vmrun.exe calls race on the vmware-authd pipe (see goad/lab/power.py).
"""
import subprocess
from typing import Any, Callable, Optional, Union

from goad.host.runner import Runner
from goad.settings import Settings
from goad.vmware.vmrun import Vmrun, norm_vmx

Count = Optional[Union[int, str]]
KILL_AFTER = 60   # seconds; Vmrun.running() uses the same timeout for list


def _state(settings: Settings):
    from goad.state import load_state
    try:
        return load_state(settings)
    except Exception:
        return None


class PowerFetch:
    def __init__(self, settings: Settings, popen: Callable[..., Any] = subprocess.Popen):
        self.settings = settings
        self.popen = popen
        self.proc: Any = None
        self.result: Count = None

    def start(self) -> None:
        """Fetch the running VMs in the background; does nothing without a lab or while a fetch runs."""
        if self.proc is not None and self.proc.poll() is None:
            return
        if _state(self.settings) is None:
            return
        self.result = None
        try:
            self.proc = self.popen(Vmrun(Runner(), self.settings).argv('list'), stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True)
        except OSError:
            self.proc, self.result = None, '?'

    def kill(self) -> None:
        """Make sure no fetch runs: wait for it to end (vmrun list takes about a second), kill it only if it
        hangs. Killing the WSL interop stub is not known to end vmrun.exe on Windows, so waiting comes first.
        The count is unknown until the next fetch."""
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.wait(timeout=KILL_AFTER)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc, self.result = None, None

    def running(self) -> Count:
        """None while fetching or after a kill, '?' when the fetch failed, else the lab VMs running."""
        if self.proc is None or self.proc.poll() is None:
            return self.result
        proc, self.proc = self.proc, None
        out, _ = proc.communicate()
        state = _state(self.settings)
        if proc.returncode != 0 or out.lstrip().startswith('Error:') or state is None:
            self.result = '?'
        else:
            up = {norm_vmx(line) for line in Vmrun._lines(out)}
            self.result = sum(1 for host in state.hosts.values() if norm_vmx(host.vmx) in up)
        return self.result


def bar_text(settings: Settings, fetch: PowerFetch) -> str:
    state = _state(settings)
    if state is None:
        return 'no lab deployed'
    count = fetch.running()
    shown = '…' if count is None else count
    return f'{state.lab} · {shown}/{len(state.hosts)} running · snapshot {state.current or "-"}'
