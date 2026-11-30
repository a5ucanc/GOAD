from goad.host.runner import FakeRunner, Result
from goad.vmware import library
from goad.vmware.library import Inventory, file_lab_vms, remove_lab_folder

EXISTING = '\r\n'.join([
    '.encoding = "windows-1252"',
    'vmlist6.config = "folder6"',
    'vmlist6.Type = "2"',
    'vmlist6.DisplayName = "dev"',
    'vmlist6.ParentID = "0"',
    'vmlist6.ItemID = "6"',
    'vmlist6.SeqID = "0"',
    'vmlist7.config = ""',
    'vmlist2.config = "C:\\goad\\lab\\dc01\\dc01.vmx"',
    'vmlist2.DisplayName = "2forests-dc01"',
    'vmlist2.ParentID = "0"',
    'vmlist2.ItemID = "2"',
    'vmlist2.SeqID = "1"',
    'index0.field0.name = "guest"',
]) + '\r\n'

VMS = {'dc01': 'C:\\goad\\lab\\dc01\\dc01.vmx', 'srv02': 'C:\\goad\\lab\\srv02\\srv02.vmx'}


def runner(tmp_path, gui=()):
    """gui: tasklist answers in order, True while the Workstation window is open."""
    fake = FakeRunner()
    appdata = tmp_path / 'Roaming'
    (appdata / 'VMware').mkdir(parents=True)
    fake.respond(lambda a: a[0] == 'cmd.exe', Result(0, 'C:\\Users\\x\\AppData\\Roaming\r\n', ''))
    answers = list(gui)
    fake.respond_gui = answers

    original = fake.run

    def run(argv, timeout=None):
        if argv[0] == 'tasklist.exe':
            fake.calls.append(list(argv))
            open_ = answers.pop(0) if answers else False
            return Result(0, '"vmware.exe","1","Console","2","1 K"' if open_ else 'INFO: No tasks', '')
        return original(argv, timeout)

    fake.run = run
    return fake, appdata / 'VMware' / 'inventory.vmls'


def setup(tmp_path, monkeypatch, gui=()):
    fake, path = runner(tmp_path, gui)
    monkeypatch.setattr(library, 'to_wsl', lambda p: tmp_path / 'Roaming')
    path.write_bytes(EXISTING.encode('cp1252'))
    return fake, path


def test_files_vms_under_goad(tmp_path, monkeypatch):
    fake, path = setup(tmp_path, monkeypatch)
    file_lab_vms(fake, '2forests', VMS, sleep=lambda s: None, notify=lambda m: None)
    inv = Inventory.load(path)
    root = inv.folder('goad')
    assert root == 8 and inv.folder('2forests', root) is None   # no per-lab subfolder
    assert inv.get(root, 'ParentID') == '0'
    assert inv.get(root, 'UUID').startswith('folder:')
    assert inv.get(2, 'ParentID') == '8'                       # existing entry moved
    new = inv.vm(VMS['srv02'])                                  # missing entry added
    assert inv.get(new, 'ParentID') == '8' and inv.get(new, 'DisplayName') == '2forests-srv02'
    assert inv.get(6, 'DisplayName') == 'dev'                   # untouched
    text = path.read_bytes().decode('cp1252')
    assert text.endswith('index0.field0.name = "guest"\r\n') and '\r\n' in text
    assert (path.parent / 'inventory.vmls.bak').read_bytes() == EXISTING.encode('cp1252')


def test_reuses_existing_goad_folder_and_is_idempotent(tmp_path, monkeypatch):
    fake, path = setup(tmp_path, monkeypatch)
    file_lab_vms(fake, 'a', {'dc01': VMS['dc01']}, sleep=lambda s: None, notify=lambda m: None)
    file_lab_vms(fake, 'b', {'srv02': VMS['srv02']}, sleep=lambda s: None, notify=lambda m: None)
    inv = Inventory.load(path)
    root = inv.folder('goad')
    assert sorted(inv.children(root)) == sorted([inv.vm(VMS['dc01']), inv.vm(VMS['srv02'])])
    before = path.read_bytes()
    fake.calls.clear()
    file_lab_vms(fake, 'b', {'srv02': VMS['srv02']}, sleep=lambda s: None, notify=lambda m: None)
    assert path.read_bytes() == before
    assert not [c for c in fake.calls if c[0] == 'tasklist.exe']   # nothing to do: no wait for the window


def test_waits_for_window_to_close(tmp_path, monkeypatch):
    fake, path = setup(tmp_path, monkeypatch, gui=[True, True, False])
    slept, said = [], []
    file_lab_vms(fake, 'lab', VMS, sleep=slept.append, notify=said.append)
    assert slept == [library.GUI_POLL] and len(said) == 1 and 'Close the VMware Workstation' in said[0]
    assert Inventory.load(path).folder('goad') is not None


def test_remove_lab_folder(tmp_path, monkeypatch):
    fake, path = setup(tmp_path, monkeypatch)
    file_lab_vms(fake, 'lab', VMS, sleep=lambda s: None, notify=lambda m: None)
    remove_lab_folder(fake, 'lab', VMS.values(), sleep=lambda s: None, notify=lambda m: None)
    inv = Inventory.load(path)
    assert inv.folder('goad') is None                           # empty goad folder dropped
    assert inv.vm(VMS['dc01']) is None and inv.vm(VMS['srv02']) is None
    assert inv.get(6, 'DisplayName') == 'dev'


def test_remove_without_folder_does_nothing(tmp_path, monkeypatch):
    fake, path = setup(tmp_path, monkeypatch)
    remove_lab_folder(fake, 'other', ['C:\\nope\\x.vmx'], sleep=lambda s: None, notify=lambda m: None)
    assert path.read_bytes() == EXISTING.encode('cp1252')


def test_moves_vms_out_of_old_lab_folder(tmp_path, monkeypatch):
    fake, path = setup(tmp_path, monkeypatch)
    inv = Inventory.load(path)
    old = inv.ensure_folder('2forests', inv.ensure_folder('goad'))
    inv.file_vm(VMS['dc01'], '2forests-dc01', old)
    inv.save(path)
    file_lab_vms(fake, '2forests', VMS, sleep=lambda s: None, notify=lambda m: None)
    inv = Inventory.load(path)
    root = inv.folder('goad')
    assert inv.folder('2forests', root) is None
    assert sorted(inv.children(root)) == sorted([inv.vm(VMS['dc01']), inv.vm(VMS['srv02'])])


def test_remove_keeps_goad_folder_with_other_items(tmp_path, monkeypatch):
    fake, path = setup(tmp_path, monkeypatch)
    file_lab_vms(fake, 'lab', VMS, sleep=lambda s: None, notify=lambda m: None)
    remove_lab_folder(fake, 'lab', [VMS['dc01']], sleep=lambda s: None, notify=lambda m: None)
    inv = Inventory.load(path)
    root = inv.folder('goad')
    assert root is not None and inv.children(root) == [inv.vm(VMS['srv02'])]
