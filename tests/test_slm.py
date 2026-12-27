"""Holographic stimulation with a light modulator: the calculated patterns, what is refused, the change of the pattern in the dark, the drivers
with imitated libraries, the NI board, and recordings and a calibration with simulated devices."""

import copy
import csv
import math
import os
import sys
import threading
import time
import types
from dataclasses import replace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_one_beam import Board, until  # noqa: E402
from test_twophoton_engine import details, light, make  # noqa: E402
from test_vr import painter  # noqa: E402, F401

from pyris import drivers, rigs  # noqa: E402
from pyris.engine.calibration import GalvoCalibration  # noqa: E402
from pyris.engine.config import load_config  # noqa: E402
from pyris.engine.opto import OptoPlan, OptoTarget, StimEvent  # noqa: E402
from pyris.engine.twophoton import slm  # noqa: E402
from pyris.engine.twophoton.devices import WORLD  # noqa: E402
from pyris.engine.twophoton.head import geometry  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.opto import make_pulses, write_stim  # noqa: E402
from pyris.engine.twophoton.scan import make_plan  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

RATE = 16000.0
WANTED, SHOWN = WORLD.index("slm_wanted"), WORLD.index("slm_shown")


def with_slm(c, **more):
    """A light modulator of 256 x 256 pixels in the path of the stimulation laser."""
    c["hardware"].update(slm="simulated", opto=True, laser="uncaging-laser")
    c["laser"].update(beam="own", power_control="analog", gate="ttl", analog_line="ao0", mw_at_full=200.0, max_power_mw=100.0, wavelength_nm=1040)
    c["slm"].update(**{"pixels": [256, 256], "pitch_um": 17.0, "focal_mm": 6.0, "write_ms": 40.0, "settle_ms": 10.0, "ahead_s": 0.2, **more})
    return c


@pytest.fixture
def cfg():
    return with_slm(copy.deepcopy(TWOPHOTON))


@pytest.fixture
def cal(cfg):
    """Pixels of the field from µm of the hologram, as the simulated microscope has them."""
    return known(cfg)


def known(cfg):
    from pyris.engine.calibration import calibrate, grid_points
    um = grid_points((0.0, 0.0), 100.0, 5)
    marks = [{"x": x, "y": y, "sx": x, "sy": y, "snr": 99.0, "amp": 1.0} for x, y in slm.simulated_field(cfg, um).tolist()]
    return calibrate(um, [marks], 0, "poly2", 1.0)


def at(cfg, *um):
    """Targets at these µm of the hologram."""
    return [OptoTarget("ABCDEFGHIJ"[k], "point", *map(float, slm.simulated_field(cfg, p[:2])[0]), z_um=p[2] if len(p) > 2 else 0.0) for k, p in enumerate(um)]


def event(start, targets, **more):
    return StimEvent(start, list(targets), **{"pulse_ms": 10.0, "freq_hz": 20.0, "n_pulses": 3, "power_mw": 5.0, **more})


# ------------------------------------------------------------------ what is calculated
def test_one_spot_is_a_ramp(cfg):
    """A grating with a period of n pixels sends the light to wavelength * focal length / period."""
    o = slm.Optics.of(cfg)
    um = o.wavelength * o.focal / (8 * o.pitch)  # a period of 8 pixels
    shown = slm.phase(o, ((um, 0.0, 0.0),), (1.0,))
    step = np.angle(np.exp(1j * np.diff(shown, axis=1)))
    assert np.allclose(step, 2 * np.pi / 8, atol=1e-3) and np.allclose(np.angle(np.exp(1j * np.diff(shown, axis=0))), 0, atol=1e-3)
    assert slm.spots_of(o, shown, [(um, 0, 0), (-um, 0, 0), (0, 0, 0)]) == pytest.approx([1, 0, 0], abs=1e-3)
    assert o.reach == pytest.approx(4 * um)


def test_depth_is_a_lens(cfg):
    """Near the axis a spot at depth z needs the phase of a lens: -pi * z * r² / (index * wavelength * f²)."""
    o = slm.Optics.of(cfg)
    r2 = np.array([0.0, 500.0 ** 2, 1000.0 ** 2])
    assert o.bend(r2) == pytest.approx(-np.pi * r2 / (o.index * o.wavelength * o.focal ** 2), rel=0.01)
    shown = slm.phase(o, ((40.0, 10.0, 80.0),), (1.0,))
    there, plane = slm.spots_of(o, shown, [(40, 10, 80), (40, 10, 0)])
    assert there > 0.999 and plane < 0.5


