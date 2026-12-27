"""What a SpikeGadgets unit has beside its electrodes: more inputs, motion sensors, impedances, current, Neuropixels probes, its USB socket. With an imitation of
the unit, as in test_spikegadgets.py."""

import copy
import struct
import types

import numpy as np
import pytest
from test_spikegadgets import Unit, connect, settings  # noqa: F401: connect is a fixture
from test_spikegadgets import read as read_at_least

from pyris.drivers import rhd2000
from pyris.drivers import spikegadgets as unit_bytes
from pyris.drivers.electrodes import openephys, spikegadgets_usb
from pyris.drivers.electrodes import spikegadgets as sg
from pyris.engine.ephys.electrical import Program, Runner
from pyris.engine.ephys.settings import ELECTRODES, UNITS, check

OHM = {1: 3e5, 2: 5e5, 33: 1e6, 64: 2e6}


def read(board, n):
    return read_at_least(board, n)[:n]


class Full(Unit):
    """With all that a headstage can have."""

    def __init__(self, *args, on=7, measures=True, sine_at_first=False, probes=(), **more):
        super().__init__(*args, **more)
        self.on, self.measures, self.sine_at_first, self.probes = on, measures, sine_at_first, probes
        self.test, self.full, self.patterns, self.enabled, self.trains, self.step = None, [], {}, False, [], None

    def command(self, data):
        self.full.append(bytes(data))
        super().command(data)
        code = data[0]
        if code == sg.HEADSTAGE:
            answer = bytearray(self.answers.pop())
            answer[18], answer[23] = self.on, self.measures << 5
            self.answers.append(bytes(answer))
        elif code == unit_bytes.PROBE_1:
            self.answers.append(self.probes[data[1]] if data[1] < len(self.probes) else bytes([code]) + bytes(291))
        elif code == unit_bytes.PROBE_2:
            self.answers.append(bytes([code]) + (bytes([8]) + b"\x01" * 7 if data[1] < len(self.probes) else bytes(8)) + bytes(686))
        elif code == unit_bytes.PROBE_2_INFO:
            self.answers.append(bytes([code]) + bytes(9) + b"NP20\x31\x00")
        elif code == sg.IMPEDANCE:
            self.test = (data[2], data[3] | data[4] << 8) if data[1] else None
        elif 0x85 <= code <= 0x8D:
            assert sum(data[:-1]) & 0xFF == data[-1]
            self.stimulator(code, data)

    def stimulator(self, code, data):
        if code == 0x85:
            assert not self.enabled and len(data) == 37
            self.patterns[data[1]] = struct.unpack("<BBBHB12HHHBB", data[:-1])
        elif code == 0x86:
            self.patterns.pop(data[1], None)
        elif code == 0x8C:
            self.step = unit_bytes.STEPS_UA[struct.unpack_from("<H", data, 1)[0] >> 4 & 15]
        elif code == 0x8D:
            bits, = struct.unpack_from("<H", data, 1)
            self.enabled = bool(bits & 8)
            if bits & 4:
                self.trains = []
        elif code == 0x88 and self.enabled:
            self.trains += [(self.n + 20, p) for p in self.patterns.values() if p[2] == 0x80 | data[1]]

    def packet(self):
        n = self.n
        whole = bytearray(super().packet())
        at = 2 + 32 * self.ecu
        if self.ecu:
            whole[3:6] = bytes([n & 0xFF, 0xAA, 0x01 if n % 2 else 0x80])  # inputs 9 to 32
        if self.sensors:  # one after the other, and most of the time none
            turn = {0: 8, 20: 4, 40: 2}.get(n % 60, 0)
            struct.pack_into("<Bxhhh", whole, at, turn, *((n // 60 + 1, -5, turn) if turn else (99, 99, 99)))
        words = np.frombuffer(whole, "<i2").copy()
        first = len(words) - self.electrodes
        if self.test:
            size, channel = self.test
            hz = 2 * np.pi * 1000
            volts = OHM[channel + 1] * np.sin(hz * (n + 11) / self.rate) * hz * rhd2000.SINE_V * dict(rhd2000.SCALES)[size]
            words[first:] = 0
            words[first + (0 if self.sine_at_first else sg.column(channel + 1, self.electrodes))] = np.clip(round(volts * 1e6 / 0.195), -32767, 32767)
        if self.kind == 303:
            words[first:] &= ~1
            for begin, p in self.trains:
                k, marks = n - begin, p[5:17]
                pulse, within = divmod(k, marks[6]) if k >= 0 else (-1, 0)
                if 0 <= pulse <= p[3] and (marks[2] <= within < marks[3] or marks[4] <= within < marks[5]):
                    second = within >= marks[4]
                    for electrode, anode in {p[17]: second, p[18]: not second}.items():
                        words[first + sg.column(electrode + 1, self.electrodes)] = np.int16(np.uint16(p[19] << 8 | 1 | 2 | anode << 2))
        return words.tobytes()


def test_inputs_9_to_32_and_the_motion_sensors(connect):  # noqa: F811
    cfg = settings("H1-2", "DIN9", "DIN18", "DIN17", "DIN25", "DIN32", "ACCX", "GYROY", "MAGZ")
    for c in cfg["channels"][1:]:
        c["units"] = UNITS[sg.input_of(c)[0]]
    check(cfg)
    board = connect(Full(), cfg)
    board.open()
    board.start()
    x, n = read(board, 1000), np.arange(1000)
    assert (x[:, 0] == 20 + n % 7).all()
    assert (x[:, 1] == n % 2).all() and (x[:, 2] == 1).all() and (x[:, 3] == 0).all() and (x[:, 4] == n % 2).all() and (x[:, 5] == 1 - n % 2).all()
    assert (x[:, 6] == n // 60 + 1).all()  # stays until the next one
    assert (x[:20, 7] == 0).all() and (x[20:, 7] == -5).all() and (x[40:, 8] == 2).all()
    assert board.per_bit(cfg["channels"][6]) * 32767 == pytest.approx(2) and board.per_bit(cfg["channels"][7]) * 32767 == pytest.approx(2000)
    assert board.per_bit(cfg["channels"][1]) == 1


@pytest.mark.parametrize("has, name, words", [({"ecu": False}, "DIN9", "none is connected"), ({"on": 6}, "ACCX", "sensor of the headstage is off"),
                                              ({}, "P1-1", "no electrode P1-1"), ({"sensors": 0}, "ACCX", "not built as expected")])
def test_an_input_that_is_not_there(connect, has, name, words):  # noqa: F811
    with pytest.raises(RuntimeError, match=words):
        connect(Full(**has), settings("H1-1", name)).open()


def test_no_other_board_has_these_inputs():
    with pytest.raises(RuntimeError, match="no input DIN9"):
        openephys.OpenEphys(settings("A1-1", "DIN9")).no_lfp()


# ------------------------------------------------------------------ impedances
@pytest.mark.parametrize("first", [False, True])
def test_impedances(connect, monkeypatch, first):  # noqa: F811
    monkeypatch.setattr(sg, "SETTLE_S", 0)
    unit = Full(sine_at_first=first)
    board = connect(unit)
    board.open()
    found, shunts = board.impedances(1000)
    assert shunts == [] and unit.test is None and not unit.running
    for name, ohm in zip(("H1-1", "H1-2", "H1-33", "H1-64"), OHM.values()):
        assert found[name][0] == pytest.approx(ohm, rel=0.02) and found[name][1] is None
    board.start()
    assert (read(board, 100)[:, 0] == 10 + np.arange(100) % 7).all()


def test_impedances_that_cannot_be_measured(connect):  # noqa: F811
    board = connect(Full(measures=False))
    board.open()
    with pytest.raises(RuntimeError, match="does not say that it can"):
        board.impedances(1000)
    board = connect(Full())
    board.open()
    with pytest.raises(RuntimeError, match="1,000 Hz only"):
        board.impedances(500)


# ------------------------------------------------------------------ current
def program(**of) -> Program:
    return Program(**{**dict(module="dbs", electrode="H1-2", back="", current_ua=100.0, first="negative", phase=6, gap=3, recovery=30, pulses=5, period=230, length=1150,
                             runs=1, starts=(300, 3000), rate=30000.0), **of})


def ready(connect, unit=None, **wish):  # noqa: F811
    unit = unit or Full(kind=303)
    board = connect(unit, settings(**{"stimulate": True, **wish}))
    board.open()
    return unit, board


def test_trains_are_given_as_planned(connect):  # noqa: F811
    unit, board = ready(connect)
    programs = [program(), program(electrode="H1-33", back="H1-64", first="positive", gap=0, current_ua=50.0, runs=3, length=1150, starts=(100,))]
    board.load(programs)
    assert unit.step == 0.5 and [p[19] for p in unit.patterns.values()] == [200, 100] and not unit.enabled
    assert (unit.patterns[2][17], unit.patterns[2][18]) == (63, 32) and unit.patterns[1][17] == unit.patterns[1][18] == 1
    runner = Runner(programs, 0, lambda site, on: board.switch(site, on) or pos)
    board.start()
    pos, rows = 0, []
    while pos < 6000:
        runner.begin(pos)
        x = board.read()
        on = board.current[:, None] >> np.arange(2) & 1
        assert not board.weak.any()
        rows += runner.feed(on.astype(bool), np.zeros_like(on), pos)
        pos += len(x)
    assert runner.done and [r[0] for r in rows].count(0) == 10 and [r[0] for r in rows].count(1) == 15
    board.stop()
    assert not unit.enabled and not unit.trains and unit.commands[-1] == sg.STOP


def test_no_current_after_a_halt_and_again_after_it(connect):  # noqa: F811
    unit, board = ready(connect)
    board.load([program(pulses=60000)])
    board.start()
    board.switch(0, True)
    read(board, 500)
    assert unit.trains and unit.enabled
    board.halt()
    assert not unit.trains and not unit.enabled
    read(board, 500)
    assert not board.current.any()
    board.switch(0, True)
    read(board, 500)
    assert unit.trains


def test_what_another_program_has_left_never_runs(connect):  # noqa: F811
    unit = Full(kind=303)
    unit.patterns, unit.enabled = {200: (0x85, 200, 0x81)}, True
    unit, board = ready(connect, unit)
    assert not unit.enabled  # already when it is opened
    board.load([program()])
    assert list(unit.patterns) == [1]
    board.load([])
    assert not unit.enabled


@pytest.mark.parametrize("unit, wish, change, words", [
    (dict(kind=400), {}, {}, "cannot give current"),
    (dict(kind=303), {"stimulate": False}, {}, "not allowed"),
    (dict(kind=303), {}, {"first": "positive"}, "negative phase"),
    (dict(kind=303), {}, {"runs": 2, "length": 5000}, "equal pulses"),
    (dict(kind=303), {}, {"pulses": 60000, "runs": 2, "length": 60000 * 230}, "count so far"),
    (dict(kind=303), {}, {"electrode": "H1-65"}, "no electrode"),
    (dict(kind=303), {}, {"current_ua": 0.013}, "cannot be given together"),
])
def test_what_the_unit_cannot_give_is_refused(connect, unit, wish, change, words):  # noqa: F811
    unit, board = ready(connect, Full(**unit), **wish)
    with pytest.raises(RuntimeError, match=words):
        board.load([program(**change)])
    assert not unit.patterns and not unit.enabled


def test_a_headstage_that_only_records_gets_no_command_for_current(connect):  # noqa: F811
    unit, board = ready(connect, Full())
    board.load([])
    board.start()
    read(board, 100)
    board.close()
    assert not [c for c in unit.commands if 0x85 <= c <= 0x8D]


# ------------------------------------------------------------------ Neuropixels probes
def answer_of(serial, gains=(500, 250), sites=None):
    states = np.zeros(960, np.uint8)
    states[np.arange(384) if sites is None else sites] = 1
    ap, lfp = (unit_bytes.GAINS.index(g) for g in gains)
    return struct.pack("<BQBBB", 0xC8, serial, 0, 0, ap | lfp << 3) + np.packbits(states, bitorder="little").tobytes() + bytes(160)


class Probes(Full):
    """Channel c (from 0) of probe p has the number 1000 * p + c, in the LFP band the negative of this."""

    def packet(self):
        n, generation, count = self.n, 2 if self.kind == 4400 else 1, len(self.probes)
        whole = Unit.packet(self)
        words = np.empty(384 * count, "<i2")
        for p in range(count):
            for c in range(384):
                words[unit_bytes.probe_column(p, c, count, generation)] = 1000 * p + c
        begin, lfp = 2 + 32 * self.ecu, b""
        if generation == 1:
            part = n % 12
            lfp = struct.pack("<H", 1 << part) + (-words[part * 32 * count:(part + 1) * 32 * count]).tobytes()
        return whole[:begin] + bytes(self.sensors) + lfp + whole[begin + self.sensors:begin + self.sensors + 4] + words.tobytes()


def test_probes_1(connect):  # noqa: F811
    sites = np.arange(384) + 384 * (np.arange(384) < 100)
    unit = Probes(electrodes=768, kind=1800, probes=(answer_of(11, sites=sites), answer_of(12, (1000, 50))))
    names = ("P1-1", "P2-384", "P1-7lfp", "P2-384lfp")
    board = connect(unit, settings(*names))
    board.open()
    board.start()
    x = read(board, 300)
    assert (x[:, 0] == 0).all() and (x[:, 1] == 1383).all() and (x[12:, 2] == -6).all() and (x[12:, 3] == -1383).all()
    of = [board.per_bit(c) for c in board.cfg["channels"]]
    assert of == pytest.approx([1000 * 600 / 32767 / g for g in (500, 1000, 250, 50)])
    assert board.place(board.cfg["channels"][0]) == {"electrode": 384} and board.place(board.cfg["channels"][1]) == {"electrode": 383}
    assert board.about()["electrodes"] == {"P1": 384, "P2": 384} and any("serial number 12" in w for w in board.about()["headstages"])
    board.stop()
    with pytest.raises(RuntimeError, match="in Trodes"):
        board.impedances(1000)


@pytest.mark.parametrize("kind", [3800, 4000, 4310])
def test_the_chip_without_a_probe(connect, kind):  # noqa: F811
    """Pixie384 and Kodama. The numbers of Trodes are those that its function convertPinChannelToTrodesHWChannel gives."""
    board = connect(Probes(electrodes=384, kind=kind, probes=(answer_of(21),)), settings("P1-1", "P1-2", "P1-3", "P1-25", "P1-384", "P1-25lfp"))
    board.open()
    board.start()
    x = read(board, 100)
    assert (x[:, :5] == [0, 1, 2, 24, 383]).all() and (x[12:, 5] == -24).all()
    assert [board.place(c)["trodes_channel"] for c in board.cfg["channels"]] == [0, 1, 32, 2, 383, 2]
    assert not any("electrode" in board.place(c) for c in board.cfg["channels"]) and board.about()["electrodes"] == {"P1": 384}


def test_a_gap_between_the_types(connect):  # noqa: F811
    with pytest.raises(RuntimeError, match="does not know"):
        connect(Probes(electrodes=384, kind=4050, probes=(answer_of(21),)), settings("P1-1")).open()


def test_probes_2(connect):  # noqa: F811
    unit = Probes(electrodes=384, kind=4400, probes=(None,))
    board = connect(unit, settings("P1-1", "P1-384"))
    board.open()
    board.start()
    x = read(board, 50)
    assert (x[:, 0] == 0).all() and (x[:, 1] == 383).all() and board.place(board.cfg["channels"][0]) == {}
    with pytest.raises(RuntimeError, match="no LFP band"):
        connect(Probes(electrodes=384, kind=4400, probes=(None,)), settings("P1-1lfp")).open()


def test_a_headstage_without_a_probe(connect):  # noqa: F811
    with pytest.raises(RuntimeError, match="no Neuropixels probe"):
        connect(Probes(electrodes=384, kind=1800), settings("P1-1")).open()


# ------------------------------------------------------------------ USB
class Chip:
    """In place of Ftdi: the packets in one row, in pieces that end anywhere."""

    def __init__(self, unit, missing=()):
        self.unit, self.missing, self.row, self.closed = unit, set(missing), b"", False

    def write(self, data):
        self.unit.answers.clear()
        self.unit.command(data)
        self.row = b"" if data[0] != sg.STOP else self.row
        self.row += b"".join(a for a in self.unit.answers if a != b"\x06")

    def read(self, most):
        while self.unit.running and len(self.row) < min(most, 5000):
            n, packet = self.unit.n, self.unit.packet()
            self.row += packet[:70] if n in self.missing else packet
        out, self.row = self.row[:most][:4097], self.row[min(most, 4097):]
        return out

    def empty(self):
        self.row = b""

    def close(self):
        self.closed = True


@pytest.fixture
def usb(monkeypatch):
    def of(unit, *inputs, **more):
        chip = Chip(unit, **more)
        monkeypatch.setattr(spikegadgets_usb, "Ftdi", lambda: chip)
        monkeypatch.setattr(spikegadgets_usb, "NO_DATA_S", 0.2)
        return spikegadgets_usb.SpikeGadgetsUsb(settings(*inputs)), chip
    return of


@pytest.mark.parametrize("electrodes", [32, 256])
@pytest.mark.parametrize("ecu, sensors", [(False, 0), (True, 8)])
def test_the_same_over_usb(usb, electrodes, ecu, sensors):
    unit = Unit(electrodes, ecu, sensors)
    board, chip = usb(unit, *(f"H1-{k}" for k in range(1, electrodes + 1)))
    assert "77" in board.open()
    for _ in range(2):
        board.start()
        x = read(board, 1500)
        assert board.lost == 0 and (x[:, :-1] == 10 * (np.arange(electrodes) + 1) + np.arange(len(x))[:, None] % 7).all()
        board.stop()
    board.close()
    assert chip.closed and not unit.running


def test_bytes_that_get_lost_at_usb_cost_only_their_samples(usb):
    unit = Unit()
    board, _ = usb(unit, "H1-1", "H1-64", missing=(500, 777, 778))
    board.open()
    board.start()
    x = read(board, 2000)
    want = np.arange(len(x))
    assert 3 <= board.lost <= 6
    wrong = np.flatnonzero(x[:, 1] != 640 + want % 7)
    assert set(wrong) <= {499, 500, 501, 776, 777, 778, 779} and (x[:, 1] - x[:, 0] == 630).all()


def test_the_usb_cable_is_pulled_out(usb):
    unit = Unit()
    board, _ = usb(unit, "H1-1")
    board.open()
    board.start()
    read(board, 100)
    unit.running = False
    with pytest.raises(RuntimeError, match="No data come"):
        for _ in range(1000):
            read(board, 100)


def test_no_current_over_usb(usb):
    board, _ = usb(Full(kind=303), "H1-2")
    board.open()
    with pytest.raises(RuntimeError, match="only over Ethernet"):
        board.load([program()])


def test_without_the_usb_driver(monkeypatch):
    def none(_):
        raise OSError
    monkeypatch.setattr(spikegadgets_usb, "ctypes", types.SimpleNamespace(CDLL=none, WinDLL=none))
    with pytest.raises(RuntimeError, match="is not installed"):
        spikegadgets_usb.Ftdi()


def test_current_is_off_unless_somebody_allows_it():
    cfg = copy.deepcopy(ELECTRODES)
    assert cfg["spikegadgets"]["stimulate"] is False
    cfg["spikegadgets"]["stimulate"] = "yes"
    with pytest.raises(ValueError, match="allowed or not"):
        check(cfg)


def test_simulated_with_the_same_inputs():
    from pyris.drivers.electrodes.simulated import SimulatedElectrodes
    cfg = settings("H1-1", "DIN9", "ACCZ", "GYROX", "MAGY")
    for c in cfg["channels"]:
        c["units"] = UNITS[sg.input_of(c)[0]]
    board = SimulatedElectrodes(cfg)
    board.start()
    x = read(board, 15000)
    assert set(x[:, 1]) == {0, 1}
    assert 0.7 < (x[:, 2] * board.per_bit(cfg["channels"][2])).mean() < 1.3
    assert np.abs(x[:, 3] * board.per_bit(cfg["channels"][3])).max() < 91
