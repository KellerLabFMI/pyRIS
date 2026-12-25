"""An amplifier that tells its settings: the packets of the MultiClamp Commander, and what the ePhys engine does with them."""

import copy
import ctypes
import json
import sys
import threading
import time

import numpy as np
import pytest

from pyris.drivers.amplifier import multiclamp
from pyris.drivers.amplifier.multiclamp import MESSAGES, MultiClamp, Packet, address, read
from pyris.drivers.amplifier.simulated import SimulatedAmplifier
from pyris.engine.ephys import amplifier
from pyris.engine.ephys.amplifier import Output, Told
from pyris.engine.ephys.device import missing
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import EPHYS, check


def packet(mode=0, channel=1, serial=b"123456", **changes) -> Packet:
    """As a 700B with its usual settings: 0.5 V/nA and 10 mV/mV, 20 mV/V and 400 pA/V."""
    voltage = mode == 0
    im, vm = (0.5, 6), (0.01, 1)
    first, second = (im, vm) if voltage else (vm, im)
    p = Packet(version=14, size=ctypes.sizeof(Packet), channel=channel, mode=mode, model=1, serial=serial,
               primary_signal=0 if voltage else 20, primary_scale=first[0], primary_units=first[1], primary_gain=1.0, primary_filter_hz=10000.0,
               secondary_signal=11 if voltage else 31, secondary_scale=second[0], secondary_units=second[1], secondary_gain=1.0,
               secondary_filter_hz=10000.0, command=0.02 if voltage else 400e-12)
    for k, v in changes.items():
        setattr(p, k, v)
    return p


# ------------------------------------------------------------------ packets
def test_a_packet_is_as_the_maker_has_it():
    assert ctypes.sizeof(Packet) == 256
    assert {k: getattr(Packet, k).offset for k in ("primary_gain", "command", "model", "serial", "series_ohm")} == \
        {"primary_gain": 28, "command": 64, "model": 88, "serial": 156, "series_ohm": 172}


def test_what_a_packet_tells():
    t = read(packet(0, primary_gain=5.0))
    assert t == Told("voltage", False, Output("Membrane Current", "pA", 2000.0, 5.0, 10000.0), Output("Membrane Potential", "mV", 100.0, 1.0, 10000.0), 20.0)
    t = read(packet(1))
    assert (t.mode, t.zero, t.command) == ("current", False, 400.0)
    assert t.primary[:3] == ("Membrane Potential", "mV", 100.0) and t.secondary[:3] == ("Membrane Current", "pA", 2000.0)
    assert read(packet(2))[:2] == ("current", True) and read(packet(2)).command == 0  # I = 0
    assert read(packet(0, secondary_signal=44, secondary_scale=0.0)).secondary.signal == "Auxiliary"
    with pytest.raises(RuntimeError, match="another model"):
        read(packet(model=0))
    with pytest.raises(RuntimeError, match="unknown mode"):
        read(packet(7))


class Commander:
    """In place of Window: what the program of the maker answers."""
    there = {}  # (serial, channel): packet
    made: list = []

    def __init__(self, names, message, data):
        self.message, self.data, self.queue, self.posted, self.closed = message, data, [], [], False
        self.open = set()
        Commander.made.append(self)

    def post(self, name, value):
        self.posted.append((name, value))
        if name == MESSAGES["BROADCAST"]:
            self.queue += [(self.message, MESSAGES["ID"], address(*k)) for k in self.there]
        elif name == MESSAGES["OPEN"]:
            self.open.add(value)
            self.send(value)

    def send(self, value):
        self.queue += [(self.data, MESSAGES["REQUEST"], bytes(p)) for k, p in self.there.items() if address(*k) == value]

    def pump(self):
        queue, self.queue = self.queue, []
        for f, *what in queue:
            f(*what)

    def close(self):
        self.closed = True


@pytest.fixture
def commander(monkeypatch):
    monkeypatch.setattr(multiclamp, "Window", Commander)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(MultiClamp, "ANSWER_S", 0.1)
    monkeypatch.setattr(MultiClamp, "ASK_S", 0.0)
    monkeypatch.setattr(MultiClamp, "LOST_S", 0.2)
    Commander.made, Commander.there = [], {}
    return Commander


