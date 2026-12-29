"""Folders of the mice: whose mouse it is, copying to the server, deleting on this computer."""

import copy
import os
import struct
import time

import numpy as np
import pytest

from pyris.engine import config
from pyris.engine.mousefolder import SUB, MouseFolders, check_mouse, initials
from pyris.engine.twophoton import irislist
from pyris.engine.twophoton.mouse import MousePlaces


@pytest.fixture
def folders(tmp_path):
    for user, mouse in (("marieque", "ME_261001_004"), ("mariexyz", "ME_261105_011"), ("tomasnow", "TS_261020_007")):
        (tmp_path / "nas" / user / mouse).mkdir(parents=True)
    return MouseFolders(tmp_path / "nas", tmp_path / "pc", 30)


def test_subject_id():
    assert check_mouse(" ab_261224_001 ") == ("AB_261224_001", True)
    assert check_mouse("AB_269924_001")[1] is False and check_mouse("M-7") == ("M-7", False)
    for wrong in ("", "..", "a/b", "a\\b", "CON", "x.", "a b"):
        with pytest.raises(ValueError):
            check_mouse(wrong)
    assert initials("marieque") == "ME" and initials("abc") == ""


def test_the_user_is_found_by_the_folder_and_only_suggested_by_the_initials(folders):
    f = folders.look("ts_261020_007")
    assert f.owners == ["tomasnow"] and f.server
    f = folders.look("ME_261224_020")  # new, and two users have these letters
    assert f.owners == [] and f.candidates == ["marieque", "mariexyz"]
    assert f.last == {"marieque": "ME_261001_004", "mariexyz": "ME_261105_011"}
    folders.make(f, "mariexyz")
    assert (folders.server / "mariexyz" / "ME_261224_020").is_dir()
    assert folders.look("ME_261224_020").owners == ["mariexyz"]  # never asked again
    f = folders.look("AN_261224_001")
    assert f.owners == f.candidates == []
    with pytest.raises(ValueError, match="AN"):
        folders.make(f, "tomasnow")
    folders.make(f, "annanoll")
    assert folders.look("AN_261224_001").owners == ["annanoll"]


def test_two_owners_are_both_given(folders):
    (folders.server / "mariexyz" / "ME_261001_004").mkdir()
    assert folders.look("ME_261001_004").owners == ["marieque", "mariexyz"]


def test_a_missing_server_folder_is_never_made(tmp_path):
    f = MouseFolders(tmp_path / "nas", tmp_path / "pc")
    found = f.look("AB_261224_001")
    assert not found.server and not (tmp_path / "nas").exists()
    f.make(found, "annab")
    assert f.look("AB_261224_001").owners == ["annab"] and not (tmp_path / "nas").exists()
    (tmp_path / "nas").mkdir()
    write(f, "annab", "AB_261224_001", "a.json")
    assert f.send() and (tmp_path / "nas" / "annab" / "AB_261224_001" / SUB / "a.json").exists()  # it came back


def write(f, user, mouse, name, data=b"x"):
    p = f.folder(user, mouse) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_files_wait_while_the_server_is_away_and_are_then_copied(folders):
    said, away = [], folders.server.with_name("away")
    folders.say = lambda text, level="INFO": said.append((level, text))
    p = write(folders, "tomasnow", "TS_261020_007", "a_rois.json", b"1")
    folders.server.rename(away)
    assert not folders.send() and "cannot be reached" in folders.error and folders.waiting() == [folders.rel(p)]
    assert not folders.send() and len(said) == 1  # told once
    away.rename(folders.server)
    there = folders.server / "tomasnow" / "TS_261020_007" / SUB / "a_rois.json"
    assert folders.send() and there.read_bytes() == b"1" and folders.waiting() == [] and len(said) == 2
    p.write_bytes(b"22")
    assert folders.waiting() and folders.send() and there.read_bytes() == b"22"
    assert MouseFolders(folders.server, folders.local).waiting() == []  # also known after a restart
    assert not list(folders.server.rglob("*.tmp"))


