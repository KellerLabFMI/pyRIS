"""Currents through electrodes (tTIS, tDCS): their waves, what is refused, and that none stays on when the program is gone."""

import os
import signal
import subprocess
import sys
import time
import tracemalloc

import numpy as np
import pytest

from pyris.engine.auxrec.pulse_out import PulseOut
from pyris.engine.config import load_config
from pyris.engine.stim.control import Play
from pyris.engine.stim.current import block_of
from pyris.engine.stim.modules import MODULES
from pyris.engine.stim.own import wave
from pyris.engine.stim.rows import rows_of_files
from test_rig_options import settle, start  # noqa: F401
from test_stim import aux, fed, rows, still, until, widefield, words  # noqa: F401

RATE = 1e5
TTIS, TDCS = MODULES["ttis"], MODULES["tdcs"]
BOTH = {"trigger": "Dev2/ao0", "pair2": "Dev2/ao1"}


def ttis(**values):
    return {**TTIS.defaults(), "ma_1": 0.125, "ma_2": 0.1, "ma_per_v_1": 1.0, "ma_per_v_2": 0.5, "highest_ma": 0.2, **values}


def tdcs(**values):
    return {**TDCS.defaults(), "on_s": 60.0, "ma": 0.1, "ma_per_v": 0.1, "highest_ma": 0.2, **values}


def plays(module, s, lines=BOTH):
    forms = module.forms(s)
    return [Play(module.key, k, lines[k], on, off, forms[k]) for k, (on, off) in module.edges(s, RATE).items()]


# ------------------------------------------------------------------ waves
def test_two_sines_on_one_clock_with_ramps():
    s = ttis(start_delay_s=0.5, on_s=1.0, ramp_s=0.25, off_s=0.1, blocks=2)
    assert TTIS.problems(s, BOTH, RATE) == TTIS.refused(s, BOTH) == []
    one, two = plays(TTIS, s)
    assert one.on.tolist() == two.on.tolist() == [50000, 210000] and one.off.tolist() == [200000, 360000]
    n = PulseOut.length([one, two])
    for p, hz, volts in ((one, 2000, 0.125), (two, 2010, 0.2)):
        v = PulseOut.volts(p, n)
        t = np.arange(150000) / RATE
        want = volts * np.clip(np.minimum(t, 1.5 - t) / 0.25, 0, 1) * np.sin(2 * np.pi * hz * t)
        for first in p.on:
            assert np.abs(v[first:first + 150000] - want).max() < 1e-9
        assert not v[:50000].any() and not v[200000:210000].any() and v[-1] == 0
        assert np.allclose(np.concatenate([PulseOut.volts(p, min(33333, n - i), i) for i in range(0, n, 33333)]), v)


def test_the_current_goes_up_stays_and_goes_down():
    p, = plays(TDCS, tdcs(start_delay_s=0.0, on_s=2.0, ramp_s=1.0))
    v = PulseOut.volts(p, PulseOut.length([p]))
    assert v[0] == v[-1] == 0 and v.max() == 1.0 and (v[100000:300001] == 1.0).all()
    assert np.allclose(np.diff(v[:100001]), 1e-5) and np.allclose(np.diff(v[300000:]), -1e-5)
    p, = plays(TDCS, tdcs(start_delay_s=0.0, on_s=2.0, ramp_s=0.0, polarity="cathode"))
    v = PulseOut.volts(p, PulseOut.length([p]))
    assert (v[:-1] == -1.0).all() and v[-1] == 0


def test_an_hour_is_computed_a_piece_at_a_time():
    p, _ = plays(TTIS, ttis(on_s=1800.0, off_s=0.2, blocks=2))
    tracemalloc.start()
    v = PulseOut.volts(p, 100000, int(p.on[1]) - 60000)  # the end of one block, the pause and the beginning of the next
    assert tracemalloc.get_traced_memory()[1] < 20e6
    tracemalloc.stop()
    assert v[:40000].any() and not v[40000:60001].any() and v[60001:].any()


def test_the_text_in_the_files_gives_the_wave_again():
    for module, s in ((TTIS, ttis(carrier_hz=1234.5678, difference_hz=0.1)), (TDCS, tdcs(on_s=0.123, ramp_s=1e-5))):
        for ((_, shape, volts),) in module.forms(s).values():
            assert str(block_of(shape)) == shape and np.abs(wave(shape, volts, 1000)).max() <= abs(volts)
    assert block_of("sine") is None and block_of("tone 4000 Hz, ramp 5 ms") is None


