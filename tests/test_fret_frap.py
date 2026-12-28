"""FRET ratios and FRAP: known answers from made-up numbers, then the whole way with the simulated devices."""

import json
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine import frap  # noqa: E402
from pyris.engine.twophoton import fret  # noqa: E402

GAINS, NM = [50.0, 60.0], 930.0


def known(**more):
    return {"donor": 0, "acceptor": 1, "zero": fret.as_measured([100.0, 20.0], GAINS, NM),
            "leak": {**fret.as_measured(0.12, GAINS, NM), "donor": 0, "acceptor": 1}, "back": {**fret.as_measured(0.03, GAINS, NM), "donor": 0, "acceptor": 1}, **more}


# ------------------------------------------------------------------ FRET
def test_the_light_of_each_molecule_comes_back():
    n, notes = fret.numbers(known(), GAINS, NM)
    d, a = np.array([500.0, 800.0]), np.array([900.0, 100.0])
    got = n.light(100 + d + 0.03 * a, 20 + a + 0.12 * d)
    assert not notes and np.allclose(got[0], d) and np.allclose(got[1], a)
    assert np.allclose(fret.ratio(100 + d + 0.03 * a, 20 + a + 0.12 * d, n), a / d)
    assert np.isnan(fret.ratio(90.0, 50.0, n))  # darker than its zero


def test_a_calibration_holds_only_for_its_gains_wavelength_and_channels():
    assert fret.numbers(known(zero=None), GAINS, NM)[0] is None
    assert fret.numbers(known(), [50, 65], NM)[0] is None
    n, notes = fret.numbers(known(), GAINS, 860)  # the zero needs no light, the bleed-through does
    assert n.zero == (100, 20) and n.leak == n.back == 0 and len(notes) == 2 and "930 nm" in notes[0]
    n, notes = fret.numbers(known(donor=1, acceptor=0), GAINS, NM)
    assert n.zero == (20, 100) and n.leak == 0 and "other channels" in notes[0]
    assert "not measured" in fret.numbers(known(back=None), GAINS, NM)[1][0]
    for d, n in (({"donor": 0, "acceptor": 0}, 2), ({"donor": 0, "acceptor": 2}, 2), ({"donor": 0, "acceptor": 1}, 1)):
        with pytest.raises(ValueError):
            fret.channels(d, n)


def cells(rng, light=600.0):
    y, x = np.mgrid[:300, :400]
    out = np.zeros((300, 400))
    for cy, cx in zip(rng.uniform(20, 280, 30), rng.uniform(20, 380, 30)):
        out += light * np.exp(-((y - cy) ** 2 + (x - cx) ** 2) / 60)
    return out


@pytest.mark.parametrize("share", [0.0, 0.05, 0.3])
def test_bleed_through_is_measured_within_its_uncertainty(share):
    off = []
    for seed in range(12):
        rng = np.random.default_rng(seed)
        own = cells(rng)
        got, error = fret.bleed(own + 100 + rng.normal(0, 30, own.shape), share * own + 20 + rng.normal(0, 30, own.shape), 100, 20)
        off.append((got - share) / error)
        assert abs(got - share) < 0.02 and error < 0.01
    assert np.mean(np.abs(off)) < 2


def test_bleed_through_is_refused_where_it_would_be_wrong():
    rng = np.random.default_rng(0)
    own = cells(rng)
    with pytest.raises(ValueError, match="Too little"):
        fret.bleed(rng.normal(100, 30, own.shape), rng.normal(20, 30, own.shape), 100, 20)
    with pytest.raises(ValueError, match="too bright"):
        fret.bleed(np.clip(own * 100, 0, fret.FULL), own, 0, 0)
    with pytest.raises(ValueError, match="right way round"):
        fret.bleed(own, 2 * own, 0, 0)


def test_dark_pixels_have_no_ratio():
    rng = np.random.default_rng(1)
    own = cells(rng)
    r, light = fret.image(own + rng.normal(100, 5, own.shape), 0.8 * own + rng.normal(20, 5, own.shape), fret.Numbers((100, 20)), 3, 200)
    assert np.isnan(r[own < 50]).mean() > 0.99 and np.nanmedian(r[own > 300]) == pytest.approx(0.8, abs=0.02)
    assert light[own > 300].mean() == pytest.approx(1.8 * own[own > 300].mean(), rel=0.02)
    assert np.nanmedian(fret.change([1.0, 1.0, np.nan, 1.5])) == 1.0


