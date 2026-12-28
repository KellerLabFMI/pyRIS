"""The drivers for Intan (through RHX), Blackrock and ONIX, each with an imitation of what it talks to."""

import copy
import enum
import re
import socket
import threading
import time
import types

import numpy as np
import pytest
from test_electrodes import until

from pyris.drivers import oni
from pyris.drivers.counted import CountedBoard
from pyris.drivers.electrodes import blackrock, intan_rhx, onix
from pyris.engine import newrig
from pyris.engine.ephys import oefile
from pyris.engine.ephys.device import usual_channels
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, check


def settings(section, inputs, rate=30000.0, **wish):
    cfg = copy.deepcopy(ELECTRODES)
    cfg["channels"] = [{"name": n, "input": n, "units": "V" if n.startswith("ADC") else "mV" if n.endswith("dc") else "uV"} for n in inputs]
    cfg["electrodes"]["sample_rate_hz"] = rate
    cfg[section].update(wish)
    return cfg


def read(board, n):
    got = [board.read()]
    while sum(map(len, got)) < n:
        got.append(board.read())
    return np.concatenate(got)


# ------------------------------------------------------------------ Intan
class Rhx:
    """RHX with its two sockets. It answers as commandparser.cpp and tcpcommunicator.cpp do: without an end of line, and only to questions and errors."""

    def __init__(self, type_="ControllerStimRecord", ports=(("A", 32), ("B", 16))):
        self.values = {"runmode": "Stop", "type": type_, "sampleratehertz": "30000", "synthetic": "False", "actuallowerbandwidthhertz": "0.0945",
                       "actualupperbandwidthhertz": "7604", "actualdspcutofffreqhertz": "0.583", "tcpwaveformdatasocket.status": "Disconnected",
                       **{f"{p}.numberamplifierchannels": "0" for p in "abcdefgh"}, **{f"{p.lower()}.numberamplifierchannels": str(n) for p, n in ports}}
        self.names = [f"{p}-{k:03d}" for p, n in ports for k in range(n)]
        self.outputs, self.said, self.lose, self.at = set(), [], range(0), 0
        self.servers = [socket.create_server(("127.0.0.1", 0)) for _ in range(2)]
        self.ports = [s.getsockname()[1] for s in self.servers]
        self.data, self.over = None, False
        threading.Thread(target=self._commands, daemon=True).start()

    def _commands(self):
        while not self.over:
            try:
                c, _ = self.servers[0].accept()
            except OSError:
                return
            with c:
                while part := c.recv(65536):
                    for words in part.decode().split(";"):
                        if words.strip() and (answer := self._do(words.strip())):
                            c.sendall(answer.encode())

    def _do(self, words):
        self.said.append(words)
        verb, what, *value = words.split(" ", 2)
        key = what.lower()
        if verb == "execute":
            if key == "clearalldataoutputs":
                self.outputs.clear()
            return ""
        if verb == "get":
            if key.endswith(".reference"):
                return f"Return: {what} Hardware"
            return f"Return: {what} {self.values[key]}" if key in self.values else "Unrecognized parameter"
        if ".tcpdataoutputenabled" in key:
            self.outputs.add(what)
        if key == "desiredupperbandwidthhertz" and float(value[0]) > 15000:
            return "Invalid value for DesiredUpperBandwidthHertz"
        self.values[key] = value[0]
        if key == "tcpwaveformdatasocket.status":
            threading.Thread(target=self._take, daemon=True).start()
        if key == "runmode" and value[0] == "Run":
            threading.Thread(target=self._run, daemon=True).start()
        return ""

    def _take(self):
        self.data, _ = self.servers[1].accept()
        self.values["tcpwaveformdatasocket.status"] = "Connected"

    def _run(self):
        """Ports in their order, of each electrode its wide band and then the other one, then the analog inputs, then the word."""
        parts = []
        for n in self.names:
            parts += [(1000 * (ord(n[0]) - 64) + int(n[2:])) for o in (f"{n}.TCPDataOutputEnabled",) if o in self.outputs]
            parts += [-(int(n[2:]) + 1) for o in (f"{n}.TCPDataOutputEnabledDC",) if o in self.outputs]
        analog = [k for k in range(1, 9) if f"ANALOG-IN-{k}.TCPDataOutputEnabled" in self.outputs]
        row = [32768 + p if p >= 0 else 512 + p for p in parts] + [32768 + 100 * k for k in analog]
        t = 0
        while self.values["runmode"] == "Run":
            if t // 128 not in self.lose:
                block = np.empty(128, np.dtype([("at", "<u4"), ("v", "<u2", (len(row) + 1,))]))
                block["at"] = np.arange(t, t + 128)
                block["v"][:, :-1] = row
                block["v"][:, -1] = block["at"] // 5 % 2 * 0x8001
                self.data.sendall(np.array([0x2EF07A08], "<u4").tobytes() + block.tobytes())
            t += 128
            time.sleep(128 / 30000)

    def close(self):
        self.over = True
        self.values["runmode"] = "Stop"
        for s in self.servers:
            s.close()


