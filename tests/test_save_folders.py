"""The save folder of every source of data: where it is, and that it is tried before a recording starts."""

import copy
import threading
import time

import pytest

from pyris.engine import files
from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.settings import AUXREC
from pyris.engine.files import FolderWatch, check_disks, check_folders, raw_folder


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


@pytest.fixture
def read_only(tmp_path, monkeypatch):
    """A folder that is there, but without the right to write (chmod does not do that for an administrator, nor on Windows)."""
    folder, write = tmp_path / "read only", files._try_writing
    folder.mkdir()

    def refuse(there):
        if there == folder:
            raise PermissionError(13, "Permission denied")
        write(there)
    monkeypatch.setattr(files, "_try_writing", refuse)
    return folder


def test_a_source_has_its_own_folder_or_the_save_folder(tmp_path):
    cfg = {"save_folder": str(tmp_path / "all"), "save_folders": {"eeg": str(tmp_path / "eeg"), "patch": " "}}
    assert raw_folder(cfg, "eeg") == tmp_path / "eeg"
    assert raw_folder(cfg, "patch") == raw_folder(cfg, "lfp") == raw_folder(cfg) == tmp_path / "all"
    assert raw_folder({"save_folder": str(tmp_path)}, "eeg") == tmp_path  # settings from before
    with pytest.raises(KeyError):  # not silently the common folder
        raw_folder(cfg, "EEG")
    with pytest.raises(ValueError, match="Enter a save folder"):  # it would be the folder of the program
        raw_folder({"save_folder": " "}, "eeg")


def test_folders_are_tried_and_left_clean(tmp_path, read_only):
    new = tmp_path / "a" / "b"
    assert check_folders([new, new]) is None and new.is_dir() and not list(new.iterdir())
    assert "cannot be written" in check_folders([new, read_only])
    (tmp_path / "file").write_text("x")
    assert "cannot be written" in check_folders([tmp_path / "file" / "in it"])


def test_free_space_does_not_hide_a_folder_without_the_right_to_write(tmp_path, read_only):
    assert check_disks([(tmp_path / "a", 0)], 0) is None
    assert "cannot be written" in check_disks([(read_only, 0)], 0)
    assert "cannot be written" in check_disks([(tmp_path / "a", 0)], 0, also=[read_only])


def test_a_file_server_that_does_not_answer_is_given_up(tmp_path, monkeypatch):
    answer = threading.Event()
    monkeypatch.setattr(files, "_try_writing", lambda folder: answer.wait(20))
    start = time.monotonic()
    assert "did not answer" in check_folders([tmp_path], seconds=0.2)
    assert time.monotonic() - start < 5
    answer.set()


def test_the_window_is_told_without_a_new_folder(tmp_path, read_only):
    watch, new = FolderWatch(), tmp_path / "not yet"
    until(lambda: watch.problem(new) == "" and new in watch._known)
    assert not new.exists() and watch.state(new, 0)[0] == "ok" and "reserve" in watch.state(new, 1e9)[1]
    until(lambda: "cannot be written" in watch.problem(read_only))
    assert watch.state(read_only, 0)[0] == "error"


def test_a_folder_that_works_again_is_noticed(tmp_path, read_only, monkeypatch):
    monkeypatch.setattr(FolderWatch, "AGAIN_S", 0.0)
    watch = FolderWatch()
    until(lambda: watch.problem(read_only))
    monkeypatch.setattr(files, "_try_writing", lambda folder: None)
    until(lambda: not watch.problem(read_only))


@pytest.fixture
def recorder(tmp_path):
    made = []

    def make():
        cfg = copy.deepcopy(AUXREC)
        cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / f"ids{len(made)}"), min_free_disk_gb=0)
        cfg["simulation"].update(first_s=2.0, high_s=3.0, period_s=6.0, speed=20.0)
        made.append(AuxRecEngine(cfg))
        made[-1].wait_ready()
        return made[-1]
    yield make
    for e in made:
        e.shutdown()


def test_the_recorder_does_not_listen_without_a_folder(recorder, read_only):
    e = recorder()
    e.cfg["save_folder"] = str(read_only)
    with pytest.raises(RuntimeError, match="cannot be written"):
        e.listen()
    assert not e.listening


def test_a_folder_entered_while_listening_counts_from_the_next_time(recorder, tmp_path):
    e = recorder()
    e.listen()
    e.cfg["save_folder"] = str(tmp_path / "later")
    until(lambda: e.recordings)
    assert (tmp_path / "data" / "S1-T1.lvd").exists() and not (tmp_path / "later").exists()
    e.stop()
    until(lambda: e.state == "idle")
    e.listen()
    until(lambda: e.recordings[-1]["folder"] == str(tmp_path / "later"))  # the last one from before can be told as finished only now
    assert all(r["folder"] == str(tmp_path / "data") for r in e.recordings[:-1])


def test_two_recorders_in_one_folder_lose_nothing(recorder, tmp_path):
    """Both follow the same leader and finish at the same moment with the same stack ID."""
    two = recorder(), recorder()
    for e in two:
        e.listen()
    until(lambda: all(e.recordings for e in two))
    for e in two:
        e.stop()
    until(lambda: all(e.state == "idle" for e in two))
    all_of_them = [r for e in two for r in e.recordings]
    bases = [r["base"] for r in all_of_them]
    assert len(set(bases)) == len(bases)
    for b in bases:
        assert (tmp_path / "data" / f"{b}.lvd").stat().st_size and (tmp_path / "data" / f"{b}.ach").stat().st_size


def test_a_file_server_that_hangs_does_not_hold_the_window(tmp_path, monkeypatch):
    """The thread of the window also looks after the recording that runs."""
    answer, usage = threading.Event(), files.shutil.disk_usage
    monkeypatch.setattr(files.shutil, "disk_usage", lambda folder: (answer.wait(30), usage(folder))[1])
    space = files.DriveSpace()
    start = time.monotonic()
    for _ in range(50):
        assert space.of(tmp_path)[1] is None
    assert time.monotonic() - start < 2
    answer.set()
    until(lambda: space.of(tmp_path)[1])
    monkeypatch.setattr(space, "FRESH_S", 0.0)  # and what is known is given at once, also if it hangs later
    answer.clear()
    start = time.monotonic()
    for _ in range(50):
        assert space.of(tmp_path)[1]
    assert time.monotonic() - start < 2
    answer.set()


def test_other_recordings_are_looked_after_while_a_folder_is_tried(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(files, "_try_writing", lambda folder: time.sleep(0.5))
    assert check_disks([(tmp_path, 0)], 0, meanwhile=lambda: calls.append(time.monotonic())) is None
    assert len(calls) > 5 and max(b - a for a, b in zip(calls, calls[1:])) < 0.3


def test_the_recorder_writes_on_while_the_free_space_is_not_known(recorder, tmp_path, monkeypatch):
    e, answer = recorder(), threading.Event()
    e.listen()
    monkeypatch.setattr(e, "_check_disk", lambda: answer.wait(30))
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"]
    answer.set()
