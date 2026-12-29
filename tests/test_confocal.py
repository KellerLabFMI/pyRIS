"""Spinning disk, pulsed laser and pinhole: drivers with imitated units, and the widefield engine with simulated ones. Nothing here was tried with a real unit."""

import copy
import json
import os
import re
import time

import pytest

from pyris import drivers
from pyris.drivers import catalogue
from pyris.engine import newrig
from pyris.engine.config import defaults, load_config, read_rig, rig_files
from pyris.engine.confocal import match
from pyris.engine.confocal.control import present
from pyris.engine.confocal.pinhole import airy_units
from pyris.engine.engine import Engine
from pyris.engine.widfile import read_wii

RIGS = sorted(p.parent.name for p in rig_files(drivers.REPO_ROOT / "rigs"))


# ------------------------------------------------------------------ the exposure and the disk
def test_whole_numbers_of_scans_give_no_stripes():
    # CSU-X1: 12 images per turn; 1800 rpm is 360 images/s
    assert match.scans(1 / 360, 1800, 12) == pytest.approx(1)
    assert match.stripes(3) == 0 and match.stripes(3.5) > match.stripes(30.5) > 0
    assert match.fits(1) and match.fits(200.5) and not match.fits(0.5) and not match.fits(3.5)


def test_stripes_are_the_spread_of_the_light_over_the_image():
    """A place that is scanned once more than another gets more light: compared with a count over many places."""
    n = 3.3
    places = [i / 10000 for i in range(10000)]  # when, within a scan, the pinhole comes by first
    hits = [int(n - p) + (n - p >= 0 and 1) if n >= p else 0 for p in places]
    mean = sum(hits) / len(hits)
    spread = (sum((h - mean) ** 2 for h in hits) / len(hits)) ** 0.5 / mean
    assert match.stripes(n) == pytest.approx(spread, rel=0.02)


def test_the_speed_or_exposure_that_is_offered_fits():
    for exposure in (0.0013, 0.0047, 0.0101, 0.033):
        rpm = match.fitting_rpm(exposure, 12, 1500, 10000)
        assert 1500 <= rpm <= 10000 and match.fits(match.scans(exposure, rpm, 12))
        assert match.fits(match.scans(match.fitting_exposure(exposure, 1800, 12), 1800, 12))
    assert match.fitting_rpm(0.0001, 3, 1500, 4000) is None  # no speed is fast enough


# ------------------------------------------------------------------ units on a serial port
class Port:
    """answers(command) -> text, with the end of line of the unit."""

    def __init__(self, answers, end=b"\r"):
        self.answers, self.end, self.sent, self.waiting, self.closed = answers, end, [], b"", False

    def write(self, data):
        command = data.decode().rstrip("\r\n")
        self.sent.append(command)
        answer = self.answers(command)
        if answer is not None:
            self.waiting += answer.encode() + self.end

    def read_until(self, end):
        i = self.waiting.find(end)
        got = self.waiting if i < 0 else self.waiting[:i + 1]
        self.waiting = self.waiting[len(got):]
        return got

    def reset_input_buffer(self):
        self.waiting = b""

    def close(self):
        self.closed = True


def unit(monkeypatch, device, answers, end=b"\r"):
    """The driver of a file in devices/, connected to an imitated unit."""
    port = Port(answers, end)
    monkeypatch.setattr("serial.Serial", lambda *a, **k: port)
    cfg = copy.deepcopy(defaults("widefield"))
    cfg["hardware"]["disk"] = device
    cfg["disk"]["com_port"] = "COM9"
    known = drivers.devices("disk")[device]
    cfg["disk"].update(copy.deepcopy(known.settings["disk"]))
    d = drivers.load("disk", known.driver)(cfg)
    d.open()
    return d, port