@pytest.mark.parametrize("beam_mm", [None, 3.0])
def test_each_target_gets_its_power(cfg, beam_mm):
    cfg["slm"].update(beam_mm=beam_mm, z_scale=1.0)
    o, chance = slm.Optics.of(cfg), np.random.default_rng(3)
    places = [(x, y) for x, y in chance.uniform(-120, 120, (40, 2)) if math.hypot(x, y) > 20][:20]
    z = [float(k % 3 * 20) for k in range(20)]
    p = slm.make_pattern(cfg, [str(k) for k in range(20)], places, places, z, 2.0)
    # the light on the whole modulator, not only on the pixels with which the weights were found
    real = slm.spots_of(o, slm.phase(o, p.um, p.weights), p.um) * o.share([q[:2] for q in p.um]) * p.laser_mw
    assert max(p.got) == pytest.approx(2.0) and min(p.got) > 1.9
    assert real.max() < 2.0 * 1.05 and real.min() > 2.0 * 0.9
    assert 40 / p.laser_mw > 0.6  # most of the light is in the spots


def test_far_targets_get_more_of_the_light(cfg):
    o = slm.Optics.of(cfg)
    assert o.share([(0, 0), (o.reach, 0), (o.reach, o.reach)]) == pytest.approx([1, (2 / np.pi) ** 2, (2 / np.pi) ** 4])
    p = slm.make_pattern(cfg, "AB", [(0, 0)] * 2, [(20, 0), (150, 0)], (0, 0), 5.0)
    light_ = slm.spots_of(o, slm.phase(o, p.um, p.weights), p.um)
    assert light_[1] / light_[0] == pytest.approx(o.share([(20, 0)])[0] / o.share([(150, 0)])[0], rel=0.05)
    cfg["slm"]["efficiency"] = [[0, 1.0], [100, 0.5]]
    assert slm.Optics.of(cfg).share([(50, 0), (100, 0), (0, 300)]) == pytest.approx([0.75, 0.5, 0.5])


@pytest.mark.parametrize("um, z, mw, words", [
    ([(5, 5)], [0], 5, "that the SLM does not bend"),
    ([(400, 0)], [0], 5, "the SLM reaches"),
    ([(50, 0)], [0], 31, "max_mw_per_target"),
    ([(50, 0)], [0], float("nan"), "max_mw_per_target"),
    ([(50, 0)], [10], 5, "slm.z_scale"),
    ([(float("nan"), 0)], [0], 5, "no place"),
    ([(50, 0), (50, 0)], [0, 0], 5, "same place")])
def test_patterns_that_are_refused(cfg, um, z, mw, words):
    with pytest.raises(ValueError, match=words):
        slm.make_pattern(cfg, "AB"[:len(um)], um, um, z, mw)
    if z == [10]:
        cfg["slm"]["z_scale"] = 0.5
        assert slm.make_pattern(cfg, "A", um, um, z, mw).um[0][2] == 20
        with pytest.raises(ValueError, match="max_z_um"):
            slm.make_pattern(cfg, "A", um, um, [101], mw)


@pytest.mark.parametrize("change, words", [
    ({"pixels": None, "focal_mm": None}, "slm.pixels, slm.focal_mm"), ({"pixels": "1024"}, "width and a height"), ({"focal_mm": 0.5}, "too short"),
    ({"pitch_um": -1}, "larger than 0"), ({"efficiency": [[0, 1], [0, 0.5]]}, "slm.efficiency")])
def test_settings_that_are_refused(cfg, change, words):
    cfg["slm"].update(change)
    with pytest.raises(ValueError, match=words):
        slm.Optics.of(cfg)


