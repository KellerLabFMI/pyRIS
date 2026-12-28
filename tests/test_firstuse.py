"""Untested devices: the checklist, what is refused until it is done, the report, and the window. The equipment comes first."""

import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pyris import drivers
from pyris.engine import firstuse, report
from pyris.engine.config import REPO_ROOT, load_config, rig_files
from pyris.engine.firstuse import FAILS, SKIPPED, WORKS
from pyris.engine.savefile import read_bytes
from pyris.engine.twophoton.devices import Power, Stage

MOVES_OR_LIGHTS = ("laser", "imaging_laser", "power", "stage", "manipulator", "scanner", "detector", "board", "led", "analog_out", "modulation", "pulse_out",
                   "valves", "electrodes", "patch", "lines", "sound_out", "led_switch", "vr_marker", "disk", "pinhole", "slm",
                   "lifetime", "behaviour_board")


@pytest.fixture
def cfg():
    c = load_config(REPO_ROOT / "rigs" / "rig2-2p" / "rig.yaml", session=False)
    c["hardware"]["stage"] = "mpc-200"
    c["stage"].update(com_port="COM9", shared_line=False)
    for n, (a, x) in enumerate(c["stage"]["axes"].items()):
        x.update(motor=n + 1 if n < 3 else None, min=-5000, max=5000)
    return c


@pytest.fixture
def trial(cfg):
    return next(t for t in firstuse.trials(cfg) if t.kind == "stage")


def check(trial, name):
    return next(c for c in trial.checks if c.id == name)


def do(trial, until=None, answer=WORKS):
    for c in trial.checks:
        if c.id == until:
            return
        trial.set(c, answer)


# ------------------------------------------------------------------ the list of checks
def test_every_check_is_complete_and_what_can_do_damage_has_safeguards():
    file = firstuse._file()
    assert set(file["kinds"]) == {*drivers.KINDS, "led", "any"}
    for kind, about in file["kinds"].items():
        checks = [firstuse.Check(**c) for c in about["checks"]]
        assert len({c.id for c in checks}) == len(checks), kind
        assert all(c.do.endswith(".") and c.see.endswith(".") for c in checks), kind
        risky = [c for c in checks if c.risk]
        assert not risky or len(about.get("before") or ()) >= 1, f"{kind}: nothing to confirm before a risk"
        assert not checks[0].risk or kind == "power" or kind == "sound_out", f"{kind}: begins with a risk"
        assert not [c for c in checks if c.most and not c.risk], kind
        most = [c.most for c in checks if c.most]
        assert all(a[u] <= b[u] for a, b in zip(most, most[1:]) for u in a if u in b), f"{kind}: small steps come first"
    for kind in MOVES_OR_LIGHTS:
        assert any(c.get("risk") for c in file["kinds"][kind]["checks"]), kind
    for kind in ("stage", "manipulator", "laser", "power", "slm"):
        assert any(c.get("most") for c in file["kinds"][kind]["checks"]), kind
    for name, own in file["drivers"].items():
        kind, _, driver = name.partition("/")
        assert driver in drivers.drivers(kind), name
        before, checks = firstuse._asked(kind, driver)
        checks = [firstuse.Check(**c) for c in checks]
        assert len({c.id for c in checks}) == len(checks) and all(c.do.endswith(".") and c.see.endswith(".") for c in checks), name
        assert not own.get("instead") or before and any(c.risk for c in checks) and not checks[0].risk, name


def test_every_answer_is_found_again_after_a_restart():
    """`on` without quotation marks is true for YAML, "true" in the file of the answers, and then not found any more: the limit of a laser would come back."""
    file = firstuse._file()
    for name, x in {**file["kinds"], **file["drivers"]}.items():
        assert all(isinstance(c["id"], str) for c in x.get("checks") or ()), name


def test_every_list_can_be_done_in_its_order():
    """A limit holds until its check has worked. If it came after a check that needs more, neither could be done."""
    for kind in (*drivers.KINDS, "led"):
        for driver in drivers.drivers(kind):
            allowed = [{u: (c.get("most") or {}).get(u, float("inf")) for u in ("um", "deg", "percent")} for c in firstuse._asked(kind, driver)[1] if c.get("risk")]
            assert all(a[u] <= b[u] for a, b in zip(allowed, allowed[1:]) for u in a), f"{kind}/{driver}"


def test_every_driver_can_be_looked_at(cfg):
    for kind in (*drivers.KINDS, "led"):
        for driver in drivers.drivers(kind):
            if driver != drivers.SIMULATED:
                assert firstuse._code(kind, driver)


