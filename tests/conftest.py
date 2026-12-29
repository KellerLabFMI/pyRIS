"""For all tests."""

import gc
import multiprocessing
import os
import sys
import time

import pytest

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # as in pyris/main.py: numpy is not loaded yet
# main() sets it if it is not there, for all tests that follow: one of them would open the window of a recording that goes on alone, and it stays open
os.environ["PYRIS_ALONE_WINDOW"] = ""
MANY_OBJECTS = 50_000  # new since Python has last looked for unused ones


@pytest.fixture(autouse=True)
def processes_have_ended():
    """A test ends the processes that it has started. One that goes on slows down all later tests, and it may be that a window or an engine of pyRIS does not end."""
    before = multiprocessing.active_children()
    yield
    left = [p for p in multiprocessing.active_children() if p not in before]
    end = time.monotonic() + 60  # a busy computer takes its time
    while (left := [p for p in left if p.is_alive()]) and time.monotonic() < end:  # join() can return early while a pool's thread waits for the same process
        time.sleep(0.01)
    for p in left:
        p.kill()
    assert not left, f"still running: {', '.join(p.name for p in left)}"


@pytest.fixture(autouse=True)
def windows_are_freed():
    """Deletes the windows that a test has made, also those that it has only closed.

    PySide6 keeps a closed window for ever if one of its signals is connected to a lambda that uses the window: Qt holds the lambda,
    the lambda holds the window, and Python's garbage collection cannot see that circle (with PyQt6 it could). apply_style() restyles
    every widget that is left, so each test would make the next one slower.

    Python looks for unused objects only here, in the thread of the windows, and not while Qt makes graphics items (see free_memory_between_events).
    It stays switched off between two tests too: a thread that an earlier test has left would do it there, delete objects of Qt, and both wait for ever.
    """
    before = _windows()
    gc.disable()
    yield
    new = [w for w in _windows() if w not in before]
    if new:
        from PySide6 import QtCore, QtWidgets
        for w in new:
            w.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    if new or gc.get_count()[0] > MANY_OBJECTS:
        gc.collect()


def _windows():
    """The windows of pyRIS. Not the menus and forms that pyqtgraph keeps for each plot: deleting those first crashes."""
    widgets = sys.modules.get("PySide6.QtWidgets")  # most tests need no Qt: do not load it for them
    if widgets is None or widgets.QApplication.instance() is None:
        return []
    return [w for w in widgets.QApplication.topLevelWidgets() if type(w).__module__.startswith("pyris.") and w.parent() is None]


@pytest.fixture(autouse=True)
def values_of_other_tests_are_gone():
    """Most tests end the engine of a window and not the window itself, which is what takes its values back (BaseWindow.begin_end). The next test would find them."""
    def known():
        live = sys.modules.get("pyris.engine.triggers.live")
        return live and live.hub
    before = [s.engine for s in known()._own] if known() else []
    yield
    if known():
        for source in list(known()._own):
            if source.engine not in before:
                known().withdraw(source.engine)


@pytest.fixture(autouse=True)
def log_file_is_closed():
    """A test that starts the whole program (main.main) begins a log file. Lines of later tests would go into it."""
    yield
    journal = sys.modules.get("pyris.engine.journal")
    if journal and journal.running():
        journal.stop()


@pytest.fixture(autouse=True)
def private_settings(tmp_path_factory):
    """No test reads the lab's own private settings, which may be beside this folder. Gives the folder used instead."""
    folder = tmp_path_factory.mktemp("lab")
    with pytest.MonkeyPatch.context() as patch:  # not the fixture monkeypatch: it would then be undone after windows_are_freed
        patch.setenv("LAB_CONFIG", str(folder))
        yield folder


@pytest.fixture(autouse=True)
def only_the_networks_of_pyris(tmp_path_factory):
    """No test uses the lab's networks, which may be in models/ of this computer. Gives the folder that is used instead."""
    from pyris.engine.behaviour import settings
    from pyris.engine.quests import networks
    folder = tmp_path_factory.mktemp("models")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(networks, "MODELS", folder)
        patch.setattr(networks, "COPIES", folder / "from_quests")
        patch.setattr(settings, "FOLDER", folder / "behaviour")
        yield folder