# ------------------------------------------------------------------ pulses
def test_all_targets_of_an_event_together(cfg, cal, tmp_path):
    plan = OptoPlan(targets=at(cfg, (50, 0), (-40, 60), (0, -90)), events=[event(1, "AB"), event(2.5, "ABC", power_mw=8.0), event(4, "AB")])
    p, errors, _ = make_pulses(plan, cfg, RATE, 10, cal)
    assert not errors and len(p.on) == 9 and len(p.patterns) == 2 and p.which.tolist() == [0] * 3 + [1] * 3 + [0] * 3
    assert slm.turns(p.which).tolist() == [0] * 3 + [1] * 3 + [2] * 3
    assert np.allclose(p.patterns[1].um, [(50, 0, 0), (-40, 60, 0), (0, -90, 0)], atol=0.1)
    assert max(p.patterns[1].got) == pytest.approx(8) and p.mw[3] == pytest.approx(p.patterns[1].laser_mw) and 24 < p.mw[3] < 45
    n = write_stim(tmp_path / "s.csv", p, make_plan(cfg), 0, 10 ** 6, dark={4})
    rows = list(csv.DictReader(open(tmp_path / "s.csv", encoding="utf-8")))
    assert n == 9 and len(rows) == 6 + 9 + 6 and [r["target"] for r in rows[6:9]] == list("ABC")
    assert {r["light"] for r in rows if float(r["on_s"]) == pytest.approx(2.55)} == {"0"} and sum(r["light"] == "0" for r in rows) == 3
    from pyris.engine import frap
    from pyris.engine.stim.rows import rows_of_files
    os.rename(tmp_path / "s.csv", tmp_path / "s_stim.csv")
    assert len(rows_of_files([tmp_path], "s")[0].on) == 8  # each pulse once, without the dark one
    assert [b.targets for b in frap.bleaches(tmp_path / "s_stim.csv")] == [("A", "B"), ("A", "B", "C"), ("A", "B")]
    assert float(rows[0]["x_px"]) == pytest.approx(plan.targets[0].x, abs=0.01)


def test_what_the_plan_may_not_ask(cfg, cal):
    targets = at(cfg, (50, 0), (-40, 60), (0, -90), (90, 90), (1, 1))

    def said(events, **laser):
        cfg["laser"].update(laser)
        p, errors, _ = make_pulses(OptoPlan(targets=targets, events=events), cfg, RATE, 10, cal)
        assert (p is None) == bool(errors)
        return " ".join(errors)
    assert "in the dark from one group" in said([event(1, "A"), event(1.5, "B")])
    gap = slm.change_s(cfg)
    assert not said([event(1, "A", n_pulses=1), event(1.01 + gap + 0.01, "B")])
    assert not said([event(1, "A", n_pulses=1), event(1.5, "A")])  # the same pattern stays
    assert "does not bend" in said([event(1, "E")])
    assert "twice" in said([event(1, "AA")]) and "no targets" in said([event(1, "")])
    assert "30 mW" in said([event(1, "A", power_mw=31)])
    assert "targets with 30 mW each need" in said([event(1, "ABCD", power_mw=30)])
    assert "different powers of the laser" in said([event(1, "A"), event(3, "AB")], power_control="usb")
    assert not said([event(1, "AB"), event(3, "AB")])
    assert "hologram is not calibrated" in make_pulses(OptoPlan(targets=targets, events=[event(1, "A")]), cfg, RATE, 10, None)[1][0]


def test_spiral_of_the_scan_head(cfg, cal):
    cfg["hardware"]["opto_scan_head"] = True
    cfg["slm"].update(spiral_v=0.2, spiral_turns=3)
    cfg["galvo"].update(center_v=[0.5, -0.5], settle_us=500)
    plan = OptoPlan(targets=at(cfg, (50, 0)), events=[event(1, "A")])
    p, errors, _ = make_pulses(plan, cfg, RATE, 10, cal)
    r = np.hypot(*(p.galvo_v - (0.5, -0.5)).T)
    assert not errors and r.max() < 0.2 and np.all(np.diff(p.galvo_t) > 0)
    during = (p.galvo_t >= p.on[1]) & (p.galvo_t < p.off[1])
    assert during.sum() == p.off[1] - p.on[1] and np.all(np.diff(r[during]) > 0) and r[p.galvo_t == p.off[1]] == 0
    cfg["slm"]["spiral_v"] = 20
    assert "galvo" in make_pulses(plan, cfg, RATE, 10, cal)[1][0]


def test_light_only_with_its_pattern(cfg, cal):
    plan = OptoPlan(targets=at(cfg, (50, 0), (-40, 60)), events=[event(1, "A", n_pulses=2), event(2, "B", n_pulses=2)])
    p, world = make_pulses(plan, cfg, RATE, 10, cal)[0], np.zeros(len(WORLD))
    p = replace(p, show_from=7)
    k = slm.Keeper(p, world)
    world[WANTED] = world[SHOWN] = 7
    assert np.array_equal(k.lit(0, 20000), p.gate(0, 20000)) and k.lit(0, 20000).any() and not k.dark
    k.played(int(p.off[1]))
    assert world[WANTED] == 7  # the light has only just gone off
    k.played(int(p.off[1]) + math.ceil(slm.MARGIN_S * RATE))
    assert world[WANTED] == 8
    a, b = int(p.on[2]), int(p.off[2])
    assert not k.lit(a - 5, a + 10).any() and k.dark == [2]  # the pattern before is still there
    world[SHOWN] = 8
    assert not k.lit(a + 10, b).any()  # no half pulses
    assert k.lit(int(p.on[3]), int(p.off[3])).all() and k.dark == [2]
    world[SHOWN] = -1
    assert k.lit(int(p.on[3]), int(p.off[3])).all()  # it was decided


