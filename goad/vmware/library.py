"""VMware Workstation library folders, kept in %APPDATA%\\VMware\\inventory.vmls.

vmrun has no folder commands, so lab VMs are filed under goad by editing that file. The Workstation
window keeps the library in memory and rewrites the file when it closes: edits are only safe while it is closed.
"""
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from goad import GoadError
from goad.host.paths import to_wsl
from goad.host.runner import Runner
from goad.vmware.vmrun import norm_vmx

ROOT_FOLDER = 'goad'
GUI_POLL = 5

_LINE = re.compile(r'^vmlist(\d+)\.(\w+) = "(.*)"$')
_ENCODING = 'cp1252'


class Inventory:
    """inventory.vmls as ordered lines; vmlist<N>.<key> values are editable, other lines are kept as they are."""

    def __init__(self, text: str):
        self.lines: List[str] = text.splitlines()

    @classmethod
    def load(cls, path: Path) -> 'Inventory':
        return cls(path.read_text(encoding=_ENCODING) if path.exists() else '')

    def save(self, path: Path) -> None:
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + '.bak'))
        path.write_bytes(('\r\n'.join(self.lines) + '\r\n').encode(_ENCODING))

    def _items(self) -> Dict[int, Dict[str, str]]:
        items: Dict[int, Dict[str, str]] = {}
        for line in self.lines:
            match = _LINE.match(line)
            if match:
                items.setdefault(int(match.group(1)), {})[match.group(2)] = match.group(3)
        return items

    def get(self, item: int, key: str) -> Optional[str]:
        return self._items().get(item, {}).get(key)

    def set(self, item: int, key: str, value: str) -> None:
        prefix = f'vmlist{item}.{key} = '
        line = f'{prefix}"{value}"'
        for index, existing in enumerate(self.lines):
            if existing.startswith(prefix):
                self.lines[index] = line
                return
        # new keys go after the item's last line, so each item stays in one block
        last = max((i for i, l in enumerate(self.lines) if l.startswith(f'vmlist{item}.')), default=None)
        if last is None:
            self.lines.insert(self._insert_at(), line)
        else:
            self.lines.insert(last + 1, line)

    def _insert_at(self) -> int:
        """New items go before the index<N> search fields, after every vmlist line."""
        last = max((i for i, l in enumerate(self.lines) if l.startswith('vmlist')), default=None)
        if last is not None:
            return last + 1
        return 1 if self.lines and self.lines[0].startswith('.encoding') else 0

    def remove(self, item: int) -> None:
        """Workstation blanks a removed item's config and drops its other keys; do the same."""
        prefix = f'vmlist{item}.'
        self.lines = [l for l in self.lines if not l.startswith(prefix) or l.startswith(prefix + 'config ')]
        self.set(item, 'config', '')

    def _new_id(self) -> int:
        return max(self._items(), default=0) + 1

    def _next_seq(self, parent: int) -> int:
        seqs = [int(v.get('SeqID', '-1')) for v in self._items().values()
                if v.get('config') and v.get('ParentID') == str(parent)]
        return max(seqs, default=-1) + 1

    def folder(self, name: str, parent: int = 0) -> Optional[int]:
        for item, values in self._items().items():
            if (values.get('Type') == '2' and values.get('DisplayName') == name
                    and values.get('ParentID') == str(parent) and values.get('config')):
                return item
        return None

    def ensure_folder(self, name: str, parent: int = 0) -> int:
        found = self.folder(name, parent)
        if found is not None:
            return found
        item = self._new_id()
        raw = secrets.token_bytes(16).hex()
        pairs = [raw[i:i + 2] for i in range(0, 32, 2)]
        uuid = ' '.join(pairs[:8]) + '-' + ' '.join(pairs[8:])
        for key, value in (('config', f'folder{item}'), ('Type', '2'), ('DisplayName', name),
                           ('ParentID', str(parent)), ('ItemID', str(item)), ('SeqID', str(self._next_seq(parent))),
                           ('IsFavorite', 'FALSE'), ('UUID', f'folder:{uuid}'), ('Expanded', 'TRUE')):
            self.set(item, key, value)
        return item

    def vm(self, vmx: str) -> Optional[int]:
        want = norm_vmx(vmx)
        for item, values in self._items().items():
            if values.get('Type') != '2' and values.get('config') and norm_vmx(values['config']) == want:
                return item
        return None

    def children(self, parent: int) -> List[int]:
        return [item for item, values in self._items().items()
                if values.get('config') and values.get('ParentID') == str(parent)]

    def file_vm(self, vmx: str, display_name: str, parent: int) -> None:
        """Put the VM under parent, adding it to the library when vmrun did not."""
        item = self.vm(vmx)
        if item is None:
            item = self._new_id()
            for key, value in (('config', vmx), ('DisplayName', display_name), ('ItemID', str(item)),
                               ('IsFavorite', 'FALSE'), ('IsClone', 'TRUE'), ('CfgVersion', '8'),
                               ('State', 'normal'), ('IsCfgPathNormalized', 'TRUE')):
                self.set(item, key, value)
        elif self.get(item, 'ParentID') == str(parent):
            return
        self.set(item, 'ParentID', str(parent))
        self.set(item, 'SeqID', str(self._next_seq(parent)))