def test_what_a_driver_shares_with_others_counts_too():
    assert "harvesters" in firstuse._code("behaviour_camera", "genicam")  # in drivers/genicam.py


# ------------------------------------------------------------------ the order
def test_a_risk_opens_only_after_everything_before_it(trial):
    small, middle = check(trial, "small"), check(trial, "middle")
    ready = {"confirmed": True, "answers": True, "recording": False}
    assert not trial.locked(trial.checks[0], False, False, True)  # looking is always possible
    assert "above first" in trial.locked(small, **ready)
    do(trial, "small")
    assert not trial.locked(small, **ready)
    assert "Tick" in trial.locked(small, **{**ready, "confirmed": False})
    assert "does not answer" in trial.locked(small, **{**ready, "answers": False})
    assert "recorded" in trial.locked(small, **{**ready, "recording": True})
    trial.set(small, SKIPPED)
    assert "left out" in trial.locked(middle, **ready)
    trial.set(small, FAILS)
    assert "failed" in trial.locked(middle, **ready)
    trial.set(small, WORKS)
    assert not trial.locked(middle, **ready)


def test_without_limits_nothing_moves(cfg):
    cfg["stage"]["axes"]["x"]["max"] = None
    t = next(t for t in firstuse.trials(cfg) if t.kind == "stage")
    do(t, "small")
    assert "travel of x" in t.locked(check(t, "small"), True, True, False)


def test_answers_stay_and_end_with_a_change(cfg, trial):
    do(trial)
    assert trial.all_work and trial.most() == {}
    end = time.time() + 10
    while not trial.path.exists() or len(json.loads(read_bytes(trial.path))) < len(trial.checks):  # it is written anew for each answer
        assert time.time() < end
        time.sleep(0.01)
    firstuse._answers.clear()  # as after a new start

    def again():
        return next(t for t in firstuse.trials(cfg) if t.kind == "stage")
    assert again().all_work
    cfg["stage"]["axes"]["x"]["max"] = 4000  # less travel is no other stage
    assert again().all_work
    cfg["stage"]["axes"]["x"]["invert"] = not cfg["stage"]["axes"]["x"].get("invert")
    t = again()
    assert t.done == 0 and t.outdated() and t.most()["um"] == 10


def test_an_answer_is_saved_also_when_another_program_has_the_file_open(trial, monkeypatch):
    """Windows refuses then to put the new file in its place, for a moment."""
    refused, put = [1] * 3, os.replace

    def once_free(new, file):
        if refused and str(file) == str(trial.path):
            refused.pop()
            raise PermissionError(13, "Access is denied")
        put(new, file)
    monkeypatch.setattr(os, "replace", once_free)
    trial.set(trial.checks[0], WORKS)
    end = time.time() + 10
    while not trial.path.exists():
        assert time.time() < end
        time.sleep(0.01)
    assert not refused and trial.checks[0].id in json.loads(read_bytes(trial.path))


def test_a_broken_file_opens_everything(trial):
    trial.path.parent.mkdir(parents=True)
    trial.path.write_text("[1", encoding="utf-8")
    assert trial.done == 0 and trial.most()["um"] == 10


# ------------------------------------------------------------------ what is refused meanwhile
class FakeStage(Stage):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.at, self.moves = {a: 0.0 for a in self.axes}, []

    def position(self):
        return dict(self.at)

    def _move(self, target):
        self.moves.append(target)
        self.at.update(target)

    def _stop(self):
        pass


def test_a_stage_makes_small_moves_first(cfg, trial):
    s = FakeStage(cfg)
    s.released, s.first_use = "", firstuse.limit(cfg, "stage", trial.driver, trial.device)
    s.move_to({"x": 10})
    with pytest.raises(ValueError, match="at most 10 µm.*Try untested devices"):
        s.move_to({"x": 60})
    with pytest.raises(ValueError):
        s.move_to({"y": 5, "x": 25})  # nothing moves if one axis goes too far
    assert s.moves == [{"x": 10}]
    do(trial, "middle")
    s.move_to({"x": 100})
    with pytest.raises(ValueError, match="at most 100"):
        s.move_to({"x": 300})
    do(trial, "again")
    s.move_to({"x": 3000})
    with pytest.raises(ValueError, match="allowed travel"):
        s.move_to({"x": 6000})
    trial.set(check(trial, "again"), FAILS)  # a failure, also a late one: as at the beginning
    with pytest.raises(ValueError, match="at most 10 µm"):
        s.move_to({"x": 0})


