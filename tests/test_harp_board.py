"""The Harp Behavior board: the packages of the Harp developers, with an imitated board in place of the serial port. No real one was tried."""

import queue
import struct
import time

import pytest

pytest.importorskip("harp.device.behavior")
from harp.device import behavior, client  # noqa: E402
from harp.protocol import HarpMessage, MessageType, PayloadType  # noqa: E402
from test_stim import until  # noqa: E402

from pyris import drivers  # noqa: E402
from pyris.drivers import harp_behavior  # noqa: E402
from pyris.engine.licks.valves import line_problem, split_line  # noqa: E402

SUPPLY0 = 0x8


class Firmware:
    """Answers like the board: what was written is said back, and an output with its pulse switched on goes low by itself."""

    def __init__(self, who=1216):
        self.out: queue.Queue = queue.Queue()
        self.regs = {0: who, 6: 3, 7: 4, 10: 0, 32: 0, 45: 56, 77: 31}
        self.writes, self.high = [], {}  # (address, value); bit -> when it goes low, None: never
        self.gone, self.ignores = False, ()
        self.framer = client._framer.HarpFramer()

    def open(self):
        pass

    def close(self):
        pass

    def read(self):
        if self.gone:
            raise client.TransportError("unplugged")
        try:
            return self.out.get(timeout=0.02)
        except queue.Empty:
            return b""

    def write(self, raw):
        self.framer.feed(raw)
        for m in self.framer.frames():
            kind = m.payload_type
            if m.message_type == MessageType.Write:
                value = int.from_bytes(bytes(m.payload_bytes), "little")
                self.writes.append((m.address, value))
                if m.address not in self.ignores:
                    self.regs[m.address] = value
                self._act(m.address, value)
            size = kind.dtype.itemsize if hasattr(kind, "dtype") else {PayloadType.U8: 1, PayloadType.U16: 2, PayloadType.S16: 2, PayloadType.U32: 4}[kind]
            self.answer(m.message_type, m.address, kind, self.regs.get(m.address, 0).to_bytes(size, "little"))

    def answer(self, message, address, kind, raw, at=None):
        self.out.put(bytes(HarpMessage(message, address, kind, raw, timestamp=time.monotonic() if at is None else at)._bytes))

    def _act(self, address, value):
        bits = [1 << k for k in range(14) if value >> k & 1]
        if address == 34:
            for b in bits:
                register = {0x1: 46, 0x2: 47, 0x4: 48, 0x8: 49, 0x10: 50, 0x20: 51, 0x400: 56, 0x800: 57, 0x1000: 58, 0x2000: 59}[b]
                self.high[b] = time.monotonic() + self.regs[register] / 1000 if self.regs[45] & b else None
        elif address == 35:
            for b in bits:
                self.high.pop(b, None)

    def is_high(self, bit):
        return bit in self.high and (self.high[bit] is None or time.monotonic() < self.high[bit])

    def event(self, address, kind, raw, at):
        self.answer(MessageType.Event, address, kind, raw, at)


@pytest.fixture
def board(monkeypatch):
    made = []

    def transport(port):
        made.append(Firmware())
        return made[-1]
    monkeypatch.setattr(harp_behavior, "_transport", transport)
    yield made
    assert not harp_behavior._boards  # every connection was given back


def config(**harp):
    return {"harp": {"port": "COM5", "analog": False, "encoder": "off", **harp}, "hardware": {"valves": "harp-behavior-valves", "behaviour_board": "harp-behavior-inputs"}}


def valves():
    return drivers.connect(config(), "valves")[0]


def test_a_valve_opens_as_a_pulse_of_the_board(board):
    v = valves()
    fw, = board
    v.use(["Harp/SupplyPort0", "Harp/DO1"])
    assert fw.regs[45] == 56 | 0x800 and not fw.high  # the others keep their function
    assert v.give("Harp/SupplyPort0", 40)
    assert fw.regs[49] == 40 and fw.is_high(SUPPLY0)
    t = time.perf_counter()
    assert v.give("Harp/SupplyPort0", 10) and time.perf_counter() - t > 0.03  # after the one before
    until(lambda: not fw.is_high(SUPPLY0))
    v.give("Harp/SupplyPort0", 5000)
    v.stop()
    assert not fw.is_high(SUPPLY0) and not v.give("Harp/SupplyPort0", 10)
    v.close()


