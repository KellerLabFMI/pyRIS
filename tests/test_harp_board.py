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
from pyris.engine.licks import harpboard  # noqa: E402
from pyris.engine.licks.valves import line_problem, split_line  # noqa: E402

SUPPLY0 = 0x8


class Firmware:
    """Answers like the board: what was written is said back, and an output with its pulse switched on goes low by itself."""

    def __init__(self, who=1216):
        self.out: queue.Queue = queue.Queue()
        self.regs = {0: who, 6: 3, 7: 4, 10: 0, 32: 0, 45: 56, 77: 31}
        self.running = {"camera": 0, "servo": 0, "pwm": 0}
        self.camera_ends = 0.0  # so long the last pulse of a camera still lasts
        self._ends, self._ending = 0.0, 0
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
            if m.address == 78 and m.message_type == MessageType.Read:
                self.regs[78] = self.running["camera"] | self._ending * (time.monotonic() < self._ends)
            size = kind.dtype.itemsize if hasattr(kind, "dtype") else {PayloadType.U8: 1, PayloadType.U16: 2, PayloadType.S16: 2, PayloadType.U32: 4}[kind]
            self.answer(m.message_type, m.address, kind, self.regs.get(m.address, 0).to_bytes(len(m.payload_bytes) if m.address in (71, 72) else size, "little"))

    def answer(self, message, address, kind, raw, at=None):
        self.out.put(bytes(HarpMessage(message, address, kind, raw, timestamp=time.monotonic() if at is None else at)._bytes))

    def _act(self, address, value):
        bits = [1 << k for k in range(14) if value >> k & 1]
        if address == 34:
            for b in bits:
                self._pulse(b)
        elif address == 35:
            for b in bits:
                self.high.pop(b, None)
        elif address == 68:  # a tone: the pulse of its output ends it
            self.running["pwm"] |= value
            for b in bits:
                self._pulse(b << 10)
        elif address == 69:
            self.running["pwm"] &= ~value
            for b in bits:
                self.high.pop(b << 10, None)
        elif address == 78:  # not before the last pulse has ended
            self.running["camera"] |= value & ~(self._ending * (time.monotonic() < self._ends))
        elif address == 79:
            if self.running["camera"] & value:
                self._ends, self._ending = time.monotonic() + self.camera_ends, self.running["camera"] & value
            self.running["camera"] &= ~value
        elif address == 80:
            self.running["servo"] |= value
        elif address == 81:
            self.running["servo"] &= ~value

    def _pulse(self, b):
        register = {0x1: 46, 0x2: 47, 0x4: 48, 0x8: 49, 0x10: 50, 0x20: 51, 0x40: 52, 0x80: 53, 0x100: 54, 0x200: 55, 0x400: 56, 0x800: 57, 0x1000: 58, 0x2000: 59}[b]
        self.high[b] = time.monotonic() + self.regs[register] / 1000 if self.regs[45] & b else None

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
    return {"harp": {**harpboard.SETTINGS, "port": "COM5", **harp}, "hardware": {"valves": "harp-behavior-outputs", "behaviour_board": "harp-behavior-inputs"}}


def valves(**harp):
    return drivers.connect(config(**harp), "valves")[0]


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
    for bad in ("Harp/SupplyPort3", "Harp/ctr8", "Harp/LED2", "Harp/Servo0", "harp/DO1", "Dev1/SupplyPort0"):
        with pytest.raises(ValueError):
            split_line(bad)
    chosen = "harp-behavior-outputs"
    assert line_problem("Harp/DO0", 20.0, chosen) == "" and "whole ms" in line_problem("Harp/DO0", 2.5, chosen) and "whole ms" in line_problem("Harp/DO0", 70000, chosen)
    assert "not an output" in line_problem("Dev1/ctr0", 20, chosen) and "not an output" in line_problem("Harp/DO0", 20, "ni-digital-outputs")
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
    assert v.give("Harp/SupplyPort0", 10) and (34, SUPPLY0) in board[-1].writes
    v.close()
    b.close()