def test_light_through_a_modulator_that_nobody_has_tried_stays_low(cfg):
    """The second laser and the pulses with the imaging beam go through the modulator of the imaging laser, and a hologram over the light modulator."""
    from types import SimpleNamespace as N

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    cfg["second_laser"].update(present=True, mw_at_full=50.0, max_power_mw=50.0)
    p = Power(cfg)
    p.first_use = firstuse.limit(cfg, "power", "pockels_cell", None)
    p.check_second(5)
    with pytest.raises(ValueError, match="at most 5"):
        p.check_second(6)
    cfg["laser"]["max_power_mw"] = 40.0
    modulator = N(first_use=firstuse.limit(cfg, "slm", "monitor", None))
    e = N(links={"power": N(driver=p), "slm": N(driver=modulator)}, cfg=cfg)

    def pulses(percent=None, patterns=(), mw=0.0):
        return N(visit=None if percent is None else N(percent=[1, percent]), patterns=patterns, power_mw=mw)
    TwoPhotonEngine._check_first_use(e, pulses(5))
    TwoPhotonEngine._check_first_use(e, pulses(patterns=("one",), mw=4.0))
    with pytest.raises(ValueError, match="at most 5"):
        TwoPhotonEngine._check_first_use(e, pulses(6))
    with pytest.raises(ValueError, match="at most 10"):
        TwoPhotonEngine._check_first_use(e, pulses(patterns=("one",), mw=5.0))
    do(p.first_use.trial), do(modulator.first_use.trial)
    TwoPhotonEngine._check_first_use(e, pulses(80, ("one",), 40.0))


def test_the_checks_of_the_power_can_be_done_in_their_order(cfg):
    """The whole curve is measured before the checks of the modulator: none of these may hold the power down until then."""
    trial = firstuse.limit(cfg, "power", "pockels_cell", None).trial
    do(trial, "curve")
    assert trial.most() == {}


def test_laser_power_stays_low(cfg):
    class P(Power):
        def _write(self, fraction):
            self.written = fraction
    p = P(cfg)
    p.first_use = firstuse.limit(cfg, "power", "elliptec", None)
    p.set_percent(5)
    with pytest.raises(ValueError, match="at most 5"):
        p.set_percent(6)
    assert p.written == 0.05
    p.set_percent(0)
    from pyris.engine.laser import Laser
    laser = Laser(cfg)
    laser.first_use = firstuse.limit(cfg, "laser", "obis", drivers.devices()["obis-473"])
    top = float(cfg["laser"]["max_power_mw"])
    assert laser.max_mw == laser.status()["max_mw"] == pytest.approx(top / 10)
    laser.set_power(top / 10)
    with pytest.raises(ValueError, match="checklist"):
        laser.set_power(top / 5)
    do(laser.first_use.trial)
    laser.set_power(top)
    with pytest.raises(ValueError, match="max_power_mw"):
        laser.set_power(top * 1.1)


def test_only_real_untested_devices_have_a_limit(cfg, monkeypatch):
    import dataclasses
    device = drivers.devices()["mpc-200"]
    assert firstuse.limit(cfg, "stage", "mpc200", device) is not None
    assert firstuse.limit(cfg, "stage", "mpc200", dataclasses.replace(device, tried=True)) is None
    assert firstuse.limit(cfg, "digitizer", "ni_analog", None) is None
    seen = []
    cls = drivers.load("stage", "mpc200")
    monkeypatch.setattr(cls, "open", lambda self: seen.append(self.first_use))
    drivers.connect(cfg, "stage")
    assert seen[0].most("um") == 10  # already there when it opens
    simulated = {**cfg, "_simulate": True}
    assert drivers.connect(simulated, "stage")[0].first_use is None and firstuse.trials(simulated) == []


# ------------------------------------------------------------------ the driver
def test_the_driver_and_what_it_needs(cfg, trial, monkeypatch):
    found = {f.name: f for f in firstuse.driver_state(trial)}
    assert found["Package pyserial"].state == "ok"

    def gone(name):
        raise firstuse.importlib.metadata.PackageNotFoundError(name)
    monkeypatch.setattr(firstuse.importlib.metadata, "version", gone)
    camera = firstuse.Trial(load_config(REPO_ROOT / "rigs" / "rig2-wf-1c" / "rig.yaml", session=False), "camera", "dcam")
    found = {f.name: f for f in firstuse.driver_state(camera)}
    assert found["Package pylablib-lightweight"].state == "error" and "--extra camera-hamamatsu" in found["Package pylablib-lightweight"].text
    assert "DCAM-API of Hamamatsu" in found


