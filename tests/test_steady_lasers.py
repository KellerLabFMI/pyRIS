"""Power of a visible laser over its own cable, as the laser power control of a scan head (drivers/steady_laser.py), with stand-ins for the lasers that answer as in
test_obis_driver.py and test_serial_lasers.py. A real laser was never connected."""

import copy
import types

import pytest

import test_obis_driver
import test_serial_lasers
from pyris import drivers
from pyris.drivers import catalogue, needs
from pyris.engine import newrig
from pyris.engine.twophoton.settings import TWOPHOTON


class Obis(test_obis_driver.Obis):
    """Constant power too. Its light comes 5 s after the command."""

    least = "0.00140"
    more = 1.0  # so much more light than was set

    def __init__(self, port="COM7", baudrate=0, timeout=None, now=(0.0,)):
        super().__init__(port, baudrate, timeout)
        self.now, self.since = now, -100.0

    @property
    def light(self):
        return 1000 * self.watts * self.more if self.emission == "ON" and self.now[0] >= self.since + 5 and self.mode == "CWP" else 0.0

    def write(self, data):
        text = data.decode("ascii").strip()
        self.status = 0x10 if self.now[0] < self.since + 5 else 0
        said = {"SOUR:POW:LEV?": f"{self.light / 1000:.5f}", "SOUR:POW:LIM:LOW?": self.least}.get(text)
        if said is not None and not self.silent:
            self.log.append(text)
            self.out += [said, "OK"]
        elif text == "SOUR:AM:INT CWP" and not self.silent:
            self.log.append(text)
            self.mode = "CWP"
            self.out.append("OK")
        else:
            if text == "SOUR:AM:STAT ON" and self.emission == "OFF":
                self.since = self.now[0]
            super().write(data)


class Cobolt(test_serial_lasers.New06):
    more = 1.0

    def setup(self):
        super().setup()
        self.runmode = "PowerModulation"

    @property
    def light(self):
        return self.mw * self.more if self.state.endswith("laser_on") and self.runmode == "ConstantPower" else 0.0

    def reply(self, text):
        name, _, value = text.partition(" ")
        if text == "laser:cp:power:setpoint?":
            return f"{self.mw:.3f}\r\n".encode()
        if name == "laser:cp:power:setpoint":
            self.mw = float(value)
            return b"OK\r\n"
        return super().reply(text)


class LuxX(test_serial_lasers.LuxX):
    more = 1.0

    @property
    def light(self):
        return self.level * 80 / 4095 * self.more if self.on and not self.mode & 0xA0 and self.mode & 0x10 else 0.0


KINDS = {"obis": (Obis, 637, 140), "cobolt_06": (Cobolt, 473, 100), "omicron": (LuxX, 473, 80)}


@pytest.fixture(params=list(KINDS))
def bench(request, monkeypatch):
    return make(request.param, monkeypatch)


def make(kind, monkeypatch):
    import serial
    head, nm, full = KINDS[kind]
    now, b = [0.0], types.SimpleNamespace(kind=kind, nm=nm, full=full, change={}, port=None)
    own = types.SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    for module in ("drivers.serial_laser", "drivers.steady_laser", "drivers.laser.obis"):
        monkeypatch.setattr(f"pyris.{module}.time", own)

    def plug(*args, **kwargs):
        b.port = head(*args, **kwargs, **({"now": now} if kind == "obis" else {}))
        vars(b.port).update(b.change)
        return b.port
    monkeypatch.setattr(serial, "Serial", plug)
    b.now, b.cfg = now, copy.deepcopy(TWOPHOTON)
    b.cfg["power"]["com_port"] = "COM7"
    b.cfg["scanner"]["shutter_line"] = "port0/line3"
    b.cfg["imaging_laser"].update(photons=1, fixed_nm=nm, shutter_line="")
    b.driver = lambda: drivers.load("power", kind)(b.cfg)
    return b


def opened(b):
    d = b.driver()
    d.open()
    return d


def later(b, d, seconds=12):
    """The state is asked again and again, as in the program."""
    for _ in range(int(seconds / 0.1)):
        b.now[0] += 0.1
        if d.arrived():
            return True
    return False


def test_a_laser_that_was_left_shining_is_dark_and_holds_constant_power_once_connected(bench):
    d = opened(bench)
    assert d.connected and bench.port.light == 0 and d.percent == 0 and d.arrived() and d.full_mw == pytest.approx(bench.full)
    assert f"{bench.full:g} mW" in d.label
    d.set_percent(20)
    assert later(bench, d) and bench.port.light == pytest.approx(0.2 * bench.full, abs=0.05)
    d.set_percent(5)
    assert d.arrived() and bench.port.light == pytest.approx(0.05 * bench.full, abs=0.05)
    d.set_percent(0)
    assert d.arrived() and bench.port.light == 0
    d.set_percent(20)
    assert later(bench, d)
    d.close()
    assert bench.port.light == 0 and bench.port.closed and not d.connected