def test_a_recording_keeps_what_its_ratio_needs():
    about = fret.for_file(known(), ["ch525", "ch610"], GAINS, NM)
    donor, acceptor, n = fret.of_file(json.loads(json.dumps({"fret": about})))
    assert (donor, acceptor) == ("ch525", "ch610") and n == fret.Numbers((100, 20), 0.12, 0.03)
    assert fret.of_file({"fret": fret.for_file(known(zero=None), ["ch525", "ch610"], GAINS, NM)})[2] is None
    assert fret.of_file({}) is None and fret.for_file(known(), ["ch525"], GAINS[:1], NM) == {}


# ------------------------------------------------------------------ FRAP
FRAME = 0.05


def bleached(rng, mobile=0.6, half=4.0, first=0.2, seconds=60.0, noise=0.03, imaging_s=250.0, light=900.0, zero=100.0):
    """(times, ROI, reference): the bleach is from 5.02 to 5.31 s."""
    t = np.arange(0, 5.3 + seconds, FRAME)
    after = t + FRAME / 2 - 5.31
    f = np.where(after < 0, 1.0, frap.curve(np.maximum(after, 0), first, first + mobile * (1 - first), half))
    dims = np.exp(-t / imaging_s)
    roi, ref = light * f * dims, 700 * dims
    roi[(t + FRAME > 5.02) & (t < 5.31)] = 8000  # light of the bleach on the PMT
    return t, zero + roi + rng.normal(0, noise * light, len(t)), zero + ref + rng.normal(0, 0.005 * 700, len(t))


def test_half_time_and_mobile_fraction_come_back_with_honest_limits():
    inside, halves, mobiles = [0, 0], [], []
    for seed in range(60):
        t, roi, ref = bleached(np.random.default_rng(seed))
        f = frap.fit(frap.recovery(t, FRAME, roi, 5.02, 5.31, ref, 100.0))
        halves.append(f.half_s)
        mobiles.append(f.mobile)
        inside[0] += f.half_ci[0] <= 4.0 <= f.half_ci[1]
        inside[1] += f.mobile_ci[0] <= 0.6 <= f.mobile_ci[1]
        assert not f.notes, f.notes
    assert np.mean(halves) == pytest.approx(4.0, rel=0.03) and np.mean(mobiles) == pytest.approx(0.6, abs=0.01)
    assert min(inside) >= 52  # of 60: 95 %


def test_without_a_reference_bleaching_by_the_imaging_is_told():
    t, roi, _ = bleached(np.random.default_rng(0))
    f = frap.fit(frap.recovery(t, FRAME, roi, 5.02, 5.31, background=100.0))
    assert f.mobile < 0.5 and any("Without a reference" in n for n in f.notes)


@pytest.mark.parametrize("more, words", [({"seconds": 8.0}, "half-times were recorded"), ({"half": 0.04}, "only an upper limit"), ({"mobile": 0.0}, "No recovery"),
                                         ({"first": 0.8}, "was bleached"), ({"half": 0.25}, "longer than the half-time"), ({"imaging_s": 80.0}, "bleaches too much")])
def test_what_makes_a_fit_doubtful_is_said(more, words):
    t, roi, ref = bleached(np.random.default_rng(3), **more)
    f = frap.fit(frap.recovery(t, FRAME, roi, 5.02, 5.31, ref, 100.0))
    assert any(words in n for n in f.notes), f.notes


def test_nothing_to_fit_is_refused():
    rng = np.random.default_rng(0)
    t, roi, ref = bleached(rng, first=1.0, mobile=0.0)
    with pytest.raises(ValueError, match="not darker"):
        frap.fit(frap.recovery(t, FRAME, roi, 5.02, 5.31, ref, 100.0))
    with pytest.raises(ValueError, match="before the bleach"):
        frap.recovery(t, FRAME, roi, 0.02, 0.3)
    with pytest.raises(ValueError, match="after the bleach"):
        frap.recovery(t, FRAME, roi, 60, 65)
    with pytest.raises(ValueError, match="not brighter"):
        frap.recovery(t, FRAME, np.full(len(t), 90.0), 5.02, 5.31, background=100.0)