class Link:
    """A device whose commands are done at once, or fail."""

    def __init__(self, device):
        self.device, self.fail = device, False

    def do(self, what, key=None, quiet=False):
        if self.fail:
            return types.SimpleNamespace(result=lambda timeout=None: (_ for _ in ()).throw(RuntimeError("no answer")))
        out = what(self.device)
        return types.SimpleNamespace(result=lambda timeout=None: out)


class Shows:
    def __init__(self):
        self.shown = []

    def show(self, image):
        self.shown.append(image)

    def flat(self):
        self.shown.append(None)


def test_patterns_are_written_as_they_are_asked_for(cfg, cal):
    plan = OptoPlan(targets=at(cfg, (50, 0), (-40, 60)), events=[event(1, "A"), event(3, "B"), event(5, "A")])
    p, world, told = make_pulses(plan, cfg, RATE, 10, cal)[0], np.zeros(len(WORLD)), []
    p = replace(p, show_from=3)
    o, link = slm.Optics.of(cfg), Link(Shows())
    s = slm.Shower(link, world, o, p, 0.01, told.append)
    s.start()
    assert world[SHOWN] == 3 and len(link.device.shown) == 1
    time.sleep(0.05)
    assert len(link.device.shown) == 1  # not before the light is over
    world[WANTED] = 4
    until(lambda: world[SHOWN] == 4)
    assert slm.spots_of(o, link.device.shown[1], p.patterns[1].um)[0] > 0.99
    link.fail = True
    world[WANTED] = 5
    until(lambda: told)
    assert world[SHOWN] == -1 and "stay dark" in told[0]
    link.fail = False
    s.stop()
    assert link.device.shown[-1] is None and world[SHOWN] == -1


# ------------------------------------------------------------------ drivers
def device(cfg, name):
    return drivers.load("slm", name)(cfg)


def test_grey_values(cfg, tmp_path):
    cfg["slm"].update(pixels=[20, 16], two_pi_level=200)
    rows = (np.arange(24 * 18).reshape(18, 24) % 256).astype(np.uint8)
    head = b"BM" + bytes(8) + (1078).to_bytes(4, "little") + (40).to_bytes(4, "little") + (24).to_bytes(4, "little") + (18).to_bytes(4, "little") \
        + (1).to_bytes(2, "little") + (8).to_bytes(2, "little") + bytes(24)
    assert len(head) == 54
    (tmp_path / "flat.bmp").write_bytes(head + b"".join(bytes([v, v, v, 0]) for v in range(256)) + rows[::-1].tobytes())
    assert np.array_equal(slm.read_bmp(tmp_path / "flat.bmp"), rows)
    d = device(cfg, "simulated")
    d.open()
    assert d.written.shape == (16, 20) and not d.written.any() and d.status()["shown"] == "flat"
    d.show(np.full((16, 20), np.pi))
    assert np.all(d.written == 100)
    for wrong in (np.zeros((20, 16)), np.full((16, 20), np.nan)):
        with pytest.raises(ValueError):
            d.show(wrong)
    cfg["slm"].update(two_pi_level=256, correction_file=str(tmp_path / "flat.bmp"))
    d = device(cfg, "simulated")
    d.open()
    assert np.array_equal(d.written, rows[:16, :20])
    cfg["slm"]["pixels"] = [32, 16]
    with pytest.raises(RuntimeError, match="only 24 x 18"):
        device(cfg, "simulated").open()
    (tmp_path / "flat.bmp").write_bytes(head)
    with pytest.raises(RuntimeError, match="cut off"):
        slm.read_bmp(tmp_path / "flat.bmp")