def test_the_board_knows_the_same_outputs_as_the_package():
    for bit, register in harp_behavior.OUTPUTS.values():
        assert bit in behavior.DigitalOutputs.__members__ and hasattr(behavior, register)


def last(fw, address):
    return [v for a, v in fw.writes if a == address]


def test_a_light_and_a_tone_are_pulses_of_the_board_too(board):
    v = valves(led0_ma=40, led0_most_ma=50, rgb1="1, 2, 3", pwm1_hz=4000, pwm1_duty=20)
    fw, = board
    v.use(["Harp/LED0", "Harp/RGB1", "Harp/PWM1"])
    assert last(fw, 73) == [2, 40] and last(fw, 75) == [50]  # the current is never above the highest one, and never above what was entered
    assert last(fw, 72) == [int.from_bytes(bytes((2, 1, 3)), "little")]  # green, red, blue
    assert last(fw, 61) == [4000] and last(fw, 65) == [20] and fw.regs[45] == 56 | 0x40 | 0x200 | 0x800
    for line in ("Harp/LED0", "Harp/RGB1", "Harp/PWM1"):
        v.give(line, 1500)  # long enough for a slow computer to see all three
    assert fw.is_high(0x40) and fw.is_high(0x200) and fw.is_high(0x800) and last(fw, 68) == [2] and not any(w & 0x800 for w in last(fw, 34))
    until(lambda: not any(map(fw.is_high, (0x40, 0x200, 0x800))))
    v.give("Harp/PWM1", 5000)
    v.stop()
    assert not fw.is_high(0x800) and not fw.running["pwm"]
    v.close()


def test_a_servo_goes_there_and_back(board):
    v = valves(servo2_rest_us=1200, servo2_out_us=1800)
    fw, = board
    v.use(["Harp/Servo2"])
    assert fw.regs[101] == 1200 and fw.regs[100] == 20000 and fw.running["servo"] == 4 and not last(fw, 34)
    t = time.perf_counter()
    v.give("Harp/Servo2", 1000)
    assert fw.regs[101] == 1800
    v.give("Harp/Servo2", 5000)  # only after it is back
    assert time.perf_counter() - t > 0.95 and last(fw, 101)[-3:] == [1800, 1200, 1800]
    v.stop()
    assert fw.regs[101] == 1200
    v.use(["Harp/Servo2"])
    v.give("Harp/Servo2", 5000)
    t = time.perf_counter()
    v.close()  # back first, and only then without pulses
    assert fw.regs[101] == 1200 and not fw.running["servo"] and time.perf_counter() - t > 0.4


def test_a_servo_that_does_not_come_back_is_told(board):
    v = valves(servo3_out_us=1600)
    fw, = board
    v.use(["Harp/Servo3"])
    v.give("Harp/Servo3", 30)
    fw.ignores = (103,)
    until(lambda: v._stuck)
    with pytest.raises(RuntimeError, match="not gone back to rest"):
        v.give("Harp/Servo3", 30)
    fw.ignores = ()
    v.close()


@pytest.mark.parametrize("line, settings, words", [
    ("Harp/LED0", {"led0_ma": 40}, "more than the 30 mA"),
    ("Harp/LED1", {"led1_ma": 120, "led1_most_ma": 120}, "from 2 to 100 mA"),
    ("Harp/Servo2", {"servo2_out_us": 2100}, "not between the 1,000 and 2,000"),
    ("Harp/Servo2", {"servo2_out_us": 1501}, "steps of 2"),
    ("Harp/Servo3", {"servo_period_us": 1900}, "above their longest pulse"),
    ("Harp/PWM0", {"pwm0_hz": 20000}, "from 1 to 10,000 Hz"),
    ("Harp/PWM3", {"pwm3_duty": 100}, "from 1 to 99 %"),
    ("Harp/RGB0", {"rgb0": "0, 300, 0"}, "from 0 to 255"),
    ("Harp/RGB0", {"rgb0": "green"}, "from 0 to 255"),
    ("Harp/PWM1", {"camera1": "always"}, "the triggers of camera 1"),
    ("Harp/Servo2", {"copy_ir0": "DO2"}, "the copy of the beam of port 0")])