def device(**changes) -> MultiClamp:
    cfg = copy.deepcopy(EPHYS)
    cfg["amplifier"].update(changes)
    return MultiClamp(cfg)


def test_the_right_channel_is_followed(commander):
    commander.there = {(123456, 1): packet(0), (123456, 2): packet(1, channel=2)}
    d = device(channel=2)
    assert d.open() == "MultiClamp 700B 123456, channel 2"
    window = commander.made[-1]
    assert [p for p in window.posted if p[0] == MESSAGES["OPEN"]] == [(MESSAGES["OPEN"], address(123456, 2))]
    assert d.told().mode == "current"
    commander.there[123456, 2] = packet(0, channel=2, primary_gain=10.0)
    window.send(address(123456, 2))
    assert d.told().mode == "voltage" and d.told().primary.gain == 10
    window.queue.append((window.data, MESSAGES["REQUEST"], bytes(packet(1))))  # of the other channel
    assert d.told().mode == "voltage"
    d.close()
    assert window.closed and window.posted[-1] == (MESSAGES["CLOSE"], address(123456, 2))


def test_why_an_amplifier_is_not_followed(commander):
    with pytest.raises(RuntimeError, match="does not answer"):
        device().open()
    commander.there = {(1, 1): packet(serial=b"1"), (2, 1): packet(serial=b"2")}
    with pytest.raises(RuntimeError, match="several amplifiers: 1, 2"):
        device().open()
    assert device(serial="2").open() == "MultiClamp 700B 2, channel 1"
    with pytest.raises(RuntimeError, match="wanted channel is not there, only 1 channel 1, 2 channel 1"):
        device(serial="2", channel=2).open()


def test_the_commander_is_closed_and_started_again(commander):
    commander.there = {(123456, 1): packet(0)}
    d = device()
    d.open()
    there, commander.there = commander.there, {}
    end = time.monotonic() + 5
    with pytest.raises(RuntimeError, match="does not answer"):
        while time.monotonic() < end:
            d.told()
            time.sleep(0.01)
    commander.there = there
    for _ in range(3):
        d._look()
    assert d.told().mode == "voltage"


@pytest.mark.skipif(sys.platform != "win32", reason="messages of Windows")
def test_with_real_messages_between_two_windows():
    """Another window plays the Commander, in a thread of its own, as another program would."""
    from ctypes import wintypes
    from pyris.drivers.amplifier.multiclamp import WM_COPYDATA, CopyData, Window
    me, over, now, clients = address(123456, 1), threading.Event(), [packet(0)], set()
    ready = threading.Event()

    def commander():
        def came(name, value):
            if name == MESSAGES["OPEN"] and value == me:
                clients.add("new")
        w = Window(MESSAGES.values(), came, lambda *_: None)
        send, find = w._user32.SendMessageW, w._user32.FindWindowExW
        send.argtypes, send.restype = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p], ctypes.c_ssize_t
        find.argtypes, find.restype = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND
        ready.set()
        told = None
        while not over.wait(0.02):
            w.pump()
            w.post(MESSAGES["ID"], me)
            if clients and now[0] is not told:
                told = now[0]
                data = bytes(told)
                buffer = ctypes.create_string_buffer(data, len(data))
                c = CopyData(w.ids[MESSAGES["REQUEST"]], len(data), ctypes.cast(buffer, ctypes.c_void_p))
                h = None
                while h := find(None, h, None, Window.CLASS):
                    if h != w.handle:
                        send(h, WM_COPYDATA, w.handle, ctypes.byref(c))
        w.close()
    t = threading.Thread(target=commander, daemon=True)
    t.start()
    assert ready.wait(5)
    d = device()
    try:
        assert d.open() == "MultiClamp 700B 123456, channel 1" and d.told().mode == "voltage"
        now[0] = packet(1)
        end = time.monotonic() + 5
        while d.told().mode != "current":
            assert time.monotonic() < end
            time.sleep(0.02)
    finally:
        d.close()
        over.set()
        t.join(5)