@pytest.mark.skipif(sys.platform != "win32", reason="files of Windows")
def test_the_version_of_a_library():
    assert firstuse.file_version("kernel32.dll").startswith(("6.", "10."))
    assert firstuse.file_version("there_is_no_such.dll") == ""


def test_opto_pulses_above_the_first_power_are_refused_before_a_recording(monkeypatch):
    """With analog power control no driver sees the power, only the plan does."""
    from pyris.engine import opto
    from pyris.engine.engine import Engine
    asked = {}
    monkeypatch.setattr(opto, "expand", lambda plan, cal, rate, galvo, laser, duration_s: asked.update(laser))
    laser = SimpleNamespace(connected=True, max_mw=5.0, first_use=SimpleNamespace(why=lambda unit: "Checklist."))
    me = SimpleNamespace(stim=SimpleNamespace(uses=lambda k: True), camera_timed=False, opto_plan=None, calibration=None, laser=laser,
                         cfg={"laser": {"max_power_mw": 50.0, "power_control": "analog"}, "galvo": {}})
    Engine.expand_opto(me, SimpleNamespace(sample_rate_hz=1e5), None)
    assert asked["max_power_mw"] == 5.0 and asked["why"] == "Checklist."


def test_lasers_of_the_photometry_are_in_the_list_and_their_limit_goes_with_it():
    from pyris.engine.photometry.settings import laser_cfg
    cfg = load_config(REPO_ROOT / "rigs" / "rig1-wf-optostim" / "photometry" / "rig.yaml", session=False)
    cfg["_simulate"] = False
    cfg["hardware"].update(modulation="ni", analog_in="ni")
    cfg["lights"][0].update(device="obis-405", com_port="COM5")
    t = next(t for t in firstuse.trials(cfg) if t.kind == "laser")
    own = drivers.devices()["obis-405"]
    seen_by_driver = laser_cfg(cfg, cfg["lights"][0])
    drivers.apply(seen_by_driver, own.id)
    limit = firstuse.limit(seen_by_driver, "laser", own.driver, own)
    assert t.print and limit.most("percent") == 10
    do(t)
    assert limit.most("percent") is None


@pytest.mark.parametrize("rig", sorted(p.parent.relative_to(REPO_ROOT / "rigs").as_posix() for p in rig_files(REPO_ROOT / "rigs", "**/rig.yaml")))
def test_what_the_checklist_answers_is_what_the_driver_asks(rig, monkeypatch):
    """Otherwise a limit would never go."""
    cfg = load_config(REPO_ROOT / "rigs" / rig / "rig.yaml", session=False)
    cfg["_simulate"] = False
    for kind in [t.kind for t in firstuse.trials(cfg) if t.most() and not cfg.get("lights")]:
        t = next(t for t in firstuse.trials(cfg) if t.kind == kind)
        cls = drivers.load(t.kind, t.driver)
        monkeypatch.setattr(cls, "open", lambda self: "there")
        monkeypatch.setattr(cls, "find", lambda self, *a, **k: "there", raising=False)
        dev, _, found = drivers.connect(cfg, kind)
        if t.device is None and found:  # auto: known only now, and the window follows (FirstUseWindow.refresh)
            cfg.setdefault("_devices", {})[kind] = found
            assert firstuse.changed(cfg, t)
            t = next(t for t in firstuse.trials(cfg) if t.kind == kind)
        assert not firstuse.changed(cfg, t)
        assert t.print and dev.first_use.most(next(iter(t.most()))) is not None
        do(t)
        assert dev.first_use.trial.most() == {}, kind


def test_the_disk_and_the_laser_beside_a_camera():
    """They hang at engine.confocal, not at the engine itself."""
    done = []

    def link(driver, **state):
        return SimpleNamespace(connected=True, answered=True, label="there", error="", do=lambda f, key=None: f(driver), **state)
    laser = SimpleNamespace(set_shutter=lambda on: done.append(("shutter", on)))
    power = SimpleNamespace(set_percent=lambda percent: done.append(("power", percent)))
    gone = SimpleNamespace(connected=False, answered=True, label="", error="no answer")
    beside = SimpleNamespace(kinds=("disk", "imaging_laser", "power"), links={"disk": gone, "imaging_laser": link(laser), "power": link(power)})
    e = SimpleNamespace(confocal=beside, state="live", stop=lambda: done.append("stop"), make_safe=lambda: done.append("safe"))
    assert firstuse.device_state(e, "disk") == (False, "no answer") and firstuse.device_state(e, "power") == (True, "there")
    firstuse.stopper(e, "power")()
    assert done == ["stop", "safe", ("shutter", False), ("power", 0.0)]