def inventory_path(runner: Runner) -> Path:
    result = runner.run(['cmd.exe', '/c', 'echo %APPDATA%'], timeout=60)
    appdata = result.stdout.strip().splitlines()[-1].strip() if result.stdout.strip() else ''
    if not result.ok or not appdata or '%' in appdata:
        raise GoadError('cannot find %APPDATA% for the VMware library')
    return to_wsl(appdata) / 'VMware' / 'inventory.vmls'


def gui_running(runner: Runner) -> bool:
    result = runner.run(['tasklist.exe', '/FI', 'IMAGENAME eq vmware.exe', '/NH', '/FO', 'CSV'], timeout=60)
    return '"vmware.exe"' in result.stdout.lower()


def wait_gui_closed(runner: Runner, sleep: Callable[[float], None] = time.sleep,
                    notify: Callable[[str], None] = print) -> None:
    if not gui_running(runner):
        return
    notify('Close the VMware Workstation window to update its library (VMs keep running); waiting...')
    while gui_running(runner):
        sleep(GUI_POLL)


def _edit(runner: Runner, change: Callable[[Inventory], bool], sleep, notify) -> None:
    """Apply change when it has something to do, with the Workstation window closed. change returns True on edit."""
    path = inventory_path(runner)
    if not change(Inventory.load(path)):
        return
    wait_gui_closed(runner, sleep, notify)
    inventory = Inventory.load(path)   # the window rewrote the file as it closed
    if change(inventory):
        inventory.save(path)


def _drop_lab_folder(inventory: Inventory, lab: str, root: int) -> bool:
    """Remove goad/<lab>, the folder earlier versions filed VMs in, moving its items up to goad."""
    folder = inventory.folder(lab, root)
    if folder is None:
        return False
    for item in inventory.children(folder):
        inventory.set(item, 'ParentID', str(root))
    inventory.remove(folder)
    return True


def file_lab_vms(runner: Runner, lab: str, vms: Dict[str, str], sleep=time.sleep, notify=print) -> None:
    """File each VM (host -> Windows .vmx path) as <lab>-<host> under goad in the library, creating the folder."""
    def change(inventory: Inventory) -> bool:
        root = inventory.folder(ROOT_FOLDER)
        if root is not None and inventory.folder(lab, root) is None and all(
                inventory.vm(vmx) is not None and inventory.get(inventory.vm(vmx), 'ParentID') == str(root)
                for vmx in vms.values()):
            return False
        root = inventory.ensure_folder(ROOT_FOLDER)
        _drop_lab_folder(inventory, lab, root)
        for host, vmx in vms.items():
            inventory.file_vm(vmx, f'{lab}-{host}', root)
        return True

    _edit(runner, change, sleep, notify)


def remove_lab_folder(runner: Runner, lab: str, vmxs: Iterable[str], sleep=time.sleep, notify=print) -> None:
    """Drop the lab's VMs from the library, and the goad folder once it is empty."""
    vmxs = list(vmxs)

    def change(inventory: Inventory) -> bool:
        root = inventory.folder(ROOT_FOLDER)
        stale = [item for item in (inventory.vm(vmx) for vmx in vmxs) if item is not None]
        for item in stale:
            inventory.remove(item)
        changed = bool(stale)
        if root is not None:
            changed = _drop_lab_folder(inventory, lab, root) or changed
            if changed and not inventory.children(root):
                inventory.remove(root)
        return changed

    _edit(runner, change, sleep, notify)
