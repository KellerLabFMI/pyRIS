"""The mean response around each trigger, of the ROI traces and of the other signals, and how the data viewer shows it."""

import time

import numpy as np
import pytest
from test_acquire_layout import window  # noqa: F401
from test_ephys_traces import eeg, shown

from pyris.engine.ephys import oefile, trace
from pyris.engine.ephys.filters import Filter
from pyris.engine.playback import Player, Region, find_recordings
from pyris.engine.responses import SETTINGS, SignalResponses, Window, frames_around, of_trace, triggers
from pyris.engine.widfile import WidWriter

W = Window(before_s=1.0, after_s=2.0, from_s=0.5, to_s=0.0, interval_s=1.0)
FPS, RATE = 20, 1000
TRAINS = np.arange(3, 57, 6.0)  # nine trains of three pulses
PULSES = (TRAINS[:, None] + 0.2 * np.arange(3)).ravel()


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


def take(reader):
    until(lambda: reader.share == 1)
    assert not reader.error
    return reader.take()


def test_a_train_is_one_trigger():
    at, late = triggers(PULSES, PULSES + 0.1, W)
    assert np.allclose(at, TRAINS) and late == 0
    assert len(triggers(PULSES, PULSES + 0.1, W._replace(interval_s=0.0))[0]) == 27
    assert triggers(PULSES, PULSES + 0.1, W._replace(from_s=5.6))[1] == 8  # the train before ends 5.5 s before: it is in the baseline of all but the first
    assert triggers(PULSES[::-1], PULSES[::-1] + 0.1, W)[0].tolist() == at.tolist()
    assert triggers([], [], W)[0].size == 0
    assert triggers([1, 2.5], [2.4, 2.6], W)[0].tolist() == [1]  # the pause counts from the end of the long pulse
    with pytest.raises(ValueError, match="begin before it ends"):
        Window.of({**SETTINGS, "from_s": 1, "to_s": 1})


def test_the_baseline_has_no_frame_from_after_the_trigger():
    """Triggers at any time within a frame: that frame is at 0 s, and what is before it was taken before the trigger."""
    values = np.full(600, 100.0)
    at = np.array([5.0, 10.02, 15.049])
    for t in at:
        k = int(t * FPS)
        values[k:k + 10] = 150.0
    r = of_trace(values, FPS, at, W)
    assert r.count == 3 and r.light and r.t[0] == -1 and r.t[-1] == 2 and np.allclose(np.diff(r.t), 1 / FPS)
    assert np.allclose(r.mean, np.where((r.t >= 0) & (r.t < 0.5), 0.5, 0)) and np.allclose(r.error, 0)


def test_each_trigger_has_its_own_baseline():
    values, k = np.full(600, np.nan), np.array([100, 200, 300, 400])
    for f0, at, size in zip((100.0, 200.0, 400.0, 0.0), k, (0.1, 0.2, 0.6, 1.0)):
        values[at - 20:at] = f0
        values[at:at + 41] = f0 * (1 + size)
    values[210] = np.nan  # a blank frame
    r = of_trace(values, FPS, [*(k / FPS), 0.5, 29.5], W)  # one without light, one at each end
    y = np.array([0.1, 0.2, 0.6])
    after = r.t >= 0
    after[30] = False
    assert r.count == 3 and np.allclose(r.mean[after], y.mean()) and np.allclose(r.error[after], y.std(ddof=1) / np.sqrt(3))
    assert np.isclose(r.mean[30], 0.35) and np.isclose(r.error[30], 0.25)
    values[180:200] = np.arange(20)  # only the last half second counts
    assert np.isclose(of_trace(values, FPS, [10.0], W._replace(to_s=0.25)).mean[25], 240 / np.arange(10, 15).mean() - 1)
    alone = of_trace(values, FPS, [5.0], W)
    assert alone.count == 1 and np.isnan(alone.error).all()