def test_a_laser_behind_a_modulator_begins_with_little_light(cfg):
    """It is on all the time, so the checks of an ordinary laser would not fit."""
    before, checks = firstuse._asked("laser", "modulated")
    assert "on" not in [c["id"] for c in checks] and before
    d = next(d for d in drivers.devices("laser").values() if d.driver == "modulated")
    drivers.apply(cfg, d.id)
    dev = drivers.load("laser", "modulated")(cfg)
    dev.first_use = firstuse.limit(cfg, "laser", "modulated", d)
    top = dev._max_mw
    dev.cfg["mw_at_full"] = top
    dev.check_power(top / 10)
    with pytest.raises(ValueError, match="never run"):
        dev.check_power(top / 5)


def test_a_focus_lens_has_no_limit_of_moves_but_its_own_checks():
    """It cannot touch anything, and a z series is one of its checks."""
    cfg = load_config(REPO_ROOT / "rigs" / "rig2-2p" / "rig.yaml", session=False)
    cfg["hardware"].update(stage="varioptic-lens", scanner="ucla-mems", detector="sipm-c11204")
    for kind in ("stage", "scanner"):
        drivers.apply(cfg, cfg["hardware"][kind])
    cfg["lens"]["curve"] = [[30, 150], [55, 0]]
    d = drivers.devices()["varioptic-lens"]
    assert firstuse.limit(cfg, "stage", d.driver, d) is None
    t = {t.kind: t for t in firstuse.trials(cfg)}
    assert t["stage"].print and not t["stage"].most() and firstuse.limits(cfg, "stage") == ("The lens goes from 0 to 150 µm, with 24.4 to 60 V", "")
    assert "lowest frequency" in firstuse.limits(cfg, "scanner")[1]
    before = t["stage"].print
    cfg["lens"]["curve"] = [[30, 140], [55, 0]]
    assert next(x for x in firstuse.trials(cfg) if x.kind == "stage").print != before


def test_the_limit_of_a_laser_is_not_taken_for_its_highest_power(monkeypatch):
    """Else 10 % would stay after the checks, or 10 % of 10 % be left."""
    from pyris.drivers.serial_laser import SerialLaser
    import re
    for file in (REPO_ROOT / "src" / "pyris" / "drivers").rglob("*.py"):
        assert not re.search(r"self\.max_mw = min\(self\.max_mw", file.read_text(encoding="utf-8")), file
    d = SerialLaser.__new__(SerialLaser)
    share = [10]
    d.first_use, d._max_mw = SimpleNamespace(most=lambda unit: share[0]), 100.0
    assert d.max_mw == 10
    share[0] = None
    assert d.max_mw == 100


def test_what_a_driver_needs_without_an_import(cfg):
    t = firstuse.Trial(cfg, "manipulator", "ump")
    assert "Package sensapex" in [f.name for f in firstuse.driver_state(t)]


def test_broken_settings_keep_the_lowest_limit(trial, monkeypatch):
    do(trial, "middle")
    assert trial.most()["um"] > 10
    monkeypatch.setattr(firstuse, "_print", lambda *a: 1 / 0)
    assert firstuse.Trial(trial.cfg, trial.kind, trial.driver, trial.device).most()["um"] == 10


# ------------------------------------------------------------------ the report
def test_the_report(trial):
    do(trial, "middle")
    trial.set(check(trial, "middle"), FAILS, r"moved 1000 instead of 100, seen by mueller")
    found = [firstuse.Found("Package pyserial", "ok", "Version 3.5")]
    r = report.of_device(trial, found, True, "Sutter MPC-200 (COM9)", None, {"mueller"})
    assert r.title == "Untested device does not work as expected: " + trial.name + " (stage/mpc200)"
    assert "**middle: does not work.**" in r.text and "moved 1000 instead of 100" in r.text and "mueller" not in r.text
    assert "small: works." in r.text and "stop: not done." in r.text and "Version 3.5" in r.text and "COM9" in r.text
    assert report.FAULT in r.text and not report.too_long(r.title, r.text)
    do(trial)
    r = report.of_device(trial, found, True, "", None)
    assert "Untested device works" in r.title and report.FAULT not in r.text and r.log == ""
    for c in trial.checks:  # every field full: it still fits into a link
        trial.set(c, WORKS, "a long note " * 6)
    r = report.of_device(trial, found, True, "", None)
    assert not report.too_long(r.title, r.text) and all(f"- {c.id}: works." in r.text for c in trial.checks)