class Yokogawa:
    """CSU-W1 with a dichroic and an emission wheel; what it does not have it refuses."""

    def __init__(self, top=4000):
        self.v, self.top = {"MS": 1500, "FW_POS, 1": 1, "DMM_POS, 1": 2, "DC_SLCT": 1}, top
        self.shutter, self.bright, self.busy = "OPEN", "OFF", 0

    def __call__(self, c):
        name, _, value = c.rpartition(", ")
        if c in ("SHO", "SHC"):
            self.shutter = "OPEN" if c == "SHO" else "CLOSE"
        elif c in ("BF_ON", "BF_OFF"):
            self.bright = c[3:]
        elif c == "MS_STOP":
            self.v["MS"] = 0
        elif c == "MS_RUN":
            self.v["MS"] = 1500
        elif c == "MS_MAX, ?":
            return f"{self.top}:A"
        elif c == "SH, ?":
            return self.shutter
        elif c == "BF_POS, ?":
            return self.bright
        elif name not in self.v:
            return ":N"
        elif value == "?":
            return f"{self.v[name]}:A"
        elif name == "MS" and self.busy:
            self.busy -= 1
            return ":N"
        else:
            self.v[name] = int(value)
        return ":A"


class Csu22:
    """rsm: speed; rsn: shutter and filter in the bits of the third character."""

    def __init__(self):
        self.rpm, self.shut, self.full, self.heard = 1800, False, True, []

    def __call__(self, c):
        self.heard.append(c)
        if c == "rsm":
            return f"{self.rpm}"
        if c == "rsn":
            return f"nA{2 * self.shut + 4 * self.full}"
        if c[:2] == "ms":
            self.rpm = int(c[2:])
        elif c in ("sh0", "sh1"):
            self.shut = c == "sh1"
        elif c in ("nd0", "nd1") and self.shut:
            self.full = c == "nd1"
        else:
            return ":N"
        return ":A"


def test_the_shutter_of_a_csu_opens_at_most_three_times_a_second(monkeypatch):
    """More can break it (manual of the CSU-X1, 7.4). It closes at once."""
    now, waited = [100.0], []
    d, port = unit(monkeypatch, "yokogawa-csu-x1", Yokogawa())
    monkeypatch.setattr("pyris.drivers.yokogawa.time.monotonic", lambda: now[0])

    def sleep(s):
        waited.append(s)
        now[0] += s
    monkeypatch.setattr("pyris.drivers.yokogawa.time.sleep", sleep)
    d.set_shutter(True)
    d.set_shutter(False)
    assert not any(waited)
    d.set_shutter(True)
    assert now[0] >= 100 + 1 / 3
    now[0] += 5
    d.set_shutter(False)
    del waited[:]
    d.set_shutter(True)
    assert not any(waited) and port.sent[-1] == "SHO"


def test_csu22(monkeypatch):
    fake = Csu22()
    d, port = unit(monkeypatch, "yokogawa-csu-22", fake)
    s = d.status()
    assert (s["rpm"], s["shutter"], s["spinning"], s["parts"]) == (1800, False, True, {"neutral": 2})  # opening it closes the shutter
    d.set_speed(5000)
    d.set_shutter(True)
    del fake.heard[:]
    d.set_part("neutral", 1)
    assert fake.heard == ["rsn", "sh1", "nd0", "sh0"] and d.status()["parts"] == {"neutral": 1} and d.status()["shutter"]
    for wrong in (1499, 5001):
        with pytest.raises(ValueError):
            d.set_speed(wrong)
    with pytest.raises(RuntimeError, match="did not understand"):
        d.tell("xx")
    with pytest.raises(RuntimeError, match="own controls"):
        d.spin(False)
    d.close()
    assert fake.shut and port.closed


