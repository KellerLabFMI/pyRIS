"""Tetrodes that are turned by hand: the log of a mouse, their depths, and what a recording gets of them."""

import copy
import datetime
import json
from types import SimpleNamespace

import pytest
from PySide6 import QtWidgets
from test_electrodes import make as make_engine, until  # noqa: F401
from test_ephys_window import make as make_window  # noqa: F401

from pyris.engine.config import SESSION_KEYS
from pyris.engine.ephys import drive as module
from pyris.engine.ephys.drive import Drive, electrodes_of, read_turns, turns_words
from pyris.engine.ephys.settings import ELECTRODES, check
from pyris.engine.mousefolder import MouseFolders
from pyris.engine.savefile import write_text

MOUSE = "AB_261224_001"


@pytest.fixture
def drive(tmp_path):
    """Gives a new one, as after a new start of the program."""
    made = []

    def of(setup="rig", **changes):
        cfg = {**copy.deepcopy(ELECTRODES), "_path": str(tmp_path / setup / "rig.yaml"), "_simulate": True, "test_mouse_folder": str(tmp_path / "mice"), **changes}
        cfg["tetrode_drive"]["on"] = True
        said = []
        d = Drive(cfg, lambda text, level="INFO": said.append((level, text)))
        d.said = said
        made.append(d)
        return d
    yield of
    for d in made:
        if d.used and not d.folders._end.is_set():
            d.folders.close(5)


def opened(d, mouse=MOUSE, user="anneb"):
    d.open(d.look(mouse), user)
    return d


def closed(d):
    """At the end of the program it waits only 2 s for the server: a slow computer needs longer, and the rest would be copied at the next start."""
    until(lambda: d.save_again() and not d.folders.waiting(), 60)
    assert d.close() == "All files are in place"


def depths(d):
    return [round(t.depth_um, 3) for t in d.table()]


@pytest.mark.parametrize("text, turns", [("1/8", 0.125), (" 1 1/4 ", 1.25), ("0.25", 0.25), ("0,25", 0.25), ("2", 2.0), (".5", 0.5)])
def test_turns_are_typed_as_they_are_done(text, turns):
    assert read_turns(text) == turns


@pytest.mark.parametrize("text", ["", "0", "0/8", "1/0", "-1/8", "an eighth", "21", "1/8/2", "nan", "1 1"])
def test_what_is_no_number_of_turns_is_refused(text):
    with pytest.raises(ValueError, match="number"):
        read_turns(text)


def test_turns_in_words():
    assert [turns_words(t) for t in (0, 0.125, 1, 3.375, -0.25, 1 / 3, 0.03)] == ["0", "1/8", "1", "3 3/8", "-1/4", "1/3", "0.03"]


def test_depth_is_the_sum_of_all_days_and_setups(drive, tmp_path, monkeypatch):
    first = opened(drive("one"))
    assert first.log.begin is None and first.table() == [] and first.record() is None
    first.begin(30, 320, 100)
    first.turn(["Tetrode 1", "Tetrode 30"], 0.5)
    first.turn(["Tetrode 1"], -0.125)
    assert len(first.table()) == 30 and depths(first)[:2] == [220, 100] and depths(first)[29] == 260
    closed(first)
    written = {p.name: p.read_bytes() for p in (tmp_path / "mice" / "server").rglob("*_tetrodes.json")}
    assert len(written) == 1

    class Tomorrow(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz) + datetime.timedelta(days=1)

    class Day(datetime.date):
        @classmethod
        def today(cls):
            return super().today() + datetime.timedelta(days=1)
    monkeypatch.setattr(module, "datetime", SimpleNamespace(datetime=Tomorrow, date=Day))
    second = opened(drive("two"))
    assert depths(second)[0] == 220 and second.table()[0].today == 0 and second.table()[0].turns == 0.375
    second.turn(["Tetrode 1"], 1)
    assert second.table()[0].today == 1 and depths(second)[0] == 540
    closed(second)
    after = {p.name: p.read_bytes() for p in (tmp_path / "mice" / "server").rglob("*_tetrodes.json")}
    assert len(after) == 2 and written.items() <= after.items()  # an earlier day is never written again
    assert depths(opened(drive("one")))[0] == 540


def test_a_wrong_entry_is_taken_back_and_stays_in_the_file(drive):
    d = opened(drive())
    d.begin(4, 250)
    d.turn(["Tetrode 2"], 2)
    wrong = d.log.entries[-1]["number"]
    d.turn(["Tetrode 2"], 0.25)
    d.take_back(wrong)
    assert depths(d) == [0, 62.5, 0, 0]
    with pytest.raises(ValueError, match="does not count already"):
        d.take_back(wrong)
    with pytest.raises(ValueError, match="later entries first"):
        d.take_back(d.log.begin["number"])
    closed(d)
    again = opened(drive())
    assert depths(again) == [0, 62.5, 0, 0] and wrong in [e["number"] for e in again.log.entries]