@pytest.fixture
def rhx():
    made = []

    def of(*inputs, wish=None, **unit):
        r = Rhx(**unit)
        made.append(r)
        cfg = settings("intan", inputs, command_port=r.ports[0], data_port=r.ports[1])
        cfg["electrodes"].update(wish or {})
        return r, intan_rhx.IntanRHX(cfg)
    yield of
    for r in made:
        r.close()


def test_intan_sends_every_input_where_it_belongs(rhx):
    r, b = rhx("ADC2", "B1-3", "A1-1dc", "A1-1", "A1-32")
    assert b.open() == "Intan controller through RHX (ControllerStimRecord)"
    assert "set NotchFilterFreqHertz None" in r.said and b.about()["electrodes"] == {"A1": 32, "B1": 16} and b.about()["high_hz"] == 7604
    b.start()
    x = read(b, 1000)
    assert (x[:, :-1] == [200, 2002, 1, 1000, 1031]).all() and b.lost == 0
    assert (x[:, -1].view(np.uint16) == np.arange(len(x)) // 5 % 2 * 0x8001).all()
    assert [b.per_bit(c) for c in b.cfg["channels"]] == [0.3125e-3, 0.195, 19.23, 0.195, 0.195]
    b.stop()
    b.start()  # nothing of the first run is left
    assert (np.diff(read(b, 1000)[:, -1].view(np.uint16)[:5]) == 0).all() and b.lost == 0
    b.close()
    assert r.values["runmode"] == "Stop" and not r.outputs


def test_intan_lost_samples_are_filled(rhx):
    r, b = rhx("A1-1")
    r.lose = range(3, 5)
    b.open()
    b.start()
    x = read(b, 2000)
    assert b.lost == 256 and (x[1000:1100, -1].view(np.uint16) == np.arange(1000, 1100) // 5 % 2 * 0x8001).all()
    b.close()


@pytest.mark.parametrize("change, words", [
    ({"runmode": "Run"}, "already running"), ({"sampleratehertz": "20000"}, "20000 samples"), ({"b.numberamplifierchannels": "0"}, "no electrode B1-3"),
    ({"tcpwaveformdatasocket.status": "Connected"}, "Another program")])
def test_intan_refuses(rhx, change, words):
    r, b = rhx("A1-1", "B1-3")
    r.values.update(change)
    with pytest.raises(RuntimeError, match=words):
        b.open()
    assert b.control is None and r.values["runmode"] == change.get("runmode", "Stop")  # what somebody else has started runs on


def test_intan_tells_what_rhx_refused(rhx):
    _, b = rhx("A1-1", wish={"high_hz": 20000.0})
    with pytest.raises(RuntimeError, match="Invalid value for DesiredUpperBandwidthHertz"):
        b.open()


def test_intan_a_recording_controller_has_no_unfiltered_signal(rhx):
    _, b = rhx("A1-1dc", type_="ControllerRecordUSB3")
    with pytest.raises(RuntimeError, match="only a controller for stimulation"):
        b.open()


def test_intan_stopped_or_closed_in_rhx_is_an_error(rhx, monkeypatch):
    monkeypatch.setattr(intan_rhx, "NO_DATA_S", 0.3)
    r, b = rhx("A1-1")
    b.open()
    b.start()
    read(b, 500)
    r.values["runmode"] = "Stop"
    with pytest.raises(RuntimeError, match="No samples come"):
        read(b, 10 ** 6)
    b.close()


def test_intan_a_recording(rhx, monkeypatch, tmp_path):
    r, _ = rhx("A1-1")
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = settings("intan", ["A1-1", "B1-16"], command_port=r.ports[0], data_port=r.ports[1])
    cfg["hardware"]["electrodes"] = "intan-rhx"
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               started_by="here", _path=str(tmp_path / "rig.yaml"))
    (tmp_path / "ids").mkdir()
    cfg["recorder"].update(pre_s=0.2, post_s=0.1, late_ms=1e9)
    e = EphysEngine(cfg)
    try:
        e.wait_ready()
        assert e.device_error == "" and "Intan" in e.label
        e.listen()
        until(lambda: e.now.get("pos", 0) > 9000)
        e.record()
        until(lambda: e.state == "recording")
        time.sleep(0.3)
        e.end_recording()
        until(lambda: e.recordings)
        e.stop()
    finally:
        e.shutdown()
    data = oefile.read(next((tmp_path / "raw").rglob("*.oebin")).with_suffix(""))["data"]
    assert len(data) > 9000 and (data[:, 0] == 1000).all() and (data[:, 1] == 2015).all() and r.values["runmode"] == "Stop"


# ------------------------------------------------------------------ Blackrock
class Mode(enum.IntEnum):
    DISABLED = 0
    ANY_BIT = 1
    RISING = 2


class Session:
    """In place of pycbsdk.Session: 64 electrodes (channels 1 to 64), 16 analog inputs (257 on), the digital port (279)."""

    last, front = None, 64

    def __init__(self, device, callback_queue_depth):
        Session.last = self
        self.group = {k: 5 if k <= 4 else 0 for k in [*range(1, self.front + 1), *range(257, 273)]}
        self.mode, self.closed, self.synced, self.proc_ident = Mode.DISABLED, False, 0, "Gemini NSP 1"

    def sync(self, timeout=5.0):
        self.synced += 1

    def get_matching_channel_ids(self, kind):
        return {0: list(range(1, self.front + 1)), 1: list(range(257, 273)), 4: [279]}[int(kind)]

    def get_channel_conversion(self, channel):
        return {"scale": 0.25, "offset": 0.0, "unit": "uV"} if channel <= self.front else {"scale": 5 / 32767, "offset": 0.0, "unit": "V"}

    def get_group_channels(self, group):
        return [k for k, g in self.group.items() if g == int(group)]

    def get_channel_smpgroup(self, channel):
        return self.group[channel]

    def set_channel_smpgroup(self, channel, group):
        self.group[channel] = int(group)

    def get_channel_dinp_mode(self, channel):
        return self.mode

    def set_channel_dinp_mode(self, channel, mode):
        self.mode = mode

    def on_group_batch(self, rate):
        return lambda f: setattr(self, "batch", (int(rate), f))

    def on_event(self, kind):
        return lambda f: setattr(self, "event", f)

    def close(self):
        self.closed = True

    def send(self, first, count, ports=()):
        """These samples, then the changes of the port that came with them: (sample, port)."""
        t = 10 ** 18 + np.rint(np.arange(first, first + count) * 1e9 / 30000 * (1 + 1e-5)).astype(np.uint64)
        group, f = self.batch
        f(np.array([[c] * count for c in self.get_group_channels(group)], np.int16).T, t)
        for at, port in ports:
            self.event(types.SimpleNamespace(time=10 ** 18 + round(at * 1e9 / 30000 * (1 + 1e-5))), (port & 255, port >> 8))


def imitated_nsp(patch, *inputs, **wish):
    """The driver with Session in place of the instrument. tools/performance.py uses it too."""
    sdk = types.SimpleNamespace(
        Session=Session, DigitalInputMode=Mode, SampleRate=enum.IntEnum("SampleRate", {f"G{k}": k for k in range(7)}),
        DeviceType=enum.IntEnum("DeviceType", ["LEGACY_NSP", "NSP", "HUB1", "HUB2", "HUB3", "NPLAY"], start=0),
        ChannelType=enum.IntEnum("ChannelType", ["FRONTEND", "ANALOG_IN", "ANALOG_OUT", "AUDIO", "DIGITAL_IN"], start=0))
    patch.setattr(blackrock.Blackrock, "_library", lambda self: sdk)
    cfg = settings("blackrock", inputs, **wish)
    cfg["electrodes"]["block_ms"] = 0.5
    return blackrock.Blackrock(cfg)


@pytest.fixture
def nsp(monkeypatch):
    return lambda *inputs, **wish: imitated_nsp(monkeypatch, *inputs, **wish)


def test_blackrock_samples_and_the_digital_port_go_together(nsp):
    b = nsp("H1-9", "ADC3", "H1-1")
    b.open()
    s = Session.last
    assert s.batch[0] == 6 and s.get_group_channels(6) == [1, 9, 259] and s.mode == Mode.ANY_BIT
    assert [b.per_bit(c) for c in b.cfg["channels"]] == [0.25, pytest.approx(5 / 32767), 0.25]
    s.send(0, 30, [(3, 0x8000)])  # before Listen: only how the port is now
    b.start()
    s.send(100, 30, [(110, 1)])
    s.send(130, 30, [(130, 2)])
    s.send(170, 30)  # ten are missing
    s.send(200, 30)
    x = b.read()
    assert (x[:, :3] == [9, 259, 1]).all() and len(x) == 100 and b.lost == 10
    assert (x[:, 3].view(np.uint16) == np.repeat([0x8000, 1, 2], [10, 20, 70])).all()
    b.close()
    assert s.group == {k: 5 if k <= 4 else 0 for k in s.group} and s.mode == Mode.DISABLED and s.closed


def test_blackrock_the_filtered_signal_and_what_is_refused(nsp, monkeypatch):
    b = nsp("H1-1", filtered=True)
    b.open()
    s = Session.last
    assert s.batch[0] == 5 and s.get_group_channels(5) == [1, 2, 3, 4]
    monkeypatch.setattr(blackrock, "NO_DATA_S", 0.1)
    b.start()
    with pytest.raises(RuntimeError, match="No samples"):
        b.read()
    s.send(0, 15000)  # as many as it should have had by now
    s.group[2] = 0
    s.send(15000, 30)
    with pytest.raises(RuntimeError, match="were changed"):
        b.read()
    b.close()
    for inputs, words, rate in ((["H1-65"], "64 electrodes", 30000), (["A1-1"], "no input of a Blackrock", 30000), (["H1-1"], "cannot send 25000", 25000)):
        b = nsp(*inputs)
        b.rate = rate
        with pytest.raises(RuntimeError, match=words):
            b.open()
        assert b.session is None


# ------------------------------------------------------------------ ONIX
CLOCK = 50_000_000


class Card:
    """In place of oni.Oni: a card with a headstage at a port, whose link comes at some volts."""

    def __init__(self, port=1, number=2, needs=4.0, works=True):
        self.port, self.number, self.needs, self.works = port, number, needs, works
        self.registers = {(254, 0): 1, (254, 2): 0x0203, (7, 5): 100_000_000}
        self.volts, self.options, self.custom, self.linked, self.t = [], [], 0b101, False, 0
        self.skip, self.closed, self.running = {}, False, False

    def open(self, driver):
        assert driver == "riffa"

    def close(self):
        self.closed = True

    def option(self, option):
        return self.custom if option == oni.CUSTOM else 4096

    def set_option(self, option, value):
        self.options.append((option, value))
        if option == oni.CUSTOM:
            self.custom = value
        if option == oni.RESET_COUNTER:
            self.running, self.t = value == 2, 0
        if option == oni.RUNNING:
            self.running = bool(value)

    def devices(self):
        def one(address, number, version=9):
            return address, types.SimpleNamespace(address=address, id=number, version=version)
        hub = self.port << 8
        return dict([one(1, 23), one(2, 23), one(6, 22), one(7, 18), *([one(hub, 3), one(hub + 3, 5), one(hub + 4, 6)] if self.linked else [])])

    def read(self, device, address):
        if device == self.port and address == onix.PORT_LINK:
            return int(self.linked)
        if device == self.port << 8 | 254:
            assert self.linked
            return {0: self.number, 4: CLOCK}[address]
        return self.registers.get((device, address), 0)

    def write(self, device, address, value):
        self.registers[device, address] = value
        if address == onix.PORT_VOLTAGE and device in (1, 2):
            assert device == self.port
            self.volts.append(value / 10)
            self.linked = self.works and value / 10 >= self.needs

    def frames_with(self, device, count, size, held):
        assert self.running and device == self.port << 8 and size == onix.SIZE
        raw, beside = np.zeros((count, size), np.uint8), []
        for row in raw:
            self.t += self.skip.get(self.t, 0)
            row[:8] = np.array([round(self.t * CLOCK / 30000) + 77], "<u8").view(np.uint8)
            row[8:] = (32768 + np.arange(67) + self.t % 3).astype("<u2").view(np.uint8)
            if 6 in held:
                held[6][8:] = (-1000 * np.arange(12)).astype("<i2").view(np.uint8)
            held[7][8] = self.t // 5 % 2 * 0x81
            beside.append(np.concatenate(list(held.values())))
            self.t += 1
        return raw, np.stack(beside)


@pytest.fixture
def card(monkeypatch):
    monkeypatch.setattr(onix.time, "sleep", lambda s: None)

    def of(*inputs, card=None, **wish):
        c = card or Card()
        monkeypatch.setattr(onix.Onix, "_library", lambda self: c)
        return c, onix.Onix(settings("onix", inputs, **{"headstage": "headstage-64", **wish}))
    return of


def test_onix_finds_the_voltage_as_the_maker_does_and_ends_without_any(card):
    c, b = card("A1-1", "A1-32", "A1-33", "A1-64", "ADC2")
    assert b.open() == "Open Ephys ONIX, gateware 2.3, headstage-64 at port A"
    assert c.volts == [0, 10, 6.5, 6.3, 6.1, 5.9, 5.7, 5.5, 5.3, 5.1, 4.9, 4.7, 4.5, 4.3, 4.1, 3.9, 3.3, 0, 7.5] and b.volts == 7.5  # 1.4 x 3.9 + 2
    assert c.custom == 0b100  # the port sends frames; the other port is left alone
    assert all(c.registers[a] == 0 for a in ((0x103, 14), (0x103, 13), (0x104, 10), (6, 1))) and c.registers[7, 7] == 3331 and c.registers[6, 0] == 1
    assert c.options[-1] == (oni.RESET, 1)
    b.start()
    assert c.options[-2][0] == oni.BLOCK_READ and c.options[-2][1] % 4 == 0 and c.options[-2][1] >= 4096
    x, t = read(b, 300), None
    t = np.arange(len(x))
    assert (x[:, :4] == np.array([0, 62, 1, 63]) + (t % 3)[:, None]).all() and (x[:, 4] == -1000).all() and (x[:, 5] == t // 5 % 2 * 0x81).all() and b.lost == 0
    assert b.per_bit({"units": "uV"}) == 0.195 and b.per_bit({"units": "V"}) == 10 / 32768
    c.skip = {c.t + 5: 7}
    read(b, 300)
    assert b.lost == 7
    b.close()
    assert c.volts[-1] == 0 and not c.linked and c.closed and not c.running


@pytest.mark.parametrize("what, wish, words", [
    (dict(number=3), {}, "another headstage"), (dict(works=False), {}, "does not answer"), (dict(works=False), {"volts": 5.0}, "does not answer")])
def test_onix_after_an_error_the_port_is_off(card, what, wish, words):
    c, b = card("A1-1", card=Card(**what), **wish)
    with pytest.raises(RuntimeError, match=words):
        b.open()
    assert c.volts[-1] == 0 and c.closed and max(c.volts) <= 10


def test_onix_gives_no_voltage_before_everything_is_known(card):
    for inputs, wish, words in ((["A1-1"], {"headstage": ""}, "not entered which headstage"), (["B1-1"], {}, "is not there"), (["A1-65"], {}, "is not there"),
                                (["A1-1"], {"volts": 11.0}, "refused")):
        c, b = card(*inputs, **wish)
        with pytest.raises(RuntimeError, match=words):
            b.open()
        assert not c.volts
    c, b = card("A1-1")
    c.registers[254, 2] = 0x0100
    with pytest.raises(RuntimeError, match="gateware 1.0"):
        b.open()
    assert not c.volts and c.closed


def test_onix_a_voltage_that_was_entered(card):
    c, b = card("B1-1", card=Card(port=2), port="B", volts=5.6)
    b.open()
    assert c.volts == [0, 5.6]
    b.close()
    assert c.volts[-1] == 0


# ------------------------------------------------------------------ together
def test_numbers_from_times():
    b = CountedBoard(settings("onix", ["A1-1"]))
    b.begin(first=None)
    t = np.rint(np.arange(90000) * 1e9 / 30000 * 1.0001).astype(np.int64) + 10 ** 18  # a clock that runs a little differently
    assert (np.concatenate([b.numbers(p, 1e9) for p in np.split(t, 9)]) == np.arange(90000)).all()
    assert (b.numbers(np.array([t[-1] - 50_000, t[-1] + 116_000]), 1e9) == [90000, 90005]).all()  # set back a little: still another sample


@pytest.mark.parametrize("name, first, count", [("intan-rhx", "A1-1", 40), ("blackrock-nsp", "H1-1", 32), ("onix-headstage-64", "A1-1", 64)])
def test_a_new_setup_with_each(name, first, count):
    cfg = newrig.empty("electrodes")
    newrig.choose(cfg, "electrodes", name)
    assert cfg["channels"] == usual_channels(name) and cfg["channels"][0]["input"] == first and len(cfg["channels"]) == count
    check(cfg)


@pytest.mark.parametrize("section, key, value, words", [
    ("intan", "address", "", "address"), ("intan", "data_port", 0, "port of RHX"), ("blackrock", "device", "HUB9", "Blackrock instrument"),
    ("blackrock", "filtered", "no", "filtered or not"), ("onix", "port", "C", "A or B"), ("onix", "headstage", "headstage-rhs2116", "headstage at ONIX"),
    ("onix", "volts", 12.0, "voltage"), ("onix", "analog_range_v", 3, "range")])
def test_settings_that_are_refused(section, key, value, words):
    cfg = copy.deepcopy(ELECTRODES)
    cfg[section][key] = value
    with pytest.raises(ValueError, match=re.compile(words, re.IGNORECASE)):
        check(cfg)