def test_yokogawa(monkeypatch):
    fake = Yokogawa()
    d, port = unit(monkeypatch, "yokogawa-csu-w1", fake)
    assert fake.shutter == "CLOSE"  # closed as soon as it is connected
    assert d.parts == {"emission": 10, "dichroic": 3, "disk": 2}
    d.set_shutter(True)
    d.set_speed(3000)
    s = d.status()
    assert (s["rpm"], s["wanted"], s["spinning"], s["shutter"], s["in_beam"]) == (3000, 3000, True, True, True)
    d.set_in_beam(False)
    d.set_part("dichroic", 3)
    assert d.status()["in_beam"] is False and fake.v["DMM_POS, 1"] == 3
    before = list(port.sent)
    for wrong in (lambda: d.set_speed(5000), lambda: d.set_speed(1000), lambda: d.set_part("dichroic", 4), lambda: d.set_part("port", 1)):
        with pytest.raises(ValueError):
            wrong()
    assert port.sent == before  # refused before anything is sent
    d.close()
    assert fake.shutter == "CLOSE" and fake.v["MS"] == 0 and port.closed
    assert port.sent[-2:] == ["SHC", "MS_STOP"]  # dark first


def test_yokogawa_basic_model_and_busy_motor(monkeypatch):
    monkeypatch.setattr("pyris.drivers.yokogawa.time.sleep", lambda s: None)
    fake = Yokogawa(top=1800)
    d, _ = unit(monkeypatch, "yokogawa-csu-x1", fake)
    assert d.highest == 1800
    with pytest.raises(ValueError, match="1800"):
        d.set_speed(5000)
    fake.busy = 3  # it refuses while the motor still changes
    d.set_speed(1700)
    assert fake.v["MS"] == 1700
    fake.busy = 100
    with pytest.raises(RuntimeError, match="refused"):
        d.set_speed(1600)
    d.close()


class Crest:
    def __init__(self, v3=True, shutter=False):
        self.v3, self.v, self.n = v3, {"B": 1, "C": 2, "A": 1, "D": 1, "N": 1, "P": 0}, {"B": 8, "C": 5, "A": 8, "D": 3, "P": 2}
        if shutter:
            self.v["S"] = 1

    def __call__(self, c):
        if c == "v":
            return "Crest driver Ver 1.0" if self.v3 else None
        if c[0] == "r":
            return f"{c}{self.n.get(c[1], '')}" if c.endswith("N") and len(c) == 3 and self.v3 else f"{c}{self.v.get(c[1], '')}"
        self.v[c[0]] = int(c[1:])
        return c


def test_xlight_v3_tells_what_it_has(monkeypatch):
    fake = Crest()
    d, port = unit(monkeypatch, "xlight-v3", fake)
    assert d.parts == {"emission": 8, "excitation": 8, "dichroic": 5, "camera_mirror": 2, "disk": 2}
    d.set_part("disk", 2)
    d.set_part("camera_mirror", 2)
    assert (fake.v["D"], fake.v["P"]) == (2, 1)
    d.set_in_beam(False)
    s = d.status()
    assert s["in_beam"] is False and s["parts"]["disk"] is None and s["rpm"] == 15000
    d.set_in_beam(True)
    assert fake.v["D"] == 2  # the disk that was chosen, not the first
    with pytest.raises(RuntimeError, match="own controls"):
        d.set_speed(10000)
    d.close()
    assert fake.v["N"] == 0


def test_older_crest_units_take_the_numbers_of_the_file(monkeypatch):
    monkeypatch.setattr("pyris.drivers.disk.crestoptics.time.sleep", lambda s: None)
    fake = Crest(v3=False)
    d, port = unit(monkeypatch, "xlight-v2", fake)
    assert "v" not in port.sent and not any(re.fullmatch("r.N", c) for c in port.sent)
    assert d.parts == {"emission": 8, "excitation": 8, "dichroic": 5, "disk": 2}
    fake = Crest(v3=False, shutter=True)
    d, port = unit(monkeypatch, "carv2", fake)
    assert "shutter" in d.can and fake.v["S"] == 0
    d.set_shutter(True)
    d.close()
    assert fake.v["S"] == 0 and fake.v["N"] == 0


def test_a_wrong_device_on_the_port(monkeypatch):
    with pytest.raises(RuntimeError, match="not an X-Light V3"):
        unit(monkeypatch, "xlight-v3", lambda c: "hello")


