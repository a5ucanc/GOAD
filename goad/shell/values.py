"""Real values for the shell's completion: lab state, the working lab.yml and the catalogues.

Every lookup reads the files again, so a command that just changed them shows at once. Nothing here calls
vmrun. Any failure means no values, never an error while the user types.
"""
from typing import Callable, Dict, List, Optional, Tuple

from goad.settings import Settings
from goad.templates.store import TemplateStore

Pairs = List[Tuple[str, str]]


def _state(settings: Settings):
    from goad.state import load_state
    return load_state(settings)


def _raw(settings: Settings) -> dict:
    from goad.lab.scenario_ops import _load
    from goad.state import working_lab_path
    return _load(working_lab_path(settings).read_text())


def _first_word(words: List[str]) -> Optional[str]:
    """The first positional among the words typed after the command path, skipping --target and its value."""
    skip = False
    for word in words:
        if skip:
            skip = False
        elif word.startswith('-'):
            skip = word == '--target'
        else:
            return word
    return None


def _templates(settings: Settings, words: List[str]) -> Pairs:
    return [(t.name, t.os) for t in TemplateStore(settings, None).list()]


def _snapshots(settings: Settings, words: List[str]) -> Pairs:
    state = _state(settings)
    return [(s.name, s.label or s.taken_at) for s in state.snapshots] if state else []


def _vms(settings: Settings, words: List[str]) -> Pairs:
    state = _state(settings)
    return [(name, host.hostname) for name, host in state.hosts.items()] if state else []


def _scenario_names(settings: Settings, words: List[str]) -> Pairs:
    from goad.lab.scenarios import load_catalogue
    return [(name, s.description) for name, s in sorted(load_catalogue().items())]


def _scenario_groups(settings: Settings, words: List[str]) -> Pairs:
    from goad.lab.scenarios import load_catalogue
    counts: Dict[str, int] = {}
    for s in load_catalogue().values():
        if s.group:
            counts[s.group] = counts.get(s.group, 0) + 1
    return [(group, f'{n} scenarios') for group, n in sorted(counts.items())]


def _enable_targets(settings: Settings, words: List[str]) -> Pairs:
    from goad.lab import extensions, scenarios
    from goad.lab.scenario_ops import SOURCE
    name = _first_word(words)
    catalogue = scenarios.load_catalogue()
    if _state(settings) is None or name not in catalogue:
        return []
    expanded = extensions.expand(_raw(settings), SOURCE)
    return [(target, '') for target in scenarios.targets(expanded, catalogue[name])]


def _enabled(settings: Settings) -> Dict[str, List[str]]:
    from goad.lab.scenario_ops import _entries
    found: Dict[str, List[str]] = {}
    for entry in _entries(_raw(settings)):
        found.setdefault(entry['name'], []).append(entry['target'])
    return found


def _disable_names(settings: Settings, words: List[str]) -> Pairs:
    return [(name, ', '.join(targets)) for name, targets in _enabled(settings).items()]


def _disable_groups(settings: Settings, words: List[str]) -> Pairs:
    from goad.lab.scenarios import load_catalogue
    catalogue = load_catalogue()
    counts: Dict[str, int] = {}
    for name in _enabled(settings):
        group = catalogue[name].group if name in catalogue else ''
        if group:
            counts[group] = counts.get(group, 0) + 1
    return [(group, f'{n} enabled') for group, n in sorted(counts.items())]


def _disable_targets(settings: Settings, words: List[str]) -> Pairs:
    return [(target, '') for target in _enabled(settings).get(_first_word(words), [])]


def _extensions_add(settings: Settings, words: List[str]) -> Pairs:
    from goad.lab import extensions
    state = _state(settings)
    if state is None:
        return []
    installed = extensions.entries(_raw(settings))
    return [(name, ext.description) for name, ext in sorted(extensions.load_catalogue().items())
            if state.lab in ext.labs and name not in installed]


def _extensions_remove(settings: Settings, words: List[str]) -> Pairs:
    from goad.lab import extensions
    catalogue = extensions.load_catalogue()
    return [(name, catalogue[name].description if name in catalogue else '')
            for name in extensions.entries(_raw(settings))]


SOURCES: Dict[Tuple[Tuple[str, ...], str], Callable[[Settings, List[str]], Pairs]] = {
    (('template', 'delete'), 'name'): _templates,
    (('lab', 'reset'), 'snapshot'): _snapshots,
    (('snapshot', 'delete'), 'name'): _snapshots,
    (('scenario', 'enable'), 'name'): _scenario_names,
    (('scenario', 'enable'), 'target'): _enable_targets,
    (('scenario', 'enable'), 'group'): _scenario_groups,
    (('scenario', 'disable'), 'name'): _disable_names,
    (('scenario', 'disable'), 'target'): _disable_targets,
    (('scenario', 'disable'), 'group'): _disable_groups,
    (('extension', 'add'), 'name'): _extensions_add,
    (('extension', 'remove'), 'name'): _extensions_remove,
    (('vm', '*'), 'vm'): _vms,
}


def values(settings: Settings, path: Tuple[str, ...], dest: str, words: List[str]) -> Pairs:
    path = tuple(path)
    source = SOURCES.get((path, dest)) or SOURCES.get(((path[0], '*'), dest) if path else ((), dest))
    if source is None:
        return []
    try:
        return source(settings, list(words))
    except Exception:
        return []
