"""tools/deepd3/upright.py: at what depth the light of a bright spot on a dendrite lies, and the page with views from the side. All images are made up."""

import json
import os
import re
import sys
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "deepd3"))
upright = pytest.importorskip("upright")

PSF = 3.7, 0.95  # µm, z and sideways
KINDS = "up", "down", "thick", "branch", "crossing", "side", "plain", "bent", "end", "dot"
DEEP = {"up": -1.3, "down": 1.3, "bent": -1.3, "crossing": 4.0}  # µm below the dendrite; up: at the depths before


def images_of(kinds, step_um, noise=0.012, seed=0, slope=0.1):
    """[depth, line, pixel] with a row of dendrites 21 µm apart, one for each kind, and the voxel (depth, line, pixel) at the middle of each."""
    px, tile = upright.PX, 156
    sigma, side = PSF[0] / upright.FWHM, PSF[1] / upright.FWHM
    z = np.arange(-12, 12.01, step_um)
    y, x = np.meshgrid((np.arange(tile) - tile // 2) * px, (np.arange(tile) - tile // 2) * px, indexing="ij")
    rng = np.random.default_rng(seed)

    def spot(depth, off, bright):
        """depth: µm, off: how far each pixel is from it"""
        return bright * np.exp(-(z[:, None, None] - depth) ** 2 / (2 * sigma ** 2) - off ** 2 / (2 * side ** 2))
    parts, places = [], []
    for n, kind in enumerate(kinds):
        turn = np.deg2rad(rng.uniform(-80, 80))
        ahead, aside = x * np.cos(turn) + y * np.sin(turn), y * np.cos(turn) - x * np.sin(turn)
        if kind == "bent":
            aside = aside - 0.12 * ahead ** 2  # with a radius of 4 µm at the place
        a = spot(slope * ahead, aside, 1.0)
        if kind in ("up", "down", "thick", "bent"):
            a += spot(DEEP.get(kind, 0.0), np.hypot(ahead, aside), 0.35)
        elif kind == "end":
            a = a / (1 + np.exp(ahead / 0.1)) + spot(0.0, np.hypot(ahead, aside), 0.8)
        elif kind == "dot":
            a = spot(0.0, np.hypot(ahead, aside), 1.0)
        elif kind == "side":
            a += spot(0.0, np.hypot(ahead, aside), 0.8)
            a -= spot(slope * ahead, aside, 1.0) - spot(slope * ahead, aside + 1.3, 1.0)  # the dendrite passes beside the place
        elif kind in ("branch", "crossing"):
            a += spot(DEEP.get(kind, 0.0), ahead * np.sin(1.2) - aside * np.cos(1.2), 0.8) * (1 if kind == "crossing" else 1 / (1 + np.exp(-(ahead * np.cos(1.2) + aside * np.sin(1.2)) / 0.1)))
        parts.append(a + rng.normal(0, noise, a.shape))
        places.append((len(z) // 2, tile // 2, n * tile + tile // 2))
    return 100 + 500 * np.concatenate(parts, 2).astype(np.float32), places


def numbers_of(images, at, step_um, psf=PSF):
    return upright.measure(*upright.piece(images, at, step_um), psf)


@pytest.mark.parametrize("step_um", (2.0, 1.0, 0.5))
def test_the_depth_of_the_light_tells_what_stands_on_a_dendrite(step_um):
    images, places = images_of(KINDS, step_um, noise=0.012 * (2 / step_um) ** 0.5)  # in the same time
    n = {kind: numbers_of(images, at, step_um) for kind, at in zip(KINDS, places)}
    assert {kind: upright.where(v, 0.15) for kind, v in n.items()} == {
        "up": "above or below", "down": "above or below", "thick": "same depth", "branch": "third process", "crossing": "third process", "side": "beside a dendrite", "plain": "same depth",
        "bent": "above or below", "end": "at an end", "dot": "no clear dendrite"}
    more = 0.35 * PSF[1] / np.hypot(PSF[1], upright.SOFT_UM * upright.FWHM)  # smoothed sideways, a spot loses more light than a line
    expected = more * 1.3 / (1 + more)  # the middle of the light of both together
    assert n["up"]["shift"] == pytest.approx(-expected, abs=0.1) and n["down"]["shift"] == pytest.approx(expected, abs=0.1)
    assert n["bent"]["shift"] == pytest.approx(-expected, abs=0.1) and n["up"]["extra_dz"] == pytest.approx(-1.3, abs=0.5) and abs(n["thick"]["shift"]) < 0.1 and abs(n["plain"]["shift"]) < 0.1


def test_other_dendrites_around_do_not_move_the_light():
    """One passes 2.5 µm beside the place and 3 µm deeper, and one along above it; both reach the place, because the PSF is long."""
    images, (at, other, third) = images_of(("up", "plain", "plain"), 2.0, noise=0.008, slope=0.0)
    tile = images.shape[2] // 3
    parts = [images[:, :, k * tile:(k + 1) * tile] - 100 for k in range(3)]
    turns = [np.deg2rad(numbers_of(images, one, 2.0)["turn"]) for one in (at, other, third)]
    side = np.round(2.5 / upright.PX * np.array([-np.cos(turns[1]), np.sin(turns[1])])).astype(int)
    near = parts[0] + 0.8 * np.roll(parts[1], (3 // 2, *side), (0, 1, 2)) + 100
    alone, among = (upright.measure(*upright.piece(a, at, 2.0), PSF) for a in (parts[0] + 100, near))
    assert upright.where(among, 0.15) in ("above or below", "third process") and among["shift"] == pytest.approx(alone["shift"], abs=0.15)


def test_sharpened_images_from_the_side():
    images, places = images_of(("up", "thick"), 2.0, noise=0.004, slope=0.0)
    cuts = []
    for at in places:
        some, z, spot = upright.piece(images, at, 2.0)
        light, to = upright.sharpened(some, z, PSF)
        along, _ = upright.courses(numbers_of(images, at, 2.0), spot)
        cuts.append([upright.from_the_side(a, d, along, 0.0) for a, d in ((some, z), (light, to))])
    n = upright.candidates.SEEN
    um = upright.candidates.CROP_UM / n
    height = (np.arange(n) + 0.5) * um - upright.candidates.CROP_UM / 2

    def middle_and_length(cut, columns):
        v = cut[:, columns].mean(1) - np.median(cut[:n // 12])
        middle = (v * height).sum() / v.sum()
        return middle, np.sum(v > v.max() / 2) * um
    beside, there = np.r_[:n // 5], np.r_[n // 2 - 5:n // 2 + 5]
    (up, up_sharp), (thick, thick_sharp) = cuts
    assert middle_and_length(up, beside)[1] == pytest.approx(PSF[0], abs=0.6) and middle_and_length(up_sharp, beside)[1] < 0.65 * PSF[0]
    for cut, least, most in ((up, -0.6, -0.15), (up_sharp, -0.9, -0.2), (thick, -0.12, 0.12), (thick_sharp, -0.12, 0.12)):  # the depths before are at the top
        assert least < middle_and_length(cut, there)[0] - middle_and_length(cut, beside)[0] < most


def test_without_the_light_of_the_dendrite_a_spine_that_points_up_is_above_it():
    kinds = {"up": -1.3, "down": 1.3, "thick": 0.0, "crossing": 4.0}  # µm below the dendrite
    images, places = images_of(kinds, 2.0, noise=0.004, slope=0.0)
    um = upright.candidates.CROP_UM / upright.candidates.SEEN
    for at, true in zip(places, kinds.values()):
        some, z, spot = upright.piece(images, at, 2.0)
        light, to = upright.sharpened(some, z, PSF)
        cut, dendrite = upright.without_dendrite(upright.from_the_side(light, to, upright.courses(numbers_of(images, at, 2.0), spot)[0], 0.0))
        there = np.clip(cut[:, 110:130].mean(1), 0, None)
        height = (np.arange(len(there)) + 0.5) * um - upright.candidates.CROP_UM / 2
        assert (there * height).sum() / there.sum() == pytest.approx(true, abs=0.35 + 0.2 * abs(true)) and there.max() > 0.2 * dendrite


def test_the_cut_along_a_bent_dendrite_stays_on_it():
    images, (at,) = images_of(("bent",), 1.0, slope=0.0)
    some, z, spot = upright.piece(images, at, 1.0)
    along, across = upright.courses(numbers_of(images, at, 1.0), spot)
    n, um = upright.candidates.SEEN, upright.candidates.CROP_UM
    straight = np.linspace(-um / 2, um / 2, n) / upright.PX * (along[0][:, n // 2 + 6] - along[0][:, n // 2 - 6])[:, None] / (12 * um / n / upright.PX) + along[0][:, n // 2, None]
    bent, left = (upright.from_the_side(some, z, (line, along[1]), 0.0)[n // 2] - 100 for line in (along[0], straight))
    assert bent[10:-10].min() > 0.75 * np.median(bent) and left[10:-10].min() < 0.2 * np.median(bent)
    assert np.hypot(*(across[0][:, 0] - across[0][:, -1])) * upright.PX == pytest.approx(um, rel=0.02)


@pytest.mark.parametrize("step_um", (2.0, 1.0))
def test_the_psf_comes_from_thin_dendrites_laid_over_each_other(step_um):
    images, places = images_of(("plain",) * 12, step_um, noise=0.03)
    rng = np.random.default_rng(1)
    for seed in (3, 4):  # what lies above, below and beside them
        for k, tile in enumerate(np.split(images_of(("plain",) * 12, step_um, noise=0, seed=seed)[0] - 100, 12, 2)):
            images[:, :, k * tile.shape[2]:(k + 1) * tile.shape[2]] += 0.7 * np.roll(tile, (int(rng.uniform(4, 9) / step_um) * rng.choice([-1, 1]), *rng.integers(-30, 31, 2)), (0, 1, 2))
    some = [(numbers_of(images, at, step_um, (6.0, 1.0)), upright.piece(images, at, step_um)[1]) for at in places]
    long, wide = upright.psf_of(some)
    assert long == pytest.approx(PSF[0], rel=0.12) and wide == pytest.approx(PSF[1], rel=0.12)


@pytest.fixture
def judged(tmp_path):
    """A folder as candidates.py writes it, and what a person has said: what stands up or is only thick cannot be told."""
    kinds = ("up", "thick", "down", "side", "plain", "branch", "dot")
    images, places = images_of(kinds * 3, 1.0)
    np.save(tmp_path / "rec-1001.npy", images.astype(np.float16))
    np.save(tmp_path / "rec-1004.npy", images_of(kinds * 3, 1.0, seed=5)[0].astype(np.float16))
    said, out = {"up": "unsure", "down": "unsure", "thick": "unsure", "side": "yes", "plain": "no", "branch": "no", "dot": "unsure"}, []
    for name in ("rec-1001", "rec-1004"):
        for k, (kind, (z, y, x)) in enumerate(zip(kinds * 3, places)):
            z += k % 2  # not all at one depth
            out.append({"id": f"p{len(out):03d}", "recording": name, "test": False, "kind": "dot", "stands_for": 2.0, "p": [0.4], "voxel": [z, y, x], "z_um": 30.0 - z, "y_um": y * 0.135, "x_um": x * 0.135,
                        "true": kind})
    (tmp_path / "candidates.json").write_text(json.dumps({"networks": ["a.onnx"], "places": out}), encoding="utf-8")
    (tmp_path / "answers.json").write_text(json.dumps({p["id"]: {"answer": said[p["true"]], "seconds": 1} for p in out}), encoding="utf-8")
    return tmp_path


def test_from_the_answers_to_the_page_and_back(judged, monkeypatch, capsys):
    def run(*words):
        monkeypatch.setattr(sys, "argv", ["upright.py", *map(str, words)])
        upright.main()
        return capsys.readouterr().out
    before = {p.name: p.read_bytes() for p in judged.iterdir()}
    numbers = judged / "out" / "numbers.json"
    numbers.parent.mkdir()
    said = run("measure", numbers, "--judged", judged, judged / "answers.json", "--plain", 18, "--processes", 1)
    got = json.loads(numbers.read_text(encoding="utf-8"))
    for name in ("rec-1001", "rec-1004"):
        assert got["about"][name]["step_um"] == pytest.approx(1) and got["about"][name]["psf_um"] == pytest.approx(PSF, rel=0.12) and len(got["plain"][name]) >= 5
    where = {kind: [p["where"] for p in got["places"] if p["true"] == kind] for kind in ("up", "down", "thick", "side", "branch", "dot")}
    assert (where["up"] + where["down"]).count("above or below") >= 11 and where["thick"].count("same depth") >= 5
    assert set(where["side"]) == {"beside a dendrite"} and set(where["branch"]) == {"third process"} and set(where["dot"]) == {"no clear dendrite"}
    assert re.search(r"cannot tell +0\.\d\d 0\.2\d 0\.\d\d +1[1-3] of 18", said), said
    out = judged / "page"
    run("page", out, numbers, "--count", 20, "--known", 4, "--twice", 2)
    text, about = (out / "page.html").read_text(encoding="utf-8"), json.loads((out / "candidates.json").read_text(encoding="utf-8"))
    places = {p["id"]: p for p in about["places"]}
    ways = json.loads(re.search(r"WAYS = (\{.*?\});", text)[1])
    assert set(ways) == set(places) and all(np.hypot(*(np.array(w) - 50).T).min() < 6 for w in ways.values())
    assert [sum(p["was"]["answer"] == "unsure" and (p["was"]["where"] in upright.ON_IT) == on for p in places.values()) for on in (True, False)] == [18, 2]  # those on a dendrite first
    assert sum(p["was"]["answer"] == "no" for p in places.values()) == 2 and len(places) == 22  # of those that were known, only what is on a dendrite
    assert not any(word in text for word in ("rec-1001", "stands_for", '"was"')) and "above or below" not in text[text.index("<script>"):]
    answers = {k: {"answer": "yes" if p["was"]["where"] == "above or below" else "no" if p["was"]["where"] == "same depth" else "unsure"} for k, p in places.items()}
    answers["s001-again"] = answers["s001"]
    (out / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    said = run("count", out, out / "answers.json")
    assert "shown twice: 1, the same answer 1 times" in said and re.search(r"cannot tell +above or below +1[1-3] +0 +0", said) and re.search(r"in (9\d|100) of 100 pairs", said), said
    run("take", out, out / "answers.json", judged / "new")
    before_that, now = (upright.answers_in(f) for f in (judged / "answers.json", judged / "new" / f"{judged.name}.json"))
    assert set(now) == set(before_that) and {k for k in now if now[k] != before_that[k]} == {p["was"]["id"] for k, p in places.items() if p["was"]["answer"] == "unsure" and answers[k]["answer"] != "unsure"}
    with pytest.raises(SystemExit, match="already has"):
        run("page", out, numbers)
    assert {name: (judged / name).read_bytes() for name in before} == before
