"""The driver for a Main Control Unit of SpikeGadgets, with an imitation of the unit that answers and sends as the source of Trodes says."""

import copy
import errno
import socket
import struct
import threading
import time
import types

import numpy as np
import pytest
from test_electrodes import until

from pyris.drivers.electrodes import spikegadgets as sg
from pyris.engine import newrig
from pyris.engine.ephys import oefile
from pyris.engine.ephys.device import usual_channels
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, check


class Unit:
    """In place of the modules socket and select in the driver. Electrode e of sample n has the number 10 * e + n % 7, e from 1."""

    def __init__(self, electrodes=64, ecu=True, sensors=8, rate=30000, kind=400, model=100, paced=False):
        self.electrodes, self.ecu, self.sensors, self.rate, self.kind, self.model, self.paced = electrodes, ecu, sensors, rate, kind, model, paced
        self.commands, self.answers, self.running, self.n, self.open = [], [], False, 0, 0
        self.skip, self.damaged, self.longer, self.silent, self.high = {}, set(), set(), range(0), range(600, 1200)
        self.taken, self.refuses, self.quiet, self.old, self.strangers = False, 0, set(), 0, 0
        self.socket = types.SimpleNamespace(**{k: getattr(socket, k) for k in ("AF_INET", "SOCK_DGRAM", "SOL_SOCKET", "SO_RCVBUF")}, socket=self.make)
        self.select = types.SimpleNamespace(select=lambda *a: time.sleep(0.001))

    def make(self, *_):
        self.open += 1
        return Socket(self)

    def command(self, data):
        self.commands.append(data[0])
        if data[0] in (sg.START, sg.START_ECU):
            assert (data[0] == sg.START_ECU) == self.ecu
            self.running, self.n, self.began = "data" not in self.quiet, 0, time.monotonic()
            self.strangers *= 20  # those left over, now among the data
        elif data[0] == sg.STOP:
            self.running = False
        if "unit" in self.quiet:
            return
        self.answers.append(b"\x06")
        if data[0] == sg.CONTROLLER:
            self.answers.append(struct.pack("<BHHBBHBBB5x", sg.CONTROLLER, self.model, 77, 21, 3, 0, 0, 30, self.ecu))
        if data[0] == sg.HEADSTAGE and self.electrodes:
            self.answers.append(struct.pack("<BHHBBHHBHHBBBBHBBBBB", sg.HEADSTAGE, self.kind, 1234, 5, 4, self.electrodes, 0, 3, 0, 0, 0, 0, 0, 0, self.rate, 0, 0, 0, 0, 0))

    def packet(self):
        if self.old:  # still there from before Stop
            self.old -= 1
            return b"\x55" * 90
        if not self.running or self.paced and self.n >= (time.monotonic() - self.began) * self.rate:
            raise BlockingIOError
        n = self.n
        self.n += 1 + self.skip.pop(n, 0)
        of = 10 * (np.arange(self.electrodes) + 1) + n % 7
        words = of.reshape(-1, 32).T.reshape(-1)  # the first of every group, the second of every group
        ecu = (struct.pack("<8B12h", 0x80 | (n % 2), 1, 0, 0, 255, 0, 0, 0, *(-100 * k for k in range(1, 9)), 1, 2, 3, 4) if self.ecu else b"")
        first = 0x11 if n in self.damaged else sg.SYNC
        return (bytes([first, (n in self.high) | 0x20 | sg.SILENT * (n in self.silent)]) + ecu + bytes(self.sensors) + struct.pack("<I", (n + 2 ** 32 - 900) % 2 ** 32)
                + words.astype("<i2").tobytes() + b"xx" * (n in self.longer))


