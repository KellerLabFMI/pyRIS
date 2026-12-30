"""An Arduino, Teensy, Pico or ESP32 with the firmware of pyRIS: the firmware itself (firmware/pyris_io/core.cpp) runs here on the computer, with the driver at its serial port. The parts of
it that belong to one chip are not in it. No real board was tried."""

import ctypes
import itertools
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("harp.device.client")
from harp.device import client  # noqa: E402
from test_stim import until  # noqa: E402

from pyris import drivers  # noqa: E402
from pyris.drivers import microcontroller  # noqa: E402
from pyris.engine.licks import mcu  # noqa: E402
from pyris.engine.licks.valves import line_problem, shares_clock, split_line  # noqa: E402

FOLDER = Path(__file__).parent / "firmware"
_number = itertools.count()


class Edge(ctypes.Structure):
    _fields_ = [("at", ctypes.c_uint32), ("pin", ctypes.c_int32), ("high", ctypes.c_int32)]


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        assert not os.environ.get("CI"), "the tests before a merge need a C++ compiler"
        pytest.skip("there is no C++ compiler on this computer")
    file = tmp_path_factory.mktemp("firmware") / "pyris_io.dll"
    more = ["-static"] if os.name == "nt" else ["-fPIC"]
    subprocess.run([compiler, "-std=c++11", "-O1", "-shared", *more, str(FOLDER / "hal_host.cpp"), str(FOLDER.parents[1] / "firmware/pyris_io/core.cpp"), "-o", str(file)],
                   check=True, capture_output=True, timeout=120)
    return file


class Chip:
    """A fresh copy of the firmware, and in place of the serial port of harp-serial. Its time goes on with that of the computer while the port is open."""

    def __init__(self, built, folder):
        copy = folder / f"chip{next(_number)}.dll"
        shutil.copy(built, copy)  # its variables are its own
        self.lib = ctypes.CDLL(str(copy))
        self.lock, self.over, self.gone, self.frozen = threading.Lock(), threading.Event(), False, False
        self.edges = []
        self.lib.host_begin(ctypes.c_uint32(4_294_000_000))  # its 32 bits of time go round within a second

    def open(self):
        self.last = time.perf_counter()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.over.wait(0.0005):
            with self.lock:
                self._until_now()

    def _until_now(self):
        """The thread above can be late by 16 ms on Windows. A chip that gets a word meanwhile would think that a pulse is not over yet."""
        now = time.perf_counter()
        self.lib.host_run(int((now - self.last) * 1e6), 50)
        self._note()
        self.last = now

    def _note(self):
        got = (Edge * 1000)()
        self.edges += [(e.at, e.pin, e.high) for e in got[:self.lib.host_edges(got, 1000)]]

    def close(self):
        self.over.set()

    def read(self):
        time.sleep(0.001)
        if self.gone:
            raise client.TransportError("unplugged")
        raw = (ctypes.c_uint8 * 4096)()
        with self.lock:
            return bytes(raw[:self.lib.host_take(raw, 4096)])

    def write(self, raw):
        if self.gone:
            raise client.TransportError("unplugged")
        with self.lock:
            self._until_now()
            self.lib.host_feed(bytes(raw), len(raw))

    def do(self, name, *values):
        with self.lock:
            return getattr(self.lib, f"host_{name}")(*values)

    def widths(self, pin):
        """Of all pulses that are over, in µs."""
        with self.lock:
            e = [(at, high) for at, p, high in self.edges if p == pin]
        return [(b[0] - a[0]) % 2 ** 32 for a, b in zip(e, e[1:]) if a[1]]


@pytest.fixture
def chips(built, tmp_path, monkeypatch):
    made = []

    def transport(port):
        made.append(Chip(built, tmp_path))
        return made[-1]
    monkeypatch.setattr(microcontroller, "_transport", transport)
    yield made
    left = dict(microcontroller._boards)
    microcontroller._boards.clear()
    for c in made:
        c.over.set()
    assert not left  # every connection was given back


def config(lines=(("water_a", "MCU/pin5"), ("puff", "MCU/pin6")), longest_ms=1000.0, **s):
    return {"microcontroller": {**mcu.SETTINGS, "port": "COM5", **s}, "own_events": {}, "hardware": {"valves": "microcontroller-outputs", "behaviour_board": "microcontroller-inputs"},
            "valves": {key: {"line": line, "longest_ms": longest_ms} for key, line in lines}}


def valves(**s):
    v = drivers.connect(config(**s), "valves")[0]
    v.use([o["line"] for o in v.cfg["valves"].values()])
    return v


def test_a_valve_opens_for_the_time_that_the_board_keeps(chips):
    v = valves()
    chip, = chips
    assert chip.do("mode", 5) == chip.do("mode", 6) == 1 and chip.do("mode", 7) == 0
    assert v.give("MCU/pin5", 20) and v.give("MCU/pin6", 0.5) and v.give("MCU/pin5", 7.25)  # the last one waits for the first
    until(lambda: len(chip.widths(5)) == 2 and len(chip.widths(6)) == 1)
    assert chip.widths(5) == pytest.approx([20_000, 7250], abs=60) and chip.widths(6) == pytest.approx([500], abs=60)
    v.close()
    assert chip.do("mode", 5) == 0


