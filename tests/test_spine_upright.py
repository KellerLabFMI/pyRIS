"""tools/deepd3/upright.py: how far above or below a dendrite the light of a bright spot on it lies. All images are made up."""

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


def test_what_the_judged_places_stand_on(judged, monkeypatch, capsys):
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
    assert {name: (judged / name).read_bytes() for name in before} == before