class Socket:
    def __init__(self, unit):
        self.unit = unit

    def bind(self, where):
        assert where == ("192.168.0.2", 8200)  # not at all network cards
        if self.unit.taken:
            raise OSError(errno.EADDRINUSE, "in use")

    def sendto(self, data, where):
        assert where == ("192.168.0.254", 8100)
        self.unit.command(data)

    def connect(self, where):
        assert where == ("192.168.0.254", 8200)
        self.unit.strangers = 0

    def recv(self, size):
        return self.recvfrom(size)[0]

    def recvfrom(self, size):
        if self.unit.strangers > 1:
            self.unit.strangers -= 1
            return bytes([self.unit.commands[-1]]) * 90, ("192.168.0.7", 8200)
        return self._recv(size), ("192.168.0.254", 8200)

    def _recv(self, size):
        if size != sg.BIGGEST:
            return self.unit.packet()
        if self.unit.refuses:
            self.unit.refuses -= 1
            raise ConnectionResetError
        if not self.unit.answers:
            raise TimeoutError
        return self.unit.answers.pop(0)

    def recv_into(self, row):
        data = self.unit.packet()[:len(row)]
        row[:len(data)] = data
        return len(data)

    def close(self):
        self.unit.open -= 1

    def setsockopt(self, *_):
        pass

    def getsockopt(self, *_):
        return sg.MEMORY

    setblocking = settimeout = setsockopt


def settings(*inputs, **wish) -> dict:
    cfg = copy.deepcopy(ELECTRODES)
    cfg["channels"] = [{"name": i, "input": i, "units": "V" if i.startswith("ADC") else "uV"} for i in inputs or ("H1-1", "H1-2", "H1-33", "H1-64")]
    cfg["spikegadgets"].update(wish)
    return cfg


@pytest.fixture
def connect(monkeypatch):
    monkeypatch.setattr(sg, "NO_DATA_S", 0.2)
    monkeypatch.setattr(sg.udp_ports, "own_address", lambda *_: "192.168.0.2")
    monkeypatch.setattr(sg.udp_ports, "program_at", lambda *_: "")

    def of(unit, cfg=None):
        monkeypatch.setattr(sg, "socket", unit.socket)
        monkeypatch.setattr(sg, "select", unit.select)
        return sg.SpikeGadgets(cfg or settings())
    return of


def read(board, n):
    parts = []
    while sum(map(len, parts)) < n:
        parts.append(board.read())
    return np.concatenate(parts)


@pytest.mark.parametrize("electrodes", [32, 64, 128, 256, 1024])
@pytest.mark.parametrize("ecu", [False, True])
@pytest.mark.parametrize("sensors", [0, 8])
def test_every_electrode_is_where_it_belongs(connect, electrodes, ecu, sensors):
    unit = Unit(electrodes, ecu, sensors)
    board = connect(unit, settings(*(f"H1-{k}" for k in range(1, electrodes + 1))))
    assert "77, version 3.21" in board.open()
    assert board.about()["electrodes"] == {"H1": electrodes} and board.per_bit(board.cfg["channels"][0]) == 0.195
    assert not unit.running and sg.STOP in unit.commands[:1]
    board.start()
    x = read(board, 1500)  # the number of the samples begins at 0 again after 900
    at = np.arange(len(x))
    assert board.lost == 0 and (x[:, :-1] == (10 * (np.arange(electrodes) + 1) + at[:, None] % 7)).all()
    lines = x[:, -1].view(np.uint16)
    assert ((lines & 1) == ((at >= 600) & (at < 1200))).all() and (lines & 0x20).all()
    assert (lines >> 8 == ((0x80 | at % 2) if ecu else 0)).all()
    board.close()
    assert not unit.running and unit.open == 0 and unit.commands[-1] == sg.STOP


def test_the_order_is_that_of_trodes():
    """SpikeConfiguration::convertHWchan: channel % 32 * groups + channel / 32, both counted from 0."""
    assert [sg.column(k + 1, 128) for k in (0, 1, 31, 32, 33, 127)] == [0, 4, 124, 1, 5, 127]


def test_the_analog_inputs_of_the_ecu(connect):
    with pytest.raises(RuntimeError, match="not entered"):
        connect(Unit(), settings("H1-1", "ADC2")).open()
    with pytest.raises(RuntimeError, match="none is connected"):
        connect(Unit(ecu=False), settings("H1-1", "ADC2", adc_bit_v=0.001)).open()
    board = connect(Unit(), settings("H1-1", "ADC2", "ADC8", adc_bit_v=0.001))
    board.open()
    board.start()
    x = read(board, 200)
    assert (x[:, 1] == -200).all() and (x[:, 2] == -800).all() and board.per_bit(board.cfg["channels"][1]) == 0.001


