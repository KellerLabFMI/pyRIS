"""Steps of 10 us for the pulses of the auxiliary computer: made in pieces, given without a gap, and refused where a board cannot do it."""

import threading
import time
import types
import unittest.mock as mock

import numpy as np
import pytest
from PySide6 import QtWidgets

from pyris.engine.auxrec.pulse_out import PulseOut
from pyris.engine.config import load_config
from pyris.engine.sampling import InputLimits, what_to_know
from pyris.engine.stim.control import Play
from pyris.engine.stim.own import SHAPES, wave
from pyris.engine.stim.pattern import Timing
from pyris.engine.stim.precision import BoardLimits, in_words
from test_stim import rows, still, until, widefield  # noqa: F401
from test_rig_options import settle, start  # noqa: F401

SLOW = BoardLimits("NI PCI-6229 (Dev2)", 0.0, 833e3, 32, 4)  # no clock for its digital lines


def tms(line="Dev2/port0/line8", rate=1e5, **change):
    on, off = Timing(**{"pulse_ms": 0.01, "pulses_per_burst": 3, "intra_hz": 300.0, "train_on_s": 3.0, **change}).ticks(rate)
    return Play("tms", "trigger", line, on, off)


# ------------------------------------------------------------------ pulses in pieces
def test_pulses_of_10_us():
    p = tms()
    assert Timing(pulse_ms=0.01).problems(1e5) == [] and (p.off - p.on == 1).all()
    assert np.array_equal(p.on[:3], np.rint((1 + np.arange(3) / 300) * 1e5))


@pytest.mark.parametrize("ms, rate, possible", [(0.25, 1e4, "0.2 or 0.3 ms"), (0.015, 1e5, "0.01 or 0.02 ms"), (0.25, 3e4, "0.233333 or 0.266667 ms")])
def test_a_width_between_two_steps_is_refused_and_not_rounded(ms, rate, possible):
    assert possible in Timing(pulse_ms=ms).problems(rate)[0]
    assert not Timing(pulse_ms=0.2, pulses_per_burst=2, intra_hz=60).problems(rate)  # the times between pulses may be: each begins on the nearest step


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_a_part_of_a_wave(shape):
    whole = wave(shape, 2.0, 101)
    assert np.allclose(np.concatenate([wave(shape, 2.0, 101, i, min(i + 7, 101)) for i in range(0, 101, 7)]), whole)


def test_the_pieces_make_the_whole():
    touching = Play("x", "trigger", "Dev2/ao1", np.array([5, 10, 15, 40, 90]), np.array([10, 15, 20, 80, 95]), ((3, "sine", 2.0), (1, "ramp_up", 4.0), (1, "square", 1.0)))
    single = Play("x", "trigger", "Dev2/ao2", np.array([0, 30]), np.array([7, 31]), ((1, "square", -1.0), (1, "square", 5.0)))
    n = PulseOut.length([touching, single])
    for size in (1, 4, 13, n):
        parts = [(i, min(size, n - i)) for i in range(0, n, size)]
        high = np.concatenate([PulseOut.samples([touching, single], i, k) for i, k in parts], 1)
        assert np.array_equal(high, PulseOut.samples([touching, single]))
        for row, p in zip(high, (touching, single)):
            want = np.zeros(n, bool)
            for a, b in zip(p.on, p.off):
                want[a:b] = True
            assert np.array_equal(row, want)
            volts = np.concatenate([PulseOut.volts(p, k, i) for i, k in parts])
            assert np.allclose(volts, PulseOut.volts(p, n)) and not volts[~want].any()
    assert np.allclose(PulseOut.volts(touching, n)[5:10], wave("sine", 2.0, 5)) and not high[:, -1].any()


def test_a_piece_ends_where_all_lines_are_low():
    high = np.array([[0, 1, 1, 0, 0, 0, 1], [0, 0, 0, 0, 1, 1, 1]], bool)
    assert PulseOut.whole(high) == 4
    assert PulseOut.whole(high[:, 4:]) == 3  # within a pulse longer than the piece there is no such place


# ------------------------------------------------------------------ the board
class Task:
    """A task of nidaqmx that plays what it was given when the test says so."""

    def __init__(self, b, log):
        self.log, self.given, self.used, self.closed, self.started = log, [], 0, False, None
        self.timing, self.triggers = mock.MagicMock(), mock.MagicMock()
        self.timing.samp_clk_rate = b.rate
        self.error = None
        task = self

        class Stream:
            output_buf_size = 0
            regen_mode = "allowed"

            @property
            def space_avail(self):
                if task.error:
                    raise task.error
                return self.output_buf_size - (task.count - task.used)

            @property
            def total_samp_per_chan_generated(self):
                return task.used
        self.out_stream = Stream()

    @property
    def count(self):
        return sum(y.shape[-1] for y in self.given)

    def write(self, y, auto_start, timeout=0):
        assert y.shape[-1] <= self.out_stream.space_avail
        self.given.append(np.array(y))

    def start(self):
        self.started = self.count

    def is_task_done(self):
        if self.error:
            raise self.error
        return self.used >= self.timing.cfg_samp_clk_timing.call_args.kwargs["samps_per_chan"]

    def close(self):
        self.closed = True


