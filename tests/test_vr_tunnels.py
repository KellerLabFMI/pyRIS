"""The 2D tunnel and the LFM tunnel: the way of the mouse, reward, patches, outputs, and the shader beside pictures of the present programs."""

import copy
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pyris.engine.vr.device import Painter  # noqa: F401
from pyris.engine.vr.display import Display
from pyris.engine.vr.engine import VREngine
from pyris.engine.vr.settings import VR, analog_lines, check, digital_lines
from pyris.engine.vr.stimuli import GREY
from pyris.engine.vr.tunnels import LFMTunnel, Tunnel2D
from test_vr import draw, ni, painter, until  # noqa: F401

NOISE = VR["position"]


def tunnel(**changes):
    cfg = copy.deepcopy(VR["tunnel_2d"])
    cfg["training"]["on"] = False  # test_vr_runs.py
    cfg["perturbation"].update(changes.pop("perturbation", {}))
    cfg.update(changes)
    return Tunnel2D(cfg, NOISE, np.random.default_rng(1))


class Mouse:
    """Runs and turns in a tunnel, by the voltages that jump from +10 to -10 V."""

    def __init__(self, t):
        self.t, self.now, self.v, self.r = t, 0.0, 0.0, 0.0
        t(0.0, 0.0, 0.0)

    def go(self, units=0.0, right=0.0, seconds=1 / 60):
        self.now += seconds
        self.v += units / self.t.cfg["units_per_volt"]
        self.r += right / self.t.cfg["right_deg_per_volt"]
        self.t(self.now, (self.v + 10) % 20 - 10, (self.r + 10) % 20 - 10)


# ------------------------------------------------------------------ 2D tunnel
def test_the_mouse_goes_where_it_is_turned_to():
    t = tunnel()
    m = Mouse(t)
    for _ in range(60):
        m.go(right=0.5)
    assert t.heading == pytest.approx(-30)
    for _ in range(20):
        m.go(units=0.1)
    assert (t.x, t.y) == pytest.approx((2 * math.sin(math.radians(30)), 2 * math.cos(math.radians(30))))
    for _ in range(100):
        m.go(units=0.1)
    assert t.x == 2.0 and t.y > 9  # it slides along the wall
    for _ in range(200):
        m.go(units=-0.1)
    assert t.y == 0.0 and t.x == -2.0  # not out of the start


def test_reward_pause_and_the_next_run():
    t = tunnel(length=10.0, pause_s=1.0)
    m = Mouse(t)
    m.go(right=0.9)
    rewards = []
    while t.runs == 0:
        m.go(units=0.1)
        rewards.append(t.reward)
    assert rewards[-1] and not any(rewards[:-1]) and 8.0 < t.y < 8.2 and "Run 1: target reached" in t.said[0]
    assert t.picture(0.4) == {"scene": GREY, "blank": 0.4} and t.volts()["along"] == 5.0
    for _ in range(59):
        m.go(units=0.1)
        assert t.pausing and not t.reward
    m.go()
    m.go()
    assert not t.pausing and t.y == t.x == 0 and t.heading == pytest.approx(-0.9) and t.runs == 1


def test_reward_by_hand_is_on_for_one_picture():
    t = tunnel()
    m = Mouse(t)
    t.give_reward()
    m.go()
    assert t.reward and t.runs == 0
    m.go()
    assert not t.reward


def test_the_view_turns_once_in_a_run():
    sides = []
    t = tunnel(perturbation={"on": True, "from": 0.3, "to": 0.5}, pause_s=0.0)
    m = Mouse(t)
    for _ in range(12):
        t.begin_again(m.now)
        before, seen = t.runs, []
        while t.runs == before:
            m.go(units=0.05)
            if t.perturbed:
                assert 6 < t.y < 10.1 and t.volts()["perturbation"] == (0.0 if t.perturbed > 0 else 5.0)
                seen.append(t.perturbed)
            else:
                assert t.volts()["perturbation"] == 2.5
        assert len(seen) == 1 and t.heading == pytest.approx(seen[0])
        sides += seen
    assert set(sides) == {30.0, -30.0}