def test_a_known_depth_counts_from_then_on(drive):
    d = opened(drive())
    d.begin(2, 250)
    d.turn(["Tetrode 1"], 1)
    d.set_depth(["Tetrode 1"], 400)
    d.turn(["Tetrode 1"], 1)
    assert depths(d) == [650, 0] and d.table()[0].turns == 2


def test_another_screw_changes_no_depth_of_before(drive):
    d = opened(drive())
    d.begin(1, 250)
    d.turn(["Tetrode 1"], 1)
    d.take_back(d.log.entries[-1]["number"])
    d.take_back(d.log.begin["number"])
    assert d.log.begin is None
    d.begin(1, 300)
    d.turn(["Tetrode 1"], 1)
    assert depths(d) == [300]


@pytest.mark.parametrize("do, words", [
    (lambda d: d.turn(["Tetrode 1"], 0), "above 0"),
    (lambda d: d.turn(["Tetrode 1"], 21), "at most 20"),
    (lambda d: d.turn(["Tetrode 1"], float("nan")), "number"),
    (lambda d: d.turn([], 1), "Choose a tetrode"),
    (lambda d: d.turn(["Tetrode 9"], 1), "has no Tetrode 9"),
    (lambda d: d.set_depth(["Tetrode 1"], 1e6), "depth"),
    (lambda d: d.begin(4, 250), "begun already"),
])
def test_what_makes_no_sense_is_refused(drive, do, words):
    d = opened(drive())
    d.begin(4, 250)
    with pytest.raises(ValueError, match=words):
        do(d)
    assert len(d.log.entries) == 1


def test_nothing_begins_without_a_mouse_or_a_known_screw(drive):
    d = drive()
    with pytest.raises(ValueError, match="No subject"):
        d.begin(4, 250)
    opened(d)
    for count, um in ((0, 250), (4, 0), (4, None), (129, 250)):
        with pytest.raises(ValueError):
            d.begin(count, um)
    with pytest.raises(ValueError, match="has not begun"):
        d.turn(["Tetrode 1"], 1)


def test_a_disk_that_is_full_gets_the_entries_later(drive, monkeypatch):
    d = opened(drive())
    d.begin(1, 250)
    until(d.save_again)

    def full(*_, **__):
        raise OSError("disk full")
    monkeypatch.setattr(module, "write_text", full)
    d.turn(["Tetrode 1"], 1)
    until(lambda: d.error)
    assert depths(d) == [250] and [t for t in d.said if t[0] == "ERROR"]
    with pytest.raises(RuntimeError, match="could not be saved: disk full"):
        d.close()
    opened(d, "AB_261224_002")  # they are not forgotten with another mouse
    monkeypatch.setattr(module, "write_text", write_text)
    monkeypatch.setattr(module, "AGAIN_S", 0)
    until(d.save_again)
    assert not d.error and depths(opened(d)) == [250]


def test_the_server_is_away(drive, monkeypatch):
    d = opened(drive())
    d.begin(1, 250)
    closed(d)

    def away(self):
        raise RuntimeError("away")
    with monkeypatch.context() as m:
        m.setattr(MouseFolders, "_root", away)
        d = opened(drive())
        assert not d.server and not d.record()["complete"]
        d.turn(["Tetrode 1"], 1)
        assert depths(d) == [250]
        until(d.save_again)  # it is written in a thread, and the next one reads the file
    d = opened(drive())
    assert d.server and depths(d) == [250]


def test_a_file_that_cannot_be_read_gives_no_wrong_depth(drive, tmp_path):
    d = opened(drive())
    d.begin(1, 250)
    closed(d)
    for path in (tmp_path / "mice").rglob("*_tetrodes.json"):
        path.write_text("{", encoding="utf-8")
    d = drive()
    with pytest.raises(RuntimeError, match="depths are not known"):
        opened(d)
    assert d.mouse == "" and d.record() is None


def test_which_electrodes_a_tetrode_has():
    cfg = copy.deepcopy(ELECTRODES)
    assert electrodes_of(cfg, 2) == ["CH5", "CH6", "CH7", "CH8"] and electrodes_of(cfg, 100) == []
    cfg["event_detectors"] = [{"name": "Tetrode 2", "kind": "spikes", "channel": "CH1, CH3"}]
    assert electrodes_of(cfg, 2) == ["CH1", "CH3"]


def test_it_is_off_unless_somebody_switches_it_on():
    from pyris.engine.config import load_config
    from pyris.engine.ephys import host
    for name, rig in host.setups().items():
        cfg = load_config(rig.path)
        assert not cfg.get("tetrode_drive", {}).get("on"), name
    assert "tetrode_drive" not in SESSION_KEYS  # Settings keeps it
    cfg = copy.deepcopy(ELECTRODES)
    cfg["tetrode_drive"]["um_per_turn"] = 0
    with pytest.raises(ValueError, match="one turn"):
        check(cfg)


