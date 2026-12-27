"""Cleaning up the pyRIS folder: what is deleted, and that nothing else ever is."""

import os
import subprocess
import sys
import tempfile
import time

import pytest

from pyris.engine import alone, cleanup, helpers, journal

DAY = 86400
MINE = {
    "data/records/350/S1-T350012_ref_ch525.png": 700, "data/records/snapshots/20260101_100000_ch525.png": 500, "data/psf/2026-01-01_1/stack_ch525.tif": 900,
    "data/laser_power/20260101_100000.json": 21, "data/laser_power/laser_power_log.csv": 22, "data/mice/anna/an_1/pyRIS/places.json": 30, "data/quest_answers/a.json": 20, "data/behaviour_labels/side/1.png": 40, "data/lab-config/pyris/rigs/lab.yaml": 10,
    "data/shared/rig1/current_stackid.json": 10, "data/lost_frames/x.txt": 5, "data/stackid_test/0/1": 0, "data/S1-T1_ch525.wid": 3000, "data/new_kind/x": 7,
    "users/Anna/user.yaml": 11, "users/Anna/rig1-wf-2c/Anna.yaml": 12, "users/.deleted/Anna/rig1/old.yaml": 13, "models/spines/mine.onnx": 100,
    "rigs/rig1-wf-2c/galvo_calibration.yaml": 9, "logs/notes.txt": 8, "own/pyris_20200101_120000_1.log": 6, ".venv/lib/x.py": 50, "README.md": 4,
}