def test_no_perturbation_when_it_is_off_or_improbable():
    for p in ({}, {"on": True, "probability": 0.0}):
        t = tunnel(perturbation=p)
        m = Mouse(t)
        while t.runs == 0:
            m.go(units=0.1)
            assert not t.perturbed


def test_voltages_are_those_of_the_present_program():
    t = tunnel()
    t.x, t.y, t.heading = 1.0, 5.0, 90.0
    assert t.volts() == {"heading": 3.75, "along": 1.25, "across": 3.75, "perturbation": 2.5}
    t.x, t.heading = -2.0, -180.0
    assert t.volts()["across"] == 0 and t.volts()["heading"] == 0


# ------------------------------------------------------------------ LFM tunnel
class Runs:
    def __init__(self, **changes):
        self.t = LFMTunnel({**copy.deepcopy(VR["lfm"]), **changes}, NOISE)
        self.v = 0.0
        self.t(0.0, 0.0)

    def go(self, units=0.0, trigger=0.0):
        for _ in range(max(1, math.ceil(abs(units)))):
            self.v += units / max(1, math.ceil(abs(units))) / self.t.cfg["units_per_volt"]
            self.t((self.v + 10) % 20 - 10, trigger)


def test_a_patch_stands_still_then_stays_on_the_wall_and_the_next_waits():
    r = Runs()
    t = r.t
    r.go(10)
    assert t.ready and t.picture()["patch_wall"][0] == 0
    r.go(trigger=2.1)
    assert t.on and not t.ready and t.picture()["patch_wall"] == (-1.0, 2.0, 4.0, 0.0) and t.picture()["patch_along"] == pytest.approx((-1, 14, 0))
    r.go(5, trigger=2.1)
    p = t.picture()  # the wall has come 5 nearer, the pattern of the patch has not
    assert p["position"] == pytest.approx(15) and p["patch_along"] == pytest.approx((-1, 14, 5))
    r.go()
    r.go(3)
    assert not t.on and t.picture()["patch_along"] == pytest.approx((-4, 11, 5))
    r.go(trigger=4.0)
    assert t.shown == 1  # too early
    r.go(27)
    assert not t.ready  # 35 after its beginning
    r.go(2)
    assert t.ready
    r.go(trigger=4.0)
    assert t.shown == 2 and t.picture()["patch_wall"] == (1.0, 2.0, 4.0, 0.0)


def test_a_long_patch_does_not_vanish_while_the_mouse_sees_it():
    r = Runs()
    r.go(trigger=5.0)
    r.go(60, trigger=5.0)
    assert r.t.on
    r.go(10)
    assert not r.t.ready
    r.go(8)
    assert r.t.ready


def test_a_mismatch_everywhere_is_not_drawn_but_counts():
    r = Runs()
    r.go(trigger=1.0)
    assert r.t.shown == 1 and not r.t.ready and r.t.picture()["patch_wall"] == (0.0,) * 4


def test_a_voltage_that_was_there_before_the_start_shows_nothing():
    t = LFMTunnel(copy.deepcopy(VR["lfm"]), NOISE)
    t(0.0, 2.0)
    t(0.0, 2.0)
    assert t.shown == 0
    t(0.0, 0.0)
    t(0.0, 2.0)
    assert t.shown == 1


# ------------------------------------------------------------------ the shader
def at(x=0.0, y=0.0, left=0.0):
    t = tunnel()
    t.x, t.y, t.heading = x, y, left
    return t.picture(105 / 255)


def patch(wall, began=10.0, now=14.2, ended=None):
    t = LFMTunnel(copy.deepcopy(VR["lfm"]), NOISE)
    t.position.units, t._at, t._ended, t.condition = now, began, ended, VR["lfm"]["conditions"][wall]
    return t.picture()


@pytest.mark.parametrize("name, what", [("tunnel_2d_turned", at(1.3, 7, 40)), ("tunnel_2d_target", at(-1, 15, -20)), ("lfm_patch", patch(1)),
                                        ("lfm_patch_right", patch(4)), ("lfm_after", patch(1, now=17.0, ended=14.2))])