# ------------------------------------------------------------------ the window
@pytest.fixture
def app():
    from PySide6 import QtWidgets

    from labstyle import apply_style
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(a)
    return a


def engine(cfg):
    e = SimpleNamespace(cfg=cfg, kinds=("stage",), stops=[], told=[], state="idle", answers=True)
    e.device_state = lambda kind: {"connected": e.answers, "label": "Sutter MPC-200 (COM9)", "error": "no answer"}
    e.stop_stage = lambda: e.stops.append(1)
    e._msg = lambda *a: e.told.append(a)
    return e


def test_the_window(app, cfg, trial, monkeypatch):
    from pyris.gui import firstuse_window
    monkeypatch.setattr(firstuse_window.helpers, "recording", lambda: False)
    monkeypatch.setattr(firstuse_window.alone, "running", lambda: {})
    e = engine(cfg)
    button = firstuse_window.TryButton(e)
    button.click()
    w = button.window_
    w.choice.setCurrentIndex([t.kind for t in w.trials].index("stage"))
    end = time.time() + 20
    while not w.found:
        assert time.time() < end
        app.processEvents()
        w.refresh()
    rows = {r.check.id: r for r in w.rows}

    def say(row, answer):
        row.answer.setCurrentIndex(row.answer.findData(answer))
        row.answer.activated.emit(row.answer.currentIndex())
    assert w.stop_btn.isVisible() and not rows["small"].answer.isEnabled() and rows["position"].answer.isEnabled()
    for name in ("start", "position", "scale", "deeper"):
        say(rows[name], WORKS)
    assert not rows["small"].answer.isEnabled() and "Tick" in rows["small"].lock.text()
    for box in w.ticks:
        box.setChecked(True)
    assert rows["small"].answer.isEnabled() and "at most" in w.head.text() and not e.stops
    w._confirmed_at -= w.CONFIRMED_S + 1  # nobody has answered for a long time
    w.refresh()
    assert not rows["small"].answer.isEnabled() and not any(b.isChecked() for b in w.ticks)
    for box in w.ticks:
        box.setChecked(True)
    e.answers = False
    w.refresh()
    assert not rows["small"].answer.isEnabled() and "does not answer" in w.device_row.text()
    e.answers = True
    w.refresh()
    rows["small"].text.setText("went 100 µm")
    say(rows["small"], FAILS)
    assert e.stops == [1] and not rows["middle"].answer.isEnabled() and "failed" in w.head.text()  # it is stopped at once
    w.stop_btn.click()
    assert e.stops == [1, 1]
    w.report_btn.click()
    while w.report_window.report is None:
        assert time.time() < end + 20
        app.processEvents()
        time.sleep(0.01)
    assert "went 100 µm" in w.report_window.text.toPlainText() and w.report_window.text.textCursor().selectedText() == report.FAULT
    w.report_window.close()
    w.close()
    assert button.window_ is None
    assert firstuse.Trial(cfg, "stage", "mpc200", drivers.devices()["mpc-200"]).failed


def test_the_button_is_only_there_for_untested_devices(app, cfg):
    from PySide6 import QtWidgets

    from pyris.gui.firstuse_window import TryButton
    page = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(page)
    here, simulated = TryButton(engine(cfg)), TryButton(engine({**cfg, "_simulate": True}))
    lay.addWidget(here)
    lay.addWidget(simulated)
    page.show()
    assert here.isVisible() and not simulated.isVisible()
    page.close()


def test_window_follows_the_device_that_was_found(app):
    """`auto`: which laser it is, is known only when it has answered."""
    from pyris.gui.firstuse_window import FirstUseWindow
    cfg = load_config(REPO_ROOT / "rigs" / "rig1-wf-optostim" / "rig.yaml", session=False)
    cfg["_simulate"] = False
    w = FirstUseWindow(SimpleNamespace(cfg=cfg, starting=True))
    w.choice.setCurrentIndex(next(i for i, t in enumerate(w.trials) if t.kind == "laser"))
    assert w.trial.device is None
    cfg["_devices"] = {"laser": "obis-594"}
    w._looked = 0.0
    w.refresh()
    assert w.trial.device.id == "obis-594" and w.choice.currentText() == f"Opto laser: {w.trial.name}"
    w.close()