def test_what_the_board_or_the_device_at_it_cannot_take_is_refused(board, line, settings, words):
    h = {**harpboard.SETTINGS, **settings}
    assert words in line_problem(line, 20.0, "harp-behavior-outputs", h) and not line_problem(line, 20.0, "harp-behavior-outputs", harpboard.SETTINGS)
    v = valves(**settings)
    before = len(board[0].writes)
    with pytest.raises(ValueError, match=words):
        v.use([line])
    assert not [w for w in board[0].writes[before:] if w[0] not in (35, 69)]  # nothing but low
    v.close()


def test_two_lines_that_are_one_output():
    assert harpboard.bare("Harp/PWM2") == harpboard.bare("harp/Servo2") == harpboard.bare("/Harp/DO2 ") != harpboard.bare("Harp/DO3")
    assert harpboard.bare("Dev1/ctr0") == "dev1/ctr0" and harpboard.bare("Harp/LED0") == "harp/led0"
    two = harpboard.problems({**harpboard.SETTINGS, "camera0": "always", "copy_valve1": "DO0"})
    assert two == ["DO0 has two uses: the triggers of camera 0 and the copy of the valve of port 1."] and not harpboard.problems(harpboard.SETTINGS)


def test_camera_triggers_in_a_recording_with_their_times(board):
    came = []
    b = inputs(came, camera0="recording", camera0_hz=100, camera1="always", dio=True, copy_ir0="DO2", copy_valve1="DIO1", timestamp=True, poke_ms=5)
    fw, = board
    until(lambda: fw.running["camera"] == 2 and len(came) == 7)
    assert fw.regs[77] == 0b11011 and fw.regs[122] == 5 and fw.regs[111] == 6 and fw.regs[118] == 2 and fw.regs[110] == 4
    b.recording(True)
    until(lambda: fw.running["camera"] == 3)
    assert fw.regs[93] == 100
    now = time.monotonic()
    fw.event(92, PayloadType.U8, b"\x01", now)
    fw.event(92, PayloadType.U8, b"\x01", now + 0.01)
    fw.event(43, PayloadType.U8, b"\x04", now + 0.02)
    until(lambda: len(came) == 10)
    assert [(c.name, c.value) for c in came[7:]] == [("Camera 0", 1.0), ("Camera 0", 2.0), ("DIO2", 5.0)] and came[8].cells[1:] == ("Camera 0", 2)
    assert float(came[8].cells[0]) == pytest.approx(now + 0.01, abs=1e-3)  # the board counts in 32 µs
    fw.camera_ends = 0.3
    b.recording(False)
    until(lambda: fw.running["camera"] == 2)
    b.recording(True)  # the next recording begins while the last pulse still lasts
    until(lambda: fw.running["camera"] == 3)
    b.close()
    assert not fw.running["camera"] and fw.regs[111] == fw.regs[118] == fw.regs[110] == 0  # it does nothing by itself any more


def test_the_simulated_board_gives_camera_triggers():
    came = []
    cfg = config(camera0="recording", camera0_hz=50)
    cfg["hardware"]["behaviour_board"] = "simulated"
    b, _, _ = drivers.connect(cfg, "behaviour_board", came=came.append)
    b.start()
    b.recording(True)
    until(lambda: sum(c.name == "Camera 0" for c in came) >= 10)
    b.close()
    got = [c for c in came if c.name == "Camera 0"]
    assert [c.value for c in got[:10]] == list(range(1, 11)) and got[9].true_at - got[0].true_at == pytest.approx(0.18, abs=1e-6)