@pytest.fixture(scope="module", autouse=True)
def threads_before():
    """Files that ran earlier in the same process may have left some."""
    return threading.active_count()


@pytest.fixture
def board(monkeypatch, still):  # noqa: F811
    pytest.importorskip("nidaqmx")
    from pyris.drivers.pulse_out.ni import NiPulseOut
    b = NiPulseOut(still.cfg)
    b.BUFFER_S, b.PIECE_S = 0.5, 0.04
    b.tasks, b.low = [], []

    def make(lines):
        b.tasks.append(Task(b, b.low))
        return b.tasks[-1]
    b._ni = types.SimpleNamespace()
    b._last_resort = mock.Mock()
    monkeypatch.setattr(b, "_digital", make)
    monkeypatch.setattr(b, "_analog", make)
    monkeypatch.setattr(b, "_low", lambda: b.low.append(b._lines))
    yield b
    b.end()


def test_the_lines_are_watched_while_the_board_is_in_use(board):
    board.load([tms()])
    board._last_resort.watch.assert_called_once_with((["Dev2/port0/line8"], []))
    board.close()
    board._last_resort.close.assert_called_once()


def test_a_long_pattern_is_given_in_pieces_without_a_gap(board):
    plays = [tms(), tms("Dev2/port0/line9", start_delay_s=1.0004)]
    wave_ = Play("own_1", "trigger", "Dev2/ao1", np.array([50000]), np.array([300000]), ((1, "sine", 3.0),))  # longer than the buffer
    board.load([*plays, wave_])
    digital, analog = board.tasks
    total = PulseOut.length([*plays, wave_])
    for t in board.tasks:
        assert t.started == t.count and 0.9 * 50000 <= t.count <= 50000  # full before the start trigger can come
        assert t.out_stream.regen_mode != "allowed"  # nothing is played twice
        t.triggers.start_trigger.cfg_dig_edge_start_trig.assert_called_once()

    def play():
        for t in board.tasks:
            t.used = min(t.count, t.used + 20000)
    until(lambda: not board._thread.is_alive(), step=play)
    high, volts = np.concatenate(digital.given, 1), np.concatenate(analog.given)
    assert high.shape[1] == len(volts) == total and not board.problem()
    assert np.array_equal(high, PulseOut.samples(plays, 0, total)) and np.allclose(volts, PulseOut.volts(wave_, total))
    assert not any(y[:, -1].any() for y in digital.given)  # wherever it runs dry, it stops between two pulses


def test_a_short_pattern_is_in_the_board_before_the_start(board):
    board.load([tms(train_on_s=0.2, start_delay_s=0.1)])
    t = board.tasks[0]
    assert t.started == t.count == board.length([tms(train_on_s=0.2, start_delay_s=0.1)]) and t.out_stream.regen_mode == "allowed"


def test_a_board_that_runs_dry_sets_its_lines_low_and_says_so(board):
    board.load([tms(train_on_s=20.0)])
    t, before = board.tasks[0], len(board.low)
    t.used, t.error = t.count, RuntimeError("no new samples")
    until(lambda: board.problem())
    assert "no new samples" in board.problem() and t.closed and len(board.low) == before + 1
    assert board.played() > 0  # what was given until then is known
    board.end()
    assert not board.problem()


def test_what_a_board_can_do_is_asked(monkeypatch, board):
    from nidaqmx.constants import TriggerUsage
    start_ = [TriggerUsage.START]
    x = types.SimpleNamespace(do_trig_usage=start_, do_max_rate=1e6, ao_samp_clk_supported=True, ao_trig_usage=start_, ao_max_rate=9e5, ao_physical_chans=[1, 2])
    m = types.SimpleNamespace(**{**vars(x), "do_trig_usage": []})  # its digital lines have no start trigger
    port = types.SimpleNamespace(do_samp_clk_supported=True, do_port_width=32)
    monkeypatch.setattr("nidaqmx.system.PhysicalChannel", lambda n: port)
    for device, want in ((x, (1e6, 9e5, 32, 2)), (m, (0, 9e5, 32, 2)), (types.SimpleNamespace(), (0, 0, 32, 0))):
        monkeypatch.setattr("nidaqmx.system.Device", lambda n, d=device: d)
        got = board.limits()
        assert (got.digital_hz, got.analog_hz, got.digital_lines, got.analog_lines) == want


