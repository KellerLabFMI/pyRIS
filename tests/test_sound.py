"""Sounds of the Stim page (engine/stim/sound.py, engine/auxrec/sound_out.py) and the perturbations beside them, on simulated devices."""

import csv
import types
import unittest.mock as mock

import numpy as np
import pytest
from test_photoconversion import config
from test_stim import Still, aux, until  # noqa: F401  aux is a fixture

from pyris.drivers.sound_out.simulated import SimulatedSoundOut
from pyris.engine.auxrec.stim import AuxStim
from pyris.engine.stim.control import Play
from pyris.engine.stim.modules import MODULES
from pyris.engine.stim.rows import rows_of_files
from pyris.engine.stim.sound import NOISE, tone, waveform

M = MODULES["sound"]
SET = {**M.defaults(), "volts": "0.2, 0.5, 0.3, 0.1"}


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def test_the_list_in_turn_and_shuffled():
    assert not M.problems(SET, {}, 1e4)
    e, f = M.edges({**SET, "repeats": 2}, 1e4), M.forms({**SET, "repeats": 2, "level_db": 70})
    assert e["trigger"][0].tolist() == [10000 + 20000 * k for k in range(8)] and (e["trigger"][1] - e["trigger"][0] == 5000).all()
    assert f["trigger"][:2] == ((1, "tone 4000 Hz, ramp 5 ms", 0.2), (1, "tone 8000 Hz, ramp 5 ms", 0.5))
    assert set(e) == set(f) == {"trigger"}  # the recorder gets the same output through a T junction
    a, b = (M.order({**SET, "repeats": 50, "shuffle": n}) for n in (3, 3))
    assert a == b and a != M.order({**SET, "repeats": 50}) and all(sorted(a[i:i + 4]) == sorted(a[:4]) for i in range(0, 200, 4))
    assert {hz for hz, _ in a[::4]} == {4000, 8000, 16000, 32000}  # another order in each repetition


@pytest.mark.parametrize("change, lines, word", [
    ({"volts": ""}, {}, "calibration"), ({"volts": "1, 2"}, {}, "4 sounds, but 2"), ({"hz": "4000, x"}, {}, "x is not a number"), ({"hz": ""}, {}, "frequencies"),
    ({"volts": "-1"}, {}, "above 0"), ({"gap_s": 0.5}, {}, "before this one ends"), ({"ramp_ms": 300}, {}, "too short")])
def test_what_is_refused(change, lines, word):
    assert word in " ".join(M.problems({**SET, **change}, lines, 1e4))


TRAINS = {**SET, "timed": "trains", "pulse_ms": 50.0, "pulses_per_burst": 3, "intra_hz": 10.0, "inter_hz": 1.0, "train_on_s": 2.0, "train_off_s": 1.0, "trains": 5}


def test_bursts_and_trains(tmp_path):
    """The same times as a stimulator gets with these settings; each train has the next sound of the list."""
    assert not M.problems(TRAINS, {}, 1e4) and not M.problems({**SET, "timed": "trains"}, {}, 1e4)  # the presets fit together
    keys = {"start_delay_s", "pulse_ms", "pulses_per_burst", "intra_hz", "inter_hz", "train_on_s", "train_off_s", "trains"}
    on, off = M.edges(TRAINS, 1e4)["trigger"]
    want = MODULES["tms"].edges({k: TRAINS[k] for k in keys}, 1e4)["trigger"]
    assert np.array_equal(on, want[0]) and np.array_equal(off, want[1]) and len(on) == 5 * 2 * 3
    forms = M.forms(TRAINS)["trigger"]
    assert [(n, shape.split(",")[0], v) for n, shape, v in forms] == [(6, f"tone {hz} Hz", v) for hz, v in ((4000, 0.2), (8000, 0.5), (16000, 0.3), (32000, 0.1), (4000, 0.2))]
    assert M.needs(TRAINS, {}) >= keys and not M.needs(TRAINS, {}) & {"gap_s", "repeats"} and not M.needs(SET, {}) & (keys - {"start_delay_s", "pulse_ms"})
    card = SimulatedSoundOut(config(tmp_path))
    on, off = M.edges(TRAINS, card.base)["trigger"]
    y = card.chunk([Play("sound", "trigger", "", on, off, forms)], int(on[6]) * card.factor, 1000)[0]  # the first sound of the second train
    assert np.array_equal(y, waveform(tone(8000, 5), 0.5, 10000, card.rate)[:1000])


