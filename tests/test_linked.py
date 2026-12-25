"""Recordings on the linked computers: who says where it saves, what is read, and that a recording there comes first."""

import json
import os
import socket
import subprocess
import sys
import time

import pytest

from pyris.engine import helpers, linked
from test_ephys_traces import aux, images, shown
from test_acquire_layout import window  # noqa: F401


def until(what, seconds=15, pump=time.sleep):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "took too long"
        pump(0.05)


def say(folder, computer="RIG-AUX", recording=False, count="1", **places):
    """What another computer writes. places: raw, records = (local, network)."""
    folder.mkdir(exist_ok=True)
    (folder / f"{computer}_aux.json").write_text(json.dumps({
        "computer": computer, "setup": "aux", "recording": recording, "count": count,
        "folders": [{"local": local, "network": str(network), "records": kind == "records"} for kind, (local, network) in places.items()]}), encoding="utf-8")


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(linked, "from_outside", lambda folder: str(folder))
    monkeypatch.setattr(helpers, "recording", lambda: False)
    made = []

    def one(name="main", simulated=False):
        path = tmp_path / "setups" / name / "rig.yaml"
        made.append(linked.Linked({"_path": str(path), "current_stack_id_file": str(tmp_path / "current.json")}, simulated))
        return made[-1]
    yield one
    for one_ in made:
        one_.close()


def test_how_a_folder_is_called_outside():
    shares = {"Data": "D:\\", "Raw": "D:\\Path", "Other": "E:\\Raw"}

    def path(folder, drives={}):
        return linked.network_path(folder, shares, drives, "nas")
    assert path("d:\\path\\a") == "\\\\nas\\Raw\\a" and path("D:\\Path2") == "\\\\nas\\Data\\Path2"
    assert path("E:\\Raw2") == path("C:\\Users") == ""
    assert path("\\\\server\\lab\\x") == "\\\\server\\lab\\x" and path("Z:\\a\\b", {"Z:": "\\\\server\\lab"}) == "\\\\server\\lab\\a\\b"


@pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("GITHUB_ACTIONS"), reason="shares a folder: only on GitHub's Windows")
def test_a_folder_that_windows_shares(tmp_path):
    (tmp_path / "x").mkdir()
    assert linked.from_outside(tmp_path / "x") == ""
    subprocess.run(["net", "share", f"pyristest={tmp_path}"], check=True, capture_output=True)
    try:
        far = linked.from_outside(tmp_path / "x")
        assert far.split("\\") == ["", "", socket.gethostname(), "pyristest", "x"] and os.path.isdir(far)
    finally:
        subprocess.run(["net", "share", "pyristest", "/delete", "/y"], check=True, capture_output=True)


def test_two_programs_find_each_other(make, tmp_path):
    for f in ("a", "b", "b_records"):
        (tmp_path / f).mkdir()
    a, b = make("a"), make("b")
    a.saves_to([tmp_path / "a"])
    b.saves_to([tmp_path / "b"], [tmp_path / "b_records"])
    until(lambda: a.folders() == [tmp_path / "b", tmp_path / "b_records"] and b.folders() == [tmp_path / "a"])
    assert a.records_of(tmp_path / "b") == tmp_path / "b_records" and a.records_of(tmp_path / "a") is None
    assert not a.recording() and a.words() == ("", "", "")  # both are on this computer
    test = make("c", simulated=True)
    test.saves_to([tmp_path])
    assert test.folder is None and test.folders() == [] and not test.recording()


def test_what_is_wrong_is_told(make, tmp_path):
    (tmp_path / "good").mkdir()
    a = make()
    say(a.folder, raw=("D:\\Raw", tmp_path / "good"))
    say(a.folder, "PC-OFF", raw=("D:\\Raw", tmp_path / "away"))
    say(a.folder, "PC-SHUT", raw=("D:\\Raw", ""))
    (a.folder / "PC-BAD_x.json").write_text("{", encoding="utf-8")
    a.saves_to([tmp_path])
    until(lambda: a.folders() and "cannot be reached" in a.words()[2])
    kind, words, more = a.words()
    assert (kind, words) == ("warning", "Some files cannot be read") and a.folders() == [tmp_path / "good"]
    assert "PC-SHUT: D:\\Raw is not shared" in more and f"RIG-AUX: {tmp_path / 'good'}" in more
    assert a.far(tmp_path / "good") and not a.far(tmp_path)
    for name in ("PC-OFF", "PC-SHUT"):
        (a.folder / f"{name}_aux.json").unlink()
    until(lambda: a.folders() and a.words()[:2] == ("idle", "Also from RIG-AUX"))