class Blink:
    """Blink_C_wrapper.dll of a modulator with 32 x 16 pixels."""

    def __init__(self, takes, boards=1, okay=1):
        self.takes, self.boards, self.okay, self.log, self.images = takes, boards, okay, [], []
        self.Get_last_error_message = lambda: b"busy"

    def Create_SDK(self, boards, okay):
        boards._obj.value, okay._obj.value = self.boards, self.okay

    def Get_image_depth(self, b): return 8
    def Get_image_width(self, b): return 32
    def Get_image_height(self, b): return 16
    def Read_Serial_Number(self, b): return 1234

    def Load_LUT_file(self, b, name):
        self.log.append(name)
        return 1

    def Write_image(self, b, image, *rest):
        assert len(rest) == self.takes - 2 and rest[-1].value == 2000 and (self.takes != 8 or rest[0].value == 512)
        self.images.append(np.ctypeslib.as_array(image, (16, 32)).copy())
        return self.okay

    def ImageWriteComplete(self, b, wait): return 1

    def Delete_SDK(self):
        self.log.append("end")


@pytest.mark.parametrize("takes", [3, 6, 8])
def test_meadowlark(cfg, tmp_path, monkeypatch, takes):
    from pyris.drivers.slm.meadowlark import MeadowlarkSlm
    header = "/* int Write_image(old) */\nBLINK_API void Create_SDK(unsigned int* n, int* ok);\nBLINK_API int Write_image(" + ", ".join(f"int a{k}" for k in range(takes)) + ");\n"
    for name, text in (("Blink_C_wrapper.dll", ""), ("Blink_C_wrapper.h", header), ("1040.lut", "")):
        (tmp_path / name).write_text(text)
    cfg["slm"].update(library_folder=str(tmp_path), lut_file=str(tmp_path / "1040.lut"), pixels=[32, 16])
    dll = Blink(takes)
    monkeypatch.setattr(MeadowlarkSlm, "_load", staticmethod(lambda f: dll))
    d = device(cfg, "meadowlark")
    d.open()
    assert "1234" in d.label and "32 x 16" in d.label and dll.log == [str(tmp_path / "1040.lut").encode()]
    shown = np.tile(np.arange(32) * 2 * np.pi / 32, (16, 1))
    d.show(shown)
    assert np.array_equal(dll.images[-1], np.tile(np.arange(32) * 8, (16, 1)))
    dll.okay = 0
    with pytest.raises(RuntimeError, match="busy"):
        d.show(shown)
    assert d.shown == ""
    dll.okay = 1
    d.close()
    assert not dll.images[-1].any() and dll.log[-1] == "end"
    cfg["slm"]["pixels"] = [1024, 1024]
    with pytest.raises(RuntimeError, match="32 x 16 pixels, the settings"):
        device(cfg, "meadowlark").open()
    assert dll.log[-1] == "end"
    dll.boards = 0
    with pytest.raises(RuntimeError, match="no SLM found"):
        device(cfg, "meadowlark").open()
    (tmp_path / "Blink_C_wrapper.h").write_text("int Create_SDK(int a, int b, int c, int d, int e, int f, int g, int h); int Write_image(int a, int b);")
    with pytest.raises(RuntimeError, match="not known"):
        device(cfg, "meadowlark").open()


class Lcos:
    """hpkSLMdaLV.dll."""

    def __init__(self):
        self.mode, self.images, self.log = 1, [], []

    def Open_Dev(self, boards, n):
        boards[0] = 3
        return 1

    def Mode_Check(self, b, mode):
        assert b.value == 3
        mode._obj.value = self.mode
        return 1

    def Write_FMemArray(self, b, image, n, w, h, slot):
        assert n.value == w.value * h.value and slot.value == 0
        self.images.append(np.ctypeslib.as_array(image, (h.value, w.value)).copy())
        return 1

    def Change_DispSlot(self, b, slot):
        self.log.append("shown")
        return 1

    def Check_Temp(self, b, head, controller):
        head._obj.value = 31.26
        return 1

    def Close_Dev(self, boards, n):
        self.log.append("end")


def test_hamamatsu(cfg, tmp_path, monkeypatch):
    from pyris.drivers.slm.hamamatsu import HamamatsuSlm
    (tmp_path / "hpkSLMdaLV.dll").write_text("")
    cfg["slm"].update(library_folder=str(tmp_path), pixels=[32, 16], two_pi_level=128)
    dll = Lcos()
    monkeypatch.setattr(HamamatsuSlm, "_load", staticmethod(lambda f: dll))
    d = device(cfg, "hamamatsu")
    d.open()
    d.show(np.full((16, 32), np.pi))
    assert np.all(dll.images[-1] == 64) and dll.log == ["shown"] * 2 and d.status()["celsius"] == 31.3
    d.close()
    assert not dll.images[-1].any() and dll.log[-1] == "end"
    dll.mode = 0
    with pytest.raises(RuntimeError, match="DVI"):
        device(cfg, "hamamatsu").open()
    assert dll.log[-1] == "end"