# ------------------------------------------------------------------ settings
VC = Told("voltage", False, Output("Membrane Current", "pA", 2000.0, 5.0, 1e4), Output("Membrane Potential", "mV", 100.0, 1.0, 1e4), 20.0)
IC = Told("current", False, Output("Membrane Potential", "mV", 100.0, 10.0, 1e4), Output("Membrane Current", "pA", 2000.0, 1.0, 1e4), 400.0)


def settings(**changes) -> dict:
    cfg = copy.deepcopy(EPHYS)
    cfg["hardware"]["amplifier"] = "simulated"
    cfg.update(changes)
    return cfg


def test_each_channel_finds_its_signal():
    cfg = settings()
    channels, command, wrong = amplifier.fit(cfg, IC)
    assert not wrong and [(c["input"], c["per_volt"], c["gain"]) for c in channels[:3]] == [("ai0", 100, 10), ("ai1", 2000, 1), ("_ao0_vs_aognd", 1, 1)]
    assert command["mode"] == "current" and command["pa_per_v"] == 400
    cfg.update(channels=channels, command=command)
    check(cfg)
    channels, command, wrong = amplifier.fit(cfg, VC)
    assert not wrong and [(c["input"], c["per_volt"], c["gain"]) for c in channels[:2]] == [("ai1", 100, 1), ("ai0", 2000, 5)]
    assert command["mode"] == "voltage" and command["mv_per_v"] == 20 and command["pa_per_v"] == 400
    check({**cfg, "channels": channels, "command": command})
    other = VC._replace(secondary=Output("External Command Potential", "mV", 20.0, 1.0, 1e4))
    channels, _, wrong = amplifier.fit(cfg, other)
    assert wrong == ["The amplifier gives External Command Potential and not the signal for Vm"] and channels[0]["input"] == "ai1"


def test_unusable_wiring_is_refused():
    cfg = settings()
    cfg["amplifier"]["secondary"] = "ai7"
    with pytest.raises(ValueError, match="need the two inputs to which the amplifier is wired: ai0 and ai7"):
        check(cfg)
    cfg["amplifier"]["secondary"] = "ai0"
    with pytest.raises(ValueError, match="an input of the board each"):
        check(cfg)


def test_the_board_may_be_opened_before_the_amplifier_has_told_anything():
    cfg = settings()
    cfg["channels"][0]["per_volt"] = cfg["channels"][1]["per_volt"] = cfg["command"]["pa_per_v"] = None
    assert missing(cfg) == []
    cfg["hardware"]["amplifier"] = "none"
    assert len(missing(cfg)) == 3


