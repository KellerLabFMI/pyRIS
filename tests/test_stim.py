"""The Stim page and its modules: which pulses are given, by which computer, and when none are."""

import csv
import os
import time

import numpy as np
import pytest

from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.outside import Outside
from pyris.engine.auxrec.stim import AuxStim
from pyris.engine.config import REPO_ROOT, load_config, rig_files, shipped
from pyris.engine.events.control import BehaviourEvents
from pyris.engine.licks.control import LickTraining
from pyris.engine.stim.modules import MODULES
from pyris.engine.stim.pattern import Timing
from pyris.engine.waveforms import OutputLines
from test_rig_options import config as widefield
from test_rig_options import settle, start  # noqa: F401


def rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def until(done, seconds=20, step=lambda: None):
    end = time.time() + seconds
    while not done():
        assert time.time() < end, "too slow"
        step()
        time.sleep(0.01)


# ------------------------------------------------------------------ times
def test_bursts_and_trains():
    t = Timing(start_delay_s=1, pulse_ms=2, pulses_per_burst=3, intra_hz=50, inter_hz=5, train_on_s=0.4, train_off_s=0.6, trains=2)
    assert t.problems(1000) == []
    on, off = t.ticks(1000)
    assert on.tolist() == [1000, 1020, 1040, 1200, 1220, 1240, 2000, 2020, 2040, 2200, 2220, 2240]
    assert (off - on == 2).all()


@pytest.mark.parametrize("change, word", [
    (dict(pulse_ms=0), "length of a pulse"), (dict(pulse_ms=0.05), "shorter than one sample"), (dict(start_delay_s=-1), "before the start"),
    (dict(pulses_per_burst=3, intra_hz=1000), "does not fit"), (dict(pulses_per_burst=20, intra_hz=50), "too long"),
    (dict(train_on_s=0.2005, pulse_ms=2), "after its train"), (dict(inter_hz=0), "above 0"), (dict(pulse_ms=float("nan")), "not a number"),
    (dict(trains=10**7), "More than")])
def test_times_that_do_not_fit_are_refused(change, word):
    assert word in " ".join(Timing(**change).problems(1000))


@pytest.mark.parametrize("ms", [0.5, 250, 500, 1500])
def test_ect_is_one_shock_with_the_eeg_cut_off_around_it(ms):
    m = MODULES["ect"]
    assert m.defaults()["pulse_ms"] == 0 and m.problems(m.defaults(), {}, 1e4)  # no preset: it has to be entered
    s = {"start_delay_s": 2, "pulse_ms": ms}
    assert m.problems(s, {"eeg_off": "x"}, 1e4) == []
    e = m.edges(s, 1e4)
    assert [x.tolist() for x in e["trigger"]] == [[20000], [20000 + ms * 10]]
    assert [x.tolist() for x in e["eeg_off"]] == [[18000], [22000 + ms * 10]]
    assert "before the shock" in m.problems({"start_delay_s": 0.1, "pulse_ms": ms}, {"eeg_off": "x"}, 1e4)[0]


# ------------------------------------------------------------------ every setup
@pytest.mark.parametrize("rig", sorted(p.parent.relative_to(REPO_ROOT / "rigs").as_posix() for p in rig_files(REPO_ROOT / "rigs")))
def test_the_lines_of_a_setup_can_be_used_and_its_to_do_list_speaks_of_them(rig):
    from pyris.engine.auxrec.pulse_out import split_line
    cfg = load_config(str(REPO_ROOT / "rigs" / rig / "rig.yaml"))
    if "stim_lines" not in cfg:
        pytest.skip("no stimulation")
    todo = shipped(REPO_ROOT / "rigs" / rig / "TODO.md").read_text(encoding="utf-8")
    assert "**Stimulation (Stim page)**" in todo
    for key, entry in cfg["stim_lines"].items():
        for signal, line in entry.items():
            if signal != "from" and line:
                split_line(line)
                assert line in todo or line.split("/", 1)[1] in todo, (key, line)