def test_files_of_a_mouse_that_is_somebody_elses_on_the_server_are_not_copied(folders):
    write(folders, "marieque", "ME_261105_011", "a_rois.json")
    write(folders, "tomasnow", "TS_261020_007", "a_rois.json")
    assert not folders.send() and "mariexyz" in folders.error
    assert not (folders.server / "marieque" / "ME_261105_011").exists()
    assert (folders.server / "tomasnow" / "TS_261020_007" / SUB / "a_rois.json").exists()


def test_only_old_files_that_are_on_the_server_are_deleted_here(folders):
    old, mouse = time.time() - 31 * 86400, ("tomasnow", "TS_261020_007")
    files = {n: write(folders, *mouse, n, n.encode()) for n in ("old.json", "new.json", "images/differs.png", "images/gone.png")}
    away = write(folders, "marieque", "ME_261001_004", "old.json")
    for n, p in files.items():
        if n != "new.json":
            os.utime(p, (old, old))
    os.utime(away, (old, old))
    assert folders.send()
    there = folders.server / mouse[0] / mouse[1] / SUB
    (there / "images" / "differs.png").write_bytes(b"other")
    (there / "images" / "gone.png").unlink()
    waits = write(folders, *mouse, "waits.json")
    os.utime(waits, (old, old))  # not on the server
    folders.open = ("marieque", "ME_261001_004")
    assert folders.clear() == 1
    assert not files["old.json"].exists() and (there / "old.json").exists()
    assert all(files[n].exists() for n in files if n != "old.json") and waits.exists() and away.exists()  # that mouse is in use
    folders.open = None
    assert folders.clear() == 1 and not (folders.local / "marieque").exists() and (folders.server / "marieque").exists()
    rel = f"{mouse[0]}/{mouse[1]}/{SUB}/old.json"
    assert folders.fetch(rel).read_bytes() == b"old.json" and rel not in folders.waiting()  # comes back when it is needed


def test_what_waits_here_is_not_replaced_by_the_file_on_the_server(folders):
    p = write(folders, "tomasnow", "TS_261020_007", "stage_x.yaml", b"1")
    folders.send()
    there = folders.server / folders.rel(p)
    there.write_bytes(b"2")
    assert folders.fetch(folders.rel(p)).read_bytes() == b"1" and folders.fetch(folders.rel(p), newest=True).read_bytes() == b"2"
    p.write_bytes(b"333")
    there.write_bytes(b"4")
    assert folders.fetch(folders.rel(p), newest=True).read_bytes() == b"333"


def test_without_a_server_nothing_is_deleted(tmp_path):
    f = MouseFolders(None, tmp_path)
    found = f.look("AB_261224_001")
    f.make(found, "annab")
    p = write(f, "annab", "AB_261224_001", "a.json")
    os.utime(p, (0, 0))
    assert f.send() and f.clear() == 0 and p.exists() and f.waiting() == [] and f.close() == 0