@pytest.mark.skipif(sys.platform == "win32", reason="the imitated process copies a pipe as Linux does")
def test_modulator_as_a_screen(cfg, monkeypatch):
    """The driver, with a process that only answers."""
    from pyris.drivers.slm import monitor
    monkeypatch.setattr(monitor.mp, "get_context", lambda how: types.SimpleNamespace(Pipe=__import__("multiprocessing").Pipe, Process=lambda target, args, **k: Imitation(args)))
    cfg["slm"].update(monitor=2, pixels=[32, 16])
    d = device(cfg, "monitor")
    d.open()
    process = d.process
    assert "screen 2, 40 x 20 at 60 Hz" in d.label
    d.show(np.full((16, 32), np.pi))
    assert np.all(process.got[-1] == 128)
    process.answer = ("error", "the graphics driver changes the grey values")
    with pytest.raises(RuntimeError, match="grey values"):
        d.show(np.zeros((16, 32)))
    process.answer = ("shown", None)
    d.close()
    assert not process.is_alive() and not process.got[-1].any()
    cfg["slm"]["pixels"] = [64, 16]
    with pytest.raises(RuntimeError, match="only 40 x 20"):
        device(cfg, "monitor").open()


class Imitation:
    def __init__(self, args):
        self.pipe, self.got, self.answer = args[1], [], ("shown", None)
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        from multiprocessing.connection import Connection
        self.pipe = Connection(os.dup(self.pipe.fileno()))
        self.thread.start()

    def run(self):
        self.pipe.send(("open", ("LCOS", (40, 20), 60)))
        while (levels := self.pipe.recv()) is not None:
            self.got.append(levels)
            self.pipe.send(self.answer)

    def is_alive(self):
        return self.thread.is_alive()

    def join(self, timeout):
        self.thread.join(timeout)


def test_present_setups_have_none_of_it():
    for rig in ("rig2-2p", "rig4-2p"):
        c = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
        assert c["hardware"]["slm"] == "none" and not slm.present(c) and "slm" not in drivers.kinds(c)


# ------------------------------------------------------------------ the board
@pytest.mark.parametrize("gate", ["ttl", "modulator"])
def test_board_gives_light_only_with_the_pattern(cfg, cal, monkeypatch, gate):
    cfg["acquisition"]["opto_turn_round"] = False
    cfg["laser"].update(gate=gate, analog_line="ao0", zero_v=0.0, full_v=1.0, limit_v=[0, 1.5])
    cfg["galvo"].update(device="Dev2", clock_in="PFI1")
    cfg["scanner"].update(device="Dev1", shutter_line="port0/line7", line_clock_in="/Dev1/PFI1", shutter_open_ms=0, opto_line="port0/line5")
    board, world, plan = Board(monkeypatch), np.zeros(len(WORLD)), make_plan(cfg)
    rate = plan.line_rate_hz
    p, errors, _ = make_pulses(OptoPlan(targets=at(cfg, (50, 0), (-40, 60)), events=[event(0.5, "A"), event(1.5, "B"), event(2.5, "A")]), cfg, rate, 10, cal)
    assert not errors
    p = replace(p, show_from=1)
    world[SHOWN] = 1
    s = drivers.load("scanner", "ni_resonant")(cfg, world)
    s.open()
    s.start(plan, p)
    line = "Dev1/port0/line5" if gate == "ttl" else "Dev2/ao0"
    task = board.task(line)
    per_line = 2 if gate == "ttl" and task.written > 0 and s.output.per_line == 2 else 1

    def light_(first, end):
        rows = np.hstack(task.rows)[task.names.index(line)][::per_line]
        return rows[first:end] > 0
    first, s_total = task.written, (s.output or s.aim).total * per_line
    assert first / per_line <= 0.31 * rate  # not far ahead
    for step in range(1, 60):  # 50 ms at a time
        board.done = int(step * 0.05 * rate) * per_line
        until(lambda: task.written >= min(board.done + 0.099 * rate * per_line, s_total))
        time.sleep(0.03)
        if world[WANTED] == 2 and world[SHOWN] == 1:
            assert board.done / per_line >= p.off[2]
            world[SHOWN] = 2  # the third one never comes
    got = light_(0, int(p.off[8]) + 1)
    want = p.gate(0, len(got))
    want[int(p.on[6]):] = False
    assert np.array_equal(got, want) and s.keeper.dark == [6, 7, 8] and not s.problem
    board.done = 0
    s.stop()
    s.close()


