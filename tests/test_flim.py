"""Fluorescence lifetimes: records, places in the image, decays, the recording with a simulated unit, and the units of PicoQuant with a stand-in for their library."""

import ctypes
import os
import time
from dataclasses import replace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import light, make

from pyris import drivers, rigs
from pyris.drivers import catalogue
from pyris.drivers.lifetime import simulated as sim
from pyris.engine.config import load_config
from pyris.engine.playback import Region
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.flim import decay, offline, ptu
from pyris.engine.twophoton.flim.images import Collector, masks
from pyris.engine.twophoton.flim.records import Decoder, Lines, Placer, encode, raster_of
from pyris.engine.twophoton.scan import make_plan


def pieces(records, rng, n=7):
    """As a unit gives them: cut anywhere."""
    return np.split(records, np.sort(rng.integers(0, len(records), n)))


# ------------------------------------------------------------------ records
def test_records_come_back_as_they_were():
    rng = np.random.default_rng(1)
    pulse = np.sort(rng.integers(0, 300_000, 5000))
    pulse[2000:] += 5_000_000  # a long pause: one record says several overflows
    dtime, source = rng.integers(0, 1 << 15, 5000), rng.integers(0, 60, 5000)
    special = rng.random(5000) < 0.05
    source = np.where(special, rng.integers(1, 16, 5000), source)
    d, got = Decoder(), []
    for r in pieces(encode(pulse, dtime, source, special), rng, 40):
        got.append(d.feed(r))
    for name, wanted in (("pulse", pulse[~special]), ("dtime", dtime[~special]), ("input", source[~special]), ("marker", pulse[special]), ("bits", source[special])):
        assert np.array_equal(np.concatenate([getattr(b, name) for b in got]), wanted), name
    before = np.concatenate([b.before + sum(len(x.pulse) for x in got[:k]) for k, b in enumerate(got)])
    assert np.array_equal(before, np.cumsum(~special)[special])


# ------------------------------------------------------------------ places
def scene(tmp_path, **lifetime):
    cfg = make(tmp_path)
    cfg["scan"]["resonance_hz"] = 12000
    cfg["acquisition"].update(roi=None, layers=1)
    cfg["lifetime"].update(lifetime)
    return cfg, make_plan(cfg)


def unit_of(cfg, resolution=25.0, divider=1):
    return {"resolution_ps": resolution, "divider": divider, "line_marker": cfg["lifetime"]["line_marker"], "frame_marker": cfg["lifetime"]["frame_marker"]}


def stripes(plan):
    out = np.zeros(plan.shape)
    out[20:60, 100:103] = 1.0
    out[200:220, 640:700] = 0.5
    out[390:, 5:9] = 0.8
    return out


def collect(cfg, plan, records, unit, sync=80e6, regions=(), sine=False):
    raster = raster_of(plan, cfg["digitizer"], 0, cfg["lifetime"], sine)
    d, p = Decoder(), Placer(plan, raster, unit, sync)
    c = Collector(plan, decay.Clock(unit["resolution_ps"], 1e9 / sync, unit["divider"]), [0, None], masks(regions, plan), None)
    for r in pieces(records, np.random.default_rng(0)):
        placed = p.feed(d.feed(r))
        if placed is not None:
            c.add(placed)
    return c.view(), p


def taken(cfg, plan, image, bound=0.0, sync=80.0, frames=4, resolution=25.0, drop=(), half=False, mirror_hz=12000.7, frame_marks=False):
    """Records of a scan. half: the unit times every second laser pulse. mirror_hz: the mirror is not as fast as the settings say, and never in step with the laser."""
    rng = np.random.default_rng(3)
    raster = replace(raster_of(plan, cfg["digitizer"], 0, cfg["lifetime"]), line_us=1e6 / (2 * mirror_hz))
    n = frames * plan.swept_lines
    made, late = sim.photons(rng, image, np.full(plan.shape, bound), plan, raster, 0, n, sync)
    lines = np.arange(n) * raster.line_us
    marks = lines[::plan.swept_lines] if frame_marks else ()
    lines = np.delete(lines, list(drop))
    pulse, dtime, what, special = sim.records(made, late, lines, 1, sync, resolution, 0, marks, 2)
    if half:  # a time counts from the last pulse with an even number
        dtime = dtime + np.where(special == 0, pulse % 2, 0) * round(1e6 / sync / resolution)
        pulse = pulse // 2 * (2 if half == "all" else 1)
    return encode(pulse, dtime, what, special), len(late)


def test_photons_are_at_their_pixels(tmp_path):
    cfg, plan = scene(tmp_path)
    image = stripes(plan)
    records, n = taken(cfg, plan, image, frames=40)
    view, placer = collect(cfg, plan, records, unit_of(cfg))
    got = view.counts[0]
    assert got.sum() > 0.985 * n and placer.missed == 0 and view.scans == pytest.approx(40)
    assert got[image == 0].sum() < 0.03 * n  # hardly any in a pixel beside its own
    full, half, last = got[20:60, 100:103].mean(), got[200:220, 640:700].mean(), got[390:, 5:9].mean()
    assert half / full == pytest.approx(0.5, abs=0.04) and last / full == pytest.approx(0.8, abs=0.1)


@pytest.mark.parametrize("divider", [1, 2, 4])
def test_no_stripes_and_no_false_lifetimes_at_edges(tmp_path, divider):
    """A pixel lasts 1.6 laser pulses. Were lines counted in whole pulses, some pixels would always get two of them and others one; were photons placed by their
    arrival, the late ones would be in the next pixel. Both would show here."""
    cfg, plan = scene(tmp_path)
    image = np.zeros(plan.shape)
    image[30:370, 100:103], image[30:370, 300:600] = 4.0, 0.25
    records, _ = taken(cfg, plan, image, frames=30)
    if divider > 1:
        records = timed(records, divider)
    view, placer = collect(cfg, plan, records, unit_of(cfg, divider=divider))
    n = view.counts[0][30:370].sum(axis=0)
    flat = n[305:595]
    assert flat.std() / flat.mean() < 1.4 / np.sqrt(flat.mean())  # nothing but the noise of the photons
    assert n[98] + n[104] < 0.01 * n[101] and n[100:103].std() < 0.03 * n[101]
    w = view.clock.omega
    for x in (100, 101, 102):
        g, s = (np.nansum(a[0][30:370, x] * view.counts[0][30:370, x]) / n[x] for a in (view.g, view.s))
        assert decay.tau_of(*decay.corrected(g, s, decay.Response(sim.T0_NS, sim.SIGMA_NS), w), w) == pytest.approx(sim.FREE_NS, abs=0.1), x


