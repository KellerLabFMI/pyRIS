"""Filters and references for the ephys signals in the Data viewer: what they compute, how the reader uses them piece by piece, and the choice on the page."""

import time

import numpy as np
import pytest
from labstyle import COLOR
from test_acquire_layout import window  # noqa: F401
from test_ephys_traces import EEG, aux, eeg, ephys, images, shown

from pyris.engine.ephys import oefile, trace
from pyris.engine.ephys.filters import READY, START, Filter, settings

LFP, SPIKES = Filter(*READY["lfp"]), Filter(*READY["spikes"])


def twice(x, f, rate):
    """filtfilt(butter(2, ...)) of SciPy, one after the other for the band and the notch."""
    from scipy.signal import butter, sosfiltfilt
    y = np.asarray(x, np.float64)
    if f.low or f.high:
        limits, kind = ((f.low, f.high), "bandpass") if f.low and f.high else (f.low, "highpass") if f.low else (f.high, "lowpass")
        y = sosfiltfilt(butter(2, limits, kind, fs=rate, output="sos"), y)
    return sosfiltfilt(butter(2, (f.notch - 1, f.notch + 1), "bandstop", fs=rate, output="sos"), y) if f.notch else y


# ------------------------------------------------------------------ what they compute
@pytest.mark.parametrize("rate", [30000, 1000])
@pytest.mark.parametrize("f", [LFP, Filter(300, 450), Filter(high=300), Filter(low=1), Filter(notch=50), Filter(4, 12, 50)], ids=lambda f: f.words)
def test_a_filter_gives_what_filtfilt_gives(f, rate):
    n = 12 * rate
    x = np.random.default_rng(1).normal(0, 100, n) + 500 * np.sin(2 * np.pi * 0.2 * np.arange(n) / rate) + 200 * np.sin(2 * np.pi * 50 * np.arange(n) / rate)
    ours, middle = f(x[None].astype(np.float32), rate)[0], slice(5 * rate, 7 * rate)
    assert f.lead_s < 5 and np.allclose(ours[middle], twice(x, f, rate)[middle], atol=0.02)


def test_half_is_left_at_the_limits_and_nothing_is_moved_in_time():
    rate, t = 2000, np.arange(40000) / 2000

    def left(f, hz):
        x = np.sin(2 * np.pi * hz * t)
        y, middle = f(x[None].astype(np.float32), rate)[0], slice(16000, 24000)
        share = float(y[middle] @ x[middle] / (x[middle] @ x[middle]))
        assert np.allclose(y[middle], share * x[middle], atol=1e-3)  # the same sine, only smaller
        return share
    band = Filter(1, 300)
    assert left(band, 1) == pytest.approx(0.5, abs=0.01) and left(band, 300) == pytest.approx(0.5, abs=0.01) and left(band, 20) > 0.99
    assert left(Filter(low=10), 1) < 0.001 and left(Filter(high=10), 100) < 0.001
    assert left(Filter(notch=50), 50) < 0.001 and left(Filter(notch=50), 45) > 0.99 and left(Filter(notch=50), 100) > 0.99


def test_what_was_chosen_becomes_a_filter():
    assert settings(None) == settings({"kind": "?", "low_hz": -1, "high_hz": "x", "notch": "yes"}) == START
    assert not any(Filter.of({}, 1000)) and not any(Filter.of({"kind": "none", "low_hz": 500, "high_hz": 5}, 1000))
    assert Filter.of({"kind": "lfp", "low_hz": 7}, 30000) == (1, 300, 0, ())
    assert Filter.of({"kind": "low", "low_hz": 500, "high_hz": 100, "notch": True}, 30000) == (0, 100, 50, ())
    assert Filter.of({"kind": "high", "low_hz": 500, "high_hz": 100}, 30000) == (500, 0, 0, ())
    assert Filter.of({"kind": "band", "low_hz": 4, "high_hz": 12.5}, 30000).words == "4 to 12.5 Hz"
    # what the samples cannot have
    assert Filter.of({"kind": "spikes"}, 10000).words == "from 300 Hz" and not any(Filter.of({"notch": True}, 100))
    for chosen, rate, words in (({"kind": "band", "low_hz": 300, "high_hz": 300}, 30000, "300 Hz is not below 300 Hz"),
                                ({"kind": "spikes"}, 500, "nothing above 250 Hz")):
        with pytest.raises(ValueError, match=words):
            Filter.of(chosen, rate)