# ------------------------------------------------------------------ recordings with simulated devices
@pytest.fixture
def engine(tmp_path):
    made = []

    def start(late=0.0):
        c = with_slm(make(tmp_path))
        c["simulation"]["slm_late_s"] = late
        c["storage"].update(record_nwb=True, frame_details=True)  # as new setups record
        c["scan"]["resonance_hz"] = 12000
        c["galvo"].update(mark_average=6, mark_ms=200.0, grid=4)
        e = TwoPhotonEngine(c)
        made.append(e)
        e.wait_ready()
        return e
    yield start
    for e in made:
        e.shutdown()


def run(e, start, *args, seconds=100):
    start(*args)
    end = time.monotonic() + seconds
    while (e.head.busy or e.head._then_check or e.state != "idle") and time.monotonic() < end:
        e.poll()
        time.sleep(0.005)
    assert e.state == "idle"
    return e.head.result


def test_calibration_with_bleached_marks(engine, tmp_path):
    e = engine()
    assert e.holograms and e.has_scan_head and e.links["slm"].connected
    light(e)
    r = run(e, e.head.calibrate)
    assert not e.head.error and r["what"] == "checked" and r["marks"] >= 3 and r["max_um"] < 2
    wanted = slm.simulated_field(e.cfg, [(50, 0), (-40, 60)])
    assert np.allclose(e.calibration.pixels_to_volts(wanted), [(50, 0), (-40, 60)], atol=2)
    r = run(e, e.head.check, wanted)
    assert r["max_um"] < 2
    kept = next(tmp_path.rglob("hologram_calibration_simulated.yaml"))
    assert np.allclose(GalvoCalibration.load(kept).pixels_to_volts(wanted), [(50, 0), (-40, 60)], atol=2)
    e.cfg["slm"]["focal_mm"] = 7.0
    assert "hologram was calibrated" in e.opto_pulses(e.plan()[0], OptoPlan(targets=at(e.cfg, (50, 0)), events=[event(1, "A")]))[1][0]


@pytest.mark.parametrize("late", [0.0, 1.0])
def test_recording_with_holograms(engine, tmp_path, late):
    e = engine(late)
    cal = known(e.cfg)
    cal.made_with = geometry(e.cfg)
    e.set_calibration(cal)
    light(e)
    e.opto_plan = OptoPlan(targets=at(e.cfg, (50, 0), (-40, 60)), events=[event(0.5, "A"), event(1.6, "AB")])
    e.cfg["acquisition"]["duration_s"] = 2.5
    e.start_recording()
    r = e.wait_idle(60)
    m = details(e)
    rows = list(csv.DictReader(open(next(tmp_path.rglob("*_stim.csv")), encoding="utf-8")))
    assert len(rows) == 3 + 6 and len(m["opto"]["holograms"]) == 2 and m["opto"]["holograms"][1]["targets"] == ["A", "B"]
    log = max(tmp_path.rglob("*_framelog.csv"), key=lambda f: f.name)
    lit = sum(float(x["opto_ms"]) for x in csv.DictReader(open(log, encoding="utf-8")))
    assert lit == pytest.approx(1000 * sum(float(x["off_s"]) - float(x["on_s"]) for x in [*rows[:3], *rows[3::2]] if x["light"] == "1"), abs=0.1)
    if late:
        assert "without light" in " ".join(r["problems"]) and [x["light"] for x in rows] == ["1"] * 3 + ["0"] * 6
    else:
        assert r["problems"] == [] and all(x["light"] == "1" for x in rows)
    until(lambda: e.poll() or e.links["slm"].state.get("shown") == "flat")
    e.start_recording()  # a second one: what the first left behind lets no pulse through and holds none back
    e.wait_idle(60)
    second = max(tmp_path.rglob("*_stim.csv"), key=lambda f: f.name)
    assert [x["light"] for x in csv.DictReader(open(second, encoding="utf-8"))] == [x["light"] for x in rows]


def test_stop_in_the_dark_between_two_patterns(engine):
    e = engine()
    cal = known(e.cfg)
    cal.made_with = geometry(e.cfg)
    e.set_calibration(cal)
    light(e)
    e.opto_plan = OptoPlan(targets=at(e.cfg, (50, 0), (-40, 60)), events=[event(0.3, "A"), event(1.6, "AB")])
    e.cfg["acquisition"]["duration_s"] = 2.5
    e.start_recording()
    until(lambda: e.poll() or e.world[WANTED] >= 2)
    e.stop()
    e.wait_idle(30)
    until(lambda: e.poll() or e.links["slm"].state.get("shown") == "flat" and not e.links["laser"].state["emission"])
    assert e.world[SHOWN] == -1 and not [t for t in threading.enumerate() if t.name == "patterns of the SLM"]