def test_there_is_never_more_light_than_was_asked_for(bench):
    """Also in the moment of the start: the power is set before the emission."""
    seen = []
    d = opened(bench)
    write = bench.port.write
    bench.port.write = lambda data: (write(data), seen.append(bench.port.light))
    for percent in (3, 0, 50, 10, 0, 4):
        seen.clear()
        most = max(percent, d.percent)
        d.set_percent(percent)
        later(bench, d)
        assert max(seen) <= most / 100 * bench.full + 0.05


def test_zero_is_possible_while_the_laser_starts(monkeypatch):
    b = make("obis", monkeypatch)
    d = opened(b)
    d.set_percent(10)
    assert not d.arrived() and d.percent == 10 and b.now[0] < 1  # nothing waits
    d.set_percent(0)
    b.now[0] += 20
    assert d.arrived() and b.port.light == 0


def test_too_little_and_too_much_are_refused(monkeypatch):
    b = make("obis", monkeypatch)
    b.change = {"least": "0.01400"}
    d = opened(b)
    d.set_percent(20)
    with pytest.raises(ValueError, match="at least 14 mW"):
        d.set_percent(5)
    assert d.percent == 20 and b.port.watts == pytest.approx(0.028)
    for wrong in (101, -1, float("nan")):
        with pytest.raises(ValueError):
            d.set_percent(wrong)
    d.set_percent(0)


def test_more_light_than_was_set_switches_it_off(bench):
    d = opened(bench)
    d.set_percent(20)
    assert later(bench, d)
    bench.port.more = 2.0
    with pytest.raises(RuntimeError, match="gives .* mW, and .* mW are set"):
        for _ in range(40):
            bench.now[0] += 0.1
            d.arrived()
    assert bench.port.light == 0 and d.percent == 0
    with pytest.raises(RuntimeError):  # and it stays so until somebody sets a power again
        d.arrived()
    bench.port.more = 1.0
    d.set_percent(5)
    assert later(bench, d)


def test_a_laser_that_goes_off_or_does_not_start_is_told(bench):
    d = opened(bench)
    d.set_percent(20)
    assert later(bench, d)
    if bench.kind == "obis":
        bench.port.emission = "OFF"
    elif bench.kind == "omicron":
        bench.port.on = False
    else:
        bench.port.state = "autostart_standby"
    with pytest.raises(RuntimeError, match="went off by itself"):
        for _ in range(40):
            bench.now[0] += 0.1
            d.arrived()
    if bench.kind != "obis":
        bench.port.broken_start = True
        d.set_percent(20)
        with pytest.raises(RuntimeError, match="did not switch its emission on"):
            later(bench, d, 20)
        assert d.percent == 0


def test_an_open_interlock_gives_no_light(monkeypatch):
    b = make("obis", monkeypatch)
    d = opened(b)
    b.port.lock = "OFF"
    with pytest.raises(RuntimeError, match="interlock"):
        d.set_percent(5)
    assert d.percent == 0 and "SOUR:AM:STAT ON" not in b.port.log


def test_a_silent_laser_is_not_taken_for_a_dark_one(bench):
    d = opened(bench)
    d.set_percent(20)
    assert later(bench, d)
    bench.port.silent = True
    with pytest.raises(RuntimeError, match="DOES NOT SAY THAT IT IS OFF"):
        d.set_percent(10)
    with pytest.raises(RuntimeError):
        d.close()
    assert bench.port.closed


def test_it_is_not_connected_without_a_shutter_a_wavelength_or_with_another_one(bench):
    bench.cfg["scanner"]["shutter_line"] = ""
    with pytest.raises(RuntimeError, match="shutter"):
        bench.driver().open()
    bench.cfg["imaging_laser"].update(shutter_line="Dev1/port0/line4", fixed_nm=None)
    with pytest.raises(RuntimeError, match="wavelength"):
        bench.driver().open()
    assert bench.port is None
    bench.cfg["imaging_laser"]["fixed_nm"] = 561
    with pytest.raises(RuntimeError, match="the settings say 561 nm"):
        bench.driver().open()
    assert bench.port.closed


def test_lasers_that_start_at_full_power_are_refused(monkeypatch):
    b = make("cobolt_06", monkeypatch)
    b.change = {"model": "0488-06-01-0100-100"}
    with pytest.raises(RuntimeError, match="full power"):
        b.driver().open()
    assert b.port.closed and all("?" in x for x in b.port.log)
    assert "stradus" not in drivers.drivers("power")