# ------------------------------------------------------------------ widefield: part of the recording
def test_lines_and_arming(tmp_path, start):  # noqa: F811
    e = start(widefield(tmp_path))
    s = e.stim
    assert s.place("ect") == "aux" and not s.is_here("ect")
    with pytest.raises(RuntimeError, match="ECT is controlled on the Aux computer"):
        s.use("ect", True)
    used = OutputLines.from_config(e.cfg).used()
    taken = next(iter(used))
    for line, word in ((f"port0/line{taken}", "is the line of"), ("Dev1/port0/line9", "port0/line0"), ("port1/line0", "port0"), ("port0/line32", "port0")):
        with pytest.raises(ValueError, match=word):
            s.set_lines("ect", "imaging", trigger=line)
    assert s.place("ect") == "aux"  # nothing of it was kept
    with pytest.raises(ValueError, match="twice"):
        s.set_lines("ect", "imaging", trigger="port0/line20", eeg_off="port0/line20")
    s.set_lines("ect", "imaging", trigger="port0/line20", eeg_off="port0/line21")
    with pytest.raises(ValueError, match="of ECT"):
        s.set_lines("tms", "imaging", trigger="port0/line21")
    s.use("ect", True)
    with pytest.raises(ValueError, match="length of a pulse"):
        s.arm("ect")
    s.change("ect", start_delay_s=0.3, pulse_ms=10)
    s.arm("ect")
    s.change("ect", pulse_ms=20)
    assert not s.armed  # new times are looked at again
    s.arm("ect")
    s.set_lines("ect", "aux")
    assert not s.armed and not s.lines("ect")  # a line belongs to one board
    s.set_lines("dbs", "imaging")
    s.use("dbs", True)
    with pytest.raises(ValueError, match="not set"):
        s.arm("dbs")
    assert load_config(e.cfg["_path"])["stim_lines"]["dbs"]["from"] == "imaging"  # kept for the next start


def test_pulses_of_a_widefield_recording(tmp_path, start):  # noqa: F811
    e = start(widefield(tmp_path))
    s = e.stim
    s.set_lines("ect", "imaging", trigger="port0/line20", eeg_off="port0/line21")
    s.set_lines("tms", "imaging", trigger="port0/line22")
    for key in ("ect", "tms"):
        s.use(key, True)
    s.change("ect", start_delay_s=0.4, pulse_ms=50)
    s.change("tms", start_delay_s=0.1, pulse_ms=1, inter_hz=10, train_on_s=0.5)
    s.arm("tms")
    with pytest.raises(RuntimeError, match="ECT.*not armed"):
        e.start_recording(duration_s=1.0)
    s.arm("ect")
    with pytest.raises(ValueError, match="Record longer"):
        e.start_recording(duration_s=0.3)
    assert e.state != "recording" and s.armed == {"ect", "tms"}
    e.start_recording(duration_s=1.0)
    gen, rate = e.job["gen"], e.job["schedule"].sample_rate_hz
    with pytest.raises(RuntimeError, match="recording"):
        s.change("tms", pulse_ms=2)
    # what the board plays, whatever the size of its blocks
    n, size = gen.preroll + round(0.7 * rate), 7777
    whole = np.concatenate([gen.chunk(k, min(size, n - k))[0] for k in range(0, n, size)])
    assert e.wait_idle(40)["problems"] == []
    got = rows(next(tmp_path.rglob("*_estim.csv")))
    assert [r["signal"] for r in got if r["module"] == "ect"] == ["eeg_off", "trigger"]
    tms = [float(r["on_s"]) for r in got if r["module"] == "tms"]
    assert np.allclose(tms, 0.1 + np.arange(5) / 10, atol=2 / rate)
    assert all(r[k] for r in got for k in r if k.startswith("frame_"))
    assert s.armed == {"tms"}  # a shock is given once
    high = np.flatnonzero(whole >> 20 & 1)
    assert high[0] - gen.preroll == round(0.4 * rate) and len(high) == round(0.05 * rate)


def test_without_a_chosen_module_nothing_is_written(tmp_path, start):  # noqa: F811
    e = start(widefield(tmp_path))
    e.start_recording(duration_s=0.3)
    assert e.wait_idle(30)["problems"] == [] and not list(tmp_path.rglob("*_estim.csv"))


def test_not_with_a_camera_at_its_own_rate(tmp_path, start):  # noqa: F811
    cfg = widefield(tmp_path)
    e = start(cfg)
    e.stim.set_lines("tms", "imaging", trigger="port0/line22")
    cfg["board"]["frames_started_by"] = "camera"
    e.stim.use("tms", True)
    with pytest.raises(ValueError, match="own rate"):
        e.stim.arm("tms")
    with pytest.raises(ValueError, match="own rate"):
        e.stim.for_recording(100)