def test_lost_and_damaged_packets_do_not_end_a_recording(connect):
    unit = Unit()
    board = connect(unit)
    board.open()
    unit.skip, unit.damaged, unit.longer = {500: 40}, {700, 701, 1000}, {1100}
    board.start()
    x = read(board, 2000)
    want = np.arange(len(x))
    want[501:541], want[700:702], want[1000], want[1100] = 500, 699, 999, 1099
    assert board.lost == 40 + 3 + 1 and (x[:, 0] == 10 + want % 7).all()


def test_a_recording_goes_on_without_the_headstage_and_says_so(connect, monkeypatch):
    monkeypatch.setattr(sg, "SILENT_S", 0.05)
    unit = Unit()
    board = connect(unit)
    board.open()
    unit.silent = range(300, 400)
    board.start()
    read(board, 200)
    assert not board.silent
    read(board, 200)
    assert board.silent and board.lost == 0
    time.sleep(0.06)
    unit.silent = range(0)
    read(board, 100)
    assert not board.silent


def test_what_is_still_there_from_before_is_thrown_away(connect):
    unit = Unit()
    board = connect(unit)
    board.open()
    for _ in range(2):
        unit.old = 30
        board.start()
        assert read(board, 300)[0, 0] == 10
        board.stop()
        board.stop()
    assert unit.commands[-4:] == [sg.START_ECU, sg.STOP] * 2


@pytest.mark.parametrize("has, change, words", [
    ({}, {"taken": True}, "Close Trodes"),
    ({}, {"quiet": {"unit"}}, "does not answer. Is it on"),
    ({}, {"quiet": {"data"}}, "firewall"),
    ({"electrodes": 0}, {}, "no headstage"),
    ({"electrodes": 40}, {}, "multiple of 32"),
    ({"electrodes": 32}, {}, "no electrode H1-33"),
    ({"kind": 9999}, {}, "type 9999"),
    ({"model": 1705}, {}, "Logger Dock"),
    ({"rate": 20000}, {}, "20000 samples per second, and 30000"),
    ({"rate": 2000}, {}, "20000 or 30000"),
    ({"sensors": 7}, {}, "not built as expected"),
    ({}, {"damaged": set(range(50))}, "not built as expected"),
])
def test_what_cannot_be_used_is_said(connect, has, change, words):
    unit = Unit(**has)
    for k, v in change.items():
        setattr(unit, k, v)
    board = connect(unit)
    with pytest.raises(RuntimeError, match=words):
        board.open()
    board.close()
    assert unit.open == 0 and not unit.running


def test_the_program_that_has_the_port_is_named(connect, monkeypatch):
    unit = Unit()
    monkeypatch.setattr(sg.udp_ports, "program_at", lambda address, port: "Trodes.exe" * (address == "192.168.0.2" and port == 8200))
    with pytest.raises(RuntimeError, match=r"port 8200\): Trodes.exe. Close it"):
        connect(unit).open()
    assert not unit.commands  # nothing was sent to a unit that another program uses


def test_an_input_of_another_board_is_refused(connect):
    for name in ("A1-1", "H1-1dc", "H2-1", "H1-1lfp", "P4-1"):
        with pytest.raises(RuntimeError, match="no input of SpikeGadgets"):
            connect(Unit(), settings(name)).open()


def test_a_unit_that_is_still_starting(connect):
    unit = Unit()
    unit.refuses = 3
    assert connect(unit).open()


def test_the_cable_is_pulled_out(connect):
    unit = Unit()
    board = connect(unit)
    board.open()
    board.start()
    read(board, 100)
    unit.running = False
    with pytest.raises(RuntimeError, match="No data come"):
        read(board, 100)
    board.close()


def test_only_nonsense_comes(connect):
    unit = Unit()
    board = connect(unit)
    board.open()
    board.start()
    read(board, 100)
    unit.damaged = range(10 ** 9)
    with pytest.raises(RuntimeError, match="no sense"):
        read(board, 100)


