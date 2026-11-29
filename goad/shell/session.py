"""The goad shell's prompt loop: completion, history hints and the bottom bar."""
from prompt_toolkit import PromptSession
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.history import FileHistory
from rich.console import Console

from goad import GoadError, __version__


def run_shell() -> int:
    from goad.cli import build_parser
    from goad.settings import load_settings
    from goad.shell.bar import PowerFetch, bar_text
    from goad.shell.complete import GoadCompleter
    from goad.shell.loop import Shell
    from goad.shell.model import build_model

    console = Console()
    try:
        settings = load_settings()
    except GoadError as e:
        console.print(f'[red]error:[/red] {e}')
        return 1
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    root = build_model(build_parser())
    fetch = PowerFetch(settings)
    shell = Shell(root, fetch, out=console)
    session = PromptSession(
        'goad> ',
        completer=GoadCompleter(root, settings),
        history=FileHistory(str(settings.state_dir / 'history')),
        auto_suggest=AutoSuggestFromHistory(),
        bottom_toolbar=lambda: bar_text(settings, fetch),
        refresh_interval=0.5,
        complete_while_typing=False,
    )
    console.print(f'goad {__version__}. Tab completes, help lists commands, Ctrl-D quits.')
    fetch.start()
    try:
        while True:
            try:
                line = session.prompt()
            except KeyboardInterrupt:
                continue
            except EOFError:
                break
            try:
                keep = shell.handle(line)
            except KeyboardInterrupt:   # Ctrl-C while waiting for the bar's fetch
                continue
            if not keep:
                break
    finally:
        fetch.kill()
    return 0