def test_another_server_gets_everything(folders, tmp_path):
    p = write(folders, "tomasnow", "TS_261020_007", "a.json")
    assert folders.send() and MouseFolders(folders.server, folders.local).waiting() == []
    (tmp_path / "new").mkdir()
    f = MouseFolders(tmp_path / "new", folders.local)
    assert f.waiting() == [f.rel(p)] and f.send() and (f.server / f.rel(p)).exists()
    (folders.local / "on_server.json").write_text('{"tomasnow/TS_261020_007/pyRIS/a.json": [1, 2]}', encoding="utf-8")  # as it was before
    assert MouseFolders(f.server, f.local).waiting() == [f.rel(p)]


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
def test_a_dummy_until_the_server_is_known(rig, tmp_path, monkeypatch):
    class Engine:
        simulated, _msg = False, lambda *a: None
        cfg = copy.deepcopy(config.defaults("twophoton"))  # the other tests use the same defaults
    given = config.read_yaml(config.REPO_ROOT / "rigs" / rig / "rig.yaml")
    Engine.cfg.update(mouse_folder=given["mouse_folder"], _path="", hardware={**Engine.cfg["hardware"], **given["hardware"]})
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    m = MousePlaces(Engine(), None)
    assert m.dummy and not m.test and not m.folders.server.exists() and m.folders._thread is None  # nothing before a mouse is typed in
    found = m.look("AB_261224_001")
    m.folders.make(found, "annab")
    p = write(m.folders, "annab", "AB_261224_001", "a.json")
    os.utime(p, (0, 0))
    assert m.folders.send() and (tmp_path / "data" / "mice_dummy_server" / m.folders.rel(p)).exists()
    assert m.folders.clear() == 0 and p.exists()  # the only computer that has it
    m.folders.close()
    Engine.cfg["mouse_folder"] = str(tmp_path)
    assert not MousePlaces(Engine(), None).dummy


def test_copying_in_the_background(folders):
    folders.start()
    write(folders, "tomasnow", "TS_261020_007", "a.json")
    folders.changed()
    assert folders.close() == 0
    assert (folders.server / "tomasnow" / "TS_261020_007" / SUB / "a.json").exists()


# ---------------------------------------------------------------------- lists of Iris
def tiff(path, image):
    data = image.astype("<u2").tobytes()
    tags = [(256, 4, 1, image.shape[1]), (257, 4, 1, image.shape[0]), (258, 3, 1, 16), (259, 3, 1, 1), (273, 4, 1, 8), (278, 4, 1, image.shape[0]),
            (279, 4, 1, len(data))]
    path.write_bytes(b"II*\0" + struct.pack("<I", 8 + len(data)) + data + struct.pack("<H", len(tags))
                     + b"".join(struct.pack("<HHII", *t) for t in tags) + b"\0" * 4)


def iris_list(folder, name="261113"):
    rows = ["-100.00\t 50.00\t 6000.00\t0\t0\t0\t11/13/2026 5:28:00 PM\tOrigin",
            "-140.50\t 60.00\t 6010.00\t-140\t60\t6010\t11/13/2026 5:17:34 AM\tV1",  # its relative columns are wrong
            "-90.00\t 50.00\t 5990.00\t10\t0\t-10\t11/13/2026 5:18:00 PM\tV1", *["\t".join("*" * 8)] * 17]
    (folder / name).write_bytes(("\r\n".join(rows) + "\r\n").encode())
    shots = folder / f"{name}_snapshots"
    shots.mkdir()
    tiff(shots / f"{name}-0.tif", np.arange(750 * 400).reshape(400, 750) % 500 + 32700)
    return folder / name


def test_a_list_of_iris(tmp_path):
    path = iris_list(tmp_path)
    (tmp_path / "261020").write_text("older")
    assert [p.name for p in irislist.lists(tmp_path)] == ["261113", "261020"] and irislist.lists(tmp_path / "none") == []
    with pytest.raises(RuntimeError, match="x, z"):
        irislist.read(path, {"x": "", "y": "same", "z": ""})
    origin, a, b = irislist.read(path, {"x": "same", "y": "opposite", "z": "same"})
    assert (origin.x, origin.y, origin.z) == (0, 0, 0) and origin.saved == "2026-11-13 17:28" and origin.image.shape == (400, 750)
    assert (a.name, a.x, a.y, a.z) == ("V1", -40.5, -10, 10) and a.saved == "2026-11-13 05:17" and a.image is None
    assert b.name == "V1 (2)" and b.x == 10
    assert origin.image[0, 0] == 0 and origin.image[0, 100] == 32  # 32768 is taken off, negative values are 0
    with pytest.raises(ValueError):
        irislist.read(tmp_path / "261020", {"x": "same", "y": "same", "z": "same"})
