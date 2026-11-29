"""Tab completion for the goad shell: command words, options and real values, each with its help."""
import shlex
from typing import Callable, Iterable, List, Optional, Tuple

from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document

from goad.settings import Settings
from goad.shell.model import Node, Option, lab_actions, resolve_alias
from goad.shell.values import values as default_values

BUILTINS = {'help': 'list commands, or show the help of one', 'exit': 'leave the shell', 'quit': 'leave the shell'}


def split_words(text: str) -> Tuple[List[str], str]:
    """The finished words before the cursor and the word being typed ('' after a space). Never raises."""
    try:
        words = shlex.split(text)
    except ValueError:   # an open quote: close it to see the words
        try:
            words = shlex.split(text + '"')
        except ValueError:
            words = text.split()
    if not text or text[-1].isspace():
        return words, ''
    return words[:-1], (words[-1] if words else '')


def _option(node: Node, word: str) -> Optional[Option]:
    for option in node.options:
        if word in option.flags:
            return option
    return None


class GoadCompleter(Completer):
    def __init__(self, root: Node, settings: Settings,
                 values: Callable[[Settings, Tuple[str, ...], str, List[str]], List[Tuple[str, str]]] = default_values):
        self.root = root
        self.settings = settings
        self.values = values

    def _values(self, path: Tuple[str, ...], dest: str, rest: List[str]) -> List[Tuple[str, str]]:
        try:
            return list(self.values(self.settings, path, dest, rest))
        except Exception:
            return []

    def _argument(self, node: Node, path: Tuple[str, ...], rest: List[str], current: str) -> List[Tuple[str, str]]:
        previous = _option(node, rest[-1]) if rest else None
        if previous is not None and previous.takes_value:
            if previous.choices is not None:
                return [(c, '') for c in previous.choices]
            return self._values(path, previous.dest, rest)
        used = {flag for word in rest for o in node.options if word in o.flags for flag in o.flags}
        options = [(o.flags[-1], o.help) for o in node.options if not used & set(o.flags)]
        if current.startswith('-'):
            return options
        filled, skip = 0, False
        for word in rest:
            if skip:
                skip = False
            elif word.startswith('-'):
                option = _option(node, word)
                skip = bool(option and option.takes_value)
            else:
                filled += 1
        if filled < len(node.positionals):
            positional = node.positionals[filled]
            if positional.choices is not None:
                return [(c, '') for c in positional.choices]
            return self._values(path, positional.dest, rest)
        return options

    def candidates(self, text: str) -> Tuple[List[Tuple[str, str]], str]:
        words, current = split_words(text)
        help_only = bool(words) and words[0] == 'help'
        if help_only:
            words = words[1:]
        words = resolve_alias(words, self.root)
        node, used = self.root.find(words)
        if node.children:
            if used < len(words):
                return [], current
            found = [(name, child.help) for name, child in node.children.items()]
            if node is self.root:
                group = self.root.children.get('lab')
                found += [(name, group.children[name].help) for name in lab_actions(self.root)
                          if name not in self.root.children]
                if not help_only:
                    found += list(BUILTINS.items())
            return found, current
        if help_only or used == 0:
            return [], current
        return self._argument(node, tuple(words[:used]), words[used:], current), current

    def get_completions(self, document: Document, complete_event: CompleteEvent) -> Iterable[Completion]:
        found, current = self.candidates(document.text_before_cursor)
        for text, meta in found:
            if text.startswith(current):
                yield Completion(text, start_position=-len(current), display_meta=meta)