def test_diskovery(monkeypatch):
    v = {"PRODUCT_MODEL": "DISKOVERY", "PRESET_SD": "1", "PRESET_IRIS": "2", "PRESET_FILTER_W": "1", "MOTOR_RUNNING_SD": "0"}

    def answers(c):
        kind, _, rest = c.partition(":")
        if kind == "Q":
            return f"{rest}={v[rest]}" if rest in v else None
        name, value = rest.split(",")
        v[name] = value
        return f"STATUS=0\n{name}={value}\nSTATUS=1"
    monkeypatch.setattr("pyris.drivers.disk.diskovery.Diskovery.TIMEOUT_S", 0.05)
    d, port = unit(monkeypatch, "diskovery", answers, b"\n")
    assert set(d.parts) == {"disk", "iris", "emission"}
    d.spin(True)
    d.set_part("disk", 4)
    n = len(port.sent)
    d.set_part("disk", 4)
    assert port.sent[n:] == ["Q:PRESET_SD"]  # nothing to move: it would say nothing
    s = d.status()
    assert s["spinning"] and s["parts"]["disk"] == 4 and s["wanted"] is None
    d.close()
    assert v["MOTOR_RUNNING_SD"] == "0"


# ------------------------------------------------------------------ a laser of one wavelength, the pinhole
def test_laser_of_one_wavelength(monkeypatch):
    cfg = copy.deepcopy(defaults("widefield"))
    laser = drivers.load("imaging_laser", "fixed")
    with pytest.raises(RuntimeError):
        laser(cfg).open()  # the wavelength is not entered
    cfg["imaging_laser"]["fixed_nm"] = 1040
    d = laser(cfg)
    d.open()
    assert d.status()["shutter"] is None and d.status()["wavelength_nm"] == 1040
    d.set_shutter(False)
    with pytest.raises(RuntimeError, match="do it at the laser"):
        d.set_shutter(True)
    with pytest.raises(ValueError):
        d.set_wavelength(920)


def test_pinhole_wheel(monkeypatch, tmp_path):
    (tmp_path / "ThorPinholeStepper.dll").write_bytes(b"")
    (tmp_path / "ThorPinholeStepperSettings.xml").write_text("<a/>")
    (tmp_path / "MPH16_SDK.h").write_text("""
        /* enum { PARAM_PINHOLE_POS = 1 }; */
        #define PARAM_PINHOLE_ALIGNMENT_MODE (0x2BF)
        enum Params { PARAM_FIRST = 700, PARAM_PINHOLE_POS = 701, // the place
                      PARAM_PINHOLE_POS_CURRENT };
        typedef enum { STATUS_BUSY = 0, STATUS_READY, STATUS_ERROR } Status;""")
    from pyris.drivers.pinhole import thorlabs_mph16 as module
    calls, at = [], [0, 0]

    class Library:
        def __getattr__(self, name):
            def call(*args):
                calls.append(name)
                if name == "FindDevices":
                    args[0]._obj.value = 1
                elif name == "SetParam" and args[0].value == 701:
                    at[1] = args[1].value
                elif name == "StartPosition":
                    at[0] = at[1]
                elif name == "StatusPosition":
                    args[0]._obj.value = 1
                elif name == "GetParam":
                    assert args[0].value == 702
                    args[1]._obj.value = at[0]
                return 1
            return call
    monkeypatch.setattr(module.ThorlabsMph16, "_load", staticmethod(lambda file: Library()))
    cfg = copy.deepcopy(defaults("twophoton"))
    cfg["pinhole"].update(library_folder=str(tmp_path), sizes_um=[25, 50, 100], emission_nm=520, magnification=80, na=1.0)
    d = module.ThorlabsMph16(cfg)
    d.open()
    d.choose(50)
    assert d.status()["um"] == 50 and d.status()["airy"] == pytest.approx(50 / (1.22 * 0.52 * 80))
    with pytest.raises(ValueError, match="no pinhole"):
        d.choose(60)
    d.close()
    assert calls[-1] == "TeardownDevice"
    cfg["pinhole"]["sizes_um"] = "25; 50, 100"  # as typed in the window for a new setup
    assert d.sizes == [25, 50, 100]
    assert airy_units(50, {"emission_nm": None}) is None