def test_stop_in_the_middle_of_an_opening_and_the_limits_that_the_board_holds(chips):
    v = valves(longest_ms=500.0, pause_ms=50.0)
    chip, = chips
    assert v.give("MCU/pin5", 400)
    until(lambda: chip.do("high", 5))
    v.stop()
    assert not chip.do("high", 5) and v.give("MCU/pin5", 10) is False
    v.use(["MCU/pin5"])
    with pytest.raises(RuntimeError, match="refused"):
        v.give("MCU/pin5", 501)  # longer than the user allows for this line
    assert not chip.do("high", 5)
    t = time.perf_counter()
    assert v.give("MCU/pin5", 10) and v.give("MCU/pin5", 10) and time.perf_counter() - t > 0.055
    with pytest.raises(RuntimeError, match="not one of the lines"):
        v.give("MCU/pin6", 10)
    v.close()


def test_all_outputs_go_low_when_pyris_is_silent(chips, monkeypatch):
    v = valves(silence_s=0.5, longest_ms=60_000.0)
    chip, = chips
    v.give("MCU/pin5", 50_000)
    until(lambda: chip.do("high", 5))
    v._board._over.set()  # the thread that says that pyRIS is there
    until(lambda: not chip.do("high", 5), 3)
    assert 400_000 < chip.widths(5)[0] < 1_000_000
    with pytest.raises(RuntimeError, match="refused|not answer|opened"):
        v.give("MCU/pin6", 10)
    assert not chip.do("high", 6)
    v._until.clear()
    v.close()


def test_what_the_board_did_by_itself_is_told_and_use_sets_it_up_again(chips):
    v = valves()
    chip, = chips
    v.give("MCU/pin5", 900)
    chip.do("linked", 0)  # the program that had the port is gone
    until(lambda: not chip.do("high", 5))
    chip.do("linked", 1)
    until(lambda: v._board.problem, 3)
    assert "port was closed" in v._board.problem
    with pytest.raises(RuntimeError, match="port was closed"):
        v.give("MCU/pin6", 10)
    v.stop()
    v.use(["MCU/pin5"])
    assert len(chips) == 2 and v.give("MCU/pin5", 5)
    v.close()


def test_an_opening_ends_although_the_timer_of_the_chip_fails(chips):
    v = valves()
    chip, = chips
    chip.do("timer_dead", 1)
    v.give("MCU/pin5", 30)
    until(lambda: chip.widths(5))
    assert chip.widths(5)[0] < 55_000  # its loop looks as well, 20 ms later
    until(lambda: v._board.problem, 3)  # and nothing is opened with such a chip
    v.close()