# ------------------------------------------------------------------ signals
def lfp(folder, base="S1-T5", offset=300.0, seconds=60, rise=0):
    """Two electrodes: 100 µV for 0.5 s after each train begins, on an offset that is another one each time; and a 50 Hz hum."""
    t = (np.arange(seconds * RATE) - rise) / RATE
    since = t - TRAINS[np.clip(np.searchsorted(TRAINS, t, side="right") - 1, 0, None)]
    y = 100.0 * ((since >= 0) & (since < 0.5)) + offset * np.sin(t // 6)
    x = np.stack([y, -2 * y, 400 * np.sin(2 * np.pi * 50 * t) + y], axis=1)
    channels = [{"name": f"CH{k + 1}", "units": "uV", "per_bit": 0.5} for k in range(3)]
    w = oefile.StreamWriter(folder / base, "LFP", RATE, channels, 0, "made up", "LFP", rise=rise)
    w.write((x / 0.5).round().astype(np.int16))
    w.close(None)


def test_signals_are_compared_with_their_baseline(tmp_path):
    lfp(tmp_path, rise=700)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    r = SignalResponses()
    r.want([s], [(0, 0), (0, 1)], {}, TRAINS, W)
    got = take(r)
    a, b = got[0, 0], got[0, 1]
    assert a.count == 9 and not a.light and len(a.t) == 1000 and a.t[0] == pytest.approx(-1.001)  # each the mean of three samples
    on = (a.t >= 0) & (a.t < 0.499)
    assert np.allclose(a.mean[on], 100, atol=0.5) and np.allclose(a.mean[a.t < 0], 0, atol=0.5) and np.allclose(b.mean, -2 * a.mean, atol=1)
    assert np.isfinite(a.error).all()
    r.want([s], [(0, 0), (0, 1)], {}, TRAINS, W)
    assert r.share == 1 and r.take() is None  # the same again is not read again
    r.want([s], [(0, 0)], {}, [0.2, *TRAINS, 59.0], W)
    assert take(r)[0, 0].count == 9
    r.want([s], [(0, 0)], {}, [], W)
    assert take(r)[0, 0].count == 0


def test_a_filtered_signal_has_a_filtered_response(tmp_path):
    lfp(tmp_path)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    r, at = SignalResponses(), TRAINS + 0.003 * np.arange(9)  # so that the hum does not cancel out by itself
    r.want([s], [(0, 0), (0, 2)], {(0, 2): Filter(notch=50.0)}, at, W)
    got = take(r)
    calm = (got[0, 0].t > -0.4) & (got[0, 0].t < -0.1)
    assert np.abs(got[0, 2].mean[calm]).max() < 15 and np.abs((got[0, 2].mean - got[0, 0].mean)[(got[0, 0].t > 0.2) & (got[0, 0].t < 0.4)]).max() < 15
    r.want([s], [(0, 2)], {}, [TRAINS[1]], W)
    assert np.ptp(take(r)[0, 2].mean[calm]) > 600


def test_the_response_of_a_signal_less_its_reference(tmp_path):
    """As the trace beside it."""
    lfp(tmp_path)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    r, one, both = SignalResponses(), Filter(less=(0,)), Filter(less=(0, 2))
    r.want([s], [(0, 0), (0, 2)], {(0, 0): one, (0, 2): both}, TRAINS, W)
    got = take(r)
    r.want([s], [(0, 0), (0, 2)], {}, TRAINS, W)
    raw = take(r)
    assert np.allclose(got[0, 0].mean, 0) and np.allclose(got[0, 2].mean, (raw[0, 2].mean - raw[0, 0].mean) / 2, atol=0.01) and np.ptp(raw[0, 2].mean) > 1


def test_nothing_is_read_while_something_is_recorded(tmp_path):
    lfp(tmp_path)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    busy = [True]
    r = SignalResponses(lambda: busy[0])
    r.want([s], [(0, 0)], {}, TRAINS, W)
    time.sleep(0.5)
    assert r.share == 0 and r.take() is None
    busy[0] = False
    assert take(r)[0, 0].count == 9


def test_a_table_with_times_of_its_own(tmp_path):
    """Values that do not come regularly. The baseline is that of real values from before the trigger."""
    class Table(trace.Timed):
        path, kind, channels = tmp_path / "table", "Camera", [("Pupil", "px")]

        def __init__(self, at, values):
            self._fill(at[:, None], values[:, None])
    t = np.sort(np.random.default_rng(1).uniform(0, 60, 1800))
    s = Table(t, 20.0 + 5 * (((t - 3) % 6 < 2) & (t >= 3)))
    r = SignalResponses()
    r.want([s], [(0, 0)], {}, TRAINS, W)
    a = take(r)[0, 0]
    assert a.count == 9 and np.allclose(a.mean[(a.t > 0.3) & (a.t < 1.7)], 5) and np.allclose(a.mean[a.t < -0.3], 0)


# ------------------------------------------------------------------ frames that are read for it
def movie(folder, base="S1-T5", seconds=60):
    """The left half answers each train with 20 %, the right one with -10 %."""
    w = WidWriter(folder / f"{base}_ch525.wid")
    t = np.arange(seconds * FPS) / FPS
    on = ((t - 3) % 6 < 1) & (t >= 3) & (t < 57)
    for k in range(len(t)):
        w.write(np.concatenate([np.full((40, 30), 1000 + 200 * on[k]), np.full((40, 30), 1000 - 100 * on[k])], axis=1).astype(np.uint16))
    w.close()
    (folder / f"{base}_ch525.wii").write_text(f"FrameRate = {FPS}\n")


def test_the_frames_around_the_triggers_are_read_whatever_the_step_is(tmp_path):
    movie(tmp_path)
    p, r = Player(), Region("R1", "rect", 10, 20, width=6, height=6)
    try:
        p.set_step(100)
        p.open(find_recordings(tmp_path)[0])
        p.set_regions([r])
        until(lambda: (t := p.trace(0, r)) is not None and not t.missing(100))
        frames, lead = frames_around(TRAINS, FPS, 1200, W)
        assert frames.shape == (9, 61) and lead == 20 and frames[0, lead] == 60
        p.set_also(frames)
        t = p.trace(0, r)
        until(lambda: t.share(p.also) == 1)
        time.sleep(0.1)
        assert set(np.flatnonzero(t.done)) == set(range(0, 1200, 100)) | set(frames.ravel())  # and no others
        got = of_trace(np.where(t.done, t.values, np.nan), FPS, TRAINS, W)
        assert got.count == 9 and np.allclose(got.mean, 0.2 * ((got.t >= 0) & (got.t < 1)))
        p.open(find_recordings(tmp_path)[0])
        assert not len(p.also)
    finally:
        p.shutdown()


# ------------------------------------------------------------------ the data viewer
ESTIM = "module,signal,on_s,off_s,shape,volts,current_ua\n"


def pulses(folder, base="S1-T5"):
    (folder / f"{base}_stim.csv").write_text("on_s,off_s\n" + "".join(f"{t},{t + 0.1}\n" for t in PULSES))
    (folder / f"{base}_estim.csv").write_text(ESTIM + "tms,trigger,20.0,20.1,ttl,,\n")


def test_responses_beside_the_traces(window, tmp_path):  # noqa: F811
    w, page, q = window, window.playback, window.playback.responses
    movie(tmp_path)
    lfp(tmp_path)
    pulses(tmp_path)
    shown(w, page, lambda: page.ephys.data and page.files.paths)
    assert page.below.isHidden() and page.hint.text().startswith("There are other signals")
    page.traces_btn.click()
    assert q.button.isVisible() and not q.row.isVisible() and not q.plots[0].isVisible() and not len(page.player.also)
    page.regions[:] = [Region("R1", "rect", 10, 20, width=6, height=6), Region("R2", "rect", 45, 20, width=6, height=6)]
    page._regions_changed()
    q.button.click()

    def ready():
        w.pump(0.3)
        return q.status.text().startswith("Mean of")
    until(lambda: ready() and "left out" not in q.status.text())  # traces are read step by step: at first some triggers are still without them
    assert q.row.isVisible() and q.plots[0].isVisible() and q.signals.isVisible()
    assert [q.around.itemText(k) for k in range(q.around.count())] == [page.stim_strips["dff"].rows[0].name, "TMS"]
    assert q.status.text() == ("Mean of 9 triggers and its standard error, compared with the baseline (shaded); 27 pulses in 9 trains.")
    for i, size in ((0, 0.2), (1, -0.1)):
        r = q.of_images[0, i]
        assert np.allclose(r.mean, size * ((r.t >= 0) & (r.t < 1)), atol=1e-6)
    (lfp1,), axis = q.of_signals.values(), q.signals.getPlotItem().getAxis("left")
    assert lfp1.mean[(lfp1.t > 0.1) & (lfp1.t < 0.4)] == pytest.approx(100, abs=1) and axis.labelText == "Change of CH1 (µV)"
    assert q.plots[0].getPlotItem().getAxis("left").labelText == "ch525 ΔF/F"
    # another baseline, by hand
    q.fields["from_s"].setValue(5.7)
    until(ready)
    assert q.of_images[0, 0].mean[-1] < -0.01 and "The baseline of 8 triggers has pulses of the train before in it" in q.status.text()
    q.fields["to_s"].setValue(6)
    assert q.status.text() == "The baseline has to begin before it ends."
    q.fields["to_s"].setValue(0)
    q.fields["from_s"].setValue(1)
    # with a shorter interval every pulse counts, not only the first of its train
    q.fields["interval_s"].setValue(0.05)
    until(ready)
    assert q.of_images[0, 0].count == 27 and "27 triggers" in q.status.text()
    q.fields["interval_s"].setValue(2)
    # another trigger
    q.around.setCurrentIndex(1)
    q.around.activated.emit(1)
    until(ready)
    assert q.status.text().startswith("Mean of 1 trigger and") and q.of_images[0, 0].count == 1
    # several signals stand under each other
    page.ephys.channel.choose(list(page.ephys.names))
    page.ephys.channel._tell()
    until(lambda: ready() and len(q.of_signals) == 3)
    assert [words for _, words in q.signals.getPlotItem().getAxis("left")._tickLevels[0]] == ["CH1", "CH2", "CH3"] and len(set(q.scales.values())) == 1
    assert w.cfg["display"]["responses"] == {**SETTINGS, "on": True, "around": "TMS", "from_s": 1.0}
    page.ephys.below_btn.click()
    w.pump(0.3)
    assert not q.signals.isVisible() and q.plots[0].isVisible()
    q.button.click()
    assert not q.row.isVisible() and not q.plots[0].isVisible() and not len(page.player.also)


def test_without_images_and_without_triggers(window, tmp_path):  # noqa: F811
    w, page, q = window, window.playback, window.playback.responses
    w.cfg["display"]["responses"]["on"] = True
    q.button.setChecked(True)
    eeg(tmp_path)  # its digital input 1 goes high once per second
    shown(w, page, lambda: page.files.paths and q.on)
    until(lambda: w.pump(0.3) or q.status.text().startswith("Mean of"))
    assert q.around.currentText() == "EEG input 1" and q.signals.isVisible() and not q.plots[0].isVisible() and len(q.of_signals) == 8
    movie(tmp_path, "S1-T6", seconds=10)
    page.open(str(tmp_path / "S1-T6_ch525.wid"))
    until(lambda: w.pump(0.1) or (page._rec is not None and page._rec.base == "S1-T6"))
    w.pump(0.5)
    assert not q.button.isVisible() and not q.row.isVisible() and not q.plots[0].isVisible() and not q.signals.isVisible()