def test_efficiency_from_acceptor_bleaching():
    rng, t = np.random.default_rng(0), np.arange(0, 30, FRAME)
    donor = 100 + 600 * np.where(t > 5.1, 1.0, 0.7) + rng.normal(0, 20, len(t))
    e, error = frap.efficiency(frap.recovery(t, FRAME, donor, 5.02, 5.31, np.full(len(t), 800.0), 100.0))
    assert e == pytest.approx(0.3, abs=2 * error) and error < 0.02


@pytest.mark.parametrize("left", [0.0, 0.3, 0.5])
def test_efficiency_when_some_acceptors_are_left(left):
    """Each donor has one acceptor. With a share left, the donor is only partly free."""
    rng, t = np.random.default_rng(1), np.arange(0, 30, FRAME)
    late, truth = t > 5.1, 0.4
    there = np.where(late, left, 1.0)
    donor = 1000 * (1 - truth * there) + rng.normal(0, 10, len(t))
    acceptor = 800 * there + rng.normal(0, 10, len(t))
    r, a = (frap.recovery(t, FRAME, x, 5.02, 5.31) for x in (donor, acceptor))
    e, error = frap.efficiency(r, a)
    assert e == pytest.approx(truth, abs=2 * error) and error < 0.01
    assert frap.efficiency(r)[0] == pytest.approx(1 - 0.6 / (1 - truth * left), abs=0.01)  # too small without it


def test_efficiency_is_refused_when_hardly_anything_was_bleached_or_the_donor_was():
    t = np.arange(0, 30, FRAME)
    same, less = (frap.recovery(t, FRAME, np.where(t > 5.1, x, 1.0) * 500, 5.02, 5.31) for x in (0.9, 0.4))
    with pytest.raises(ValueError, match="too little was bleached"):
        frap.efficiency(same, same)
    with pytest.raises(ValueError, match="it was bleached, too"):
        frap.efficiency(less, less)


def test_a_closed_shutter_is_a_gap_in_the_ratio():
    donor, acceptor = np.full((2, 50), 100.0), np.full((2, 50), 50.0)
    donor[:, 20:30], acceptor[:, 20:30] = 0.3, -4.0
    donor[1, 40] = np.nan
    r = fret.ratio(donor, acceptor, fret.Numbers())
    assert np.isnan(r[:, 20:30]).all() and np.isnan(r[1, 40]) and r[0, 40] == r[1, 0] == 0.5


def test_bleaches_of_a_file(tmp_path):
    (tmp_path / "a_stim.csv").write_text("on_s,off_s,event,repeat,power_mw,target\n5.0,5.1,\"bleach\",1,20,A\n5.2,5.3,\"bleach\",1,20,B\n9,9.1,\"bleach\",2,20,A\n7,7.1,\"x\",1,3,C\n")
    got = frap.bleaches(tmp_path / "a_stim.csv")
    assert [(b.name, b.start_s, b.end_s, b.targets) for b in got] == [("bleach, 1", 5.0, 5.3, ("A", "B")), ("x", 7.0, 7.1, ("C",)), ("bleach, 2", 9.0, 9.1, ("A",))]


@pytest.mark.parametrize("n_after", [80, 300])
def test_noise_is_not_taken_for_a_bleach(n_after):
    """The first image after the bleach has noise as well: compared only with the mean before, every third cell looked bleached."""
    rng, t = np.random.default_rng(1), np.arange(60 + n_after) / 30
    dark = np.where(t >= 2, 0.3 * (0.3 + 0.7 * np.exp(-(t - 2) * np.log(2) / 1.4)), 0)

    def taken(y):
        try:
            return bool(frap.fit(frap.recovery(t, 1 / 30, y + rng.normal(0, 0.05, t.size), 2, 2)))
        except ValueError:
            return False
    assert sum(taken(np.ones(t.size)) for _ in range(40)) <= 2
    assert all(taken(1 - dark) for _ in range(10))