@pytest.fixture
def ended():
    """The number of a program that has ended."""
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait()
    return p.pid


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A pyRIS folder in which everything is a year old, and an own folder for temporary files."""
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setattr(cleanup, "_asked", -1.0)
    monkeypatch.setattr(helpers, "recording", lambda: False)
    monkeypatch.setattr(alone, "running", lambda *a: {})
    for name, size in MINE.items():
        old(tmp_path / "pyRIS" / name, size)
    return tmp_path / "pyRIS"


def old(path, size, days=365):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (time.time() - days * DAY,) * 2)
    return path


def test_only_log_files_and_what_ended_programs_left_can_go(root, ended):
    temp = root.parent / "temp"
    log, crash = (old(root / "logs" / f"pyris_20260101_120000_{ended}{end}", 60) for end in (".log", ".crash"))
    running = old(root / "logs" / f"pyris_20260101_120000_{os.getpid()}.log", 60)
    gone = [old(temp / f"pyris_3d_{ended}_abcd_123" / "images.npz", 100).parent, old(temp / f"pyris_quests_{ended}_abcdefgh" / "x" / "y", 10).parent.parent]
    before = old(temp / "pyris_cells_ab12cd34" / "images.npz", 100).parent  # of a version that did not write its number
    os.utime(before, (time.time() - 40 * DAY,) * 2)
    others = [old(temp / f"pyris_3d_{os.getpid()}_abcdefgh" / "x", 1), old(temp / "pyris_cells_zz12cd34" / "x", 1), old(temp / "pyris_notes" / "x", 1),
              old(temp / f"other_{ended}_abcdefgh" / "x", 1), old(temp / "pyris_alone" / "1_2.json", 1)]
    found = cleanup.look(root)
    assert {p for p, _ in found.leftovers} == {log, crash, *gone, before}
    assert found.can_go == 330 and cleanup.delete(found.leftovers) == 330
    assert not any(p.exists() for p in (log, crash, *gone, before))
    assert running.exists() and all(p.exists() for p in others)
    assert {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} == {*MINE, running.relative_to(root).as_posix()}
    assert cleanup.look(root).leftovers == []


def test_a_crash_that_can_still_be_reported_stays(root, ended, monkeypatch):
    log = old(root / "logs" / f"pyris_20260101_120000_{ended}.log", 60)
    monkeypatch.setattr(journal, "crashes", [(log, None)])
    assert cleanup.look(root).leftovers == []


def test_nothing_else_is_deleted_even_if_it_is_asked_for(root):
    names = [root / n for n in ("users/Anna/user.yaml", "data/S1-T1_ch525.wid", "data/records", "users", "data/laser_power", "data/laser_power/laser_power_log.csv")]
    assert cleanup.delete([(p, 1) for p in names]) == 0 and all(p.exists() for p in names)


def test_every_file_is_counted_once(root):
    parts = {p.name: p for p in cleanup.look(root).parts}
    assert sum(p.size for p in parts.values()) == sum(MINE.values()) and sum(p.files for p in parts.values()) == len(MINE)
    assert parts["Details of recordings, snapshots, 3D reconstructions"].size == 1200 and parts["Users and their profiles"].size == 36 and parts["Laser power logs"].size == 43
    assert parts["The program"].size == 50 and parts[cleanup.MOVIES_IN].movies == 3000


def test_links_are_not_followed(root, ended):
    outside = old(root.parent / "elsewhere" / "S1-T1.wid", 5000)
    left = root.parent / "temp" / f"pyris_3d_{ended}_abcdefgh"
    left.mkdir()
    try:
        for link in (root / "data" / "link", left / "link", root.parent / "temp" / f"pyris_3d_{ended}_hgfedcba"):
            link.symlink_to(outside.parent, target_is_directory=True)
    except OSError:
        pytest.skip("this user may not make links")
    found = cleanup.look(root)
    assert found.size == sum(MINE.values()) and [p for p, _ in found.leftovers] == [left]
    cleanup.delete(found.leftovers)
    assert not left.exists() and outside.exists()


def test_a_recording_comes_first(root, ended, monkeypatch):
    log = old(root / "logs" / f"pyris_20260101_120000_{ended}.log", 60)
    leftovers = cleanup.look(root).leftovers
    monkeypatch.setattr(helpers, "recording", lambda: True)
    with pytest.raises(InterruptedError):
        cleanup.look(root)
    assert cleanup.delete(leftovers) == 0 and log.exists()
    monkeypatch.setattr(helpers, "recording", lambda: False)
    monkeypatch.setattr(alone, "running", lambda *a: {7: [{}]})  # one that goes on after a crash of its program
    monkeypatch.setattr(cleanup, "_asked", -1.0)
    assert cleanup.delete(leftovers) == 0 and log.exists()


def test_the_start_deletes_nothing_and_tells_only_of_a_large_folder(root, ended, monkeypatch):
    said = []
    left = old(root.parent / "temp" / f"pyris_scale_{ended}_abcdefgh" / "x", 2000).parent
    log = old(root / "logs" / f"pyris_20260101_120000_{ended}.log", 60)
    cleanup.tell(lambda text, level: said.append((level, text)), root)
    assert not said
    monkeypatch.setattr(cleanup, "MUCH_GB", 1e-6)
    cleanup.tell(lambda text, level: said.append((level, text)), root)
    assert len(said) == 1 and said[0][0] == "WARN" and "The pyRIS folder has" in said[0][1] and "Settings, Clean up" in said[0][1]
    assert left.exists() and log.exists()
    found = cleanup.Found([cleanup.Part(cleanup.MOVIES_IN, "", root, 10 ** 10, 1, 10 ** 10)], [])
    assert "Choose a save folder on another drive" in found.problem()


def test_the_folders_of_jobs_can_be_told(root):
    for name in ("3d", "cells", "scale", "quests"):
        folder = helpers.scratch(name)
        assert cleanup._SCRATCH.fullmatch(os.path.basename(folder))[1] == str(os.getpid())
    assert cleanup.left_behind() == []


def test_the_window(root, ended, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.gui.clean_up import CleanUpDialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    look = cleanup.look
    monkeypatch.setattr(cleanup, "look", lambda: look(root))
    log = old(root / "logs" / f"pyris_20260101_120000_{ended}.log", 2000)

    def until(true):
        end = time.monotonic() + 10
        while not true():
            assert time.monotonic() < end
            app.processEvents()
            time.sleep(0.01)
    d = CleanUpDialog()
    d.show()
    until(lambda: d.part.found is not None)
    assert d.part.table.rowCount() == len(cleanup.KINDS) and "2 kB can be deleted" in d.part.status.text()
    d.part.delete_btn.click()
    until(lambda: d.part._thread is None)
    assert not log.exists() and d.part.status.text().startswith("2 kB deleted.") and not d.part.delete_btn.isEnabled()
    d.close()