# ------------------------------------------------------------------ the engine
@pytest.fixture
def make(tmp_path):
    engines = []

    def start(change=lambda cfg: None):
        cfg = load_config(str(tmp_path / "none.yaml"))
        cfg.update(min_free_disk_gb=0, **{k: str(tmp_path / k) for k in ("save_folder", "test_stack_id_folder", "lost_frames_folder", "records_folder")})
        cfg["calibration"]["file"] = str(tmp_path / "calibration.yaml")
        cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
        cfg["storage"].update(online_compression=False, save_details=True)
        cfg["hardware"].update(disk="simulated", imaging_laser="simulated", power="simulated")
        cfg["power"]["mw_at_full"] = {920: 300.0}
        cfg["leds"][0].update(laser=True, center_nm=920, name="Laser 920")
        change(cfg)
        e = Engine(cfg)
        engines.append(e)
        e.wait_ready()
        poll(e, lambda: all(link.answered for link in e.confocal.links.values()))
        return e
    yield start
    for e in engines:
        e.shutdown()


def poll(e, until, seconds=30):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, e.log[-8:]
        e.poll()
        time.sleep(0.01)


def turn(e, rpm=3000):
    c = e.confocal
    c.set_speed(rpm)
    c.spin(True)
    c.set_disk_shutter(True)
    poll(e, lambda: c.state("disk").get("shutter") and c.state("disk").get("rpm") == rpm)


def shutter(e):
    return e.confocal.state("imaging_laser").get("shutter")


def test_no_light_on_a_disk_that_stands(make):
    e = make()
    with pytest.raises(RuntimeError, match="disk stands"):
        e.start_live()
    e.confocal.spin(True)
    poll(e, lambda: e.confocal.state("disk")["spinning"])
    if e.confocal.state("disk")["rpm"] < 9000:
        with pytest.raises(RuntimeError, match="not at its speed"):
            e.start_live()
    poll(e, lambda: e.confocal.state("disk")["rpm"] == 10000)
    with pytest.raises(RuntimeError, match="shutter of the disk unit is closed"):
        e.start_live()
    assert e.state == "idle" and shutter(e) is False


def test_the_laser_shutter_is_open_only_during_a_run(make):
    e = make()
    turn(e)
    assert shutter(e) is False
    e.start_live()
    assert shutter(e) is True
    e.stop()
    poll(e, lambda: e.state == "idle" and shutter(e) is False)


def test_a_recording_says_what_disk_and_laser_did(make, tmp_path):
    e = make()
    turn(e)
    e.confocal.set_wavelength(920)
    poll(e, lambda: e.confocal.wavelength_nm == 920 and e.confocal.state("imaging_laser")["ready"])
    e.confocal.set_power(20)
    poll(e, lambda: e.confocal.state("power").get("percent") == 20 and e.confocal.state("power").get("arrived"))
    e.start_recording(duration_s=1.0)
    for wrong in (lambda: e.confocal.spin(False), lambda: e.confocal.set_speed(2000), lambda: e.confocal.set_wavelength(900)):
        with pytest.raises(RuntimeError, match="during a recording"):
            wrong()
    e.confocal.set_power(30)  # this may change, and is saved
    poll(e, lambda: e.state == "idle")
    poll(e, lambda: shutter(e) is False)
    wii = read_wii(next((tmp_path / "save_folder").rglob("*.wii")))
    text = str(wii)
    assert "3000" in text and "Laser_power_mW_at_sample" in text and "Disk_scans_per_exposure" in text
    meta = json.loads(next((tmp_path / "save_folder").rglob("*_acq.json")).read_text())
    assert meta["confocal"]["disk"]["rpm"] == 3000 and meta["confocal"]["power"]["mw_at_sample"] == pytest.approx(60)
    assert any("30 %" in words for _, words in meta["confocal"]["changes"])


