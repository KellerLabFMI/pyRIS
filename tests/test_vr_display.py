"""The process that draws, here without a process: what goes to the outputs with each picture, and what happens when a device fails while it runs."""

import copy
import queue
import time
from types import SimpleNamespace

import pytest

from pyris import drivers
from pyris.engine.vr import display, runs
from pyris.engine.vr.engine import VREngine
from pyris.engine.vr.settings import VR
from pyris.engine.vr.stimuli import GREY
from test_vr import until


class Screen:
    """Takes no time; `broken` lets the next picture fail."""
    waits, period_s, broken = True, 1 / 60, ""

    def __init__(self, cfg=None):
        self.pictures, self.closed = [], False

    def show(self, picture):
        if self.broken:
            raise RuntimeError(self.broken)
        self.pictures.append(picture)

    def close(self):
        self.closed = True


class Board:
    """Analog and digital outputs, and the inputs of the ball. `broken`: the names of what fails."""

    def __init__(self):
        self.volts, self.on, self.history, self.broken = [], [], [], set()
        self.position = 0.0

    def _do(self, name):
        if name in self.broken:
            raise RuntimeError(f"{name}: board unplugged")

    def write(self, volts):
        self._do("write")
        self.volts = volts
        self.history.append(volts)

    def switch(self, on):
        self._do("switch")
        self.on = on

    def read(self):
        self._do("read")
        return self.position

    def read_named(self, falling=False):
        self._do("read")
        return {"position": self.position, "turn": 0.0, "trigger": 0.0}

    def close(self):
        self._do("close")


@pytest.fixture
def d(monkeypatch):
    """A Display with devices that stand still until they are asked."""
    cfg = copy.deepcopy(VR)
    cfg["marker"]["lines"] = ["Dev1/ao0"]
    cfg["gratings"].update(gap_s=[0.0, 0.0], stimulus_s=[10.0, 10.0])
    board, screen = Board(), Screen()
    monkeypatch.setattr(drivers, "connect", lambda cfg, kind: (screen if kind == "vr_screen" else board, f"a {kind}", ""))
    events, seen = queue.Queue(), []
    d = display.Display(cfg, queue.Queue(), events, display.Shared(SimpleNamespace(Array=lambda t, n, lock: [0.0] * n)), SimpleNamespace(put=seen.append))
    d.board, d.screen, d.seen = board, screen, seen
    d.told = lambda: [events.get() for _ in range(events.qsize())]
    d.open()
    assert d.told() == [("opened", {k: f"a {k}" for k in display.KINDS}, {})]
    return d


def show(d, kind, **cfg):
    d.cfg[kind].update(cfg)
    assert d._command("show", {"stimulus": kind}, None)


def draw(d):
    """The next picture, as fast as it goes. Returns it."""
    d._picture(time.perf_counter() - d.screen.period_s)
    return d.screen.pictures[-1]


def is_grey(d, picture):
    return picture["scene"] == GREY and picture["blank"] == pytest.approx(d.cfg["screen"]["background"] / 255)


def test_the_marker_is_on_while_a_grating_is_and_off_after_stop(d):
    assert is_grey(d, draw(d)) and not d.shared.get()["showing"]
    show(d, "gratings")
    until(lambda: draw(d) and d.board.volts != [0.0], 5)
    assert not is_grey(d, d.screen.pictures[-1]) and d.shared.get()["on"] == 1 and d.seen[-1] is d.screen.pictures[-1]
    d._command("blank")
    assert d.board.volts == [0.0] and is_grey(d, draw(d)) and not d.shared.get()["showing"]


def test_the_outputs_are_set_only_when_they_change(d):
    d._mark({"Dev1/ao0": 2.0})
    d._mark({"dev1/AO0": 2.0})  # the same line
    d._mark({})
    assert d.board.history == [[2.0], [0.0]]
    d.board.broken = {"write"}
    with pytest.raises(RuntimeError):
        d._mark({"Dev1/ao0": 3.0})
    d.board.broken = set()
    d._mark({})  # what the board has is not known after a failure: it is set once more
    assert d.board.history == [[2.0], [0.0], [0.0]]


def test_an_output_that_fails_stops_the_stimulus_and_the_screen_goes_grey(d):
    show(d, "gratings")
    d.board.broken = {"write"}
    until(lambda: draw(d) and not d.showing, 5)
    assert [e for e in d.told() if e[0] != "log"] == [("stopped", "write: board unplugged")]
    assert is_grey(d, draw(d)) and not d.shared.get()["showing"] and not d.told()  # said once