# ------------------------------------------------------------------ what is refused
@pytest.mark.parametrize("module, s, word", [
    (TTIS, ttis(ma_2=0.0), "current of both pairs"), (TTIS, ttis(ma_per_v_2=0.0), "for 1 V"), (TTIS, ttis(highest_ma=0.0), "highest current"),
    (TTIS, ttis(ma_1=0.21), "more than the highest"), (TTIS, ttis(ma_per_v_2=0.009), "gives 10 V at most"), (TTIS, ttis(carrier_hz=4995.0), "up to 5000 Hz, not of 5005"),
    (TTIS, ttis(carrier_hz=0.0), "above 0"), (TTIS, ttis(difference_hz=-1.0), "above 0"), (TTIS, ttis(on_s=float("nan")), "not a number"), (TTIS, ttis(ramp_s=-1.0), "below 0"),
    (TTIS, ttis(on_s=1.000001), "whole number of steps"), (TTIS, ttis(blocks=0), "at least one"),
    (TDCS, tdcs(ma=0.0), "Enter the current."), (TDCS, tdcs(on_s=0.0), "how long"), (TDCS, tdcs(ma=0.3), "more than the highest"), (TDCS, tdcs(polarity="x"), "no x")])
def test_what_cannot_be_given_is_refused(module, s, word):
    assert word in " ".join(module.problems(s, BOTH, RATE) + module.refused(s, BOTH))


def test_nothing_has_a_preset_that_could_drive_a_current():
    for m in (TTIS, TDCS):
        s = {**m.defaults(), **{f.key: 0.0 for f in m.device}}
        assert len(m.refused(s, BOTH)) == 3 and not any(volts for ((_, _, volts),) in m.forms(s).values())
    assert "Each pair" in TTIS.refused(ttis(), {"trigger": "Dev2/ao0"})[0]


# ------------------------------------------------------------------ on the auxiliary computer
def wired(e, key, **values):
    s = e.stim
    s.set_lines(key, "aux", **({"trigger": "Dev2/ao0", "pair2": "Dev2/ao1", "ma_per_v_1": 1, "ma_per_v_2": 0.5} if key == "ttis" else {"trigger": "Dev2/ao0", "ma_per_v": 0.1}), highest_ma=0.2)
    s.use(key, True)
    s.change(key, **values)


def test_what_is_connected_is_kept_with_the_lines(still):  # noqa: F811
    s = still.stim
    with pytest.raises(ValueError, match="not an analog output"):
        s.set_lines("tdcs", "aux", trigger="Dev2/port0/line9")
    for bad in (-1, float("nan"), 1e6):
        with pytest.raises(ValueError, match="Current for 1 V"):
            s.set_lines("tdcs", "aux", trigger="Dev2/ao0", ma_per_v=bad)
    assert not s.lines("tdcs")
    s.disarm("opto")
    wired(still, "tdcs", ma=0.1, on_s=1.0)
    assert s.settings("tdcs")["ma_per_v"] == 0.1 and "ma_per_v" not in still.cfg["stim"]["tdcs"]  # it belongs to the setup, not to the experiment
    with pytest.raises(ValueError, match="no setting"):
        s.change("tdcs", highest_ma=5.0)
    s.arm("tdcs")
    s.set_lines("tdcs", "aux", highest_ma=0.05)  # another line or limit: looked at again
    assert not s.armed and s.lines("tdcs") == {"trigger": "Dev2/ao0"} and "more than the highest" in s.problems("tdcs")[0]
    kept = load_config(still.cfg["_path"])["stim_lines"]["tdcs"]
    assert (kept["ma_per_v"], kept["highest_ma"]) == (0.1, 0.05)  # for the next start
    s.set_lines("tdcs", "imaging")
    assert s.connected("tdcs") == {"ma_per_v": 0, "highest_ma": 0}


def test_the_requirements_say_what_only_a_person_can_check(still):  # noqa: F811
    s = still.stim
    wired(still, "ttis", ma_1=0.1, ma_2=0.1)
    needs = [str(n) for n in s.precision("ttis").needs]
    assert any("isolated from each other" in n for n in needs) and any("2,010 Hz" in n for n in needs) and any("switch the stimulator off" in n for n in needs)
    assert any("3 analog outputs" in n for n in needs) and not s.problems("ttis")
    s.disarm("opto")
    s.set_step("ttis", 100.0)
    assert "up to 500 Hz" in s.problems("ttis")[0]
    assert any("one that is made for pulses" in str(n) for n in s.precision("tdcs").needs)


def test_a_recording_with_ttis(aux, tmp_path):  # noqa: F811
    e = aux(first_s=1.0, high_s=1.0)
    e.stim.use("opto", False)
    wired(e, "ttis", ma_1=0.125, ma_2=0.1, start_delay_s=0.1, on_s=0.1, ramp_s=0.05, off_s=0.1, blocks=2)
    e.stim.arm("ttis")
    until(lambda: e.recordings and list((tmp_path / "data").rglob("*_estim.csv")))
    file = next((tmp_path / "data").rglob("*_estim.csv"))
    got = rows(file)
    assert [(r["signal"], r["on_s"], r["off_s"], r["shape"], float(r["volts"])) for r in got] == [
        (signal, on, off, f"sine {hz} Hz 0.2 s with ramps of 0.05 s", volts) for on, off in (("0.100000", "0.300000"), ("0.400000", "0.600000"))
        for signal, hz, volts in (("trigger", 2000, 0.125), ("pair2", 2010, 0.2))]
    assert "ma_per_v_2 0.5" in next((tmp_path / "data").rglob("*.ach")).read_text(encoding="utf-8")
    assert [r.name for r in rows_of_files([file.parent], file.name.removesuffix("_estim.csv"))] == ["tTIS, Pair 1", "tTIS, Pair 2"]
    assert e.stim.armed == {"ttis"}