def test_a_disk_that_slows_down_is_told(make, monkeypatch):
    e = make()
    turn(e)
    e.start_recording(duration_s=2.0)
    monkeypatch.setattr(e.confocal, "_off_speed", lambda: "it has 2000 instead of 3000 rpm")
    poll(e, lambda: e.state == "idle")
    assert [t for _, lv, t in e.log if "it has 2000" in t and lv == "ERROR"]


def test_a_disk_that_stops_ends_the_light(make):
    e = make()
    turn(e)
    e.start_live()
    for wrong in (lambda: e.confocal.spin(False),):
        with pytest.raises(RuntimeError, match="Light is on"):
            wrong()
    e.confocal.device("disk").spin(False)  # by itself, or by hand at the unit
    poll(e, lambda: e.state == "idle" and shutter(e) is False)
    assert [t for _, lv, t in e.log if "the disk stands" in t and lv == "ERROR"]


def test_light_switched_by_hand_needs_a_disk_that_turns(make):
    e = make()
    with pytest.raises(RuntimeError, match="disk stands"):
        e.set_output("led:0", True)
    e.set_output("led:0", False)
    turn(e)
    e.set_output("led:0", True)
    poll(e, lambda: (e.board_static or {}).get("leds", [False])[0])
    with pytest.raises(RuntimeError, match="Light is on"):
        e.confocal.spin(False)
    e.confocal.device("disk").spin(False)
    poll(e, lambda: not (e.board_static or {}).get("leds", [False])[0])


def test_limits(make):
    e = make()
    c = e.confocal
    for wrong, words in ((lambda: c.set_power(60), "150"), (lambda: c.set_power(101), "outside"), (lambda: c.set_speed(20000), "outside"),
                         (lambda: c.set_wavelength(2000), "outside")):  # 60 % is 180 mW
        with pytest.raises(ValueError, match=words):
            wrong()
    c.set_power(40)


def test_the_exposure_is_compared_with_the_disk(make):
    e = make(lambda cfg: cfg["acquisition"].update(exposure_ms=4.7))
    turn(e, 1700)
    sched = e.plan()
    assert sched.ok and any("rpm fits" in w for w in sched.warnings)
    what, rpm = e.confocal.fitting(sched)
    turn(e, rpm)
    assert not any("disk" in w.lower() for w in e.plan().warnings)
    e.confocal.set_in_beam(False)
    poll(e, lambda: e.confocal.state("disk")["in_beam"] is False)
    assert e.confocal.scans(sched) is None


def test_a_laser_that_does_not_open_gives_no_run(make, monkeypatch):
    e = make()
    turn(e)
    monkeypatch.setattr("pyris.engine.confocal.control.OPEN_S", 0.2)
    laser = e.confocal.device("imaging_laser")
    monkeypatch.setattr(laser, "set_shutter", lambda on: None)
    with pytest.raises(RuntimeError, match="did not open"):
        e.start_live()
    poll(e, lambda: e.state == "idle")


def test_everything_is_off_at_the_end(make):
    e = make()
    turn(e)
    e.start_live()
    disk, laser, power = (e.confocal.device(k) for k in ("disk", "imaging_laser", "power"))
    e.shutdown()
    assert not disk.shutter and not disk.turning
    assert not any(d.connected for d in (disk, laser, power))


@pytest.mark.parametrize("line, told", [("", "Close it by hand"), ("Dev1/port0/line5", "Shutter closed")])
def test_what_is_said_of_the_shutter_of_a_laser_run_by_hand(make, line, told):
    e = make(lambda cfg: (cfg["hardware"].update(imaging_laser="fixed-laser"), cfg.update(_simulate=True),
                          cfg["imaging_laser"].update(fixed_nm=920, shutter_line=line)))
    poll(e, lambda: e.confocal.state("imaging_laser"))
    assert shutter(e) is (False if line else None)
    done = e.shutdown()
    assert told in next(item.text for item in done.items if item.name == "Imaging laser")