def recorded(e, folder, count):
    until(lambda: e.latest(0.2, 100, [0])[2] > 0.3 * e.rate)
    e.record()
    until(lambda: e.state == "recording")
    yield
    e.end_recording()
    until(lambda: len(e.recordings) == count and e.state == "live")
    e.settle()
    yield json.loads(next(folder.rglob(f"{e.recordings[-1]['base']}_tetrode_ephys.json")).read_text(encoding="utf-8"))


def test_each_recording_has_the_depths(make_engine, tmp_path):  # noqa: F811
    e = make_engine(started_by="here", file_ending="tetrode", recorder={"pre_s": 0.1, "post_s": 0.1}, tetrode_drive={"on": True},
                    test_mouse_folder=str(tmp_path / "mice"))
    e.listen()
    steps = recorded(e, tmp_path / "records", 1)
    next(steps)
    about = next(steps)
    assert about["tetrodes"] == {"at_start": None, "at_end": None} and about["problems"] == []
    assert any("no log of a subject is open" in text for _, _, text in e.log)
    opened(e.drive).begin(8, 320)
    e.drive.turn(["Tetrode 2"], 0.25)
    steps = recorded(e, tmp_path / "records", 2)
    next(steps)
    e.drive.turn(["Tetrode 2"], 0.25)  # during the recording
    about = next(steps)["tetrodes"]
    assert [about[k]["tetrodes"][1]["depth_um"] for k in ("at_start", "at_end")] == [80, 160]
    assert about["at_end"]["mouse"] == MOUSE and about["at_end"]["tetrodes"][1]["electrodes"] == ["CH5", "CH6", "CH7", "CH8"]


def test_the_log_of_another_mouse_is_not_saved_with_a_recording(drive):
    class Program:
        cfg = {"mouse_folder": ""}

        class engine:
            session = {"subject_id": MOUSE.lower()}
    d = opened(drive())
    d.begin(1, 250)
    d.host = Program
    assert d.record()["mouse"] == MOUSE
    Program.engine.session = {"subject_id": "AB_261224_002"}
    assert d.record() is None
    Program.engine.session = {}
    assert d.record() is not None


def test_turns_are_entered_in_the_window(make_window, tmp_path, monkeypatch):  # noqa: F811
    from pyris.gui.twophoton import mouse_field
    monkeypatch.setattr(mouse_field.OwnerDialog, "exec", lambda self: self.user.setEditText("anneb") or QtWidgets.QDialog.DialogCode.Accepted)
    w = make_window(ELECTRODES, file_ending="tetrode", hardware={"electrodes": "simulated", "lines": "none"}, test_mouse_folder=str(tmp_path / "mice"))
    tab = w.part_names.index("Depth")
    w.until(lambda: w.engine.about)
    assert not w.parts.isTabVisible(tab) and not w.engine.drive.used
    w.cfg["tetrode_drive"].update(on=True, tetrodes=30, um_per_turn=320)  # as Settings does it
    w.until(lambda: w.parts.isTabVisible(tab))
    w.parts.setCurrentIndex(tab)
    p, d = w.drive, w.engine.drive
    p.id.setText(MOUSE)
    p.open_btn.click()
    w.until(lambda: p.first.isVisible())
    assert (p.count.value(), p.pitch.value()) == (30, 320) and not p.now.isVisible()
    p.begin_btn.click()
    assert p.now.isVisible() and p.table.rowCount() == 30 and not p.deeper_btn.isEnabled()
    p.table.selectRow(2)
    p.amount.setEditText("1/4")
    p.deeper_btn.click()
    assert depths(d)[2] == 80 and p.table.item(2, 4).text() == "80 µm" and p.done.text() == "Tetrode 3: 1/4 deeper, now at 80 µm"
    assert p.chosen() == ["Tetrode 3"] and p.list.rowCount() == 1  # of the chosen one
    p.up_btn.click()
    assert depths(d)[2] == 0 and p.list.item(0, 2).text() == "1/4 back up"
    p.list.selectRow(0)
    p.back_btn.click()
    assert depths(d)[2] == 80 and p.list.item(0, 2).text() == "1/4 back up (taken back)" and not p.back_btn.isEnabled()
    monkeypatch.setattr(QtWidgets.QInputDialog, "getDouble", lambda *a, **k: (500.0, True))
    p.set_btn.click()
    assert depths(d)[2] == 500
    p.amount.setEditText("a bit")
    p.deeper_btn.click()
    assert "no number of turns" in w.problem_text() and depths(d)[2] == 500
    p.table.clearSelection()
    assert p.list.rowCount() == 4 and p.list.item(3, 1).text() == "All"
    w.until(lambda: p.state.text().startswith(f"{MOUSE}: the depths are saved"))
