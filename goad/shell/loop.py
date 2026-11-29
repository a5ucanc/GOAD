"""One shell line: built-ins, bare lab actions, or a goad command run as a child process."""
import shlex
import signal
import subprocess
import sys
from typing import Any, Callable, List

from rich.console import Console
from rich.table import Table

from goad.shell.complete import BUILTINS
from goad.shell.model import Node, lab_actions, resolve_alias


def _ignore(signum, frame) -> None:
    pass


def run_child_argv(argv: List[str]) -> int:
    """Run argv on the shell's terminal. Ctrl-C reaches the child (same process group); the shell only
    swallows it. The parent handler is a Python function, never SIG_IGN, which exec would pass on."""
    previous = signal.signal(signal.SIGINT, _ignore)
    try:
        return subprocess.call(argv)
    finally:
        signal.signal(signal.SIGINT, previous)


def run_child(words: List[str]) -> int:
    return run_child_argv([sys.executable, '-m', 'goad', *words])


class Shell:
    def __init__(self, root: Node, fetch: Any, run: Callable[[List[str]], int] = run_child,
                 out: Console = None):
        self.root = root
        self.fetch = fetch
        self.run = run
        self.out = out or Console()

    def _run(self, words: List[str]) -> None:
        self.fetch.kill()   # never two vmrun.exe at once
        try:
            code = self.run(words)
            if code:
                self.out.print(f'[dim]exit {code}[/dim]')
        except KeyboardInterrupt:   # a second Ctrl-C just after the child exits
            self.out.print('[dim]interrupted[/dim]')
        self.fetch.start()

    def _help(self) -> None:
        table = Table('Command', 'What it does', box=None, show_header=False)
        for name, node in self.root.children.items():
            table.add_row(name, node.help)
        group = self.root.children.get('lab')
        for name in lab_actions(self.root):
            if name not in self.root.children:
                table.add_row(name, f'lab {name}: {group.children[name].help}')
        for name, text in BUILTINS.items():
            table.add_row(name, text)
        self.out.print(table)

    def handle(self, line: str) -> bool:
        """Handle one line; False means leave the shell."""
        try:
            words = shlex.split(line)
        except ValueError as e:
            self.out.print(f'error: {e}')
            return True
        if words and words[0] == 'goad':   # habit from the command line
            words = words[1:]
        if not words:
            return True
        if words[0] in ('exit', 'quit'):
            return False
        if words[0] == 'help':
            if len(words) == 1:
                self._help()
            else:
                self._run(resolve_alias(words[1:], self.root) + ['-h'])
            return True
        self._run(resolve_alias(words, self.root))
        return True