# ------------------------------------------------------------------ auxiliary computer: started by the start trigger
@pytest.fixture
def aux(tmp_path):
    engines = []

    def make(first_s=1.0, high_s=1.0, period_s=100.0):
        cfg = load_config(str(REPO_ROOT / "rigs" / "rig4-2p-aux" / "rig.yaml"))
        cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"), save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"),
                   min_free_disk_gb=0)
        cfg["simulation"].update(first_s=first_s, high_s=high_s, period_s=period_s)
        cfg["recorder"].update(pre_s=0.1, post_s=0.1)
        e = AuxRecEngine(cfg)
        engines.append(e)
        e.wait_ready()
        e.listen()
        until(lambda: e.listening and e.stim.high is False)
        return e
    yield make
    for e in engines:
        e.shutdown()


def words(e):
    return " ".join(str(line) for line in e.log)


def test_no_arming_without_a_known_start_signal(aux):
    e = aux(first_s=30)
    s = e.stim
    s.use("opto", True)
    with pytest.raises(ValueError, match="not on Dev2"):
        s.set_lines("tms", "aux", trigger="Dev1/port0/line1")
    with pytest.raises(ValueError, match="such as"):
        s.set_lines("tms", "aux", trigger="Dev2/port1/line1")  # port1 has no clock
    s.arm("opto")
    e.stop()
    until(lambda: not e.listening)
    until(lambda: not s.armed)
    with pytest.raises(RuntimeError, match="Listen first"):
        s.arm("opto")


def test_pulses_follow_the_start_trigger(aux, tmp_path):
    e = aux(first_s=2.0, high_s=1.0)
    s = e.stim
    s.set_lines("ect", "aux", trigger="Dev2/port0/line8", eeg_off="Dev2/port0/line9")
    for key in ("ect", "opto"):
        s.use(key, True)
    s.change("ect", start_delay_s=0.5, pulse_ms=100)
    s.change("opto", start_delay_s=0.1, train_on_s=0.2)
    s.arm("ect")
    s.arm("opto")
    until(lambda: e.recordings and list((tmp_path / "data").rglob("*_estim.csv")))
    got = rows(next((tmp_path / "data").rglob("*_estim.csv")))
    assert [(r["signal"], float(r["on_s"]), float(r["off_s"])) for r in got if r["module"] == "ect"] == [("eeg_off", 0.3, 0.8), ("trigger", 0.5, 0.6)]
    assert [float(r["on_s"]) for r in got if r["module"] == "opto"] == [0.1, 0.15, 0.2, 0.25]
    assert s.armed == {"opto"}
    ach = next((tmp_path / "data").rglob("*.ach")).read_text(encoding="utf-8")
    assert "pyris.stim.ect" in ach


def test_the_pulses_of_a_recording_that_could_not_be_completed_are_written_all_the_same(aux, tmp_path):
    e = aux(first_s=2.0, high_s=1.0)

    def broken(*args):
        raise RuntimeError("no such part")
    e.outside.complete = broken
    e.stim.use("opto", True)
    e.stim.change("opto", start_delay_s=0.1, train_on_s=0.2)
    e.stim.arm("opto")
    until(lambda: "could not be completed: no such part" in words(e) and list((tmp_path / "data").rglob("*_estim.csv")))
    assert not e.stim.runs


def test_chosen_but_not_armed_is_an_error(aux, tmp_path):
    e = aux()
    e.stim.use("opto", True)
    until(lambda: e.recordings)
    assert "No stimulation in this recording by Opto" in words(e)
    assert not list((tmp_path / "data").rglob("*_estim.csv"))


def fed(e, *parts):
    """The start signal by hand, in blocks as the board gives them: (high, seconds)."""
    s = e.stim
    e.listening = True
    s._forget_signal()
    level = np.concatenate([np.full(round(1000 * t), h, bool) for h, t in parts])
    for i in range(0, len(level), 50):
        s.feed(level[i:i + 50], 1000.0)


