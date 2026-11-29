import os
import subprocess
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Result:
    code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0


class Runner:
    """Runs a program from an argv list (never through a shell)."""

    def run(self, argv: List[str], timeout: Optional[float] = None) -> Result:
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                                  encoding='utf-8', errors='replace')
        except FileNotFoundError as e:
            return Result(127, '', str(e))
        except subprocess.TimeoutExpired:
            return Result(124, '', f'timed out after {timeout}s: {argv[0]}')
        return Result(done.returncode, done.stdout or '', done.stderr or '')

    def spawn(self, argv: List[str]) -> None:
        """Start a program detached and return at once."""
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)

    def stream(self, argv: List[str], log_path: Path, env: Optional[Dict[str, str]] = None,
               sink: Optional[Callable[[str], bool]] = None) -> int:
        """Run a long command, echoing each output line to the terminal and to log_path. Returns the exit code.
        env: extra environment variables, merged over the current environment.
        sink: gets each line instead of the terminal; a True return keeps that line out of the log."""
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, 'a', encoding='utf-8') as log:
            try:
                process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, encoding='utf-8', errors='replace',
                                           env={**os.environ, **env} if env else None)
            except FileNotFoundError as e:
                log.write(f'{e}\n')
                return 127
            for line in process.stdout:
                if sink is not None:
                    if sink(line):
                        continue
                else:
                    sys.stdout.write(line)
                    sys.stdout.flush()
                log.write(line)
                log.flush()  # the log is followed live while a build runs
            return process.wait()


class FakeRunner(Runner):
    """Records every argv; answers with the first matching canned result, else success with no output."""

    def __init__(self):
        self.calls: List[List[str]] = []
        self._responses: List[Tuple[Callable[[List[str]], bool], Result]] = []

    def respond(self, predicate: Callable[[List[str]], bool], result: Result) -> None:
        self._responses.append((predicate, result))

    def run(self, argv: List[str], timeout: Optional[float] = None) -> Result:
        self.calls.append(list(argv))
        for predicate, result in self._responses:
            if predicate(argv):
                return result
        return Result(0, '', '')

    def spawn(self, argv: List[str]) -> None:
        self.calls.append(list(argv))

    def stream(self, argv: List[str], log_path: Path, env: Optional[Dict[str, str]] = None,
               sink: Optional[Callable[[str], bool]] = None) -> int:
        return self.run(argv).code