# ------------------------------------------------------------------ setups
@pytest.mark.parametrize("rig", RIGS)
def test_no_setup_of_the_lab_has_any_of_it(rig):
    cfg = read_rig(drivers.REPO_ROOT / "rigs" / rig / "rig.yaml")
    hardware = cfg["hardware"]
    assert hardware.get("disk", "none") == "none" and hardware.get("pinhole", "none") == "none"
    if (cfg["rig"].get("engine") or "widefield") == "widefield":
        assert hardware.get("imaging_laser", "none") == "none" and hardware.get("power", "none") == "none"
    assert not any(led.get("laser") for led in cfg.get("leds") or [])


def test_power_and_laser_have_the_settings_that_their_drivers_know():
    """Those of the two-photon setups: a key that a new driver there needs must not be missing here."""
    ours, theirs = defaults("widefield"), defaults("twophoton")
    with_mirrors = {"curve", "timed", "clock_in", "dark_return", "ahead_s", "ahead_recording_s"}  # a camera setup has no mirrors to switch it with (beam.py)
    of_a_pulse = {"max_pulse_nj", "max_focus_nj", "photons", "pulse_mhz", "attenuation_um", "max_one_photon_mw"}  # for one focus with few and strong pulses, not for the many of a disk
    in_steps = {"step_counts", "max_step_counts"}  # a wave plate that only a two-photon setup can have (engines in devices/waveplate-by-steps.yaml)
    for kind in ("power", "imaging_laser"):
        assert set(theirs[kind]) - with_mirrors - of_a_pulse - in_steps == set(ours[kind])