def timed(records, divider, res=500):
    """As a unit whose divider lets only some laser pulses through, and that counts only those."""
    b = Decoder().feed(records)
    special = np.concatenate([np.zeros(len(b.pulse), int), np.ones(len(b.marker), int)])
    pulse = np.concatenate([b.pulse, b.marker])
    dtime = np.concatenate([b.dtime + (b.pulse % divider) * res, np.zeros(len(b.marker), int)])
    order = np.lexsort((1 - special, pulse))
    return encode(pulse[order] // divider, dtime[order], np.concatenate([b.input, b.bits])[order], special[order])


def test_the_exact_time_of_a_line():
    """Lines begin anywhere between two laser pulses; the unit tells only the pulse before. The two directions need not be evenly apart."""
    lines, number = Lines(3333.0), np.arange(6000)
    real = 17.3 + number * 3331.871 + np.where(number % 2, 40.6, 0) + 5 * np.sin(number / 4000)
    got = []
    for part in np.array_split(number, 9):
        at = np.floor(real[part]).astype(np.int64)
        got.append(lines.exact(lines.feed(at), at))
    off = np.concatenate(got) - real
    assert np.abs(off).max() < 1 and off[100:].std() < 0.1 and abs(off.mean()) < 0.05


def test_lines_after_the_laser_failed():
    lines = Lines(3333.0)
    at = np.arange(200) * 3333
    assert np.array_equal(lines.feed(at), np.arange(200))
    after = lines.feed(at[-1] + 1200 + np.arange(1, 60) * 3333)  # the counter stood still for a time
    assert lines.lost == 1 and (after[:7] == -1).all() and (np.diff(after[7:]) == 1).all() and after[-1] > 200


@pytest.mark.parametrize("half", ["all", "timed"])
def test_a_unit_that_times_every_second_pulse(tmp_path, half):
    """TimeHarp 260 with an 80 MHz laser. Whether its records count all pulses or only the timed ones shows in the lines."""
    cfg, plan = scene(tmp_path)
    image = stripes(plan)
    records, n = taken(cfg, plan, image, half=half)
    view, placer = collect(cfg, plan, records, unit_of(cfg, divider=2))
    assert placer.pulse_us == pytest.approx(0.0125 if half == "all" else 0.025)
    assert view.counts[0].sum() > 0.97 * n and view.counts[0][image == 0].sum() < 0.05 * n
    assert decay.fit(view.decays[0, 0], view.clock).taus[0] == pytest.approx(sim.FREE_NS, rel=0.03)


def test_missing_line_pulses_do_not_shift_the_image(tmp_path):
    cfg, plan = scene(tmp_path)
    image = stripes(plan)
    whole, n = taken(cfg, plan, image, mirror_hz=12019)
    holes, _ = taken(cfg, plan, image, mirror_hz=12019, drop=(30, 31, 32, 205, 700, 1100))
    a, _ = collect(cfg, plan, whole, unit_of(cfg))
    b, placer = collect(cfg, plan, holes, unit_of(cfg))
    assert placer.missed == 6 and a.counts.sum() > 0.985 * n
    assert np.abs(a.counts - b.counts).sum() < 0.03 * n and np.array_equal(a.counts.sum(axis=2) > 0, b.counts.sum(axis=2) > 0)


def test_a_frame_pulse_corrects_the_lines(tmp_path):
    """Pulses that the time between lines does not show: here the unit begins in the middle of the scan."""
    cfg, plan = scene(tmp_path, frame_marker=2)
    image = stripes(plan)
    records, n = taken(cfg, plan, image, drop=range(10), frame_marks=True)
    view, placer = collect(cfg, plan, records, unit_of(cfg))
    assert placer.slipped >= 1 and view.counts[0][image == 0].sum() < 0.35 * n
    wrong = scene(tmp_path / "x", frame_marker=0) if (tmp_path / "x").mkdir() is None else None
    without, _ = collect(wrong[0], plan, records, unit_of(wrong[0]))
    assert without.counts[0][image > 0].sum() < 0.6 * view.counts[0][image > 0].sum()


def test_pulses_that_are_not_those_of_the_lines_are_refused(tmp_path):
    cfg, plan = scene(tmp_path)
    records, _ = taken(cfg, plan, stripes(plan), drop=range(0, 1600, 2))  # one for each period of the mirror
    view, placer = collect(cfg, plan, records, unit_of(cfg))
    assert view is None and "every 83.3 µs" in placer.problem and "41.7 µs" in placer.problem


def test_places_as_the_mirror_moves(tmp_path):
    cfg, plan = scene(tmp_path)
    even = raster_of(plan, cfg["digitizer"], 0, cfg["lifetime"])
    sine = raster_of(plan, cfg["digitizer"], 0, cfg["lifetime"], sine=True)
    t = even.delay_us + (np.arange(750) + 0.5) * even.pixel_us
    there, back = np.zeros(750, bool), np.ones(750, bool)
    assert np.array_equal(even.place(t, there), np.arange(750)) and np.array_equal(even.place(t, back), np.arange(750)[::-1])
    x = sine.place(t, there)
    assert x[0] == 0 and x[-1] == 749 and x[375] == 375 and np.array_equal(sine.place(t, back), 749 - x)
    phase = np.pi * (t - t.mean()) / sine.line_us
    assert np.abs(x + 0.5 - (375 + 375 * np.sin(phase) / np.sin(np.pi * 375 * even.pixel_us / sine.line_us))).max() <= 0.51


# ------------------------------------------------------------------ lifetimes
def times(rng, n, share=0.0, tau=(2.6, 0.8), t0=2.0, sigma=0.12):
    short = rng.random(n) < share * tau[1] / (share * tau[1] + (1 - share) * tau[0])
    return (t0 + rng.normal(0, sigma, n) + rng.exponential(1.0, n) * np.where(short, tau[1], tau[0])) % 12.5


@pytest.mark.parametrize("resolution", [1.0, 5.0, 25.0, 80.0, 250.0])
def test_a_known_lifetime_is_found(resolution):
    """With the resolutions of all the units; the light of a pulse is not over when the next one comes."""
    clock = decay.Clock(resolution, 12.5)
    d = (times(np.random.default_rng(1), 200_000) / clock.resolution).astype(int)
    counts = np.bincount(clock.bin_of[d], minlength=clock.bins)
    f = decay.fit(counts, clock)
    assert f.taus[0] == pytest.approx(2.6, abs=0.04) and abs(f.taus[0] - 2.6) < 5 * f.errors["tau1"] and 0.6 < f.chi2 < 1.6
    assert f.t0 == pytest.approx(2.0, abs=0.03) and f.expected.sum() == pytest.approx(counts.sum())
    z = np.exp(1j * clock.omega * clock.times[d]).mean()
    r = decay.response_from(z, 2.6, clock.omega)
    assert r.t0_ns == pytest.approx(2.0, abs=0.03) and decay.tau_of(*decay.corrected(z.real, z.imag, r, clock.omega), clock.omega) == pytest.approx(2.6, abs=0.01)


def test_the_bound_share_with_known_lifetimes():
    """As for a FRET sensor: both lifetimes are known, and a ROI has few photons."""
    clock = decay.Clock(25.0, 12.5)
    for share in (0.2, 0.6):
        d = (times(np.random.default_rng(2), 20_000, share) / clock.resolution).astype(int)
        f = decay.fit(np.bincount(clock.bin_of[d], minlength=clock.bins), clock, 2, {"tau1": 2.6, "tau2": 0.8, "t0": 2.0, "sigma": 0.12})
        assert f.amounts[1] == pytest.approx(share, abs=0.04) and f.tau_mean == pytest.approx(2.6 - 1.8 * share, abs=0.07)
        assert f.taus == [2.6, 0.8] and set(f.errors) == {"share2", "background"}


def test_background_and_few_photons():
    clock, rng = decay.Clock(25.0, 12.5), np.random.default_rng(3)
    d = (np.concatenate([times(rng, 50_000), rng.uniform(0, 12.5, 25_000)]) / clock.resolution).astype(int)
    f = decay.fit(np.bincount(clock.bin_of[d], minlength=clock.bins), clock)
    assert f.taus[0] == pytest.approx(2.6, abs=0.1) and f.background == pytest.approx(1 / 3, abs=0.03)
    z = np.exp(1j * clock.omega * clock.times[d]).mean()  # the angle does not change
    assert decay.tau_of(*decay.corrected(z.real, z.imag, decay.Response(2.0, 0.12), clock.omega), clock.omega) == pytest.approx(2.6, abs=0.1)
    known = {"t0": 2.0, "sigma": 0.12, "background": 0.0}
    small = [decay.fit(np.bincount(clock.bin_of[(times(rng, 300) / clock.resolution).astype(int)], minlength=clock.bins), clock, 1, known).taus[0] for _ in range(60)]
    assert np.mean(small) == pytest.approx(2.6, abs=0.1)
    with pytest.raises(ValueError, match="too few"):
        decay.fit(np.ones(clock.bins), clock)


# ------------------------------------------------------------------ the file
def test_a_file_of_photons(tmp_path):
    unit = {"model": "TimeHarp 260 P", "serial": "1", "record_type": 0x00010306, "resolution_ps": 25.0, "divider": 2, "sync_hz": 80_000_000, "line_marker": 1, "frame_marker": 0}
    path, records = tmp_path / "a_photons.ptu", np.arange(3_000_000, dtype=np.uint32)
    w = ptu.PtuWriter(path, unit, {"pixels": 750, "lines": 400, "segments": []})
    w.write(records[:10])
    w.write(records[10:])
    w.f.flush()
    assert sum(len(r) for r in ptu.read_records(path)) == 3_000_000  # as after a crash
    w.close({"pixels": 750, "lines": 400, "segments": [[0, 5, None]]}, 12.5e-9)
    tags, _ = ptu.read_header(path)
    assert tags["TTResult_NumberOfRecords"] == 3_000_000 and tags["TTResultFormat_TTTRRecType"] == 0x00010306 and tags["HW_Type"] == "TimeHarp 260 P"
    assert tags["MeasDesc_GlobalResolution"] == 12.5e-9 and tags["MeasDesc_Resolution"] == pytest.approx(25e-12) and ptu.details_of(path)["segments"] == [[0, 5, None]]
    assert np.array_equal(np.concatenate(list(ptu.read_records(path))), records)
    with pytest.raises(FileExistsError):
        ptu.PtuWriter(path, unit, {"pixels": 1, "lines": 1})
    (tmp_path / "b.ptu").write_bytes(b"something else")
    with pytest.raises(ValueError):
        ptu.read_header(tmp_path / "b.ptu")


# ------------------------------------------------------------------ recording with a simulated unit
def with_unit(tmp_path, **kw):
    cfg = make(tmp_path, **kw)
    cfg["hardware"]["lifetime"] = "simulated"
    return cfg


@pytest.fixture
def engine(tmp_path):
    e = TwoPhotonEngine(with_unit(tmp_path))
    e.wait_ready()
    yield e
    e.shutdown()


def until(e, true, seconds=60):
    """Ends as soon as it is true. The limits are wide: on a busy computer the simulated photons take ten times as long."""
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end
        e.poll()
        time.sleep(0.01)


def test_a_recording_with_its_photons(engine):
    e = engine
    light(e)
    e.start_recording("a note")
    r = e.wait_idle(30)
    until(e, lambda: e.flim.finished)
    f = e.flim.finished
    assert r["problems"] == [] and r["frames"] == 100 and f["problem"] == "" and f["photons"] > 10_000
    path = f["path"]
    d = ptu.details_of(path)
    assert d["segments"] == [[0, 100, None]] and d["pixels"] == 128 and d["lines"] == 80 and path.endswith("_photons.ptu")
    assert os.path.dirname(path) == e.cfg["save_folder"] and f["missed_lines"] == 0
    assert sum(int(np.count_nonzero(x < 1 << 31)) for x in ptu.read_records(path)) == f["photons"]


def test_live_view_and_lifetimes(engine, tmp_path):
    e = engine
    light(e)
    [e.flim.calibrate(k, decay.Response(sim.T0_NS, sim.SIGMA_NS, "known")) for k in (0, 1)]
    e.start_live()
    until(e, lambda: e.flim.count >= 4)
    v = e.flim.view
    f = decay.fit(v.decays[0, 0], v.clock)
    assert sim.BOUND_NS < f.tau_mean < sim.FREE_NS + 0.1 and e.flim.courses and e.flim.finished is None
    tau, n = v.tau(0, e.flim.responses[0], 3)
    assert tau.shape == v.counts[0].shape and np.nanmedian(tau[n > 30]) > 1.0
    e.set_regions([Region("R1", "circle", 250, 130, radius=8)])
    until(e, lambda: e.flim.view is not None and "R1" in e.flim.view.names)
    until(e, lambda: any(c[2] == "R1" for c in e.flim.courses))
    path = tmp_path / "times.csv"
    e.flim.save_courses(path)
    head, *rows = path.read_text(encoding="utf-8").splitlines()
    assert head == "time_s,channel,roi,photons_in_5_s,lifetime_ns" and len(rows) == len(e.flim.courses) and any(",R1," in r for r in rows)
    e.stop()
    e.wait_idle(20)


@pytest.mark.parametrize("wrong_us", [0.1, -0.12])
def test_lines_are_brought_in_line(tmp_path, wrong_us):
    """The unit gets the line pulses earlier or later than the settings say: the button finds it."""
    cfg = with_unit(tmp_path)
    cfg["acquisition"]["roi"] = None
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        light(e)
        e.start_live()
        until(e, lambda: e.flim.count >= 1)
        e.flim.d["shift_us"] = wrong_us  # the simulated unit began with 0
        e.flim.show_again()
        until(e, lambda: e.flim.view is not None and e.flim.view.scans > 60)
        e.flim.align()
        # one laser pulse: a line of the simulated scanner lasts exactly 5000 pulses, so its start is known only to half a pulse, always to the same side. A real
        # mirror is never in step with the laser, and the mean over many lines finds the start more exactly
        assert e.flim.d["shift_us"] == pytest.approx(0, abs=0.0125)
        e.stop()
        e.wait_idle(20)
    finally:
        e.shutdown()


def test_each_detector_has_its_own_calibration(engine):
    """Their cables are not equally long. A dye calibrates all that see it."""
    e = engine
    light(e)
    e.start_live()
    until(e, lambda: e.flim.view is not None and e.flim.view.decays[:, 0].sum(axis=1).min() > 12_000)
    assert e.flim.calibrate_with(2.0) == [0, 1] and None not in e.flim.responses
    e.flim.calibrate(1, decay.Response(5.0, 0.2, "x"))
    assert e.flim.responses[0].source == "dye of 2 ns" and e.flim.responses[1].t0_ns == 5.0 and len(e.cfg["lifetime"]["calibration"]) == 2
    e.stop()
    e.wait_idle(20)


def test_images_go_on_without_the_unit(engine):
    e = engine
    light(e)
    e.flim.process.terminate()
    e.flim.process.join(5)
    e.poll()
    e.start_recording()
    r = e.wait_idle(30)
    assert r["frames"] == 100 and any("photon" in p for p in r["problems"])


def test_the_lab_setups_have_nothing_of_it(tmp_path):
    for rig in ("rig2-2p", "rig4-2p"):
        cfg = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
        assert cfg["hardware"]["lifetime"] == "none" and "lifetime" not in drivers.kinds(cfg)
        assert not [p for p in catalogue.places(cfg) if p.kind == "lifetime"]
    e = TwoPhotonEngine(make(tmp_path))
    try:
        assert e.flim is None and "lifetime" not in e.kinds
    finally:
        e.shutdown()


# ------------------------------------------------------------------ the units of PicoQuant, with a stand-in for their library
class Library:
    """Does what the maker's demo programs expect of it. Notes every call."""

    def __init__(self, prefix, model, serials=("0123456",), inputs=2, base_ps=25.0, records=(), sync=80_000_000):
        self.prefix, self.model, self.serials, self.inputs, self.base, self.sync = prefix, model, serials, inputs, base_ps, sync
        self.calls, self.flags, self.waiting, self.binning = [], 0, [np.asarray(r, np.uint32) for r in records], 0

    def __getattr__(self, name):
        if not name.startswith(self.prefix + "_"):
            raise AttributeError(name)
        name = name[len(self.prefix) + 1:]

        def f(*args):
            plain = [a.value if isinstance(a, ctypes.c_int) else a for a in args]
            self.calls.append((name, *[a for a in plain if isinstance(a, int)]))
            return getattr(self, "do_" + name, lambda *a: 0)(*plain)
        return f

    def do_OpenDevice(self, i, serial):
        if i >= len(self.serials):
            return -1
        serial.value = self.serials[i].encode()
        return 0

    def do_GetErrorString(self, words, code):
        words.value = b"a word of the maker"
        return 0

    def do_GetHardwareInfo(self, i, model, part, version):
        model.value = self.model.encode()
        return 0

    @staticmethod
    def put(ref, value):
        ref._obj.value = value
        return 0

    def do_GetNumOfInputChannels(self, i, n):
        return self.put(n, self.inputs)

    def do_SetBinning(self, i, b):
        self.binning = b
        return 0

    def do_GetResolution(self, i, r):
        return self.put(r, self.base * 2 ** self.binning)

    def do_GetSyncRate(self, i, r):
        return self.put(r, self.sync)

    def do_GetCountRate(self, i, n, r):
        return self.put(r, 1000 * (n + 1))

    def do_GetWarnings(self, i, w):
        return self.put(w, 0)

    def do_GetFlags(self, i, f):
        return self.put(f, self.flags)

    def do_CTCStatus(self, i, c):
        return self.put(c, 0)

    def do_ReadFiFo(self, i, buffer, *rest):
        r = self.waiting.pop(0) if self.waiting else np.empty(0, np.uint32)
        ctypes.memmove(buffer, r.ctypes.data, r.nbytes)
        return self.put(rest[-1], len(r))


UNITS = {"timeharp260": ("TH260", "TimeHarp 260 P", 25.0), "multiharp150": ("MH", "MultiHarp 150 4P", 5.0), "picoharp330": ("PH330", "PicoHarp 330", 1.0)}


def unit(tmp_path, monkeypatch, name, library=None, **settings):
    prefix, model, base = UNITS[name]
    cls = drivers.load("lifetime", name)
    library = library or Library(prefix, model, base_ps=base)
    monkeypatch.setattr(cls, "_load", lambda self: library)
    cfg = make(tmp_path)
    cfg["scan"]["resonance_hz"] = 12000
    cfg["lifetime"].update({"sync_level_mv": -100, "input_level_mv": -50, **settings})
    return cls(cfg), library


@pytest.mark.parametrize("name", UNITS)
def test_a_unit_opens_measures_and_closes(tmp_path, monkeypatch, name):
    a, b = np.arange(5, dtype=np.uint32), np.arange(7, dtype=np.uint32)
    prefix, model, base = UNITS[name]
    u, library = unit(tmp_path, monkeypatch, name, Library(prefix, model, base_ps=base, records=(a, b)))
    u.open()
    assert u.connected and u.serial == "0123456" and u.model == model
    assert u.divider == {"timeharp260": 4, "multiharp150": 2, "picoharp330": 1}[name] and ("SetSyncDiv", 0, u.divider) in library.calls
    assert u.resolution_ps == base and u.resolution_ps * 32768 >= 12_500 * u.divider  # the finest one that still covers a period
    names = [c[0] for c in library.calls]
    assert names.index("OpenDevice") < names.index("Initialize") < names.index("SetSyncDiv") < names.index("SetMarkerEnable")
    assert ("Initialize", 0, 3) == next(c for c in library.calls if c[0] == "Initialize")[:3] and ("SetMarkerEnable", 0, 1, 0, 0, 0) in library.calls
    assert ("SetInputCFD" in names) == (name == "timeharp260") and ("SetSyncTrgMode" in names) == (name == "picoharp330")
    assert u.rates() == {"sync": 80_000_000, "inputs": [1000, 2000]}
    u.start(None)
    assert np.array_equal(u.read(), a) and np.array_equal(u.read(), b) and len(u.read()) == 0
    for flag, words in ((0x2, "too slow"), (0x10, "hardware")):
        library.flags = flag
        with pytest.raises(RuntimeError, match=words):
            u.read()
    library.flags = u.dropped | 0x4  # the scan goes on, and says it
    assert len(u.read()) == 0 and set(u.trouble) == {"dropped", "sync_lost"}
    u.close()
    names = [c[0] for c in library.calls]
    assert names.count("StartMeas") == names.count("StopMeas") == 1 and names[-1] == "CloseDevice"


def test_what_a_unit_refuses(tmp_path, monkeypatch):
    def refuses(words, folder, name="multiharp150", library=None, **settings):
        (tmp_path / folder).mkdir()
        u, lib = unit(tmp_path / folder, monkeypatch, name, library, **settings)
        with pytest.raises(RuntimeError, match=words):
            u.open()
        return lib
    refuses("lifetime", "a", sync_level_mv=None)
    refuses("input", "b", inputs=[1, 9])
    refuses("no PicoQuant MultiHarp 150 found", "c", library=Library("MH", "x", serials=()))
    two = refuses("2 units found", "d", library=Library("MH", "MultiHarp 150 4P", serials=("1", "2")))
    assert [c for c in two.calls if c[0] == "CloseDevice"] == [("CloseDevice", 0), ("CloseDevice", 1)]
    refuses("negative", "e", "timeharp260", sync_level_mv=100)
    refuses("line_marker", "f", line_marker=0)


def test_the_library_is_named_when_it_is_missing(tmp_path):
    cfg = make(tmp_path)
    cfg["lifetime"].update(sync_level_mv=-100, input_level_mv=-50, library=str(tmp_path))
    with pytest.raises(RuntimeError, match="cannot be loaded"):
        drivers.load("lifetime", "multiharp150")(cfg).open()


# ------------------------------------------------------------------ the window
@pytest.fixture
def window(tmp_path, request):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = with_unit(tmp_path)
    cfg["lifetime"].update(getattr(request, "param", {}))
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    w = TwoPhotonWindow(e)
    w.show()

    def wait(true, seconds=120):  # wide: see until()
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end
            app.processEvents()
            time.sleep(0.005)
    yield w, e, wait
    if e.state != "idle":
        e.stop()
        wait(lambda: e.state == "idle")
    w.close()
    app.processEvents()


def test_the_window_for_lifetimes(window):
    w, e, wait = window
    light(e)
    e.set_regions([Region("R1", "circle", 250, 130, radius=8)])
    w.lifetime_btn.click()
    f = w.lifetimes
    assert f.isVisible() and f.detector.count() == 2 and not f.align_btn.isEnabled()
    [e.flim.calibrate(k, decay.Response(sim.T0_NS, sim.SIGMA_NS, "known")) for k in (0, 1)]
    e.start_live()
    wait(lambda: f.table.rowCount() == 2 and f.table.item(0, 2).text())
    assert [f.table.item(r, 0).text() for r in (0, 1)] == ["Whole image", "R1"] and sim.BOUND_NS < float(f.table.item(0, 2).text()) < sim.FREE_NS + 0.1
    assert f.picture.image.shape == (80 - e.flim.view.info["flyback"], 128, 3) and np.ptp(f.picture.image, axis=2).max() > 20  # coloured
    f.parts.setCurrentIndex(1)
    f.known[0].setValue(sim.FREE_NS), f.known[1].setValue(sim.BOUND_NS)
    wait(lambda: 0 < float(f.table.item(0, 4).text() or 0) < 60)  # the first ones are from few photons and can be 0
    assert "with the second one" in f.words.text()
    f.parts.setCurrentIndex(0)
    wait(lambda: f.fit_btn.isEnabled())
    f.fit_btn.click()
    assert [r.source for r in e.flim.responses] == ["from a fit", "known"] and e.flim.responses[0].t0_ns == pytest.approx(sim.T0_NS, abs=0.3)
    e.stop()
    wait(lambda: e.state == "idle" and e.flim.run is None)
    e.start_recording()
    wait(lambda: e.state == "idle" and e.flim.finished)
    f.read(e.flim.finished["path"])
    wait(lambda: f.saved and f.table.rowCount() == 2 and "File" in f.status.text())
    assert f.saved[0].counts.sum() > 0.8 * e.flim.finished["photons"] and f.saved[1][0].source == "from a fit"
    f.live_btn.click()
    f.close()
    assert not f.timer.isActive()


@pytest.mark.parametrize("window", [{"lens_marker": 3, "lens_planes": 4, "lens_range_um": 30.0, "lens_phase": 0.3}], indirect=True)
def test_the_window_shows_one_depth_of_the_lens(window):
    w, e, wait = window
    light(e)
    w.lifetime_btn.click()
    f = w.lifetimes
    assert [f.plane.itemText(k) for k in range(f.plane.count())] == ["All together", "-22 µm", "-8 µm", "+8 µm", "+22 µm"] and not f.depth_btn.isEnabled()
    e.start_recording()
    wait(lambda: e.state == "idle" and e.flim.finished)
    f.read(e.flim.finished["path"])
    wait(lambda: f.saved)
    whole = f.saved[0].counts.sum()
    f.plane.setCurrentIndex(2)
    f.plane.activated.emit(2)
    wait(lambda: f.saved and f.saved[0].info["plane"] == 1)
    assert 0 < f.saved[0].counts.sum() < 0.5 * whole and e.flim.plane == 1
    wait(f.live_btn.isEnabled)  # at the next tick of the window; a click before does nothing
    f.live_btn.click()
    e.start_live()
    wait(lambda: e.flim.view is not None and e.flim.view.info["plane"] == 1 and f.depth_btn.isEnabled())


def test_settings_of_boards_and_lens(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.settings import sections
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = with_unit(tmp_path)
    fields = {f.path: f for f in next(s for s in sections(cfg) if s[0] == "Photon timing unit")[3]}
    assert ("lifetime", "lens_marker") in fields and ("lifetime", "boards", 1) in fields and ("lifetime", "serials", 0) in fields


def test_the_window_of_the_lab_setups_has_no_button(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.settings import sections
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    w = TwoPhotonWindow(e)
    assert not hasattr(w, "lifetime_btn") and "Photon timing unit" not in [s[0] for s in sections(e.cfg)]
    w.close()
    app.processEvents()


@pytest.mark.parametrize("name", [*UNITS, "spc150", "spc180n"])
def test_a_new_setup_with_a_photon_timing_unit(tmp_path, name):
    """As in the window for a new setup: the unit is chosen, its wires are asked for, and the setup opens with simulated devices."""
    from pyris.engine import newrig
    cfg = newrig.empty("twophoton")
    assert cfg["hardware"]["lifetime"] == "none"
    newrig.choose(cfg, "lifetime", name)
    path = tmp_path / "rig9-2p" / "rig.yaml"
    path.parent.mkdir()
    newrig.write(path, cfg)
    cfg = load_config(path)
    asked = {".".join(map(str, p.path)) for p in catalogue.places(cfg) if p.kind == "lifetime"}
    assert cfg["hardware"]["lifetime"] == name and {"lifetime.laser_mhz", "lifetime.inputs.0", "lifetime.line_marker", "lifetime.sync_level_mv"} <= asked
    assert ("lifetime.zero_cross_mv" in asked) == (name in ("timeharp260", "spc150", "spc180n"))
    assert drivers.kinds(cfg).count("lifetime") == 1


# ------------------------------------------------------------------ TAG lens
def test_the_phase_of_the_lens():
    from pyris.engine.twophoton.flim.records import LensClock
    khz, mhz = 188.7, 80.0
    period = mhz * 1000 / khz
    marks = np.floor(np.arange(4000) * period).astype(np.int64)
    marks = np.delete(marks, [900, 901, 2000])  # some were not seen
    at = np.sort(np.random.default_rng(1).uniform(20 * period, marks[-1], 20_000))
    clock = LensClock()
    clock.feed(marks[:30])
    got = []
    for a in range(int(marks[30]), int(marks[-1]) - 50_000, 50_000):
        clock.feed(marks[(marks >= a) & (marks < a + 50_000)])
        got.append(clock.phase(at[(at >= a) & (at < a + 50_000)]))
    got = np.concatenate(got)
    late = at[at >= marks[30]][:len(got)]
    off = (got - late / period + 0.5) % 1 - 0.5
    assert len(got) > 18_000 and np.abs(off).max() < 0.005
    assert np.isnan(clock.phase(np.array([marks[-1] + 30 * period]))).all()  # the lens was switched off


def test_planes_of_the_lens():
    from pyris.engine.twophoton.flim.lens import ALL, Lens
    a = Lens(8, 40.0, 0.3, False)
    assert a.plane_of(np.array([0.3, 0.8, np.nan])).tolist() == [7, 0, ALL] and Lens(8, 40.0, 0.3, True).plane_of(np.array([0.3])).tolist() == [0]
    assert [a.z_um(k) for k in (0, 7)] == [-35, 35] and sum(a.share(k) for k in range(8)) == pytest.approx(1)
    seen = np.bincount(a.plane_of(np.random.default_rng(0).random(200_000)), minlength=8) / 200_000
    assert np.allclose(seen, [a.share(k) for k in range(8)], atol=0.005)


def with_lens(tmp_path, **more):
    cfg = with_unit(tmp_path)
    cfg["acquisition"]["roi"] = None
    cfg["lifetime"].update(lens_marker=3, lens_planes=5, lens_range_um=30.0, lens_phase=0.1, **more)
    return cfg


def test_depths_with_a_tag_lens(tmp_path):
    from pyris.engine.twophoton.flim.lens import ALL, Lens
    e = TwoPhotonEngine(with_lens(tmp_path, seconds=4.0))
    try:
        e.wait_ready()
        light(e)
        e.go({"z_fine": 150.0})
        until(e, lambda: e._way is None and abs(e.position()["z_fine"] - 150) < 0.1)
        e.start_live()
        until(e, lambda: e.flim.view is not None and not isinstance(e.flim.view.info["turn"], str) and e.flim.view.seconds > 2.5, 150)
        both = float(e.flim.view.counts.sum())
        phase = e.flim.align_depths()
        assert min(abs((phase - sim.SimulatedLifetime.LENS_PHASE - half + 0.5) % 1 - 0.5) for half in (0, 0.5)) < 0.02
        e.flim.set(lens_phase=sim.SimulatedLifetime.LENS_PHASE)
        e.flim.set_plane(2)
        until(e, lambda: e.flim.view is not None and e.flim.view.info["plane"] == 2 and e.flim.view.seconds > 2.5, 150)
        assert 0 < e.flim.view.counts.sum() < 0.5 * both
        e.stop()
        e.wait_idle(20)
        e.start_recording()
        e.wait_idle(30)
        until(e, lambda: e.flim.finished)
    finally:
        e.shutdown()
    path = e.flim.finished["path"]
    whole, _ = offline.load(path)
    parts = [offline.load(path, plane=k)[0] for k in range(5)]
    assert whole.info["plane"] == ALL and 0.9 < sum(p.counts.sum() for p in parts) / whole.counts.sum() <= 1.0
    turned = offline.load(path, plane=0, lens=Lens(5, 30.0, sim.SimulatedLifetime.LENS_PHASE, True))[0]
    assert np.array_equal(turned.counts, parts[4].counts)


# ------------------------------------------------------------------ several boards
def test_two_boards_make_one_image(tmp_path):
    cfg = with_unit(tmp_path)
    cfg["lifetime"].update(inputs=[1, 1], boards=[1, 2], serials=["A1", "B2", "", ""])
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        assert e.flim.state["label"].count("simulated photon timing unit") == 2
        light(e)
        e.start_live()
        until(e, lambda: e.flim.view is not None and e.flim.view.counts.sum(axis=(1, 2)).min() > 3000, 30)
        assert e.flim.view.detectors == [0, 1]
        e.stop()
        e.wait_idle(20)
        e.start_recording()
        e.wait_idle(30)
        until(e, lambda: e.flim.finished)
        f = e.flim.finished
        assert f["problem"] == ""
    finally:
        e.shutdown()
    second = f["path"].replace("_photons.ptu", "_photons_2.ptu")
    a, b = ptu.details_of(f["path"]), ptu.details_of(second)
    assert (a["unit"]["serial"], b["unit"]["serial"], a["inputs"], b["inputs"], a["boards"]) == ("A1", "B2", [0, None], [None, 0], 2)
    view, _ = offline.load(f["path"])
    assert np.array_equal(view.counts, offline.load(second)[0].counts) and view.counts.sum(axis=(1, 2)).min() > 3000
    os.remove(second)
    with pytest.raises(ValueError, match="_photons_2.ptu"):
        offline.load(f["path"])


def test_boards_that_make_no_sense(tmp_path):
    from pyris.engine.twophoton.flim.device import each_board
    cfg = make(tmp_path)
    assert each_board(cfg) == [cfg]
    for more, words in (({"boards": [1, 3]}, "without a gap"), ({"boards": [1, 2]}, "serial"), ({"boards": [1, 2], "serials": ["7", "7"]}, "serial")):
        cfg["lifetime"].update(serials=["", ""])
        cfg["lifetime"].update(more)
        with pytest.raises(RuntimeError, match=words):
            each_board(cfg)
    cfg["lifetime"].update(boards=[2, 2], inputs=[1, 2], serials=["1", "2"])
    with pytest.raises(RuntimeError, match="gap"):
        each_board(cfg)


# ------------------------------------------------------------------ Becker & Hickl, with a stand-in for their library
class Spcm:
    """What SPCM-DLL does, as its manual says. Boards: {number: (kind, serial number)}."""

    def __init__(self, boards, records=(), rates=(80e6, 1.5e6)):
        self.boards, self.records, self.rates = boards, [np.asarray(r, np.uint32) for r in records], rates
        self.calls, self.set, self.state, self.opened = [], {}, 0, 0

    def __getattr__(self, name):
        if not name.startswith("SPC_"):
            raise AttributeError(name)

        def f(*args):
            plain = [a.value if isinstance(a, (ctypes.c_short, ctypes.c_float)) else a for a in args]
            self.calls.append((name[4:], *[a for a in plain if isinstance(a, (int, float))]))
            return getattr(self, "do_" + name[4:], lambda *a: 0)(*plain)
        return f

    def do_init(self, path):
        assert b"SPCM" in open(path, "rb").readline()
        self.opened += 1
        return 0 if self.boards else -31

    def do_close(self):
        self.opened -= 1
        return 0

    def do_get_init_status(self, k): return 0 if k in self.boards else -1
    def do_test_id(self, k): return self.boards[k][0]

    def do_get_eeprom_data(self, k, ref):
        ref._obj.serial = self.boards[k][1].encode()
        return 0

    def do_get_error_string(self, code, text, n):
        text.value = b"a word of the maker"
        return 0

    def do_set_parameter(self, k, what, value):
        self.set[k, what] = value
        return 0

    def do_get_parameter(self, k, what, ref):
        ref._obj.value = self.set[k, what] * (1.0007 if what == 8 else 1)  # the range is rounded
        return 0

    def do_read_rates(self, k, ref):
        ref._obj.sync, ref._obj.cfd = self.rates
        return 0

    def do_get_sync_state(self, k, ref):
        ref._obj.value = 1
        return 0

    def do_test_state(self, k, ref):
        ref._obj.value = self.state
        return 0

    def do_read_fifo(self, k, n, buffer):
        r = self.records.pop(0) if self.records else np.empty(0, np.uint32)
        assert n._obj.value >= 2 * len(r)
        ctypes.memmove(buffer, r.ctypes.data, r.nbytes)
        n._obj.value = 2 * len(r)
        return 0


def spc_board(tmp_path, monkeypatch, name, library, **settings):
    from pyris.drivers import becker_hickl
    monkeypatch.setattr(becker_hickl.Spcm, "load", classmethod(lambda cls, entered: library))
    cfg = make(tmp_path)
    cfg["lifetime"].update({"sync_level_mv": -100, "input_level_mv": -50, "inputs": [1, 0], "line_marker": 2, **settings})
    return drivers.load("lifetime", name)(cfg)


def spc_records(pulse, late, what, special, steps=4096):
    """Photons and markers as such a board writes them: the time to the next laser pulse, turns of the clock in the next record or in one of their own."""
    turns = np.diff(np.asarray(pulse) // steps, prepend=0)
    out = []
    for p, d, w, s, n in zip(np.asarray(pulse) % steps, late, what, special, turns):
        if n > 1:
            out.append(1 << 31 | 1 << 30 | int(n) - 1)
        out.append((1 << 31 | 1 << 28 if s else (steps - 1 - int(d)) << 16) | int(w) << 12 | (1 << 30 if n else 0) | int(p))
    return np.array(out, np.uint32)


def test_records_of_becker_and_hickl():
    from pyris.drivers.becker_hickl import SpcReader
    rng = np.random.default_rng(3)
    n = 20_000
    pulse = np.cumsum(rng.integers(0, 400, n) + (rng.random(n) < 0.001) * 50_000)
    special = rng.random(n) < 0.05
    what = np.where(special, rng.choice([1, 2, 4], n), rng.integers(0, 16, n))
    late = np.where(special, 0, rng.integers(0, 4096, n))
    raw = spc_records(pulse, late, what, special)
    raw = np.insert(raw, 100, 1 << 31)  # a photon that is not valid
    reader, decoder = SpcReader(), Decoder()
    blocks = [decoder.feed(reader.feed(x)) for x in pieces(raw, rng)]
    got = [np.concatenate([getattr(b, k) for b in blocks]) for k in ("pulse", "dtime", "input", "marker", "bits")]
    photon = ~special
    for a, b in zip(got, (pulse[photon], late[photon], what[photon], pulse[special], what[special])):
        assert np.array_equal(a, b)
    with pytest.raises(RuntimeError, match="lost"):
        reader.feed(np.array([1 << 29], np.uint32))


@pytest.mark.parametrize("name, kind, model", [("spc150", 150, "SPC-150"), ("spc150", 151, "SPC-150N"), ("spc180n", 180, "SPC-180N")])
def test_a_board_of_becker_and_hickl(tmp_path, monkeypatch, name, kind, model):
    from pyris.drivers import becker_hickl as bh
    library = Spcm({0: (kind, "3A0001")}, [spc_records([5, 9000], [10, 0], [0, 2], [0, 1])])
    u = spc_board(tmp_path, monkeypatch, name, library)
    u.open()
    assert u.model == model and u.serial == "3A0001" and u.divider == 1
    s = {k: v for (_, k), v in library.set.items()}
    assert s[bh.MODE] == 5 and s[bh.MACRO_CLOCK] == 1 and s[bh.CFD_LOW] == -50 and s[bh.SYNC_LEVEL] == -100
    assert s[bh.ROUTING] == 1 << 9 | 1 << 13 and s[bh.PIXEL_CLOCK] == 0  # only marker 1 of the maker, and its rising edge
    assert s[bh.TAC_GAIN] == 3 and u.resolution_ps * 4096 > 12_500 / 0.95
    assert u.rates()["sync"] == 80e6
    u.start(None)
    b = Decoder().feed(u.read())
    assert b.pulse.tolist() == [5] and b.dtime.tolist() == [10] and b.marker.tolist() == [9000] and b.bits.tolist() == [2] and len(u.read()) == 0
    library.state = 0x400
    with pytest.raises(RuntimeError, match="lost"):
        u.read()
    u.close()
    names = [c[0] for c in library.calls]
    assert names.count("start_measurement") == names.count("stop_measurement") == 1 and names[-1] == "close" and library.opened == 0


def test_two_boards_of_becker_and_hickl_share_the_library(tmp_path, monkeypatch):
    library = Spcm({0: (150, "1"), 1: (150, "2")})
    for k in "ab":
        (tmp_path / k).mkdir()
    a, b = (spc_board(tmp_path / f, monkeypatch, "spc150", library, serial=s) for f, s in (("a", "1"), ("b", "2")))
    a.open(), b.open()
    assert (a.number, b.number, library.opened) == (0, 1, 1)
    a.close()
    assert library.opened == 1
    b.start(None)
    b.close()
    assert library.opened == 0


def test_what_a_board_of_becker_and_hickl_refuses(tmp_path, monkeypatch):
    for k, (words, name, boards, more) in enumerate((
            ("no board", "spc150", {}, {}), ("2 boards found", "spc150", {0: (150, "1"), 1: (150, "2")}, {}), ("SPC-150, not one", "spc180n", {0: (150, "1")}, {}),
            ("negative", "spc150", {0: (150, "1")}, {"sync_level_mv": 100}), ("1, 2 or 4", "spc150", {0: (150, "1")}, {"sync_divider": 8}),
            ("not entered", "spc150", {0: (150, "1")}, {"input_level_mv": None}), ("lens_marker", "spc150", {0: (150, "1")}, {"lens_marker": 2}))):
        (tmp_path / str(k)).mkdir()
        library = Spcm(boards)
        u = spc_board(tmp_path / str(k), monkeypatch, name, library, **more)
        with pytest.raises(RuntimeError, match=words):
            u.open()
        u.close()
        assert library.opened == 0


def test_places_and_lifetimes_with_becker_and_hickl(tmp_path):
    """The same photons as records of either maker make the same image."""
    from pyris.drivers.becker_hickl import SpcReader
    cfg, plan = scene(tmp_path)
    records, _ = taken(cfg, plan, stripes(plan), frames=20)
    b = Decoder().feed(records)
    photons, marks = len(b.pulse), len(b.marker)
    pulse = np.concatenate([b.pulse, b.marker])
    order = np.argsort(pulse, kind="stable")
    late = np.concatenate([b.dtime * 25 // 16 + 100, np.zeros(marks, int)]).astype(int)
    raw = spc_records(pulse[order], late[order], np.concatenate([b.input, b.bits])[order], (np.arange(photons + marks) >= photons)[order])
    a, _ = collect(cfg, plan, records, unit_of(cfg))
    c, placer = collect(cfg, plan, SpcReader().feed(raw), unit_of(cfg, resolution=16.0))
    assert placer.missed == 0 and c.counts.sum() == pytest.approx(a.counts.sum(), rel=0.01)
    assert np.abs(c.counts[0] - a.counts[0]).sum() < 0.05 * a.counts[0].sum()