def test_a_position_that_cannot_be_read_stops_the_tunnel_at_once(d):
    show(d, "tunnel")
    assert not is_grey(d, draw(d))
    d.board.broken = {"read"}
    assert is_grey(d, draw(d))  # not the last place, as if the mouse stood still
    assert d.told() == [("stopped", "read: board unplugged")]


def test_no_reward_stays_on_when_the_board_fails(d):
    d.cfg["tunnel_2d"]["reward_line"] = "Dev1/port0/line0"
    show(d, "tunnel_2d")
    d._command("reward")
    draw(d)
    assert d.board.on == [True]
    d.board.broken = {"read"}
    draw(d)
    assert d.board.on == [False] and ("stopped", "read: board unplugged") in d.told()


def test_late_pictures_are_counted_only_while_a_stimulus_is_shown(d):
    def count(took, showing="gratings"):
        d._count(time.perf_counter(), took / 60, 1 / 60, 0.004, showing)
        return d.shared.get()["late"]
    d.showing = "gratings"
    assert count(5) == 0  # the first one: it waited for the stimulus, not for the screen
    assert count(1) == 0 and count(1.4) == 0
    assert count(2) == 1 and count(4) == 4  # one, then three more
    assert [e for e in d.told() if e[0] == "late"] == [("late", 1), ("late", 3)] and d.shared.get()["slowest_ms"] == pytest.approx(4)
    d.showing = ""
    assert count(9, "") == 4 and d.shared.get()["slowest_ms"] == 0


def test_what_cannot_be_closed_is_told_and_the_others_are_closed(d):
    d.board.broken = {"close"}
    assert d.close() == "vr_marker: close: board unplugged; vr_position: close: board unplugged"
    assert d.screen.closed and not d.devices


def test_only_what_is_missing_is_opened_again(d, monkeypatch):
    asked = []

    def connect(cfg, kind):
        asked.append(kind)
        raise RuntimeError("not there")
    monkeypatch.setattr(drivers, "connect", connect)
    d.devices.pop("vr_marker")
    d.labels.pop("vr_marker")
    d._command("open")
    assert asked == ["vr_marker"] and d.told() == [("opened", {k: f"a {k}" for k in ("vr_screen", "vr_position")}, {"vr_marker": "not there"})]


def test_the_screen_that_was_left_is_closed_also_if_the_next_one_fails(d, monkeypatch):
    class Missing(Screen):
        def open(self):
            raise RuntimeError("no screen 3")
    made = []
    monkeypatch.setattr(drivers, "load", lambda *a: lambda cfg: made.append(Missing()) or made[-1])
    d._command("move", {"monitor": 3}, True)
    assert d.screen.closed and made[0].closed and "vr_screen" not in d.devices and d.told()[-1][2] == {"vr_screen": "no screen 3"}


def test_the_place_of_the_picture_changes_with_the_next_one(d):
    d.cfg["screen"].update(background=51)
    assert is_grey(d, draw(d)) and d.screen.pictures[-1]["blank"] == pytest.approx(0.2)
    before = d.screen.pictures[-1]
    d._command("screen", {"centre_x": 0.25, "rotate_deg": 90, "background": 102})
    after = draw(d)
    assert after["centre"] == (0.25, before["centre"][1]) and after["oriented"] != before["oriented"] and after["blank"] == pytest.approx(0.4)


def test_the_dots_that_were_shown_are_told_with_their_marker_and_the_end_is_grey(d):
    show(d, "sparse_noise", total_s=1.0, frame_s=0.4)
    n, told = d.noise, []
    for at in (0.0, 0.1, 0.41, 0.81):
        picture, (marks,) = d._what(100 + at)
        new = [e[1] for e in d.told() if e[0] == "noise"]
        told += new
        assert new == ([] if at == 0.1 else [n.dots]) and picture == n.picture()
        assert marks == {"Dev1/ao0": 0.0 if at == 0.1 else n.volts()} and d.shared.get()["shown"] == len(told)
    picture, marks = d._what(101.0)
    assert is_grey(d, picture) and d.told() == [("finished",)] and d.showing == "" and len(told) == 3


def test_the_process_ends_with_the_reason_and_everything_closed(d, monkeypatch):
    d.commands.put(("show", {"stimulus": "tunnel"}, None))
    d.screen.broken = "graphics card lost"
    monkeypatch.setattr(display, "Display", lambda *a: d)
    display.run(d.cfg, d.commands, d.events, d.shared, None)
    assert d.told()[-1] == ("ended", "graphics card lost") and d.screen.closed and not d.devices