def test_a_pattern_is_there_while_the_output_is_given(chips):
    v = valves(patterns="6: 1000 Hz 25 %")
    chip, = chips
    v.give("MCU/pin6", 50)
    until(lambda: v._over("MCU/pin6"))
    time.sleep(0.05)
    w = chip.widths(6)
    assert 49 <= len(w) <= 51 and sorted(w)[len(w) // 2] == pytest.approx(250, abs=55) and not chip.do("high", 6)
    v.close()


@pytest.mark.parametrize("line, words", [("MCU/pin13", "pin13|Pin 13"), ("MCU/pin40", "cannot be an output"), ("Dev1/ctr0", "form MCU/pin5")])
def test_a_pin_that_cannot_be_an_output_is_refused(chips, line, words):
    v = drivers.connect(config(lines=(("water_a", line),)), "valves")[0]
    with pytest.raises(ValueError, match=words):
        v.use([line])
    v.close()


def test_the_wrong_firmware_is_refused(chips, monkeypatch):
    monkeypatch.setattr(microcontroller, "INTERFACE", 2)
    with pytest.raises(RuntimeError, match="does not fit this version"):
        drivers.connect(config(), "valves")


def test_inputs_analog_encoder_and_cameras_become_traces(chips):
    came = []
    cfg = config(inputs="Lick = 7; Beam = 8 pullup", quiet_ms=0, analog=2, analog_hz=100, encoder="10, 11", encoder_hz=100, camera0="recording", camera0_pin=12, camera0_hz=100.0, camera0_us=2000)
    v = drivers.connect(cfg, "valves")[0]  # both have one port
    b, words, _ = drivers.connect(cfg, "behaviour_board", came=came.append)
    chip, = chips
    b.start()
    assert "firmware 0.1" in words and [s.name for s in b.signals()] == ["Lick", "Beam", "Analog 0", "Analog 1", "Encoder", "Camera 0"]
    assert chip.do("mode", 7) == 2 and chip.do("mode", 8) == 3

    def values(name):
        return [c.value for c in list(came) if c.name == name]
    until(lambda: values("Lick") == [0.0] and values("Analog 1") and values("Encoder"))
    assert values("Analog 1")[0] == 2000 and values("Encoder")[-1] == 0 and not values("Camera 0")
    chip.do("outside", 7, 1)
    until(lambda: values("Lick") == [0.0, 5.0])
    for pin, high in ((10, 1), (11, 1), (10, 0), (11, 0)):  # one whole turn of the two signals
        chip.do("outside", pin, high)
    until(lambda: abs(values("Encoder")[-1]) == 4)
    b.recording(True)
    until(lambda: len(values("Camera 0")) >= 10)
    b.recording(False)
    until(lambda: not b._running)
    time.sleep(0.05)
    n = len(values("Camera 0"))
    time.sleep(0.05)
    assert len(values("Camera 0")) == n and values("Camera 0") == [float(k) for k in range(1, n + 1)]
    at = [float(c.cells[0]) for c in came if c.name == "Camera 0"]
    assert [b - a for a, b in zip(at, at[1:])] == pytest.approx([0.01] * (n - 1), abs=0.0002)
    assert set(chip.widths(12)) <= set(range(1900, 2101)) and b.state()[0] == "ok"
    b.close()
    v.close()


def test_the_last_trigger_of_a_camera_is_as_long_as_the_others(chips):
    """Stop in the middle of a pulse: it is counted, so the camera has to see it."""
    b = drivers.connect(config(camera0="recording", camera0_pin=12, camera0_hz=20.0, camera0_us=30000), "behaviour_board")[0]
    chip, = chips
    b.start()
    for n in (1, 2):  # and the board starts again after that
        b.recording(True)
        until(lambda: chip.edges and chip.edges[-1][1:] == (12, True))
        b.recording(False)
        until(lambda: len(chip.widths(12)) >= n and not chip.edges[-1][2])
        time.sleep(0.08)
    assert all(29900 <= w <= 31000 for w in chip.widths(12)), chip.widths(12)
    b.close()


def test_an_unplugged_board_is_told_and_tried_again(chips, monkeypatch):
    from pyris.drivers.behaviour_board import microcontroller as board
    monkeypatch.setattr(board, "AGAIN_S", 0.1)
    said = []
    b = drivers.connect(config(inputs="Lick = 7"), "behaviour_board", said=lambda words, level="INFO": said.append((level, words)))[0]
    b.start()
    chips[0].gone = True
    until(lambda: any("connected again" in w for _, w in said), 8)
    assert said[0][0] == "ERROR" and "cannot be used any more" in said[0][1] and len(chips) == 2 and b.connected
    b.close()


def test_settings_and_lines():
    assert mcu.problems(mcu.SETTINGS) == []
    assert mcu.patterns("5: 1000 Hz 50 %; pin6 = 20 Hz, 5 ms") == {5: (1000, 500), 6: (50_000, 5000)}
    assert mcu.inputs("Lick = 7; Beam: pin 8 pull-up") == {"Lick": (7, False), "Beam": (8, True)}
    for wrong, words in (({"patterns": "5: fast"}, "enter the pin"), ({"patterns": "5: 10 Hz 100 %"}, "never go low"), ({"inputs": "7"}, "enter a name"), ({"inputs": "A = 7; B = 7"}, "two uses"),
                         ({"encoder": "2"}, "two pins"), ({"silence_s": 0.1}, "0.5 to 60 s"), ({"camera0": "always", "camera0_hz": 100.0, "camera0_us": 20_000}, "does not fit"),
                         ({"inputs": "Encoder = 4"}, "is taken")):
        assert any(words in p for p in mcu.problems({**mcu.SETTINGS, **wrong})), wrong
    s = {**mcu.SETTINGS, "inputs": "Lick = 5"}
    assert split_line("MCU/pin5") == ("MCU", "pin5") and not shares_clock("MCU/pin5", "MCU/pin6") and shares_clock("Bpod/Valve1", "bpod/valve2")
    assert "input Lick" in line_problem("MCU/pin5", 10, "microcontroller-outputs", None, s)
    assert line_problem("MCU/pin6", 10, "microcontroller-outputs", None, s) == "" == line_problem("MCU/pin6", 10, "simulated", None, s)
    assert "not an output of the board" in line_problem("MCU/pin6", 10, "ni") and "not an output of the board" in line_problem("Dev1/ctr0", 10, "microcontroller-outputs")
    assert "whole µs" in line_problem("MCU/pin6", 0.0001, "microcontroller-outputs", None, s) and "at most" in line_problem("MCU/pin6", 700_000, "microcontroller-outputs", None, s)


def test_the_simulated_board_has_the_signals_of_the_microcontroller():
    came = []
    b = drivers.connect({**config(inputs="Lick = 7", analog=1, encoder="2, 3", camera1="always", camera1_pin=9), "_simulate": True}, "behaviour_board", came=came.append)[0]
    assert b.simulated and [s.name for s in b.signals()] == ["Lick", "Analog 0", "Encoder", "Camera 1"]
    b.start()
    until(lambda: {"Lick", "Analog 0", "Encoder", "Camera 1"} <= {c.name for c in list(came)})
    b.close()