# ------------------------------------------------------------------ auxiliary computer
def test_steps_of_10_us_unless_another_is_chosen(still):  # noqa: F811
    s = still.stim
    p = s.precision("opto")
    assert p.step_us == 10 and p.choices == (10.0, 100.0) and "less than one step" in p.after_start and p.after_event == ""
    old = s.board
    with pytest.raises(ValueError, match="cannot be chosen"):
        s.set_step("opto", 20)
    s.set_step("opto", 100)
    assert not s.armed and s.rate() == 1e4 and s.precision("tms").step_us == 100  # one clock for all lines of the board
    assert load_config(still.cfg["_path"])["pulse_out"]["sample_rate_hz"] == 1e4  # kept
    s.arm("opto")
    assert s.board is not old and s.board.rate == 1e4 and int(s.board.plays[0].on[0]) == 1e4
    s.feed(np.ones(100, bool), 1000.0)
    with pytest.raises(RuntimeError, match="recording"):
        s.set_step("opto", 10)
    with pytest.raises(RuntimeError, match="recording"):
        s.limits = None
        s.ask_board("opto")


def test_events_are_answered_later_than_the_start_trigger(still):  # noqa: F811
    s = still.stim
    s.change("photoconversion", when="running")
    assert "10 ms" in s.precision("photoconversion").after_event  # the samples are read more often while a trigger is looked for


def test_what_the_board_cannot_do_is_refused_with_the_reason(still):  # noqa: F811
    s = still.stim
    s.set_lines("tms", "aux", trigger="Dev2/port0/line8")
    s.use("tms", True)
    for limits, word in ((SLOW, "Dev2/ao0"), (BoardLimits("old board", 50e3, 0, 32, 0), "up to 50,000. Choose the longer step"),
                         (BoardLimits("small board", 1e6, 0, 0, 0), "1 digital line at the same time: the board has 0")):
        s.limits = limits
        with pytest.raises(ValueError, match=word):
            s.arm("tms")
        assert "tms" not in s.armed and "opto" in s.armed
    s.limits = SLOW
    s.set_lines("tms", "aux", trigger="Dev2/ao0")  # its analog outputs have a clock
    s.arm("tms")
    assert s.armed == {"opto", "tms"}


def test_the_board_is_asked_before_it_is_armed(still):  # noqa: F811
    s = still.stim
    s.disarm("opto")
    s.limits = None
    assert any(n.met is None and "not been asked" in n.found for n in s.precision("opto").needs)
    s.board.limits = lambda: BoardLimits("weak board")
    with pytest.raises(ValueError, match="weak board has none"):
        s.arm("opto")


def test_a_board_that_fails_in_a_recording_is_one_error(still, tmp_path):  # noqa: F811
    s = still.stim
    s.feed(np.ones(1060, bool), 1000.0)
    s.board.played = lambda: 10 ** 7  # a board that failed does not know how far it was
    s.board.failure = "the board has stopped"
    for _ in range(5):
        s.feed(np.ones(10, bool), 1000.0)
    assert [text for level, text in still.said if level == "ERROR"] == ["Stimulation: the board has stopped. Nothing is armed any more."]
    assert not s.armed
    s.feed(np.zeros(1100, bool), 1000.0)
    s.file_saved(s.runs[0].rises[0], tmp_path / "a", 1000.0)
    assert [r["on_s"] for r in rows(tmp_path / "a_estim.csv")] == ["1.000000", "1.050000"]


def test_hours_of_pulses_are_armed_at_once(still):  # noqa: F811
    s = still.stim
    s.change("opto", train_on_s=3 * 3600.0)
    t = time.perf_counter()
    s.arm("opto")
    assert time.perf_counter() - t < 2 and len(s.board.plays[0].on) > 1e5
    s.change("opto", train_on_s=5 * 3600.0, inter_hz=1.0)
    with pytest.raises(ValueError, match="4 h are possible"):
        s.arm("opto")


# ------------------------------------------------------------------ what to know at the limit
X6363 = InputLimits("NI PCIe-6363 (Dev1)", 2e6, 1e6)


def test_the_tip_is_worked_out_from_the_board_and_the_channels():
    ten = " ".join(what_to_know(10, 1e5, X6363))
    for words in ("100,000 samples per second for each of 10 inputs. This is its limit, with nothing to spare", "up to 1 µs apart", "9 µs after the first",
                  "at most 1 µs to settle", "28.8 GB per hour"):
        assert words in ten, words
    assert "gives 76,923 samples" in what_to_know(13, 1e5, X6363)[0] and "too much for it" in what_to_know(13, 1e5, X6363)[0]
    assert "28.8 GB" in what_to_know(13, 1e5, X6363)[3]  # at the fastest possible rate
    assert "within that" in what_to_know(5, 2e4, X6363)[0]
    one = " ".join(what_to_know(1, 1e5, X6363))
    assert "2,000,000 samples per second for one input" in one and "parallel" not in one and "Crosstalk" not in one
    parallel = " ".join(what_to_know(8, 1e5, InputLimits("S", 2.5e6, 2.5e6, at_once=True)))
    assert "2,500,000 samples" in parallel and "parallel" not in parallel
    assert "not known" in what_to_know(3, 1e5, None)[0]