@pytest.mark.parametrize("change, word", [({"pulse_ms": 200.0}, "does not fit into a burst"), ({"inter_hz": 5.0}, "too long for 5 bursts"), ({"inter_hz": 0.0}, "above 0"),
                                          ({"pulse_ms": 8.0}, "too short to rise"), ({"timed": "x"}, "no timing x")])
def test_bursts_that_do_not_fit_are_refused(change, word):
    assert word in " ".join(M.problems({**TRAINS, **change}, {}, 1e4))


def test_a_sound_rises_and_falls_and_has_its_frequency_and_volts():
    y = waveform(tone(8000, 5), 0.5, 100000, 2e5)
    assert y[0] == 0 and abs(y[-1]) < 1e-3 and np.abs(y[:100]).max() < 0.02 and np.abs(y).max() == pytest.approx(0.5, abs=1e-3)
    assert np.argmax(np.abs(np.fft.rfft(y))) * 2e5 / 1e5 == 8000
    n = [waveform("noise, ramp 5 ms", 0.5, 20000, 2e5, k) for k in (0, 1)]
    assert np.abs(n[0]).max() <= 0.5 and np.abs(np.corrcoef(n)[0, 1]) < 0.05


def test_the_pieces_of_the_card_make_the_whole(tmp_path):
    card = SimulatedSoundOut(config(tmp_path))
    s = {**SET, "repeats": 2, "start_delay_s": 0.01, "pulse_ms": 20.0, "gap_s": 0.05, "level_db": 60}
    e, f = M.edges(s, card.base), M.forms(s)
    plays = [Play("sound", k, "", *e[k], f[k]) for k in ("trigger",)]
    whole = card.chunk(plays, 0, card.length(plays))
    assert (whole[:, -1] == 0).all() and np.array_equal(whole, np.concatenate([card.chunk(plays, i, min(777, whole.shape[1] - i)) for i in range(0, whole.shape[1], 777)], 1))
    on = int(e["trigger"][0][1]) * card.factor
    assert not whole[0, on - 5000:on].any() and np.array_equal(whole[0, on:on + 4000], waveform(tone(8000, 5), 0.5, 4000, card.rate))


# ------------------------------------------------------------------ auxiliary recorder
@pytest.fixture
def still(tmp_path):
    e = Still(config(tmp_path))
    e.stim = AuxStim(e, 1.0)
    e.stim.feed(np.zeros(50, bool), 1000.0)
    yield e
    e.stim.close()


def armed(e, **change):
    s = e.stim
    s.use("sound", True)
    s.change("sound", **{"volts": "0.2", "repeats": 1, "start_delay_s": 0.1, "pulse_ms": 100, "gap_s": 0.2, **change})
    s.set_lines("sound", "aux", trigger="Dev4/ao14")
    s.arm("sound")
    return s


def test_sound_and_pulses_together(still, tmp_path):
    s = armed(still)
    s.use("opto", True)
    s.change("opto", start_delay_s=0.1, train_on_s=0.2)
    s.arm("opto")
    assert [p.module for p in s.board.plays] == ["opto"] and [p.module for p in s.sound.plays] == ["sound"]
    s.feed(np.ones(500, bool), 1000.0)
    run = s.run
    until(lambda: s.sound.played() >= 0.8 * s.rate())
    s.feed(np.zeros(1200, bool), 1000.0)
    assert not run.saved and s.armed == {"sound", "opto"} and s.sound.played() == 0  # loaded again
    s.file_saved(50, tmp_path / "S1-T1", 1000.0)
    got = read(tmp_path / "S1-T1_estim.csv")
    assert [(r["shape"].split(",")[0], float(r["on_s"]), r["volts"]) for r in got if r["module"] == "sound"] == \
        [(f"tone {hz} Hz", pytest.approx(t), "0.2") for hz, t in ((4000, 0.1), (8000, 0.3), (16000, 0.5), (32000, 0.7))]
    assert sum(r["module"] == "opto" for r in got) == 4


@pytest.mark.parametrize("change, word", [({"volts": "4"}, "More than 3 V"), ({"hz": "90000"}, "too high")])
def test_the_limits_of_the_card(still, change, word):
    with pytest.raises(ValueError, match=word):
        armed(still, **change)
    assert still.stim.sound is None