class Still:
    """A recorder that is asked nothing."""

    def __init__(self, cfg):
        self.cfg, self.state, self.listening, self.simulated, self.said, self.link = cfg, "idle", True, True, [], None

    def _msg(self, text, level="INFO"):
        self.said.append((level, text))


def equip(e):
    """Its parts, as the recorder has them."""
    e.stim, e.training, e.events, e.outside = AuxStim(e, 1.0), LickTraining(e), BehaviourEvents(e), Outside(e)
    return e


@pytest.fixture
def still(tmp_path):
    cfg = load_config(str(REPO_ROOT / "rigs" / "rig4-2p-aux" / "rig.yaml"))
    cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"))
    e = equip(Still(cfg))
    e.stim.use("opto", True)
    fed(e, (False, 0.1))
    e.stim.arm("opto")
    return e


def test_the_next_file_does_not_start_the_pulses_again(still, tmp_path):
    s = still.stim
    loads = []
    load = s.board.load
    s.board.load = lambda plays: (loads.append(1), load(plays))
    s.board.played = lambda: 100000  # the simulated board goes by the clock on the wall, which stands still here
    s.feed(np.ones(500, bool), 1000.0)
    run = s.run
    s.feed(np.zeros(10, bool), 1000.0)
    s.feed(np.ones(500, bool), 1000.0)
    assert s.run is run and len(run.rises) == 2 and not loads
    s.feed(np.zeros(900, bool), 1000.0)
    assert s.run is run
    s.feed(np.zeros(200, bool), 1000.0)
    assert s.run is None and loads == [1] and s.armed == {"opto"}
    # a pulse is in the file in which it began
    run.plays[0] = type(run.plays[0])("opto", "trigger", "Dev2/ao3", np.array([10000, 60000]), np.array([10500, 60500]))
    run.played = 100000
    s.file_saved(run.rises[0], tmp_path / "a", 1000.0)
    assert not list(tmp_path.glob("*_estim.csv"))
    s.file_saved(run.rises[1], tmp_path / "b", 1000.0)
    a, b = rows(tmp_path / "a_estim.csv"), rows(tmp_path / "b_estim.csv")
    assert [r["on_sample"] for r in a] == ["10000"] and [r["on_sample"] for r in b] == [str(60000 - 51000)]


def test_stop_stimulation_ends_the_pulses_and_keeps_what_was_given(still, tmp_path):
    s = still.stim
    s.feed(np.ones(100, bool), 1000.0)
    s.board.played = lambda: 106000  # 1.06 s: two pulses, at 1.0 and 1.05 s
    s.abort()
    assert not s.armed and not s.board.levels()
    s.feed(np.zeros(1100, bool), 1000.0)
    s.file_saved(s.runs[0].rises[0], tmp_path / "a", 1000.0)
    assert [r["on_s"] for r in rows(tmp_path / "a_estim.csv")] == ["1.000000", "1.050000"]


def test_a_board_that_saw_no_start_trigger_is_an_error(still):
    s = still.stim
    s.board.saw_start = lambda: None
    s.feed(np.ones(100, bool), 1000.0)
    s.feed(np.zeros(1100, bool), 1000.0)
    assert any(level == "ERROR" and "no pulses were given" in text for level, text in still.said)


def test_a_fault_of_the_board_never_reaches_the_recording(still):
    s = still.stim

    def broken():
        raise RuntimeError("cable")
    s.board.saw_start = broken
    s.feed(np.ones(100, bool), 1000.0)
    assert not s.armed and any(level == "ERROR" and "cable" in text for level, text in still.said)


def test_no_simulated_stimulation_in_a_real_recording(still):
    still.simulated = False
    still.stim._disarm("opto")
    with pytest.raises(ValueError, match="only simulated"):
        still.stim.arm("opto")