def test_the_address_of_the_unit_is_one():
    cfg = copy.deepcopy(ELECTRODES)
    newrig.choose(cfg, "electrodes", "spikegadgets-mcu")
    check(cfg)
    cfg["spikegadgets"]["address"] = "the unit"
    with pytest.raises(ValueError, match="address of the SpikeGadgets"):
        check(cfg)


def test_only_the_unit_is_listened_to(connect):
    """Packets of another computer in the network, also some that look like an answer."""
    unit = Unit()
    unit.strangers = 20  # before the answers, and as many again before the data
    board = connect(unit)
    board.open()
    assert board.headstage.electrodes == 64
    board.close()


def test_over_a_real_network_connection(monkeypatch):
    """The same with sockets of this computer: ports, answers, and that a second program does not get the data."""
    unit, there = Unit(paced=True), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    there.bind(("127.0.0.1", 0))
    there.settimeout(0.02)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        data = free.getsockname()[1]
    monkeypatch.setattr(sg, "CONTROL", there.getsockname()[1])
    monkeypatch.setattr(sg, "DATA", data)
    done = threading.Event()

    def serve():
        there.setblocking(False)
        while not done.is_set():
            try:
                command, sender = there.recvfrom(100)
                unit.command(command)
                while unit.answers:
                    there.sendto(unit.answers.pop(0), sender)
            except (BlockingIOError, ConnectionError):
                pass
            try:
                there.sendto(unit.packet(), ("127.0.0.1", data))
            except BlockingIOError:
                time.sleep(0.0005)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    board = sg.SpikeGadgets(settings(address="127.0.0.1"))
    try:
        board.open()
        other = sg.SpikeGadgets(settings(address="127.0.0.1"))
        with pytest.raises(RuntimeError, match="Another program gets the data"):
            other.open()
        other.close()
        board.start()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger, pytest.raises(BlockingIOError):
            board._halt()
            time.sleep(0.1)
            board._empty()
            stranger.sendto(b"\x55" * 90, ("127.0.0.1", data))
            time.sleep(0.05)
            board.data.recv(100)
        board._go()
        x = read(board, 6000)  # a slow computer may lose some: they are filled then
        assert (x[:, 1] - x[:, 0] == 10).all() and (board.lost or (np.diff(x[:, 0]) % 7 == 1).all())
    finally:
        board.close()
        done.set()
        thread.join()
        there.close()


# ------------------------------------------------------------------ in the program
def test_settings():
    cfg = newrig.empty("electrodes")
    newrig.choose(cfg, "electrodes", "spikegadgets-mcu")
    assert [c["input"] for c in cfg["channels"]] == [f"H1-{k}" for k in range(1, 33)] and cfg["channels"] == usual_channels("spikegadgets-mcu")
    check(cfg)
    cfg["spikegadgets"]["adc_bit_v"] = 0
    with pytest.raises(ValueError, match="Volts for 1"):
        check(cfg)


def test_a_recording(connect, monkeypatch, tmp_path):
    unit = Unit(paced=True)
    connect(unit)
    monkeypatch.setattr(sg, "NO_DATA_S", 3.0)
    monkeypatch.setattr(sg, "SILENT_S", 0.1)
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = settings()
    cfg["hardware"]["electrodes"] = "spikegadgets-mcu"
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               started_by="here", _path=str(tmp_path / "rig.yaml"))
    (tmp_path / "ids").mkdir()
    cfg["recorder"].update(pre_s=0.2, post_s=0.1, late_ms=1e9)
    e = EphysEngine(cfg)
    try:
        e.wait_ready()
        assert e.device_error == "" and "SpikeGadgets" in e.label and e.about["electrodes"] == {"H1": 64}
        e.listen()
        until(lambda: e.now.get("pos", 0) > 9000)
        e.record()
        until(lambda: e.state == "recording")
        unit.silent = range(unit.n, unit.n + 3000)
        time.sleep(0.6)
        e.end_recording()
        until(lambda: e.recordings)
        e.stop()
        problems = e.recordings[0]["problems"]
        assert sum("headstage did not answer" in p for p in problems) == 1, problems
    finally:
        e.shutdown()
    r = oefile.read(next((tmp_path / "raw").rglob("*.oebin")).with_suffix(""))
    assert (r["data"][:, 1] - r["data"][:, 0] == 10).all() and unit.open == 0
