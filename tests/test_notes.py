"""Who has recorded what under a stack ID: engine/notes.py."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from pyris.engine import notes, recorded
from pyris.engine.files import stack_id_of
from pyris.engine import checksums
from pyris.engine.notes import Notes, folder_of, read

CFG = {"_path": "rigs/rig9-wf/rig.yaml", "auxrec": {"rig9-wf-aux": "aux"}}


def until(true, seconds=20):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end
        time.sleep(0.01)


def noted(engine, base, *folders):
    """An engine has signed in and out for this recording, and named exactly the files that are there. Used by the tests of all engines."""
    until(lambda: not engine.notes.waiting)
    note, = read(notes.LOCAL / "test", stack_id_of(base))
    assert note["finished"] and note["recording"] == base and note["kind"] == engine.notes.kind and note["started"]
    there = [p for f in folders for p in recorded.files_of(base, [f])]
    assert there and {f["name"]: f["blake3"] for f in note["files"]} == {p.name: checksums.of(p) for p in there}
    return note


@pytest.fixture
def busy():
    return []


@pytest.fixture
def imaging(own_notes, busy, monkeypatch):
    monkeypatch.setattr(Notes, "AGAIN_S", 0.05)
    monkeypatch.setattr(Notes, "LOOK_S", 0.05)
    said = []
    out = Notes("imaging", lambda text, level="INFO": said.append(text), rests=lambda: bool(busy))
    out.said = said
    return out


def test_a_program_signs_in_and_out(imaging, own_notes, tmp_path):
    imaging.sign_in(CFG, 350012, "S1-T350012", False, role="main")
    until(lambda: not imaging.waiting)
    first, = read(own_notes / "shared", 350012)
    assert not first["finished"] and first["role"] == "main" and first["expects"] == [{"kind": "auxiliary", "setup": "rig9-wf-aux"}]
    for name in ("S1-T350012_ch525.wid", "S1-T350012_ch525.wii", "S1-T350012.lvd", "S1-T3500123_ch525.wid", "S1-T350012_EEG.dat"):
        (tmp_path / name).write_bytes(name.encode())
    imaging.sign_out(CFG, 350012, "S1-T350012", [tmp_path, tmp_path, tmp_path / "nowhere"], ["a problem"], False)
    until(lambda: not imaging.waiting)
    note, = read(own_notes / "shared", 350012)
    assert note["finished"] and note["problems"] == ["a problem"] and note["stack_id"] == 350012 and note["kind"] == "imaging"
    assert [(f["name"], f["bytes"]) for f in note["files"]] == [("S1-T350012_ch525.wid", 20), ("S1-T350012_ch525.wii", 20)]  # not those of others
    assert note["files"][0]["blake3"] == checksums.of(tmp_path / "S1-T350012_ch525.wid")
    assert folder_of(own_notes / "shared", 350012) == own_notes / "shared" / "350" / "350012"
    assert not list((own_notes / "local").rglob("*.json")) and not imaging.said


def test_raw_files_with_an_ending_of_their_own(imaging, own_notes, tmp_path):
    (tmp_path / "S1-T7_ch525.raw").write_bytes(b"x")
    (tmp_path / "S1-T7_ch525.wii").write_text("[widefield config]\nRaw_ending = raw\n")
    (tmp_path / "S1-T7.raw").write_bytes(b"x")  # of the auxiliary recorder, as its settings file says
    (tmp_path / "S1-T7.ach").write_text('[main]\npyris.raw_ending = "raw"\n')
    imaging.sign_out(CFG, 7, "S1-T7", [tmp_path], [], False)
    until(lambda: not imaging.waiting)
    assert [f["name"] for f in read(own_notes / "shared", 7)[0]["files"]] == ["S1-T7_ch525.raw", "S1-T7_ch525.wii"]


def test_no_file_is_read_while_something_is_recorded(imaging, own_notes, busy, tmp_path):
    (tmp_path / "S1-T7_ch525.wid").write_bytes(b"x" * 100)
    busy.append(1)
    imaging.sign_in(CFG, 7, "S1-T7", False)
    imaging.sign_out(CFG, 7, "S1-T7", [tmp_path], [], False)
    until(lambda: read(own_notes / "shared", 7))  # that it takes part is known at once
    time.sleep(0.3)
    assert imaging.waiting and not read(own_notes / "shared", 7)[0]["finished"]
    busy.clear()
    until(lambda: not imaging.waiting)
    assert read(own_notes / "shared", 7)[0]["finished"]


def test_the_file_server_is_away(imaging, own_notes, tmp_path, monkeypatch):
    away = tmp_path / "server"
    monkeypatch.setattr(notes, "shared_folder", lambda: (away, False))
    imaging.sign_in(CFG, 7, "S1-T7", False)
    until(lambda: imaging.said)
    time.sleep(0.2)
    assert not away.exists() and len(imaging.said) == 1  # never made here, and said once
    waiting, = (own_notes / "local" / "waiting").glob("*.json")
    other = Notes("camera", rests=lambda: False)  # another program on this computer leaves it alone
    other.sign_in(CFG, 8, "S1-T8", True)
    until(lambda: not other.waiting)
    assert waiting.exists()
    away.mkdir()
    until(lambda: not imaging.waiting)
    assert read(away, 7) and not waiting.exists()


def test_what_waited_when_the_program_ended_is_sent_with_the_next_recording(imaging, own_notes, tmp_path, monkeypatch):
    away = tmp_path / "server"
    monkeypatch.setattr(notes, "shared_folder", lambda: (away, False))
    monkeypatch.setattr(imaging, "AGAIN_S", 1e6)
    imaging.sign_in(CFG, 7, "S1-T7", False)
    until(lambda: imaging.said)
    away.mkdir()
    after = Notes("imaging", rests=lambda: False)
    after.sign_in(CFG, 8, "S1-T8", False)
    until(lambda: not after.waiting)
    assert read(away, 7) and read(away, 8)


def test_a_full_disk_loses_no_note(imaging, own_notes, monkeypatch):
    """The disk of this computer takes nothing for a while. Told once, and each note comes afterwards."""
    full, real = [True], notes.write_text

    def write(file, text, *more, **about):
        if full:
            raise OSError(28, "No space left on device")
        return real(file, text, *more, **about)
    monkeypatch.setattr(notes, "write_text", write)
    for number in (350012, 350013):
        imaging.sign_in(CFG, number, f"S1-T{number}", False)
    until(lambda: imaging.said)
    time.sleep(0.3)  # several tries
    assert imaging.waiting and len(imaging.said) == 1 and "tried again" in imaging.said[0]
    assert not read(own_notes / "shared", 350012)
    full.clear()
    until(lambda: not imaging.waiting)
    assert [read(own_notes / "shared", n)[0]["recording"] for n in (350012, 350013)] == ["S1-T350012", "S1-T350013"]


def test_a_listener_signs_in_as_soon_as_it_knows_the_number(own_notes, monkeypatch):
    monkeypatch.setattr(Notes, "LOOK_S", 0.02)
    listener, look = Notes("auxiliary", rests=lambda: False), SimpleNamespace(done=threading.Event(), number=None)
    listener.sign_in(CFG, look, "", True)
    time.sleep(0.1)
    assert listener.waiting
    look.number = 12
    look.done.set()
    until(lambda: not listener.waiting)
    assert read(own_notes / "local" / "test", 12)[0]["kind"] == "auxiliary" and not (own_notes / "shared").exists()  # not one of the lab's numbers
    listener.sign_in(CFG, None, "", False)  # it never got one
    until(lambda: not listener.waiting)
    assert not (own_notes / "shared").exists()


def test_a_damaged_note_does_not_hold_up_the_others(imaging, own_notes):
    waiting = own_notes / "local" / "waiting"
    waiting.mkdir(parents=True)
    (waiting / "1_x_imaging_in.json").write_text("{")
    imaging.sign_in(CFG, 7, "S1-T7", False)
    until(lambda: not imaging.waiting)
    assert read(own_notes / "shared", 7) and (waiting / "1_x_imaging_in.damaged").exists()
    folder = folder_of(own_notes / "shared", 7)
    (folder / "y_camera_out.json").write_text("{")
    with pytest.raises(ValueError, match="y_camera_out.json cannot be understood"):
        read(own_notes / "shared", 7)


def test_two_windows_of_a_kind_on_one_computer_send_the_same_notes(imaging, own_notes, monkeypatch):
    """The other one has sent and removed a note between the look into the folder and the reading, or before the end of this one."""
    from pathlib import Path
    waiting, read_text = own_notes / "local" / "waiting", Path.read_text
    waiting.mkdir(parents=True)
    (waiting / "1_x_imaging_in.json").write_text("{}")

    def taken(path, *args, **kwargs):
        if path.name.startswith("1_"):
            path.unlink(missing_ok=True)
        text = read_text(path, *args, **kwargs)
        if path.parent == waiting:
            path.unlink()
        return text
    monkeypatch.setattr(Path, "read_text", taken)
    imaging.sign_in(CFG, 7, "S1-T7", False)
    until(lambda: not imaging.waiting)
    monkeypatch.undo()
    assert (own_notes / "shared").is_dir() and list((own_notes / "shared").rglob("*_in.json")) and not imaging.said


def test_every_kind_of_file_belongs_to_a_program():
    import re

    from test_recorded import NAMES
    ephys, camera = r"_EEG([._].*)?|_LFP([._].*)?|_patch([._].*)?|_DI[st]\.npy", r"[._](eye|eyeR|face)([._].*)?"
    for name in NAMES:
        end = name[len(recorded.base_of(name)):]
        whose = [k for k, v in {**notes.MINE, "ephys": ephys, "camera": camera}.items() if re.fullmatch(v, end, re.IGNORECASE)]
        assert whose or name.endswith("012.h5"), name  # that one is of combine.py


def test_no_folder_no_notes(imaging, own_notes, monkeypatch):
    monkeypatch.setattr(notes, "shared_folder", lambda: (None, False))
    imaging.sign_in(CFG, 7, "S1-T7", False)
    until(lambda: not imaging.waiting)
    assert not list(own_notes.rglob("*.json")) and json.dumps(imaging.said) == "[]"