def test_pictures_are_those_of_the_present_programs(painter, name, what):  # noqa: F811
    """data/vr_present_tunnels.npz: made with automated_tunnel_2d.py (length 20) and lfmVR.py (revision 627), at a quarter of 1024 x 768, green.
    Drawn again on 2026-12-25 with Panda3D. lfm_patch: a patch that began at 10, seen at 14.2; lfm_after: it has ended there, seen at 17."""
    theirs = np.load(Path(__file__).parent / "data" / "vr_present_tunnels.npz")[name].astype(float)
    ours = draw(painter, channel=1, **what).reshape(192, 4, 256, 4).mean((1, 3))
    there = (theirs > 0) | (ours > 0)
    assert np.corrcoef(ours[there], theirs[there])[0, 1] > 0.98
    assert np.corrcoef(ours[:, ::-1][there], theirs[there])[0, 1] < 0.6


def test_only_the_patch_differs_from_the_wall(painter):  # noqa: F811
    without = draw(painter, **{**patch(1), "patch_wall": (0.0,) * 4})
    left = draw(painter, **patch(1)) != without
    right = draw(painter, **patch(3)) != without
    assert left.sum() > 5000 and not left[:, 520:].any() and right.sum() > 5000 and not right[:, :504].any()


def test_the_target_is_blue(painter):  # noqa: F811
    picture = [draw(painter, channel=c, **at(y=15.0)) for c in range(3)]
    blue = (picture[2] > 200) & (picture[0] < 30)
    assert blue.sum() > 1000 and np.nonzero(blue)[0].min() > 384  # ahead is at the bottom


# ------------------------------------------------------------------ settings, outputs, engine
def wired(**hardware):
    cfg = copy.deepcopy(VR)
    cfg["hardware"].update(hardware)
    cfg["position"]["input"], cfg["marker"]["lines"] = "Dev1/ai0", ["Dev1/ao0"]
    cfg["tunnel_2d"].update(turn_input="Dev1/ai1", reward_line="Dev1/port0/line0", outputs={"heading": "/dev1/ao0", "along": "Dev1/ao1", "across": "", "perturbation": "Dev1/ao2"})
    cfg["lfm"].update(trigger_input="Dev1/ai2", ready_line="Dev1/port0/line0")
    return cfg


def test_lines_are_shared_between_stimuli():
    cfg = wired(vr_position="ni")
    assert analog_lines(cfg) == ["Dev1/ao0", "Dev1/ao1", "Dev1/ao2"] and digital_lines(cfg) == ["Dev1/port0/line0"]
    for stimulus in ("tunnel_2d", "lfm"):
        cfg["stimulus"] = stimulus
        check(cfg)


@pytest.mark.parametrize("change, words", [
    (lambda c: c["tunnel_2d"].update(turn_input=""), "turning"), (lambda c: c["tunnel_2d"].update(turn_input="Dev2/ai1"), "one board"),
    (lambda c: c["tunnel_2d"].update(turn_input="Dev1/ai0"), "different"), (lambda c: c["tunnel_2d"].update(length=2), "length"),
    (lambda c: c["tunnel_2d"]["outputs"].update(across="Dev1/ao1"), "same line"), (lambda c: c["screen"].update(shape="flat"), "Not entered|toroidal"),
    (lambda c: c["lfm"]["conditions"].append({"volts": 5.5, "wall": "left", "low": 0, "high": 1}), "1 V apart"),
    (lambda c: c["lfm"]["conditions"].append({"volts": 7, "wall": "top", "low": 0, "high": 1}), "patch 6")])
def test_settings_that_cannot_be_used(change, words):
    cfg = wired(vr_position="ni")
    cfg["stimulus"] = "tunnel_2d"
    change(cfg)
    with pytest.raises(ValueError, match=words):
        check(cfg)


def display(stimulus):
    """Without a process: the simulated board, and the voltages of the inputs in `volts`."""
    cfg = wired()
    cfg["stimulus"] = stimulus
    events = SimpleNamespace(put=lambda e: None)
    d = Display(cfg, None, events, SimpleNamespace(put=lambda **k: None), None)
    d.open()
    volts = {"position": 0.0, "turn": 0.0, "trigger": 0.0}
    d.devices["vr_position"].read_named = lambda falling: volts
    d._command("show", cfg, None)
    return d, volts, d.devices["vr_marker"]