def test_what_was_chosen_becomes_a_reference():
    there = {"CH1": 0, "CH2": 1, "CH4": 3}
    assert Filter.of({"reference": " All "}, 1000, there) == (0, 0, 0, (0, 1, 3)) and Filter.of({"reference": "all"}, 1000, there).words == "less the mean of 3"
    f = Filter.of({"kind": "lfp", "reference": "CH4, CH1,CH4,"}, 30000, there)
    assert f == (1, 300, 0, (0, 3)) and f.words == "less the mean of 2, 1 to 300 Hz"
    assert Filter.of({"reference": "CH2"}, 1000, there).words == "less one electrode"
    assert not any(Filter.of({"reference": "all"}, 1000)) and not any(Filter.of({"reference": 5}, 1000, there))  # a cell has none
    with pytest.raises(ValueError, match="there is no electrode CH3"):
        Filter.of({"reference": "CH1, CH3"}, 1000, there)


# ------------------------------------------------------------------ the reader
@pytest.fixture
def recording(tmp_path, monkeypatch):
    """100 s of three electrodes and an input, at 2 kHz, filtered in pieces of about 4 s."""
    monkeypatch.setattr(trace, "SHORTEST", 1 << 13)
    rate, n = 2000, 200_100
    t, rng = np.arange(n) / rate, np.random.default_rng(2)
    x = rng.normal(0, 200, (n, 4)) + 3000 * np.sin(2 * np.pi * 0.1 * t)[:, None] + 1000 * np.sin(2 * np.pi * 50 * t)[:, None]
    x[:, 3] = np.where(t % 2 < 1, 10000, 0)
    channels = [*({"name": f"CH{k + 1}", "units": "uV", "per_bit": 0.5} for k in range(3)), {"name": "ADC1", "units": "V", "per_bit": 0.001}]
    w = oefile.StreamWriter(tmp_path / "S1-T5", "EEG", rate, channels, 0, "made up", "EEG", rise=0)
    w.write(x.round().astype(np.int16))
    w.close(n)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    s.raw = np.fromfile(s.path, "<i2").reshape(-1, 4)
    return s


def steps(reader, *want):
    """Does in this thread what the reader does in its own. After each step: how much of the screen is there."""
    reader._begin((tuple(want[0]), *want[1:]))
    data = reader.source.data()
    while reader._go_on(data):
        yield reader._share()


def drawn(reader):
    return reader._read(reader.source.data(), *reader._last)