@pytest.fixture(autouse=True)
def no_templates_placed_before(tmp_path_factory):
    """No test finds or leaves places of templates in data/ of this checkout. Gives the folder that is used instead."""
    from pyris.engine.quests import placed_before
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(placed_before, "FOLDER", tmp_path_factory.mktemp("placed") / "templates")
        yield placed_before.FOLDER


@pytest.fixture(autouse=True)
def last_settings_stay():
    """A window that a test opens from rigs/ does not write its last settings there: they may be those of the setup of this computer."""
    from pyris.engine import config
    write, real = config.write_text, config.REPO_ROOT / "rigs"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "write_text", lambda path, text: None if path.is_relative_to(real) else write(path, text))
        yield


@pytest.fixture(autouse=True)
def own_shared_folder(tmp_path_factory):
    """No test sees or changes the folder that this computer shares with its Listeners, or what was entered about that of a Main."""
    from pyris.engine import shared
    folder = tmp_path_factory.mktemp("main")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(shared, "here", lambda: folder / "shared")
        patch.setattr(shared, "_file", lambda: folder / "shared_folders.yaml")
        yield folder / "shared"


@pytest.fixture
def first_checks_done(monkeypatch):
    """For tests of how a driver speaks with its device: as if its checklist had worked. What is refused before is in test_firstuse.py."""
    from pyris.engine import firstuse
    monkeypatch.setattr(firstuse, "limit", lambda *a: None)


@pytest.fixture(autouse=True)
def own_first_use(tmp_path_factory):
    """No test sees or changes what was answered on this computer about untested devices."""
    from pyris.engine import firstuse
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(firstuse, "FOLDER", tmp_path_factory.mktemp("first_use"))
        yield


@pytest.fixture
def copied_ephys_setups(tmp_path, monkeypatch):
    """The page ephys of a window opens copies of the ephys setups, so that the last settings beside the real ones stay as they are."""
    import dataclasses
    import json

    from pyris.engine.config import shipped
    from pyris.engine.ephys import host
    known = {}
    for name, rig in host.setups().items():
        path = tmp_path / "ephys_setups" / name / "rig.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(f"{shipped(rig.path).read_text(encoding='utf-8')}\nrecords_folder: {json.dumps(str(tmp_path / 'records'))}\n", encoding="utf-8")
        known[name] = dataclasses.replace(rig, path=path)
    monkeypatch.setattr(host, "setups", lambda: known)


@pytest.fixture(autouse=True)
def own_users(tmp_path_factory):
    """No test sees or changes the users of this computer, or copies them to a NAS. Gives the folder used instead."""
    from pyris.engine import rights, users
    folder = tmp_path_factory.mktemp("lab_users")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(users, "LOCAL", folder / "users")
        patch.setattr(users, "LAB_FILE", folder / "lab.yaml")
        yield folder / "users"
    rights._entered.clear()
    rights._only_read.clear()


@pytest.fixture(autouse=True)
def own_backup_notes(tmp_path_factory):
    """No test sees or changes which recordings of this computer are backed up, or the list of its folders."""
    from pyris.engine import backup, data_paths
    folder = tmp_path_factory.mktemp("backup_notes")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(backup, "DONE_FILE", folder / "backed_up.json")
        patch.setattr(backup, "OWN_STORAGE", folder / "backup_storage.json")
        patch.setattr(data_paths, "FILE", folder / "recorded_data.json")
        yield folder


@pytest.fixture(autouse=True)
def own_quests(tmp_path_factory):
    """No test sees what this computer has from the page Quests, or the folder that all setups share. Gives an empty one instead."""
    from pyris.engine.quests import networks, own, sources
    folder = tmp_path_factory.mktemp("quests")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(networks, "COPIES", folder / "copies")
        patch.setattr(own, "ALLOWED", folder / "quest_code.json")
        patch.setattr(sources, "KEPT", folder / "kept")
        patch.setattr(sources, "shared_folder", lambda: (folder / "shared", False))
        yield folder