def test_outputs_of_the_2d_tunnel():
    d, volts, board = display("tunnel_2d")
    d._mark(*d._what(0.0)[1])
    assert board.volts == [2.5, 0.0, 2.5] and board.on == [False]
    d.tunnel.y = 17.99
    volts["position"] = -1.0
    d._mark(*d._what(0.1)[1])
    assert board.on == [True] and board.volts[1:] == [5.0, 2.5]
    d._mark(*d._what(0.2)[1])
    assert board.on == [False]
    d.tunnel.perturbed = 30.0
    assert d.tunnel.volts()["perturbation"] == 0.0
    d._command("reward")
    d._mark(*d._what(0.3)[1])
    assert board.on == [True]
    d._command("blank")
    assert board.on == [False] and board.volts == [0.0] * 3


def test_ready_output_of_the_lfm_tunnel():
    d, volts, board = display("lfm")
    d._mark(*d._what(0.0)[1])
    assert board.on == [True] and board.volts == [0.0] * 3
    volts["trigger"] = 3.0
    d._mark(*d._what(0.1)[1])
    assert board.on == [False] and d.tunnel.on
    d._stopped(RuntimeError("unplugged"))
    assert board.on == [False] and d.tunnel is None


def test_ni_board_switches_the_reward_off_when_it_closes(ni, monkeypatch):  # noqa: F811
    from pyris.drivers.vr_marker.ni import NiMarker
    from pyris.drivers.vr_position.ni import NiPosition
    from test_vr import Task
    made = Task.__init__

    def with_digital(self):
        made(self)
        self.do_channels = SimpleNamespace(add_do_chan=lambda line: self.lines.append((line, {})))
    monkeypatch.setattr(Task, "__init__", with_digital)
    monkeypatch.setattr(Task, "read", lambda self: [1.0, 2.0, 3.0])
    p = NiPosition(wired())
    p.open()
    assert p.read_named() == {"position": 1.0, "turn": 2.0, "trigger": 3.0} and p.read() == 1.0 and len(Task.made) == 1
    m = NiMarker(wired())
    assert "Dev1/port0/line0" in m.open()
    m.switch([True])
    m.write([1.0, 2.0, 0.0])
    m.close()
    assert [t.written for t in Task.made[1:]] == [[0.0, 1.0, 0.0], [0.0, 2.0, 0.0], [0.0, 0.0, 0.0], [False, True, False]] and all(t.closed for t in Task.made[1:])


def test_engine_and_window(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.gui.vr.window import VRWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = wired()
    cfg["_path"] = str(tmp_path / "rig.yaml")
    cfg["stimulus_file"] = str(tmp_path / "vr.json")
    e = VREngine(cfg)
    e.wait_ready()
    w = VRWindow(e)
    try:
        with pytest.raises(RuntimeError, match="not on the screen"):
            e.reward()
        w.kind.setCurrentIndex(w.kind.findData("tunnel_2d"))
        w._tick()
        assert not w.reward_btn.isEnabled()
        w.length.setValue(4)
        cfg["tunnel_2d"]["training"].update(every=1, interval_s=600.0)
        w.rec_btn.click()
        until(lambda: e.numbers()["shown"] >= 1, meanwhile=app.processEvents)  # the simulated mouse reaches the target
        w._tick()
        assert w.state_shown() == ("active", "2D tunnel, not saving") and "°" in w.f["Position"].text() and w.problem_text() == ""
        until(lambda: cfg["tunnel_2d"]["length"] > 4 and w.length.value() == cfg["tunnel_2d"]["length"], meanwhile=lambda: (app.processEvents(), w._tick()))
        assert "a reward every" in w.length_now.text()
        w.length.setValue(50)
        until(lambda: e.numbers()["length"] == 50)
        w.reward_btn.click()
        w.again_btn.click()
        assert any("Reward given by hand" in text for _, _, text in e.log)
        w.kind.setCurrentIndex(w.kind.findData("lfm"))
        w.rec_btn.click()
        until(lambda: any("Mismatch 1" in text for _, _, text in e.log), meanwhile=app.processEvents)
        w._tick()
        assert not w.reward_btn.isEnabled() and w.f["Shown"].text() == "1"
    finally:
        w.timer.stop()
        w.ended = w._may_close = True
        w.close()
        assert not e.shutdown().failed
