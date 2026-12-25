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
KINDS = "up", "down", "thick", "branch", "crossing", "side", "plain"
DEEP = {"up": -1.3, "down": 1.3, "crossing": 4.0}  # µm below the dendrite; up: at the depths before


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
        a = spot(slope * ahead, aside, 1.0)
        if kind in ("up", "down", "thick"):
            a += spot(DEEP.get(kind, 0.0), np.hypot(ahead, aside), 0.35)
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
        "up": "above or below", "down": "above or below", "thick": "same depth", "branch": "third process", "crossing": "third process", "side": "beside a dendrite", "plain": "same depth"}
    expected = 0.35 * 1.3 / 1.35  # the middle of the light of both together
    assert n["up"]["shift"] == pytest.approx(-expected, abs=0.1) and n["down"]["shift"] == pytest.approx(expected, abs=0.1)
    assert n["up"]["extra_dz"] == pytest.approx(-1.3, abs=0.5) and abs(n["thick"]["shift"]) < 0.1 and abs(n["plain"]["shift"]) < 0.1
    assert n["crossing"]["third_dz"] == pytest.approx(4, abs=0.5) and abs(n["branch"]["third_dz"]) < 0.4
    assert n["plain"]["long"] == pytest.approx(PSF[0], rel=0.1) and n["plain"]["wide"] == pytest.approx(PSF[1], rel=0.15)


def test_sharpened_images_from_the_side():
    images, places = images_of(("up", "thick"), 2.0, noise=0.004, slope=0.0)
    cuts = []
    for at in places:
        some, z, spot = upright.piece(images, at, 2.0)
        light, to = upright.sharpened(some, z, PSF)
        turn = numbers_of(images, at, 2.0)["turn"]
        cuts.append([upright.from_the_side(a, d, spot, turn, 0.0) for a, d in ((some, z), (light, to))])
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


@pytest.fixture
def judged(tmp_path):
    """A folder as candidates.py writes it, and what a person has said: what stands up or is only thick cannot be told."""
    kinds = ("up", "thick", "down", "side", "plain", "branch")
    images, places = images_of(kinds * 3, 1.0)
    np.save(tmp_path / "rec-1001.npy", images.astype(np.float16))
    np.save(tmp_path / "rec-1004.npy", images_of(kinds * 3, 1.0, seed=5)[0].astype(np.float16))
    said, out = {"up": "unsure", "down": "unsure", "thick": "unsure", "side": "yes", "plain": "no", "branch": "no"}, []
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
    said = run("measure", numbers, "--judged", judged, judged / "answers.json", "--plain", 40, "--processes", 1)
    got = json.loads(numbers.read_text(encoding="utf-8"))
    for name in ("rec-1001", "rec-1004"):
        about = got["psf"][name]
        assert about["step_um"] == pytest.approx(1) and about["psf_um"][0] == pytest.approx(PSF[0], rel=0.1) and 0.8 < about["psf_um"][1] < 1.2 and len(got["plain"][name]) >= 3
    where = {kind: [p["where"] for p in got["places"] if p["true"] == kind] for kind in ("up", "down", "thick", "side", "branch")}
    assert (where["up"] + where["down"]).count("above or below") >= 11 and where["thick"].count("same depth") >= 5
    assert set(where["side"]) == {"beside a dendrite"} and set(where["branch"]) == {"third process"}
    assert re.search(r"cannot tell +0\.\d\d 0\.[23]\d 0\.\d\d +1[1-3] of 18", said), said
    out = judged / "page"
    run("page", out, numbers, "--count", 12, "--known", 4, "--twice", 2)
    text, about = (out / "page.html").read_text(encoding="utf-8"), json.loads((out / "candidates.json").read_text(encoding="utf-8"))
    places = {p["id"]: p for p in about["places"]}
    turns = json.loads(re.search(r"TURNS = (\{.*?\});", text)[1])
    assert len(places) == 14 and set(turns) == set(places) and all(-90 <= t <= 90 for t in turns.values())  # of those that were known, only what is on a dendrite
    assert not any(word in text for word in ("rec-1001", "stands_for", "above or below", '"was"'))
    answers = {k: {"answer": "yes" if p["was"]["where"] == "above or below" else "no"} for k, p in places.items()}
    answers["s001-again"] = answers["s001"]
    (out / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    said = run("count", out, out / "answers.json")
    assert "shown twice: 1, the same answer 1 times" in said and re.search(r"cannot tell +above or below +\d+ +0 +0", said) and re.search(r"in (9\d|100) of 100 pairs", said), said
    with pytest.raises(SystemExit, match="already has"):
        run("page", out, numbers)
    assert {name: (judged / name).read_bytes() for name in before} == before