@pytest.fixture(autouse=True)
def own_log(tmp_path_factory):
    """No test finds a pyRIS that did not close, on this computer or in a test before: the start would ask about it, and nobody answers."""
    from pyris.engine import journal
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(journal, "FOLDER", tmp_path_factory.mktemp("logs"))
        patch.setattr(journal, "crashes", [])
        yield


@pytest.fixture(autouse=True, scope="session")
def no_notes_afterwards(tmp_path_factory):
    """What a thread of an engine still writes when its test is over does not come into data/ of this checkout either: every program started there goes on with it."""
    from pyris.engine import notes, nwb
    folder = tmp_path_factory.mktemp("notes_afterwards")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(nwb, "WAITING", folder / "nwb")
        patch.setattr(notes, "LOCAL", folder / "local")
        yield


@pytest.fixture(autouse=True)
def own_notes(tmp_path_factory):
    """No test leaves notes about its recordings on this computer, or in the folder that all setups share. Gives the folder used instead."""
    from pyris.engine import notes, nwb
    folder = tmp_path_factory.mktemp("notes")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(nwb, "WAITING", folder / "nwb")
        patch.setattr(notes, "LOCAL", folder / "local")
        patch.setattr(notes, "shared_folder", lambda: (folder / "shared", True))
        yield folder


@pytest.fixture(autouse=True)
def no_other_recording(tmp_path_factory):
    """Neither the recording of a test before, nor one of other tests or of pyRIS on the same computer, makes the data viewer wait here."""
    from pyris.engine import accounts, helpers
    folder, opened = tmp_path_factory.mktemp("recording"), tmp_path_factory.mktemp("open")  # whatever is new in the first one counts as a recording
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(helpers, "_marks", lambda: folder)
        patch.setattr(accounts, "_folder", lambda: opened)
        patch.setattr(helpers, "_here", {})
        patch.setattr(helpers, "_elsewhere", False)
        yield


@pytest.fixture(autouse=True)
def no_crash_before(tmp_path_factory):
    """No test starts with the question about a pyRIS that crashed, in a test before or on this computer: nobody would answer, and the tests wait for ever."""
    from pyris.engine import journal
    folder = tmp_path_factory.mktemp("logs")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(journal, "FOLDER", folder)
        patch.setattr(journal, "crashes", [])
        yield


@pytest.fixture(autouse=True)
def look_of_the_lab():
    """The theme of one test must not be that of the next."""
    yield
    theme = sys.modules.get("pyris.gui.theme")
    if theme is not None:
        theme.use(theme.DEFAULT)


@pytest.fixture(autouse=True)
def own_trust(tmp_path_factory):
    """No test sees or changes which admins of a lab-config this computer trusts, or the key of the person at it. Gives the folder used instead."""
    from pyris.engine import config, lab_shared, lab_signing, lab_trust
    folder = tmp_path_factory.mktemp("trust")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(lab_trust, "place", lambda: folder / "admin only" / lab_trust.NAME)
        patch.setattr(lab_signing, "key_file", lambda: folder / "admin-key.json")
        patch.setattr(lab_shared, "_signed", None)
        patch.setattr(lab_shared, "_trouble", "")
        yield folder
    for name in (config.SIGNED, config.FIXED):
        os.environ.pop(name, None)


@pytest.fixture
def own_marks(tmp_path, monkeypatch):
    """The environment for a program that a test starts: what it leaves for the others on the computer (accounts.py) is in tmp_path, and is looked for there."""
    from pyris.engine import alone
    common = tmp_path / "pyRIS" if sys.platform == "win32" else tmp_path
    common.mkdir(exist_ok=True)
    monkeypatch.setattr(alone, "FOLDER", common / "pyris_alone")
    return {**os.environ, **dict.fromkeys(("TMPDIR", "TEMP", "TMP", "PROGRAMDATA"), str(tmp_path))}
