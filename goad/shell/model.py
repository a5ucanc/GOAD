"""The shell's command model, read from goad's argparse parser so it never drifts from the CLI."""
import argparse
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

LAB_ALIAS_GROUP = 'lab'


@dataclass(frozen=True)
class Option:
    flags: Tuple[str, ...]
    dest: str
    help: str
    takes_value: bool
    choices: Optional[Tuple[str, ...]]


@dataclass(frozen=True)
class Positional:
    dest: str
    help: str
    choices: Optional[Tuple[str, ...]]


@dataclass
class Node:
    help: str
    children: Dict[str, 'Node'] = field(default_factory=dict)
    positionals: List[Positional] = field(default_factory=list)
    options: List[Option] = field(default_factory=list)

    def find(self, words: Sequence[str]) -> Tuple['Node', int]:
        """The deepest node the leading words name, and how many words that took."""
        node, used = self, 0
        for word in words:
            child = node.children.get(word)
            if child is None:
                break
            node, used = child, used + 1
        return node, used


def _choices(action: argparse.Action) -> Optional[Tuple[str, ...]]:
    return tuple(action.choices) if action.choices is not None else None


def _node(parser: argparse.ArgumentParser, help_text: str) -> Node:
    node = Node(help=help_text)
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._VersionAction)):
            continue
        if isinstance(action, argparse._SubParsersAction):
            helps = {choice.dest: choice.help or '' for choice in action._choices_actions}
            for name, sub in action.choices.items():
                node.children[name] = _node(sub, helps.get(name, ''))
        elif action.option_strings:
            node.options.append(Option(tuple(action.option_strings), action.dest, action.help or '',
                                       action.nargs != 0, _choices(action)))
        else:
            node.positionals.append(Positional(action.dest, action.help or '', _choices(action)))
    return node


def build_model(parser: argparse.ArgumentParser) -> Node:
    return _node(parser, '')


def lab_actions(root: Node) -> List[str]:
    group = root.children.get(LAB_ALIAS_GROUP)
    return sorted(group.children) if group else []


def resolve_alias(words: List[str], root: Node) -> List[str]:
    """Bare lab actions (creds, tree, start, ...) get the lab group word in front."""
    if words and words[0] not in root.children and words[0] in lab_actions(root):
        return [LAB_ALIAS_GROUP, *words]
    return list(words)