# ------------------------------------------------------------------ the page
def test_the_page_shows_controls_only_for_lines_of_this_computer(tmp_path, start):  # noqa: F811
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.gui.stim_page import StimPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = start(widefield(tmp_path))
    own = QtWidgets.QWidget()
    e.stim.add("opto")
    e.stim.add("tms")
    p = StimPage(e, {"opto": own})
    try:
        p.show()
        p.select("tms")
        app.processEvents()
        v = p.views["tms"]
        assert v.elsewhere.isVisible() and "on the Aux computer: control it there" in v.elsewhere.text()
        assert not v.controls.isVisible()
        v.place.setCurrentIndex(v.place.findData("imaging"))
        v._moved()
        v.edits["trigger"].setText("port0/line22")
        v._edited()
        v.apply_btn.click()
        app.processEvents()
        assert v.controls.isVisible() and not v.elsewhere.isVisible() and not v.arm_btn.isEnabled()
        assert not e.stim.uses("tms") and p.use_btns["tms"].text() == "Use" and "not used" in p.plot.getAxis("left")._tickLevels[0][-1][1]
        p.use_btns["tms"].click()
        assert e.stim.uses("tms") and p.use_btns["tms"].text() == "Leave out"
        v.arm_btn.click()
        assert e.stim.armed == {"tms"} and not v.boxes["pulse_ms"].isEnabled() and v.disarm_btn.isVisible()
        v.disarm_btn.click()
        v.boxes["pulse_ms"].setValue(3)
        assert e.cfg["stim"]["tms"]["pulse_ms"] == 3 and not e.stim.armed
        v.arm_btn.click()
        for _ in range(3):  # looking at modules changes nothing
            for key in p.keys:
                p.buttons[key].click()
                assert p.shown == key and e.stim.chosen() == ["opto", "tms"] and e.stim.armed == {"tms"}
        p.buttons["opto"].click()
        assert p.stack.currentWidget() is own and own.isEnabled()
        p.use_btns["opto"].click()
        assert not own.isEnabled() and not e.stim.uses("opto") and e.stim.armed == {"tms"}
        p.use_btns["tms"].click()  # leaves it out, and still shows the other one
        assert p.shown == "opto" and not e.stim.uses("tms") and not e.stim.armed
        p.use_btns["tms"].click()
        assert p.shown == "tms" and e.stim.uses("tms")
        p._fill_menu()
        next(a for a in p.add_menu.actions() if a.text().startswith("DBS")).trigger()
        assert p.shown == "dbs" and p.use_btns["dbs"].isHidden() and not p.use_btns["tms"].isHidden()  # its line is on the other computer
    finally:
        p.close()
        p.deleteLater()


def test_the_pulses_get_the_room_that_the_module_does_not_need(tmp_path, start):  # noqa: F811
    from PySide6 import QtWidgets

    from pyris.gui.stim_page import LINE, StimPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = start(widefield(tmp_path))
    e.stim.set_lines("ect", "imaging", trigger="port0/line22", eeg_off="port0/line23")
    e.stim.set_lines("tms", "imaging", trigger="port0/line24")
    for key in ("ect", "tms"):
        e.stim.add(key)
    e.stim.change("ect", pulse_ms=500.0)
    p = StimPage(e)
    try:
        p.resize(1300, 900)
        p.show()
        for key in ("ect", "tms"):
            p.select(key)
            for _ in range(5):
                app.processEvents()
            assert p.common.height() <= p.views[key].sizeHint().height() and [w for w in p.common.every if w.isVisible()] == [p.views[key]]
            assert p.plot.height() > 150
        names = p.plot.getAxis("left")._tickLevels[0]
        assert len(names) == 4 and p.plot.minimumHeight() >= 4 * LINE  # of Opto, ECT with its relay, and TMS; their names stay apart when the window is small
    finally:
        p.close()
        p.deleteLater()


def test_a_panel_of_a_device_is_shown_with_its_modules(tmp_path, start):  # noqa: F811
    from PySide6 import QtWidgets

    from pyris.gui.stim_page import StimPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = start(widefield(tmp_path))
    device = QtWidgets.QLabel("Micromanipulator")
    with pytest.raises(ValueError, match="no module"):
        StimPage(e, panels=[(QtWidgets.QLabel(), ("nonsense",))])
    p = StimPage(e, panels=[(device, ("dbs",)), (None, ("tms",))])
    try:
        p.show()
        for key in p.keys:
            p.select(key)
            app.processEvents()
            assert device.isVisible() == (key == "dbs")
    finally:
        p.close()
        p.deleteLater()


def test_a_setup_without_opto_does_not_offer_it(tmp_path, start):  # noqa: F811
    e = start(widefield(tmp_path, opto=False))
    assert e.stim.keys() == ["ect", "tms", "dbs", "transcranial", "ttis", "tdcs", "sound"]