def test_lines_of_the_sound_card(still):
    s = still.stim
    for line, word in (("Dev4/port0/line1", "not an analog output"), ("Dev2/ao1", "board of its own")):
        with pytest.raises(ValueError, match=word):
            s.set_lines("sound", "aux", trigger=line)
    with pytest.raises(ValueError, match="not on Dev2"):
        s.set_lines("tms", "aux", trigger="Dev4/ao1")


def test_a_card_that_stops_is_an_error(still):
    s = armed(still)
    s.feed(np.ones(100, bool), 1000.0)
    s.sound.problem = lambda: "the sound card has stopped: too slow"
    s.feed(np.ones(100, bool), 1000.0)
    assert not s.armed and any(level == "ERROR" and "has stopped" in text for level, text in still.said)


def test_stopped_sound_is_no_missing_start(still):
    s = armed(still)
    s.feed(np.ones(100, bool), 1000.0)
    s.abort()
    s.feed(np.zeros(1500, bool), 1000.0)
    assert not any("has not seen" in text for _, text in still.said)


def test_noise_on_the_page(still):
    from PySide6 import QtWidgets

    from pyris.gui.stim_page import StimPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    still.job = None
    page = StimPage(still)
    page.show()
    page.select("sound")
    v = page.views["sound"]
    v.boxes["volts"].setText("0.3")
    v.boxes["volts"].editingFinished.emit()
    assert still.stim.settings("sound")["volts"] == "0.3"
    v._changed("what", NOISE)
    app.processEvents()
    assert v.form["hz"].isHidden() and not v.form["volts"].isHidden()
    v._changed("timed", "trains")
    app.processEvents()
    assert not v.form["pulses_per_burst"].isHidden() and v.form["gap_s"].isHidden()
    for bad in (0.001, 1e5):  # impossible for a moment, while it is typed
        v._changed("inter_hz", bad)
        app.processEvents()
    page.close()
    page.deleteLater()


# ------------------------------------------------------------------ VR controller
def test_perturbations_are_beside_the_stimulation(still, tmp_path):
    s, names = still.stim, [c["name"] for c in still.cfg["channels"]]
    v = np.zeros((5000, len(names)))
    v[950:2000, names.index("Perturbation")] = 1.0  # began before the recording
    v[3000:3500, names.index("Perturbation")] = 2.0
    high = np.zeros(5000, bool)
    high[1000:3400] = True
    for i in range(0, 5000, 50):
        s.feed(high[i:i + 50], 1000.0, v[i:i + 50])
    s.file_saved(1050, tmp_path / "S1-T7", 1000.0)
    rows = rows_of_files([tmp_path], "S1-T7")
    assert [r.name for r in rows] == ["VR perturbation"]
    assert rows[0].on.tolist() == [0, 2] and rows[0].off.tolist() == [1, 2.5] and rows[0].forms == ((1, "square", 1.0), (1, "square", 2.0))


# ------------------------------------------------------------------ driver
def test_the_card_is_supplied_piece_by_piece(tmp_path):
    """nidaqmx with an invented task that takes everything at once."""
    pytest.importorskip("nidaqmx")
    from pyris.drivers.sound_out.ni import NiSoundOut
    cfg = config(tmp_path)
    cfg["sound_out"]["start_in"] = "/Dev4/PFI0"
    card = NiSoundOut(cfg)
    got, tasks = [], []

    def task():
        t = mock.MagicMock()
        t.timing.samp_clk_rate = card.rate
        t.out_stream.space_avail = 10 ** 9
        t.write.side_effect = lambda y, **kw: got.append(np.array(y))
        t.__enter__.return_value = t
        tasks.append(t)
        return t
    card._ni = types.SimpleNamespace(Task=task)
    s = {**SET, "start_delay_s": 1.0}
    (on, off), forms = M.edges(s, card.base)["trigger"], M.forms(s)["trigger"]
    plays = [Play("sound", "trigger", "Dev4/ao14", on[:4], off[:4], forms[:4])]
    card.load(plays)
    until(lambda: not card._thread.is_alive())
    assert not card.problem() and got[0] == 0  # first of all 0 V
    y = np.concatenate(got[1:])
    assert len(y) == card.length(plays) and np.array_equal(y, card.chunk(plays, 0, len(y))[0])
    assert tasks[1].triggers.start_trigger.cfg_dig_edge_start_trig.call_args[0][0] == "/Dev4/PFI0"
    card.end()
    assert got[-1] == 0 and tasks[1].close.called