def test_a_recording_there_comes_first(make, tmp_path, monkeypatch):
    a, raw = make(), ("D:\\Raw", tmp_path)
    say(a.folder, raw=raw)
    a.saves_to([tmp_path / "own"])
    until(lambda: a.folders() and not a.recording())
    say(a.folder, raw=raw, recording=True, count="2")
    until(a.recording)
    assert a.words()[:2] == ("busy", "RIG-AUX records: nothing is read")
    monkeypatch.setattr(linked, "SILENT_S", 1.0)  # it was ended by force
    until(lambda: a.folders() and not a.recording())
    say(a.folder, raw=raw, recording=True, count="3")
    until(a.recording)
    say(a.folder, raw=raw, count="4")
    until(lambda: a.folders() and not a.recording())
    monkeypatch.setattr(linked, "UNSURE_S", 0.5)  # the common folder is away
    a.folder.rename(tmp_path / "gone")
    until(a.recording)


def test_a_recording_here_is_told(make, tmp_path, monkeypatch):
    a, on = make(), [False]
    monkeypatch.setattr(helpers, "recording", lambda: on[0])
    monkeypatch.setattr(linked, "TELL_S", 0.1)
    a.saves_to([tmp_path])

    def told():
        try:
            return json.loads((a.folder / a._file).read_text(encoding="utf-8"))
        except OSError:
            return {}
    until(lambda: told().get("recording") is False)
    on[0] = True
    until(lambda: told().get("recording") is True)
    count = told()["count"]
    until(lambda: told().get("count") != count)  # again and again
    on[0] = False
    until(lambda: told().get("recording") is False)
    monkeypatch.setattr(linked, "LOOK_S", 60.0)
    time.sleep(0.5)
    on[0] = True
    helpers.tell(a, True)  # Record is pressed: it does not wait for the next look
    until(lambda: told().get("recording") is True, seconds=2)
    helpers.tell(a, False)
    a.close()
    until(lambda: told().get("recording") is False)


def choose(page, base):
    """As with a click: `clicked` comes after the selection has changed."""
    row = next(k for k, x in enumerate(page._entries) if x["base"] == base)
    page.table.selectRow(row)
    page.table.cellClicked.emit(row, 0)


def test_the_viewer_reads_the_trigger_from_the_other_computer(window, tmp_path, make):  # noqa: F811
    """Nothing is entered in Settings. The other computer is found while a recording of this one is on screen already."""
    w, page, e = window, window.playback, window.playback.ephys
    far = tmp_path / "far"
    far.mkdir()
    images(tmp_path)
    aux(far)
    (far / "S1-T5_estim.csv").write_text("module,signal,on_s,off_s,shape,volts,current_ua\ntms,trigger,2.0,2.5,ttl,,\n")
    aux(far, "S1-T4")
    e.linked = make()
    e.linked.saves_to([tmp_path])
    shown(w, page)
    assert not e.names and page.table.rowCount() == 1
    say(e.linked.folder, raw=("D:\\Raw", far), recording=True)
    until(lambda: page.far_status.text() == "RIG-AUX records: nothing is read", pump=w.pump)
    assert not e.names  # it records
    say(e.linked.folder, raw=("D:\\Raw", far), count="2")
    until(lambda: page.table.rowCount() == 2, pump=w.pump)
    w.pump(0.5)
    assert not e.names and page._rec.base == "S1-T5"  # it was opened by itself: nothing is fetched for it
    choose(page, "S1-T5")
    until(lambda: e.names and page.stim_strips["dff"].rows, pump=w.pump)
    assert [r.name for r in page.stim_strips["dff"].rows] == ["TMS"] and page._rec.base == "S1-T5" and page.far_status.text() == "Also from RIG-AUX"
    until(lambda: e.data, pump=w.pump)
    # while that computer records nothing is read from it; what is on this one goes on
    say(e.linked.folder, raw=("D:\\Raw", far), recording=True, count="3")
    until(e.waits, pump=w.pump)
    assert not page._reads_from_recorder()
    row = next(k for k, x in enumerate(page._entries) if x["base"] == "S1-T4")
    page.table.selectRow(row)
    w.pump(1.0)
    assert page._reads_from_recorder() and page._rec is None
    say(e.linked.folder, raw=("D:\\Raw", far), count="4")
    until(lambda: page._rec is not None and page._rec.base == "S1-T4", pump=w.pump)