def test_the_opto_drivers_cannot_be_set_to_constant_light():
    from pyris.drivers.laser.cobolt_06 import Cobolt06
    d = Cobolt06({"laser": {"com_port": "COM7", "max_power_mw": 50, "input": "steady"}})
    with pytest.raises(RuntimeError, match="no input 'steady'"):
        d.open()


def test_in_a_new_setup_it_needs_the_fixed_laser_and_a_shutter():
    cfg = newrig.empty("twophoton")
    newrig.choose(cfg, "scanner", "ni-galvos")
    newrig.choose(cfg, "power", "obis-power")
    newrig.choose(cfg, "imaging_laser", "chameleon")
    said = [m.words for m in needs.missing(cfg) if m.kind == "power"]
    assert any("Laser of one wavelength" in w for w in said)
    newrig.choose(cfg, "imaging_laser", "fixed-laser")
    said = [m.words for m in needs.missing(cfg) if m.kind == "power"]
    assert not any("Laser of one wavelength" in w for w in said) and any("shutter" in w for w in said)
    cfg["scanner"]["shutter_line"] = "port0/line3"
    assert not [m for m in needs.missing(cfg) if m.kind == "power"]
    assert ("power", "com_port") in [p.path for p in catalogue.places(cfg) if p.needed]


def test_only_a_tenth_of_its_power_before_its_checks_are_done(bench):
    bench.cfg["hardware"]["power"] = {"obis": "obis-power", "cobolt_06": "cobolt-06-power", "omicron": "omicron-luxx-power"}[bench.kind]
    d, _, found = drivers.connect(bench.cfg, "power")
    assert found and d.set_percent(10) is None
    with pytest.raises(ValueError, match="at most 10 %"):
        d.set_percent(11)
    assert d.percent == 10
    d.close()


def test_a_reading_that_follows_late_is_no_fault(bench):
    """After a lower power the laser may say the one before for a moment. More light that stays is one."""
    d = opened(bench)
    d.set_percent(50)
    assert later(bench, d)
    d.set_percent(5)
    real, light = d.laser._measured, d.laser._measured()
    late = [0.5 * bench.full]
    d.laser._measured = lambda: late.pop() if late else real()
    for _ in range(60):
        bench.now[0] += 0.1
        assert d.arrived()
    assert not late and d.percent == 5 and light == pytest.approx(0.05 * bench.full, rel=0.02)


def test_it_says_that_it_is_still_dark(bench):
    d = opened(bench)
    assert d.still_dark() == ""  # 0 %: nobody waits for light
    d.set_percent(20)
    assert "still starts" in d.still_dark()
    assert later(bench, d) and d.still_dark() == ""


def test_too_little_is_known_before_a_recording(monkeypatch):
    """check() is what a z series asks before it starts, so that it does not end half way."""
    b = make("obis", monkeypatch)
    b.change = {"least": "0.01400"}
    d = opened(b)
    assert d.least_percent == pytest.approx(10)
    with pytest.raises(ValueError, match="at least 14 mW"):
        d.check(5)
    d.check(10)
    d.check(0)


@pytest.mark.parametrize("first, least, steps", [(None, 0.0, [0, 5, 10, 15, 20]), (10.0, 0.0, [0, 5, 10]), (None, 7.0, [0, 10, 15, 20]), (7.0, 0.0, [0, 5, 7])])
def test_the_power_is_measured_only_in_steps_that_the_laser_takes(first, least, steps):
    from pyris.engine.twophoton.powerlog import PowerMeasurement
    cfg = copy.deepcopy(TWOPHOTON)
    cfg["power_meter"].update(from_percent=0, to_percent=20, step_percent=5)
    limit = None if first is None else types.SimpleNamespace(most=lambda unit: first)
    power = types.SimpleNamespace(first_use=limit, least_percent=least)
    m = types.SimpleNamespace(e=types.SimpleNamespace(cfg=cfg, links={"power": types.SimpleNamespace(driver=power)}))
    assert PowerMeasurement.plan(m) == steps


def test_only_for_scan_heads():
    for name in ("obis-power", "cobolt-06-power", "omicron-luxx-power"):
        assert catalogue.fits(drivers.devices()[name], "twophoton") and not catalogue.fits(drivers.devices()[name], "widefield")


def test_its_checks_open_again_when_the_code_for_the_laser_changes():
    from pathlib import Path
    from pyris.drivers import serial_laser
    from pyris.drivers.laser import cobolt_06, obis, omicron
    from pyris.engine import firstuse
    for name, module in (("obis", obis), ("cobolt_06", cobolt_06), ("omicron", omicron)):
        assert Path(module.__file__).read_text(encoding="utf-8") in firstuse._sources("power", name)
    assert Path(serial_laser.__file__).read_text(encoding="utf-8") in firstuse._sources("power", "omicron")