def test_the_tip_comes_with_steps_below_100_us(still):  # noqa: F811
    s = still.stim
    still.device = types.SimpleNamespace(limits=X6363)
    n = len(still.cfg["channels"])
    assert f"each of {n} inputs" in s.precision("tms").tip[0] and not s.precision("tms", 100.0).tip


def test_the_tip_is_in_the_settings_above_10_khz(tmp_path):
    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.gui.auxrec.window import AuxRecWindow
    from test_auxrec import config
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = AuxRecEngine({**config(tmp_path), "_path": str(tmp_path / "rig.yaml")})  # its last settings are kept there, not beside a real setup
    w = AuxRecWindow(e)
    try:
        e.wait_ready()
        w.nav.setCurrentRow(w.PAGES.index("Settings"))
        rate, tip = w.rate_tip.rate, w.rate_tip
        w.settings.nav.setCurrentRow([s[0] for s in w.settings.sections].index("Board"))
        assert tip.isHidden()
        rate.setValue(100000)
        assert not tip.isHidden() and "Simulated board gives" in tip.words.text() and "GB per hour" in tip.words.text()
        rate.setValue(10000)
        assert tip.isHidden()
    finally:
        w._may_close = True
        e.shutdown()
        w.close()
        w.deleteLater()
        app.processEvents()


# ------------------------------------------------------------------ the page
def test_the_requirements_are_shown_before_the_shorter_step_is_used(still, monkeypatch):  # noqa: F811
    from pyris.gui.stim_page import StimPage
    from pyris.gui.stim_timing import Requirements
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    page = StimPage(still)
    page.select("opto")
    bar, asked, tips = page.timing, [], []
    assert [bar.step.itemText(i) for i in range(bar.step.count())] == ["10 µs", "0.1 ms"] and bar.step.currentText() == "10 µs"

    def choose(us, answer):
        monkeypatch.setattr(Requirements, "exec", lambda self: (tips.append(self.tip.words.text()), asked.append([
            w.text() for w in self.rows.findChildren(QtWidgets.QLabel) if w.text()]), answer)[-1])
        bar.step.setCurrentIndex(bar.step.findData(us))
        bar.step.activated.emit(bar.step.currentIndex())
    choose(100.0, 1)
    assert not asked and still.stim.rate() == 1e4 and bar.step.currentText() == "0.1 ms"
    choose(10.0, 0)
    assert still.stim.rate() == 1e4 and bar.step.currentText() == "0.1 ms"  # cancelled
    choose(10.0, 1)
    assert "Not truly parallel" in tips[-1] and "GB per hour" in tips[-1]
    assert still.stim.rate() == 1e5 and bar.step.currentText() == "10 µs"
    assert "100,000 samples per second or more: Simulated board gives up to 900,000" in " ".join(asked[-1])  # opto is on an analog output here
    still.stim.limits = SLOW
    still.stim.set_lines("tms", "aux", trigger="Dev2/port0/line8")
    page.select("tms")
    assert "1 requirement is not met" in bar.status.text()
    app.processEvents()
    page.close()
    page.deleteLater()


def test_the_imaging_computer_has_one_step(tmp_path, start):  # noqa: F811
    s = start(widefield(tmp_path)).stim
    p = s.precision("opto")
    assert p.step_us == 1e6 / s.cfg["board"]["sample_rate_hz"] and p.choices == ()
    with pytest.raises(RuntimeError, match="cannot be chosen"):
        s.set_step("opto", 10)


def test_a_two_photon_pulse_is_counted_in_lines_of_the_scanner():
    from pyris.engine.config import REPO_ROOT
    from pyris.engine.stim.control import NoBoardStim
    s = NoBoardStim(types.SimpleNamespace(cfg=load_config(str(REPO_ROOT / "rigs" / "rig2-2p" / "rig.yaml"))))
    p = s.precision("opto")
    assert in_words(p.step_us) == "41.7 µs" and "auxiliary computer" in p.limit
    assert s.precision("tms").refused()


def test_words(threads_before):
    assert [in_words(us) for us in (10.0, 100.0, 1e6 / 30000, 1000.0)] == ["10 µs", "0.1 ms", "33.3 µs", "1 ms"]
    assert threading.active_count() < threads_before + 10  # the boards and engines of this file have ended theirs