# ------------------------------------------------------------------ the engine
@pytest.fixture
def make(tmp_path, monkeypatch):
    engines = []

    def of(**changes):
        monkeypatch.setattr(EphysEngine, "PROCESS", False)
        cfg = settings(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
                       min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"), started_by="here")
        cfg["recorder"].update(pre_s=0.2, post_s=0.2)
        cfg.update(changes)
        e = EphysEngine(cfg)
        engines.append(e)
        e.wait_ready()
        until(lambda: e.amplifier.told)
        return e
    yield of
    for e in engines:
        e.shutdown()


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def turn(e, **how):
    """At the amplifier. Returns when the program knows it."""
    before = e.amplifier.told
    e.amplifier.device.turn(**how)
    until(lambda: e.amplifier.told != before)


def said(e, text):
    return any(text in t for _, _, t in e.log)


def test_a_recording_goes_on_while_the_amplifier_is_changed(make, tmp_path):
    e = make()
    e.listen()
    until(lambda: e._at[0] > 0.3 * e.rate)
    e.record()
    until(lambda: e.now.get("seconds", 0) > 0.6)
    scale = list(e.per_bit)
    turn(e, mode="voltage")
    until(lambda: e.now.get("seconds", 0) > 1.4)
    turn(e, gain=10.0)  # of the current
    assert e.cfg["channels"][1]["gain"] == 10 and list(e.per_bit) == scale  # one file has one scale
    until(lambda: e.now.get("seconds", 0) > 2.2)
    e.end_recording()
    until(lambda: e.recordings)
    e.settle()
    base = e.recordings[0]["base"]
    assert e.recordings[0]["problems"] == []
    about = json.loads(next((tmp_path / "records").rglob(f"{base}_patch_ephys.json")).read_text(encoding="utf-8"))
    first, second, third = about["amplifier"]
    assert (first["at_sample"], first["mode"], first["command"]) == (0, "current", 400)
    assert second["mode"] == "voltage" and second["primary"]["signal"] == "Membrane Current" and third["primary"]["gain"] == 10
    raw = np.fromfile(tmp_path / "raw" / f"{base}_patch.dat", "<i2").reshape(-1, 8)
    vm, im = raw[:, 0] * about["settings"]["channels"][0]["per_volt"] * 10 / 32000, raw[:, 1] * about["settings"]["channels"][1]["per_volt"] * 10 / 32000
    a, b = second["at_sample"], third["at_sample"]
    assert np.median(vm[:a - 3000]) == pytest.approx(-72, abs=2) and np.median(im[:a - 3000]) == pytest.approx(0, abs=2)
    # voltage clamp at 0 mV: the current through 140 MOhm, the same at both gains
    assert np.median(vm[a + 200:b]) == pytest.approx(0, abs=0.5) and np.median(im[a + 200:b]) == pytest.approx(514, abs=20)
    assert np.median(im[b + 200:]) == pytest.approx(514, abs=20)
    # after the recording the finer scale is used, for what was seen before too
    until(lambda: list(e.per_bit) != scale)
    assert e.per_bit[1] == pytest.approx(scale[1] / 10)
    assert np.median(e.latest(0.5)[1][:, 1]) == pytest.approx(514, abs=20)


def test_a_change_of_the_mode_ends_what_was_meant_for_the_other(make):
    rule = {**EPHYS["closed_loop"]["rules"][0], "name": "Current", "output": "Command", "amplitude": 50.0}
    e = make(closed_loop={"on": False, "rules": [rule]})
    e.listen()
    e.set_loop(True)
    e.start_protocol()
    until(lambda: e.now.get("protocol"))
    turn(e, mode="voltage")
    until(lambda: not e.now.get("protocol"))
    assert said(e, "the protocol ended") and said(e, "closed loop was switched off") and not e.cfg["closed_loop"]["on"]
    e.apply({"command": {**e.cfg["command"], "mode": "current", "holding_mv": -60.0}})  # a window that has not seen it yet
    assert e.cfg["command"]["mode"] == "voltage"
    until(lambda: np.median(e.signal("Vm", 0.05)) == pytest.approx(-60, abs=1))
    turn(e, zero=True)
    assert e.cfg["command"]["pa_per_v"] == 0
    with pytest.raises(ValueError, match="off at the amplifier"):
        e.start_protocol()
    at = int(e._at[0])
    until(lambda: e._at[0] > at + 2000)
    assert e.listening
    with pytest.raises(ValueError, match="tells its gains itself"):
        e.set_gain("Vm", 5.0)


def test_nothing_is_given_while_the_amplifier_is_not_known(make, monkeypatch):
    monkeypatch.setattr(amplifier.Amplifier, "AGAIN_S", 0.2)
    e = make()
    e.listen()

    def gone():
        raise RuntimeError("the Commander does not answer")
    told = SimulatedAmplifier.told
    monkeypatch.setattr(SimulatedAmplifier, "told", lambda self: gone())
    until(lambda: e.amplifier.error)
    with pytest.raises(RuntimeError, match="not known: the Commander does not answer"):
        e.start_protocol()
    assert e.listening  # the cell is not lost for it
    e.stop()
    with pytest.raises(RuntimeError, match="not known"):
        e.listen()
    monkeypatch.setattr(SimulatedAmplifier, "told", told)
    until(lambda: e.amplifier.told)
    e.listen()


def test_the_start_and_the_end_tell_of_it(make):
    e = make()
    steps = {i.name: i.text for i in e.startup().items}
    assert steps["Amplifier"] == "Simulated amplifier: Current clamp, Membrane Potential x1, Membrane Current x1, command 400 pA/V"
    e.shutdown()
    assert not e.amplifier._thread.is_alive()