@pytest.mark.parametrize("f", [Filter(4, 40), Filter(high=40, notch=50), Filter(low=300)], ids=lambda f: f.words)
def test_the_pieces_are_those_of_the_whole_signal(recording, f):
    s, r = recording, trace.Reader(recording)
    whole = twice(s.raw[:, 1], f, s.rate) * 0.5
    list(steps(r, (0, 1, 3), -1.0, 200.0, 300, {1: f}))
    got = drawn(r)
    inner = slice(4, -4)  # filtfilt sees the ends of the file a little differently
    t, y = got[1]
    k = np.round(t * s.rate).astype(int)
    step = 2 * (k[1:][k[1:] > k[0]][0] - k[0]) // 2
    low, high = ([of(whole[max(0, m - step // 2):m + step // 2]) for m in k[::2]] for of in (np.min, np.max))
    assert len(y) >= 200 and np.allclose(y[::2][inner], low[inner], atol=0.05) and np.allclose(y[1::2][inner], high[inner], atol=0.05)
    # those that are not filtered are as they were, and an input never is
    plain = trace.Reader(s)
    list(steps(plain, (0, 1, 3), -1.0, 200.0, 300, {}))
    for c in (0, 3):
        assert np.array_equal(got[c][1], drawn(plain)[c][1]) and np.array_equal(got[c][0], drawn(plain)[c][0])
    assert s.signals() == {"uV": [0, 1, 2]}


@pytest.mark.parametrize("first_s", [0.0, 40.0, 99.05])
def test_a_short_stretch_has_the_same_values(recording, first_s):
    s, r, f = recording, trace.Reader(recording), Filter(4, 40)
    list(steps(r, (0, 1), first_s, first_s + 1, 4000, {0: f, 1: f}))
    t, y = drawn(r)[1]
    whole, at = twice(s.raw[:, 1], f, s.rate) * 0.5, round(first_s * s.rate)
    away = round(f.lead_s * s.rate)  # so far from the ends of the file, that filtfilt sees a little differently
    kept = slice(away if at == 0 else 0, 2000 - (away if first_s > 99 else 0))
    assert len(y) == 2000 and t[0] == first_s and np.allclose(y[kept], whole[at:at + 2000][kept], atol=0.1) and np.ptp(y[kept]) > 20


@pytest.mark.parametrize("less", [(0, 1, 2), (1,), (0, 2)])
def test_the_reference_is_taken_off_as_in_the_live_view(recording, less):
    from pyris.engine.ephys.settings import ELECTRODES
    from pyris.engine.ephys.view import Samples
    s, n = recording, len(recording.raw)
    cfg = {**ELECTRODES, "channels": [*ELECTRODES["channels"][:3], ELECTRODES["channels"][32]], "reference": ", ".join(f"CH{k + 1}" for k in less)}
    live = Samples(cfg, s.rate, s.per_bit, lambda first, n, columns=None: s.raw[first:first + n][:, slice(None) if columns is None else columns])
    whole, r, f = live.values(0, n) * s.per_bit, trace.Reader(s), Filter(less=less)
    list(steps(r, (0, 1, 3), 40.0, 41.0, 5000, {0: f, 1: f}))
    for c, (t, y) in drawn(r).items():  # single samples
        assert t[0] == 40 and np.allclose(y, whole[80000:82000, c], atol=1e-3)
    list(steps(r, (0, 1, 3), 0.0, 100.05, 1500, {0: f, 1: f}))
    bins = whole[:n // 256 * 256].reshape(-1, 256, 4)
    for c, (_, y) in drawn(r).items():  # the lowest and the highest ones of the whole recording
        assert np.allclose(y[::2][:len(bins)], bins[:, :, c].min(axis=1), atol=1e-3) and np.allclose(y[1::2][:len(bins)], bins[:, :, c].max(axis=1), atol=1e-3)
    # with a filter it is taken off first, which gives the same as afterwards
    both = Filter(4, 40, less=less)
    list(steps(r, (0,), 40.0, 41.0, 5000, {0: both}))
    assert np.allclose(drawn(r)[0][1], twice(whole[:, 0], both, s.rate)[80000:82000], atol=0.1)


def test_electrodes_with_other_steps_of_the_converter(recording):
    s = recording
    s.per_bit = np.array([0.5, 0.25, 1.0, 0.001])
    data, f = s.raw * s.per_bit, Filter(less=(1, 2))
    got = f.taken(s, s.raw, 1000, 3000, [0, 2]) * s.per_bit[[0, 2]][:, None]
    assert np.allclose(got, (data[1000:3000, [0, 2]] - data[1000:3000, 1:3].mean(axis=1, keepdims=True)).T, atol=1e-2)


def test_at_the_ends_of_the_file_a_filter_sees_no_step(tmp_path):
    n, rate = 20000, 1000
    x = np.stack([np.full(n, -13000), np.linspace(0, 20000, n)], axis=1).round().astype(np.int16)
    w = oefile.StreamWriter(tmp_path / "S1-T5", "EEG", rate, EEG[:2], 0, "made up", "EEG", rise=0)
    w.write(x)
    w.close(n)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    r = trace.Reader(s)
    list(steps(r, (0, 1), 0, 20, 50000, {0: Filter(high=30), 1: Filter(high=30)}))
    for c in (0, 1):
        assert np.allclose(drawn(r)[c][1], x[:, c] * 0.195, atol=0.5)
    list(steps(r, (0, 1), 0, 20, 50000, {0: Filter(low=1), 1: Filter(low=1)}))
    assert max(abs(y).max() for _, y in drawn(r).values()) < 1


def test_what_is_on_the_screen_comes_first(recording, monkeypatch):
    r, f, order = trace.Reader(recording), Filter(4, 40), []
    size = r._size(f)
    do = r._filter
    monkeypatch.setattr(r, "_filter", lambda data, f, piece, channels: (order.append(piece), do(data, f, piece, channels)))
    shares = list(steps(r, (0, 1), 60.0, 80.0, 100, {0: f, 1: f}))
    seen = list(range(int(60 * 2000 / 256) // size, -(-int(np.ceil(80 * 2000 / 256)) // size)))
    assert len(seen) > 2 and order[:len(seen)] == seen and sorted(order) == list(range(-(-r.bins // size)))
    assert shares[:len(seen)] == pytest.approx([(k + 1) / len(seen) for k in range(len(seen))]) and set(shares[len(seen):]) == {1.0}
    # and once it is there, nothing is computed again
    order.clear()
    list(steps(r, (0, 1), 0.0, 100.0, 100, {0: f, 1: f}))
    assert order == []


def test_each_step_is_short_and_shows_what_is_there(recording, monkeypatch):
    """A recording that begins waits for no more than one of them."""
    s, r, f, sizes = recording, trace.Reader(recording), Filter(4, 40), []
    monkeypatch.setattr(trace, "FILTERED", 10000)
    do = r._around
    monkeypatch.setattr(r, "_around", lambda data, first, n, channels, f: (sizes.append((n, len(channels))), do(data, first, n, channels, f))[1])
    for first, last, most in ((0.0, 100.0, 100), (50.0, 51.0, 4000)):
        there = [(share, set(drawn(r))) for share in steps(r, (0, 1, 2), first, last, most, {c: f for c in (0, 1, 2)})]
        assert there[0][0] < 1 and there[0][1] < {0, 1, 2} and there[-1] == (1.0, {0, 1, 2})  # without the signals of which nothing is filtered yet
    assert all(channels == 1 or n * channels <= 10000 for n, channels in sizes) and {channels for _, channels in sizes} == {1, 2}


def test_nothing_is_filtered_while_a_recording_runs(recording, monkeypatch):
    busy, r, f, begun = [False], None, Filter(4, 40), []
    r = trace.Reader(recording, lambda: busy[0])
    do = r._filter

    def first_only(*what):
        do(*what)
        begun.append(1)
        busy[0] = True  # a recording begins
    monkeypatch.setattr(r, "_filter", first_only)
    r.want((0,), 0.0, 100.0, 100, {0: f})
    end = time.monotonic() + 10
    while not begun:
        assert time.monotonic() < end
        time.sleep(0.01)
    time.sleep(0.4)
    assert len(begun) == 1 and not r.error
    monkeypatch.setattr(r, "_filter", do)
    busy[0] = False
    while r.share < 1:
        assert time.monotonic() < end and not r.error, r.error
        time.sleep(0.01)
    r.close()


def test_a_long_piece_does_not_hold_up_a_recording_or_another_filter(recording, monkeypatch):
    """It is read in parts, and given up between two of them."""
    s, one, other, read = recording, Filter(4, 40), Filter(low=300), []
    monkeypatch.setattr(trace, "AT_ONCE", 1000 * 2 * 4)  # 1000 samples of four channels

    class Data:
        def __getitem__(self, part):
            read.append(part)
            if len(read) == 3:
                begins()
            return s.raw[part]
    for begins, goes_on in ((lambda: setattr(r, "busy", lambda: True), lambda: setattr(r, "busy", lambda: False)),
                            (lambda: r.want((0,), 0.0, 100.0, 100, {0: other}), lambda: setattr(r, "_want", None))):
        r = trace.Reader(s)
        monkeypatch.setattr(r, "_thread", "this one")  # it is not begun
        r._begin(((0,), 0.0, 100.0, 100, {0: one}))
        read.clear()
        assert r._go_on(Data()) and len(read) == 3 and r._share() == 0  # nothing more was read, and the piece is still missing
        goes_on()
        assert r._go_on(Data()) and r._share() > 0
        # a wish for another stretch with the same filter waits until it is done
        r._begin(((0,), 0.0, 100.0, 100, {0: one}))
        r.want((0,), 50.0, 60.0, 100, {0: one})
        there = r._share()
        assert r._go_on(Data()) and r._share() > there


def test_the_newest_filter_counts(recording):
    r, one, other = trace.Reader(recording), Filter(4, 40), Filter(low=300)
    half = steps(r, (0, 1), 0.0, 100.0, 100, {0: one, 1: one})
    for _ in range(3):
        next(half)
    list(steps(r, (0, 1), 0.0, 100.0, 100, {0: other}))
    assert {f for _, f in r._filtered} == {other}  # the values of the one before are forgotten
    fresh = trace.Reader(recording)
    list(steps(fresh, (0, 1), 0.0, 100.0, 100, {0: other}))
    for c in (0, 1):
        assert np.array_equal(drawn(r)[c][1], drawn(fresh)[c][1])


# ------------------------------------------------------------------ the page
def pick(row, kind):
    row.kind.setCurrentIndex(row.kind.findData(kind))
    row.kind.activated.emit(row.kind.currentIndex())


def read(w, e):
    """Wait until what is on the screen is there."""
    w.pump(0.1)
    end = time.monotonic() + 15
    while any(r.share < 1 or r._want or r._got for r in e.readers):
        assert time.monotonic() < end, e.status.text()
        w.pump(0.05)
    w.pump(0.2)


def test_the_filters_on_the_page(window, tmp_path):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    f = e.filter
    images(tmp_path)
    eeg(tmp_path)
    ephys(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    shown(w, page, lambda: e.data)
    page.traces_btn.click()
    assert f.isVisible() and f.text() == "Reference and filter" and w.cfg["display"]["ephys_traces"]["filters"] == {}
    assert [r.words for r in f.rows.values()] == ["EEG", "Vm", "Im"] or [r.words for r in f.rows.values()] == ["Vm", "Im", "EEG"]
    e.channel.choose(["EEG CH2", "EEG CH8", "patch Vm"])
    e.channel._tell()
    read(w, e)
    raw = {n: e.data[e.names[n]][1] for n in ("EEG CH2", "EEG CH8", "patch Vm")}
    f.click()
    row = f.rows["EEG uV"]
    assert f.box.isVisible() and row.kind.currentData() == "none" and not (row.low.isVisible() or row.high.isVisible())
    # 2 Hz is left and 8 Hz is not, and the cell is as before
    pick(row, "low")
    row.high.setValue(4)
    assert row.high.isVisible() and not row.low.isVisible() and row.high_words.text() == "up to" and f.text() == "EEG up to 4 Hz"
    read(w, e)
    peak = {n: float(np.nanmax(np.abs(e.data[e.names[n]][1]))) for n in raw}
    assert peak["EEG CH2"] == pytest.approx(100 / (1 + 0.5 ** 4), rel=0.02) and peak["EEG CH8"] == pytest.approx(100 / (1 + 2 ** 4), rel=0.02)
    assert np.array_equal(e.data[e.names["patch Vm"]][1], raw["patch Vm"], equal_nan=True)
    assert "EEG: 200 µV from one line to the next" in e.status.text()
    # a ready-made one fills in its limits, and is a band-pass as soon as one of them is changed
    pick(row, "lfp")
    assert (row.low.value(), row.high.value(), row.kind.currentText()) == (1, 300, "LFP, 1 to 300 Hz") and row.high_words.text() == "to"
    row.low.setValue(6)
    assert row.kind.currentData() == "band" and row.kind.currentText() == "Band-pass" and f.text() == "EEG 6 to 300 Hz"
    row.notch.click()
    assert "EEG: 6 to 300 Hz, no 50 Hz" in f.toolTip() and "files are not changed" in f.toolTip()
    # limits that make no sense
    row.high.setValue(5)
    w.pump(0.1)
    assert row.error.isVisible() and row.low.property("state") == "error" and "Vm" not in f.text() and f.of("EEG uV") is None
    read(w, e)
    assert e.status.text().startswith("EEG is drawn as it was recorded: 6 Hz is not below 5 Hz. Lined up by ")
    assert e.status._dot._dot.color.name() == COLOR["warning"].lower()
    assert np.allclose(e.data[e.names["EEG CH2"]][1], raw["EEG CH2"])
    row.high.setValue(7)
    assert not row.error.isVisible() and row.low.property("state") != "error"
    # the potential of a cell has a filter of its own, and it goes over the images filtered, too
    pick(f.rows["patch mV"], "high")
    assert f.of("patch mV") == (1, 0, 0, ()) and f.of("patch pA") is None and f.text() == "EEG, Vm" and "Vm: from 1 Hz" in f.toolTip()
    f.box.hide()
    e.channel.choose(["patch Vm"])
    e.channel._tell()
    e.over_btn.click()
    read(w, e)
    over = e.overlays[page.plots[0, "dff"]].lines[0].getData()[1]
    assert np.nanmax(raw["patch Vm"]) - np.nanmin(raw["patch Vm"]) >= 300 and np.array_equal(over, e.lines["dff"].getData()[1], equal_nan=True)
    assert abs(np.nanmean(over)) < abs(np.nanmean(raw["patch Vm"]))
    # all of it is kept for the next recording, and no file was touched
    assert w.cfg["display"]["ephys_traces"]["filters"] == {"EEG uV": {"kind": "band", "low_hz": 6.0, "high_hz": 7.0, "notch": True, "reference": ""},
                                                           "patch mV": {"kind": "high", "low_hz": 1.0, "high_hz": 300.0, "notch": False, "reference": ""}}
    page.open(str(tmp_path / "S1-T5_ch525.wid"))
    w.pump(0.3)
    shown(w, page, lambda: e.data)
    assert f.text() == "EEG, Vm" and f.rows["EEG uV"].low.value() == 6
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.name in before} == before


def test_the_reference_on_the_page(window, tmp_path):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    f = e.filter
    images(tmp_path)
    eeg(tmp_path)
    ephys(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    shown(w, page, lambda: e.data)
    page.traces_btn.click()
    w.pump(0.1)
    e.channel.choose(["EEG CH2", "EEG CH8", "patch Vm"])
    e.channel._tell()
    page.plots[0, "mean"].getPlotItem().vb.setXRange(2, 2.3, padding=0)  # single samples
    read(w, e)
    raw = {n: e.data[e.names[n]][1] for n in ("EEG CH2", "EEG CH8", "patch Vm")}
    f.click()
    row = f.rows["EEG uV"]
    assert row.reference.isVisible() and row.reference.currentText() == "Headstage reference (as recorded)" and not row.names.isVisible()
    assert not f.rows["patch mV"].reference.isVisible()  # there is only one of them

    def choose(kind):
        row.reference.setCurrentIndex(row.reference.findData(kind))
        row.reference.activated.emit(row.reference.currentIndex())

    def enter(names):
        row.names.setText(names)
        row.names.editingFinished.emit()
    choose("all")
    assert f.text() == "EEG less the mean of 8" and not row.names.isVisible() and f.of("EEG uV") == (0, 0, 0, tuple(range(8)))
    read(w, e)
    t, y = e.data[e.names["EEG CH2"]]
    of_all = np.mean([100 * np.sin(2 * np.pi * k * (t + 1)) for k in range(1, 9)], axis=0)  # the start trigger came after 1 s
    assert np.allclose(y, 100 * np.sin(2 * np.pi * 2 * (t + 1)) - of_all, atol=0.5) and np.allclose(raw["EEG CH2"] - y, of_all, atol=0.5)
    assert np.array_equal(e.data[e.names["patch Vm"]][1], raw["patch Vm"], equal_nan=True)
    # one alone, and it is flat itself
    choose("some")
    assert row.names.isVisible() and row.names.text() == "CH1" and f.text() == "EEG less one electrode"
    enter("CH2")
    read(w, e)
    assert not e.data[e.names["EEG CH2"]][1].any() and np.allclose(e.data[e.names["EEG CH8"]][1], raw["EEG CH8"] - raw["EEG CH2"], atol=1e-3)
    # one that is not there
    enter("CH2, CH77")
    w.pump(0.1)
    assert row.error.text() == "EEG is drawn as it was recorded: there is no electrode CH77" and f.of("EEG uV") is None
    assert row.names.property("state") == "error" and row.low.property("state") != "error"
    read(w, e)
    assert e.status.text().startswith("EEG is drawn as it was recorded: there is no electrode CH77. ")
    assert np.array_equal(e.data[e.names["EEG CH2"]][1], raw["EEG CH2"])
    enter("")
    assert row.reference.currentData() == "" and not row.names.isVisible() and row.names.property("state") != "error" and f.of("EEG uV") is None
    enter("CH2, CH8")
    pick(row, "low")
    assert f.text() == "EEG" and "EEG: less the mean of 2, up to 300 Hz" in f.toolTip()
    f.box.hide()
    page.open(str(tmp_path / "S1-T5_ch525.wid"))
    w.pump(0.3)
    shown(w, page, lambda: e.data)
    assert f.rows["EEG uV"].names.text() == "CH2, CH8" and f.of("EEG uV") == (0, 300, 0, (1, 7))
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.name in before} == before


def test_signals_that_are_no_electrodes_have_no_filter(window, tmp_path):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    aux(tmp_path)
    w.cfg["ephys_folders"] = str(tmp_path)
    shown(w, page, lambda: e.data)
    assert e.channel.isVisible() and not e.filter.isVisible() and e.filter_keys == {}


def test_the_row_leaves_the_plots_their_room(window, tmp_path):  # noqa: F811
    """Long words stand below the choices, short ones beside them."""
    w, page, e = window, window.playback, window.playback.ephys
    eeg(tmp_path)
    ephys(tmp_path)
    w.resize(1366, 728)
    shown(w, page, lambda: e.data)
    for r in e.filter.rows.values():
        pick(r, "band")
        r.notch.click()
    read(w, e)
    assert e.filter.text() in ("EEG, Vm, Im", "Vm, Im, EEG") and e.row.minimumSizeHint().width() < 800
    assert e.status.y() > e.filter.geometry().bottom() and e.row.height() < 90 and e.plots["dff"].height() > 200
    e.channel.choose(["patch Vm"])
    e.channel._tell()
    read(w, e)
    assert e.status.text() == "Lined up by the start trigger and its end." and e.status.x() > e.filter.geometry().right() and e.row.height() < 45