def test_the_box_includes_the_other_computer_or_not(window, tmp_path, make):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    far = tmp_path / "far"
    far.mkdir()
    images(tmp_path)
    images(far)  # the same channel: the own one counts
    (far / "S1-T5_ch525.wid").rename(far / "S1-T5_ch610.wid")
    (far / "S1-T5_ch525.wii").rename(far / "S1-T5_ch610.wii")
    images(far, "S1-T4")
    aux(far)
    e.linked = make()
    say(e.linked.folder, raw=("D:\\Raw", far))
    e.linked.saves_to([tmp_path])

    def together():
        return page._rec is not None and len(page._rec.movies) == 2 and e.data and page.table.rowCount() == 2
    there, e.linked = e.linked, None  # a window without linked computers has no box
    shown(w, page)
    assert not page.linked_box.isVisible()
    e.linked = there
    assert page.linked_box.isChecked()
    until(lambda: page.table.rowCount() == 2, pump=w.pump)
    choose(page, "S1-T5")
    until(together, pump=w.pump)
    assert page.linked_box.isVisible()
    assert {m.path.parent for m in page._rec.movies} == {tmp_path, far}
    page.linked_box.click()
    until(lambda: page._rec is not None and len(page._rec.movies) == 1 and page.table.rowCount() == 1, pump=w.pump)
    w.pump(1)
    assert not e.names and page.far_status.text() == "" and w.cfg["display"]["linked_computers"] is False and not e.others_record()
    page.linked_box.click()
    until(together, pump=w.pump)
    # one that only the other computer has goes from the screen with the box
    choose(page, "S1-T4")
    until(lambda: page._rec is not None and page._rec.base == "S1-T4", pump=w.pump)
    page.linked_box.click()
    w.pump(1)
    assert page._rec is None and page.table.rowCount() == 1 and not e.names


def test_no_image_is_read_from_a_computer_that_records(window, tmp_path, make):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    far, raw = tmp_path / "far", {}
    far.mkdir()
    images(tmp_path)
    images(far, "S1-T4")
    raw["raw"] = ("D:\\Raw", far)
    e.linked = make()
    say(e.linked.folder, **raw)
    e.linked.saves_to([tmp_path])
    until(lambda: e.linked.known() and e.linked.folders())
    w.nav.setCurrentRow(w.PAGES.index("Playback"))
    until(lambda: page.table.rowCount() == 2, pump=w.pump)
    w.pump(0.5)
    assert page._rec is None and page.player.recording is None and page.status.text().startswith("Click a stack ID")
    choose(page, "S1-T4")
    until(lambda: page._rec is not None and page._rec.base == "S1-T4", pump=w.pump)
    page._toggle_play()
    w.pump(0.3)
    say(e.linked.folder, recording=True, count="2", **raw)
    until(page.player.hold, seconds=2, pump=w.pump)
    w.pump(0.5)
    assert page._play_from is None and not page.player.busy()
    read, movie = [], page.player.recording.movies[0]
    movie.frame = lambda *a, **k: read.append(a)
    page._go(50)
    w.pump(1)
    assert not read
    choose(page, "S1-T5")  # on this computer: it can be opened
    until(lambda: page._rec is not None and page._rec.base == "S1-T5", pump=w.pump)
    choose(page, "S1-T4")
    w.pump(1)
    assert page._rec is None and "linked computer" in page.status.text()
    say(e.linked.folder, count="3", **raw)
    until(lambda: page._rec is not None and page._rec.base == "S1-T4", pump=w.pump)