# ------------------------------------------------------------------ what the engine makes of it
@pytest.fixture
def engine(tmp_path):
    cfg = copy.deepcopy(VR)
    cfg["stimulus_file"] = str(tmp_path / "vr.json")
    e = VREngine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def errors(e):
    return [text for _, level, text in e.log if level == "ERROR"]


def test_a_stimulus_that_stopped_is_told_and_ends_in_the_vrd_file(engine):
    e = engine
    e.cfg["stimulus"] = "tunnel_2d"
    e.start()
    began = time.time()
    e._events.put(("stopped", "board unplugged"))
    until(lambda: e.state == "idle")
    assert errors(e) == ["The stimulus has stopped: board unplugged"]
    until(lambda: any(r["until"] for r in runs.shown(e.runs.file, 0, began + 100)))  # the run is written a little later
    assert not runs.shown(e.runs.file, time.time(), time.time() + 1)  # a recording that starts now gets nothing of it


def test_what_is_missing_keeps_only_the_stimuli_away_that_need_it(engine):
    e = engine
    e.errors = {"vr_position": "no such line"}
    e.cfg["stimulus"] = "tunnel"
    with pytest.raises(RuntimeError, match="The input for the position cannot be used: no such line"):
        e.start()
    e.cfg["stimulus"] = "gratings"
    e.start()
    assert e.state == "live"
    assert any(level == "WARN" and "No marker output is entered" in text for _, level, text in e.log)
    e.stop()
    e.errors = {"vr_marker": "no board"}
    with pytest.raises(RuntimeError, match="The marker outputs cannot be used: no board"):
        e.start()
    e.cfg["stimulus"] = "tunnel"
    e.start()
    assert e.state == "live"


def test_late_pictures_are_told_once_in_ten_seconds(engine):
    e = engine
    for _ in range(3):
        e._events.put(("late", 1))
    e._events.put(("log", "after them", "INFO"))
    until(lambda: any(text == "after them" for _, _, text in e.log))
    assert sum("Pictures came late" in text for _, _, text in e.log) == 1


def test_a_vrd_file_that_cannot_be_written_is_told_once(engine):
    e = engine
    e.runs.file.unlink(missing_ok=True)
    e.runs.file.mkdir()  # nothing can be written there
    e.cfg["stimulus"] = "tunnel_2d"
    e.start()
    until(lambda: errors(e))
    for _ in range(3):
        e._save_runs()
    assert len(errors(e)) == 1 and "cannot be kept for the .vrd files" in errors(e)[0] and e.state == "live"


def test_turning_the_picture_twice_over_gives_the_first_one(engine):
    e = engine
    was = copy.deepcopy(e.cfg["screen"])
    e.turn("right")
    assert e.cfg["screen"]["rotate_deg"] == (was["rotate_deg"] + 90) % 360
    e.turn("left")
    e.turn("across")
    assert e.cfg["screen"]["mirrored"] is not was["mirrored"]
    e.turn("across")
    assert e.cfg["screen"] == was


def test_the_length_of_the_tunnel_goes_to_the_screen_and_into_the_settings(engine):
    e = engine
    with pytest.raises(RuntimeError, match="not on the screen"):
        e.reward()
    e.cfg["stimulus"] = "tunnel_2d"
    e.start()
    e.set_length(36)
    until(lambda: e.numbers()["length"] == 36)
    assert e.cfg["tunnel_2d"]["length"] == 36
    e.reward()
    e.begin_again()
    until(lambda: e.numbers()["units"] < 1)
    assert not errors(e)


def test_a_finished_run_is_kept_for_the_vrd_file_and_the_next_start_has_its_length(engine):
    e = engine
    e.cfg["stimulus"] = "tunnel_2d"
    e.start()
    began, run = time.time(), {"run": 1, "took_s": 9.5, "ran": 0, "length": 28.0, "initial": 20.0, "rewards": 1, "interval_s": 10.0}
    e._events.put(("run", {**run, "at": began}))
    until(lambda: any(s["events"] for s in runs.shown(e.runs.file, 0, began + 100)))
    assert runs.shown(e.runs.file, 0, began + 100)[0]["events"] == [{**run, "at": began}] and e.cfg["tunnel_2d"]["length"] == 28


@pytest.mark.parametrize("lines, warned", [([], True), (["Dev1/ao0"], False)])
def test_only_without_a_marker_output_it_is_said_that_the_recording_does_not_know(engine, lines, warned):
    e = engine
    e.cfg["marker"]["lines"], e.cfg["stimulus"] = lines, "gratings"
    e.start()
    assert any("No marker output is entered" in text for _, _, text in e.log) is warned