def test_a_laser_in_the_network_can_be_the_light_of_a_disk(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.gui.settings_page import confocal as confocal_sections
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg["hardware"].update(disk="xlight-v3", imaging_laser="cronus-3p", power="rotation-mount")
    paths = [f.path for section in confocal_sections(cfg) for f in section[3]]
    assert {("imaging_laser", "serial"), ("imaging_laser", "address"), ("imaging_laser", "channel")} <= set(paths) and ("imaging_laser", "com_port") not in paths
    cfg["hardware"]["imaging_laser"] = "discovery"
    assert ("imaging_laser", "com_port") in [f.path for section in confocal_sections(cfg) for f in section[3]]


def test_a_setup_without_it_has_no_part_of_it(tmp_path):
    cfg = load_config(str(tmp_path / "none.yaml"))
    assert present(cfg) == ()


def test_a_laser_as_the_light_of_a_new_setup():
    light = drivers.devices("led")["laser-light"]
    assert light.entry["leds"]["laser"] is True
    assert "laser-light" in {d.id for d in catalogue.for_engine("widefield")["led"]}
    place, entry = newrig.new_entry(light, 1040)
    assert place == "leds" and (entry["name"], entry["suffix"], entry["center_nm"]) == ("Laser 1040", "laser1040", 1040)


def test_a_new_setup_with_a_disk(tmp_path, monkeypatch, private_settings):
    """As it is made in the start window: chosen, wired, written, read again, and it records with simulated devices."""
    (tmp_path / "rigs").mkdir()
    monkeypatch.setattr("pyris.engine.config.REPO_ROOT", tmp_path)
    monkeypatch.setattr(newrig, "host", lambda: "TEST")
    cfg = newrig.empty("widefield")
    assert not [k for k in ("disk", "imaging_laser", "power") if k in catalogue.missing(cfg)]  # a setup is complete without them
    for kind, device in (("camera", "pco-panda-42"), ("board", "ni-board"), ("disk", "yokogawa-csu-mp"), ("imaging_laser", "fixed-laser")):
        newrig.choose(cfg, kind, device)
    newrig.add(cfg, drivers.devices("led")["laser-light"], 1040)
    asked = {".".join(map(str, p.path)) for p in catalogue.places(cfg)}
    assert {"disk.images_per_turn", "imaging_laser.fixed_nm"} <= asked and "disk.max_rpm" not in asked  # its file knows it
    for p in catalogue.places(cfg):
        path = ".".join(map(str, p.path))
        if path in ("disk.images_per_turn", "imaging_laser.fixed_nm"):
            newrig.enter(cfg, p, {"disk.images_per_turn": "2", "imaging_laser.fixed_nm": "1040"}[path])
    path = tmp_path / "rigs" / "disk" / "rig.yaml"
    newrig.write(path, cfg)
    cfg = load_config(path)
    drivers.apply(cfg, cfg["hardware"]["disk"])  # as when it is connected
    assert (cfg["disk"]["images_per_turn"], cfg["disk"]["max_rpm"], cfg["hardware"]["disk"]) == (2, 10000, "yokogawa-csu-mp")
    assert cfg["leds"][0]["laser"] and cfg["leds"][0]["center_nm"] == 1040
    d = drivers.load("disk", "by_hand")(cfg)
    d.open()
    assert d.status()["spinning"] is False and d.wiring  # until somebody says that it turns


def test_two_photon_light_is_not_judged_by_one_photon_spectra(tmp_path):
    from pyris.engine.optics import evaluate, load_optics
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg["leds"][0].update(laser=True, center_nm=920, name="Laser 920")
    got = evaluate(cfg, load_optics(cfg), [{"camera": 0, "led": 0, "suffix": "ch525"}, {"camera": 1, "led": 1, "suffix": "ch610"}])
    words = [t for _, t in got["channels"][0]["items"]]
    assert any("two photons" in t for t in words) and not any("Crosstalk" in t or "of peak" in t for t in words)
    assert any("Excitation" in t for _, t in got["channels"][1]["items"])
    cfg["leds"][0].update(center_nm=488)  # a laser for one photon is a light like the others
    assert any("Excitation" in t for _, t in evaluate(cfg, load_optics(cfg), [{"camera": 0, "led": 0, "suffix": "ch525"}])["channels"][0]["items"])


# ------------------------------------------------------------------ the panels
def test_panel(make, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from pyris.gui.confocal_panel import ConfocalPanel
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = make(lambda cfg: cfg["acquisition"].update(exposure_ms=4.7))
    p = ConfocalPanel(e)
    p.update_state(e.plan())
    assert p.spin.text() == "Disk stands" and not p.spin.lit
    turn(e, 1700)
    p.update_state(e.plan())
    assert p.spin.text() == "Disk turns" and p.shutter.text() == "Shutter open" and "1700 rpm" in p.disk_state._said
    assert not p.fix.isHidden() and "rpm" in p.fix.text()
    p.fix.click()
    poll(e, lambda: e.confocal.state("disk")["rpm"] == e.confocal.state("disk")["wanted"] != 1700)
    p.update_state(e.plan())
    assert p.fix.isHidden()
    p.power._box.setValue(90)  # 270 mW
    assert "150" in p.status.text() and p.power._box.value() == 0


def test_pinhole_in_the_two_photon_window(tmp_path):
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.twophoton.pinhole_panel import PinholePanel
    from pyris.gui.twophoton.settings import sections
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = load_config(drivers.REPO_ROOT / "rigs" / "rig2-2p" / "rig.yaml")
    assert "Pinhole" not in [s[0] for s in sections(cfg)]
    cfg.update(_simulate=True, min_free_disk_gb=0, **{k: str(tmp_path / k) for k in ("save_folder", "test_stack_id_folder", "lost_frames_folder", "records_folder")})
    cfg["hardware"]["pinhole"] = "pinhole-by-hand"
    cfg["pinhole"].update(sizes_um=[25, 50], emission_nm=520, magnification=80, na=1.0)
    assert "Pinhole" in [s[0] for s in sections(cfg)]
    e = TwoPhotonEngine(cfg)
    try:
        poll(e, lambda: e.state == "idle" and e.links["pinhole"].connected)
        p = PinholePanel(e)
        p.update_state()
        assert [p.size.itemText(i) for i in range(p.size.count())] == ["25 µm", "50 µm", "No pinhole"]
        e.set_pinhole(50)
        poll(e, lambda: e.links["pinhole"].state.get("um") == 50)
        assert e._settings_now()["pinhole"]["airy"] == pytest.approx(0.985, abs=0.001)
    finally:
        e.shutdown()
