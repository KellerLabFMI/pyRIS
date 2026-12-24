"""LED current sources that the program sets over USB (Thorlabs DC22), with a stand-in for Thorlabs' library."""

import copy
import json
import time

import pytest

from pyris import drivers
from pyris.drivers.led import dc22
from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.engine import Engine


class Library:
    """TLDC_64.dll with DC22s behind it."""

    def __init__(self, *serials, model=b"DC22", limit=4.0, free=1):
        self.serials, self.model, self.free, self.calls = serials, model, free, []
        self.mode, self.on, self.current, self.limit, self.stuck = 0, 1, 1.0, limit, False

    def __getattr__(self, name):
        if not name.startswith("TLDC_"):
            raise AttributeError(name)

        def call(*a):
            self.calls.append(name[5:])
            return getattr(self, "do_" + name[5:], lambda *a: 0)(*a) or 0
        self.__dict__[name] = call
        return call

    def do_findRsrc(self, _h, n):
        n._obj.value = len(self.serials)
        return 0 if self.serials else dc22.NOT_FOUND

    def do_getRsrcInfo(self, _h, i, model, serial, maker, free):
        model.value, serial.value, free._obj.value = self.model, self.serials[i.value], self.free

    def do_getRsrcName(self, _h, i, address):
        address.value = b"USB::" + self.serials[i.value]

    def do_init(self, address, _id, _reset, handle):
        self.opened, handle._obj.value = address.value, 7

    def do_setLedMode(self, _h, mode):
        if self.on:
            return -1074001651  # only allowed with the output off
        self.mode = self.mode if self.stuck else mode.value

    def do_errorMessage(self, _h, _code, text):
        text.value = b"not allowed in one of the ON modes"

    def do_switchLedOutput(self, _h, on):
        self.on = on.value

    def do_setLedCurrentSetpoint(self, _h, amps):
        self.current = amps.value

    def do_getLedMode(self, _h, p):
        p._obj.value = self.mode

    def do_getLedOutputState(self, _h, p):
        p._obj.value = self.on

    def do_getLedCurrentSetpoint(self, _h, _what, p):
        p._obj.value = self.current

    def do_getLedCurrentLimitUser(self, _h, _what, p):
        p._obj.value = 10.0

    def do_getLedInfo(self, _h, _name, _serial, limit, _volts, _nm):
        limit._obj.value = self.limit


def source(monkeypatch, lib, **led):
    monkeypatch.setattr(dc22, "_library", lambda: lib)
    return dc22.Dc22({"name": "LED 565", "current_percent": 80, **led})


def test_ttl_mode_at_80_percent_of_the_leds_own_limit(monkeypatch):
    lib = Library(b"M01")
    s = source(monkeypatch, lib)
    s.start()
    assert (lib.mode, lib.on, lib.current) == (dc22.TTL, 1, 3.2) and s.connected and lib.opened == b"USB::M01"
    assert lib.calls.index("switchLedOutput") < lib.calls.index("setLedMode")  # the mode only changes when it is off
    assert s.check() == "" and "80 %" in s.words()
    lib.current = 2.0  # turned by hand: kept, and told
    assert "stays" in s.check() and lib.current == 2.0
    lib.mode = 0  # another mode would give light all the time: put right
    assert "set again" in s.check() and (lib.mode, lib.on, lib.current) == (dc22.TTL, 1, 3.2)
    s.stop()
    assert lib.on == 0 and lib.calls[-1] == "close"


@pytest.mark.parametrize("lib, led, words", [
    (Library(), {}, "no DC22 found"),
    (Library(b"1", model=b"PM100"), {}, "no DC22 found"),
    (Library(b"1", b"2"), {}, "more than one"),
    (Library(b"1"), {"driver_serial": "3"}, "serial number 3"),
    (Library(b"1", free=0), {}, "another program"),
    (Library(b"1", limit=0.0), {}, "limit"),
])
def test_what_cannot_be_set_is_told(monkeypatch, lib, led, words):
    s = source(monkeypatch, lib, **led)
    with pytest.raises(RuntimeError, match=words):
        s.start()
    assert not s.connected and "setLedCurrentSetpoint" not in lib.calls


def test_settings_that_do_not_arrive_leave_the_led_off(monkeypatch):
    lib = Library(b"1")
    lib.stuck = True
    with pytest.raises(RuntimeError, match="did not take"):
        source(monkeypatch, lib).start()
    assert lib.on == 0
    for wrong in (0, 101):
        with pytest.raises(ValueError):
            source(monkeypatch, lib, current_percent=wrong)


def test_the_right_one_of_two(monkeypatch):
    lib = Library(b"1", b"2")
    source(monkeypatch, lib, driver_serial="2").start()
    assert lib.opened == b"USB::2"


@pytest.fixture
def engine(tmp_path):
    cfg = load_config(REPO_ROOT / "rigs" / "rig1-wf-2c" / "rig.yaml")
    cfg = copy.deepcopy(cfg)
    cfg.update(_simulate=True, save_folder=str(tmp_path / "data"), min_free_disk_gb=0,
               test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"))
    cfg["storage"].update(online_compression=False, save_details=True)
    e = Engine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def wait_for(e, ready, timeout_s=10):
    t = time.time()
    while not ready():
        assert time.time() - t < timeout_s
        e.poll()
        time.sleep(0.02)


def test_rig1_sets_led_565_and_saves_it_with_the_recording(engine, tmp_path):
    e = engine
    assert list(e.led_sources) == [1] and isinstance(e.led_sources[1], drivers.load("led", "simulated"))
    s = e.led_sources[1]
    wait_for(e, lambda: s.connected)
    assert s.device == {"ttl": True, "on": True, "current_a": 3.2, "limit_a": 4.0}

    s.device["ttl"] = False  # somebody pressed MODE
    reads, read = [], s.read
    s.read = lambda: reads.append(e.state) or read()
    e.start_recording(duration_s=0.5)
    e.wait_idle(60)
    assert s.device["ttl"] and any("was changed by hand" in text for _, _, text in e.log)
    assert reads and set(reads) == {"idle"}  # nothing is asked while it records
    meta = json.loads(next((tmp_path / "data").rglob("*_acq.json")).read_text(encoding="utf-8"))
    assert meta["led_sources"]["LED 565"]["ttl"] and meta["led_sources"]["LED 565"]["current_a"] == 3.2

    def gone():
        raise RuntimeError("cable pulled")
    s.read = gone
    with pytest.raises(RuntimeError, match="LED 565.*cable pulled"):
        e.start_live()
    assert e.state == "idle" and not s.connected
    e.start_live()  # from now on it counts as set by hand
    e.stop()
    s.read = read
    e.connect_devices()
    wait_for(e, lambda: s.connected)
    e.shutdown()
    assert not s.device["on"]