def test_tdcs_is_armed_for_one_recording_and_an_early_end_is_told(still):  # noqa: F811
    s = still.stim
    s.disarm("opto")
    s.use("opto", False)
    wired(still, "tdcs", ma=0.1, on_s=5.0, ramp_s=1.0, start_delay_s=0.0)
    s.arm("tdcs")
    s.board.played = lambda: 200000  # 2 s
    s.feed(np.ones(2000, bool), 1000.0)
    s.feed(np.zeros(1100, bool), 1000.0)
    assert not s.armed and s.run is None
    assert any("without its ramp" in text for _, text in still.said) and any("no longer armed" in text for _, text in still.said)


def test_the_imaging_board_cannot(tmp_path, start):  # noqa: F811
    e = start(widefield(tmp_path))
    e.stim.set_lines("ttis", "imaging")
    assert "on the Aux computer" in e.stim.problems("ttis")[0] and "digital" not in e.stim.problems("ttis")[0]


# ------------------------------------------------------------------ the program is gone
PROGRAM = """
import sys, time
from pyris.engine.auxrec.last_resort import LastResort
last = LastResort("a_board")
last.watch(((), ("Dev9/ao7",)))
last.watch((("Dev2/port0/line8",), ("Dev2/ao0",)))
if sys.argv[1] == "close":
    last.close()
print("ready", flush=True)
if sys.argv[1] == "wait":
    time.sleep(60)
elif sys.argv[1] == "fail":
    raise RuntimeError("a mistake in the program")
"""


@pytest.mark.parametrize("ends", ["wait", "fail", "close"])
def test_lines_are_set_low_when_the_program_is_gone(tmp_path, ends):
    seen = tmp_path / "seen.txt"
    (tmp_path / "a_board.py").write_text(f"""
import pathlib
tries = []
def set_low(lines):
    tries.append(1)
    if len(tries) < 3:
        raise RuntimeError("the board is still taken")
    pathlib.Path({str(seen)!r}).write_text(repr(lines))
""")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), *sys.path])}
    program = subprocess.Popen([sys.executable, "-c", PROGRAM, ends], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
    assert program.stdout.readline() == "ready\n"
    if ends == "wait":
        assert not seen.exists()
        program.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
    program.wait(20)
    if ends == "close":
        time.sleep(1.5)
        assert not seen.exists()  # the program has done it itself
    else:
        until(seen.exists)
        until(seen.read_text)
        assert seen.read_text() == "[['Dev2/port0/line8'], ['Dev2/ao0']]"


# ------------------------------------------------------------------ the page
def test_the_page_asks_for_the_stimulator_and_shows_what_follows(still, tmp_path):  # noqa: F811
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.stim_generator import outline
    from pyris.gui.stim_page import StimPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    still.stim.use("opto", False)
    for key in ("ttis", "tdcs"):
        still.stim.add(key)
    still.stim.use("ttis", False)
    p = StimPage(still)
    try:
        p.show()
        p.select("tdcs")
        v = p.views["tdcs"]
        assert v.boxes["ma"].text() == v.boxes["on_s"].text() == v.connected["ma_per_v"].text() == "Not entered"
        v.boxes["ma"].setValue(0.1)
        v.boxes["on_s"].setValue(60)
        v.boxes["area_mm2"].setValue(5)
        assert "20 A/m²" in v.note.text() and " V at the board" not in v.note.text()
        assert len(p.plot.listDataItems()) == 1  # the shape can be seen before the stimulator is known
        v.edits["trigger"].setText("Dev2/ao0")
        v.connected["ma_per_v"].setValue(0.1)
        p.refresh()
        assert v.connected["ma_per_v"].value() == 0.1 and not v.apply_btn.isHidden()  # half entered: it stays
        v.apply_btn.click()
        assert "1 V at the board" in v.note.text() and v.apply_btn.isHidden()
        assert "highest current" in p.states["tdcs"].text()
        v.connected["highest_ma"].setValue(0.05)
        v.apply_btn.click()
        v.arm_btn.click()
        assert not still.stim.armed and "more than the highest" in v.status.text()
        v.connected["highest_ma"].setValue(0.2)
        v.apply_btn.click()
        v.arm_btn.click()
        assert still.stim.armed == {"tdcs"}
        p.select("ttis")
        assert "beat: 10 Hz" in p.views["ttis"].note.text() and len(p.plot.listDataItems()) == 3
    finally:
        p.close()
        p.deleteLater()
        app.processEvents()
    x, y = outline("sine 2000 Hz 10 s with ramps of 1 s", 2.0)
    assert (x[0], x[-1], y[0], y[-1]) == (0, 1, 0, 0) and (y.min(), y.max()) == (-2, 2)