def test_nothing_opens_without_the_word_of_the_board(board):
    v = valves()
    fw, = board
    v.use(["Harp/SupplyPort0"])
    fw.ignores = (49,)
    with pytest.raises(RuntimeError, match="Nothing was opened"):
        v.give("Harp/SupplyPort0", 40)
    fw.ignores = (45,)
    fw.regs[45] = 0
    with pytest.raises(RuntimeError, match="Nothing is opened"):
        v.use(["Harp/SupplyPort0"])
    assert not fw.high and not [w for w in fw.writes if w[0] == 34]
    v.close()


def test_lines_and_times_that_the_board_cannot_do():
    assert split_line("Harp/SupplyPort2") == ("Harp", "SupplyPort2") and split_line("Dev1/ctr0") == ("Dev1", "ctr0")
    for bad in ("Harp/SupplyPort3", "Harp/ctr8", "Harp/Led0", "harp/DO1", "Dev1/SupplyPort0"):
        with pytest.raises(ValueError):
            split_line(bad)
    chosen = "harp-behavior-valves"
    assert line_problem("Harp/DO0", 20.0, chosen) == "" and "whole ms" in line_problem("Harp/DO0", 2.5, chosen) and "whole ms" in line_problem("Harp/DO0", 70000, chosen)
    assert "not an output" in line_problem("Dev1/ctr0", 20, chosen) and "not an output" in line_problem("Harp/DO0", 20, "ni-valves")
    for bad in (0, 0.5, 2.5, 65536):
        with pytest.raises(ValueError):
            harp_behavior.whole_ms(bad)


def test_another_harp_device_is_refused(monkeypatch):
    monkeypatch.setattr(harp_behavior, "_transport", lambda port: Firmware(who=1152))
    with pytest.raises(RuntimeError, match="WhoAmI"):
        valves()
    with pytest.raises(RuntimeError, match="not entered"):
        drivers.connect(config(port=""), "valves")
    assert not harp_behavior._boards


def inputs(came, said=None, **harp):
    b, _, _ = drivers.connect(config(**harp), "behaviour_board", said=lambda words, level="INFO": said.append(words) if said is not None else None, came=came.append)
    b.start()
    return b


def test_pokes_and_the_encoder_come_with_the_time_of_the_board(board):
    came = []
    b = inputs(came, analog=True, encoder="position")
    fw, = board
    assert [s.name for s in b.signals()] == ["Port 0", "Port 1", "Port 2", "DI3", "Analog input 0", "Analog input 1", "Encoder"]
    until(lambda: len(came) == 4)  # how they are now
    assert fw.regs[77] == 0b101 and fw.regs[82] == 4 and fw.regs[83] == 0
    now = time.monotonic() - 0.5  # not the quickest one: the clock is known by then
    fw.event(32, PayloadType.U8, b"\x02", now)
    fw.event(44, PayloadType.S16, struct.pack("<3h", 100, -5, 200), now + 0.001)
    until(lambda: len(came) == 8)
    assert [(c.name, c.value) for c in came[4:]] == [("Port 1", 5.0), ("Analog input 0", 100.0), ("Analog input 1", 200.0), ("Encoder", -5.0)]
    assert float(came[4].cells[0]) == pytest.approx(now, abs=1e-3) and came[5].true_at - came[4].true_at == pytest.approx(0.001, abs=1e-4)
    b.close()


def test_one_connection_for_valves_and_inputs_and_a_cable_that_is_pulled(board, monkeypatch):
    monkeypatch.setattr(harp_behavior, "LOOK_S", 0.05)
    monkeypatch.setattr("pyris.drivers.behaviour_board.harp.AGAIN_S", 0.05)
    came, said = [], []
    v, b = valves(), inputs(came, said)
    assert len(board) == 1 and board[0].regs[77] == 1  # no values that nobody wants
    v.use(["Harp/SupplyPort0"])
    board[0].gone = True
    until(lambda: any("again" in s for s in said) and len(board) >= 2 and b.connected)
    with pytest.raises(RuntimeError, match="does not answer"):
        v.give("Harp/SupplyPort0", 10)
    v.use(["Harp/SupplyPort0"])  # on the new connection
    assert v.give("Harp/SupplyPort0", 10) and board[-1].writes[-1] == (34, SUPPLY0)
    v.close()
    b.close()


def test_the_board_knows_the_same_outputs_as_the_package():
    for bit, register in harp_behavior.OUTPUTS.values():
        assert bit in behavior.DigitalOutputs.__members__ and hasattr(behavior, register)