def test_screen_shows_what_it_is_given(painter):  # noqa: F811
    """With OpenGL: pixel for pixel, the first row on top, black where there is no pattern."""
    from pyris.drivers.slm.monitor import Painter
    p, target = Painter(painter.context, (40, 20)), painter.context.simple_framebuffer((40, 20), components=3)
    for k in range(3):
        levels = np.random.default_rng(k).integers(0, 256, (16, 32), dtype=np.uint8)
        p.take(levels)
        p.draw(target)
        assert p.right(target, levels)
    there = np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(20, 40, 3)[::-1]
    assert there[0, 0].tolist() == [levels[0, 0]] * 3 and not there[16:].any() and not there[:, 32:].any()
    assert not p.right(target, 255 - levels)


# ------------------------------------------------------------------ in the windows
def test_a_new_setup_can_have_one(tmp_path):
    from pyris.drivers import catalogue
    from pyris.engine import newrig
    c = newrig.empty("twophoton")
    assert c["slm"]["two_pi_level"] == 256 and c["hardware"]["slm"] == "none" and not [p for p in catalogue.places(c) if p.path[0] == "slm"]
    ids = [d.id for d in drivers.devices().values() if d.kind == "slm"]
    assert {"meadowlark-slm-1024", "hamamatsu-x15213-usb", "hamamatsu-x15213-dvi", "holoeye-pluto-2-1", "slm-as-screen"} <= set(ids)
    for name in ids:
        newrig.choose(c, "slm", name)
        asked = {".".join(map(str, p.path)) for p in catalogue.places(c) if p.path[0] == "slm"}
        assert ("slm.pixels" in asked) == (name in ("meadowlark-slm", "slm-as-screen")) == ("slm.pitch_um" in asked)
        assert "slm.focal_mm" in asked and "(untested)" in drivers.devices()[name].words


def test_bleach_of_all_targets_at_once():
    from pyris.gui.twophoton.frap_window import event_of
    d = {"pulse_ms": 5.0, "before_s": 2.0, "passes": 3, "power_mw": 10.0}
    one, together = event_of(d, list("ABC"), 0.0), event_of(d, list("ABC"), 0.0, together=True)
    assert one.pulse_ms == 15 and together.pulse_ms == 5  # else each would get three times as much


def test_page_with_holograms(tmp_path, monkeypatch):
    from PySide6 import QtWidgets
    from labstyle import apply_plot_style, apply_style
    from pyris.gui.opto_tab import T_COLS
    from pyris.gui.twophoton import settings as fields
    from pyris.gui.twophoton.opto_page import CalibrationDialog
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes))
    c = with_slm(make(tmp_path))
    c["rig"]["made_in_pyris"] = True
    assert "Light modulator" in [s[0] for s in fields.sections(c)]
    e = TwoPhotonEngine(c)
    w = TwoPhotonWindow(e)
    try:
        w.show()
        until(lambda: app.processEvents() or e.state == "idle" and all(link.connected for link in e.links.values()), 40)
        light(e)
        page = w.opto
        page.update_state()
        assert "Hologram not calibrated" in page.head_state._label.text() and not page.calib_btn.isHidden()
        assert not page.tt.isColumnHidden(T_COLS.index("z_um")) and page.tt.isColumnHidden(T_COLS.index("shape"))
        dialog = CalibrationDialog(e.cfg)
        dialog.fields["half_range_um"].setValue(80)
        dialog.accept()
        assert e.cfg["slm"]["half_range_um"] == 80
        cal = known(e.cfg)
        cal.made_with = geometry(e.cfg)
        e.set_calibration(cal)
        e.cfg["acquisition"]["duration_s"] = 5.0
        page.plan.targets, page.plan.events = at(e.cfg, (50, 0), (-40, 60)), [event(1, "AB")]
        page.refresh()
        said = page.result.text() if hasattr(page.result, "text") else page.result._label.text()
        assert "up to 2 targets at a time" in said and "mW of the laser" in said
        page.tt.item(0, T_COLS.index("z_um")).setText("20")
        assert page.plan.targets[0].z_um == 20 and "slm.z_scale" in page.result._label.text()
        w.devices.update_status() if hasattr(w, "devices") else None
    finally:
        w.close()
        app.processEvents()
