"""Live provisioning view: reads the goad_events callback lines and draws plays, hosts and failures."""
import json
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from rich.console import Console, Group
from rich.live import Live
from rich.progress_bar import ProgressBar
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

MARKER = '\x1egoad '   # keep in step with ansible/callback_plugins/goad_events.py


def parse_event(line: str) -> Optional[dict]:
    """The event a callback line carries, or None for an ordinary output line."""
    if not line.startswith(MARKER):
        return None
    try:
        event = json.loads(line[len(MARKER):])
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


@dataclass
class HostRow:
    ok: int = 0
    changed: int = 0
    failed: bool = False


@dataclass
class Failure:
    host: str
    task: str
    msg: str


@dataclass
class Progress:
    """What the playbook has done so far, built from events."""
    plays: int = 0
    play_index: int = 0
    play: str = ''
    task: str = ''
    hosts: Dict[str, HostRow] = field(default_factory=dict)
    failures: List[Failure] = field(default_factory=list)
    finished: bool = False

    def apply(self, event: dict) -> None:
        kind = event.get('e')
        if kind == 'start':
            self.plays = int(event.get('plays', 0))
        elif kind == 'play':
            self.play_index += 1
            self.play = event.get('name', '')
            self.task = ''
        elif kind == 'task':
            self.task = event.get('name', '')
        elif kind == 'result':
            row = self.hosts.setdefault(event.get('host', '?'), HostRow())
            status = event.get('status')
            if status == 'ok':
                row.ok += 1
            elif status == 'changed':
                row.ok += 1
                row.changed += 1
            elif status in ('failed', 'unreachable'):
                row.failed = True
                self.failures.append(Failure(event.get('host', '?'), event.get('task', ''), event.get('msg', '')))
        elif kind == 'end':
            self.finished = True


def _clock(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours}:{minutes:02d}:{secs:02d}' if hours else f'{minutes:02d}:{secs:02d}'


class ProgressView:
    """Draws a Progress on the terminal while the playbook runs. Use as a context manager."""

    def __init__(self, title: str, console: Optional[Console] = None, clock: Callable[[], float] = time.monotonic):
        self.title = title
        self.console = console or Console()
        self.clock = clock
        self.progress = Progress()
        self.started = clock()
        self._spinner = Spinner('dots', style='cyan')
        self._live = Live(console=self.console, get_renderable=self.render, refresh_per_second=8, transient=False)

    def __enter__(self) -> 'ProgressView':
        self.started = self.clock()
        self._live.start()
        return self

    def __exit__(self, *exc) -> None:
        self._live.stop()

    def handle(self, line: str) -> bool:
        """Runner.stream sink: True keeps an event line out of the log; other lines only go to the log."""
        event = parse_event(line)
        if event is None:
            return False
        self.progress.apply(event)
        return True

    def render(self) -> Group:
        p = self.progress
        head = Text.assemble((self.title, 'bold'), '  ')
        if p.play:
            head.append(f'play {p.play_index}/{p.plays or "?"}: {p.play}', 'cyan')
        else:
            head.append('starting', 'dim')
        head.append(f'  {_clock(self.clock() - self.started)}', 'dim')
        done = p.play_index if p.finished else max(p.play_index - 1, 0)
        bar = ProgressBar(total=max(p.plays, 1), completed=done if p.plays else 0, width=50)

        task = Table.grid(padding=(0, 1))
        if p.finished:
            task.add_row(Text('finished', 'green' if not p.failures else 'red'))
        elif p.task:
            task.add_row(self._spinner, Text(p.task))

        hosts = Table.grid(padding=(0, 2))
        for name in sorted(p.hosts):
            row = p.hosts[name]
            mark = Text('✗', 'red') if row.failed else Text('✓', 'green')
            hosts.add_row(mark, Text(name, 'bold'), Text(f'ok {row.ok}'),
                          Text(f'changed {row.changed}', 'yellow' if row.changed else 'dim'))
        return Group(head, bar, task, hosts)

    def report_failures(self) -> None:
        for f in self.progress.failures:
            self.console.print(f'[red]failed[/red] [bold]{f.host}[/bold]: {f.task}')
            if f.msg:
                self.console.print(Text(f.msg, 'dim'))
