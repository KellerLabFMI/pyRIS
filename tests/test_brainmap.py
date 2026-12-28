"""The map of the cortex on the widefield image, regions at places of the brain, and the same places again on a later day."""

import json
import time
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage

from pyris.engine import brainmap
from pyris.engine.brainalign import Shot, Stopped, align
from pyris.engine.brainmap import FOURTEEN, SECOND, BrainMap, Place, Placement, places_of

ALL = (0, 0, 1024, 1024)


# ---------------------------------------------------------------------- an animal
def vessels(seed: int, n: int = 1024) -> np.ndarray:
    """1 is brain, less is a vessel. Every animal has the sinus along the midline, and other vessels than the next one."""
    r = np.random.default_rng(seed)
    width = np.zeros((n, n), np.float32)
    for _ in range(60):
        p, way, w = r.uniform(0, n, 2), r.uniform(0, 2 * np.pi), r.uniform(2, 9)
        for _ in range(400):
            i, j = p.astype(int)
            if not (0 <= i < n and 0 <= j < n):
                break
            width[i, j] = max(width[i, j], w)
            way += r.normal(0, 0.08)
            p = p + 3 * np.array([np.sin(way), np.cos(way)])
    dark = np.exp(-((np.arange(n) - n / 2) / 14) ** 2)[None].repeat(n, 0)
    for lo, hi in ((2, 4), (4, 6), (6, 9)):
        m = ndimage.gaussian_filter(((width > lo) & (width <= hi)).astype(np.float32), (lo + hi) / 3)
        dark = np.maximum(dark, m / m.max())
    return 1 - 0.45 * np.minimum(dark, 1)


def photo(brain, a=1.0, shift=0j, seed=1, roi=ALL, binning=1) -> Shot:
    """The animal mounted differently: turned and zoomed by a about the middle, then shifted. With other light each time."""
    x0, y0, w, h = roi
    r, c = np.random.default_rng(seed), complex(*(v / 2 for v in brain.shape))
    x, y = np.meshgrid(x0 + (np.arange(w // binning) + 0.5) * binning, y0 + (np.arange(h // binning) + 0.5) * binning)
    z = (x + 1j * y - c - shift) / a + c
    light = 8000 * np.exp(-((x / 1024 - r.uniform(0.35, 0.65)) ** 2 + (y / 1024 - r.uniform(0.35, 0.65)) ** 2) / 0.3)
    image = ndimage.map_coordinates(brain, [z.imag - 0.5, z.real - 0.5], order=1, mode="nearest") * light + r.normal(0, 80, x.shape)
    return Shot(image.clip(0).astype(np.uint16), roi, binning)


@pytest.fixture(scope="module")
def brain():
    return vessels(0)


# ---------------------------------------------------------------------- the same place again
@pytest.mark.parametrize("roi, binning", [(ALL, 1), (ALL, 4), ((100, 60, 860, 800), 2)])
def test_a_brain_that_was_mounted_differently_is_found(brain, roi, binning):
    a, shift = 1.03 * np.exp(1j * np.radians(-11)), 90 - 60j
    fit = align(photo(brain), photo(brain, a, shift, seed=2, roi=roi, binning=binning))
    assert fit.good, fit.words()
    points, middle = np.array([300 + 300j, 700 + 300j, 512 + 800j]), 512 + 512j
    np.testing.assert_allclose(fit.a * points + fit.b, a * (points - middle) + middle + shift, atol=1.5)
    assert fit.angle == pytest.approx(-11, abs=0.2) and fit.zoom == pytest.approx(1.03, abs=0.003)


@pytest.mark.parametrize("seed", range(1, 6))
def test_another_animal_is_not_taken_for_it(brain, seed):
    assert not align(photo(brain), photo(vessels(seed), seed=seed + 20)).good


def test_nothing_is_found_in_an_image_of_nothing(brain):
    noise = np.random.default_rng(3).normal(500, 20, (1024, 1024)).astype(np.uint16)
    for nothing in (noise, np.zeros((1024, 1024), np.uint16)):
        with pytest.raises(ValueError, match="today"):
            align(photo(brain), Shot(nothing, ALL))


def test_a_recording_ends_the_search(brain):
    asked = []

    def stop():
        asked.append(1)
        return len(asked) > 3
    with pytest.raises(Stopped):
        align(photo(brain), photo(brain), stop)


# ---------------------------------------------------------------------- places
def test_places_seen_from_above_and_in_a_mirrored_image():
    at = Placement(500 + 800j, 500 + 380j)  # 100 px per mm, the front is up
    assert at.px_per_mm == pytest.approx(100)
    np.testing.assert_allclose(at.on_sensor(1, 0), (600, 800))  # right is right, as when seen from above
    np.testing.assert_allclose(at.on_sensor(0, 2), (500, 600))
    mirrored = Placement(500 + 800j, 500 + 380j, "bregma", True)
    np.testing.assert_allclose(mirrored.on_sensor(1, 2), (400, 600))
    for p in (at, mirrored, Placement(300 + 200j, 610 + 480j, "icv", True)):
        np.testing.assert_allclose(p.on_brain(*p.on_sensor(1.2, 3.4)), (1.2, 3.4))
        assert complex(*p.on_sensor(0, SECOND[p.second][1])) == pytest.approx(p.other)
        assert Placement.from_dict(p.to_dict()).to_dict() == p.to_dict()
    with pytest.raises(ValueError):
        Placement(5 + 5j, 6 + 5j)


def test_the_regions_move_with_the_brain():
    from pyris.engine.brainalign import Fit
    at, a, b = Placement(500 + 800j, 510 + 380j, "bregma", True), 1.02 * np.exp(0.1j), 12 - 30j
    x, y = at.on_sensor(2.0, 3.0)
    later = at.moved(Fit(a, b, 1, 9, 1, 0j)).on_sensor(2.0, 3.0)
    assert complex(*later) == pytest.approx(a * complex(x, y) + b)


def test_the_lab_s_regions_are_on_the_right_side():
    places = places_of(FOURTEEN, 0.3)
    assert len(places) == 14 and all(p.size == 0.3 and (p.ml > 0) == p.name.startswith("right") for p in places)
    by = {p.name: p for p in places}
    assert by["leftV1"].ap < by["leftS1"].ap < by["leftM1"].ap < by["leftM2"].ap


# ---------------------------------------------------------------------- the private files
def _map(folder, lines):
    (folder / "pyris" / "brain-map").mkdir(parents=True, exist_ok=True)
    np.savetxt(folder / "pyris" / "brain-map" / "cortex_outlines.csv", lines, fmt="%d", delimiter=",")


def test_the_outlines_lie_where_the_file_has_them(private_settings):
    with pytest.raises(FileNotFoundError):
        brainmap.outlines()
    lines = np.ones(brainmap.OUTLINE_SHAPE)
    lines[100:301, [128, 228, 328]] = 0  # two areas beside the midline, 2.5 mm wide each
    lines[[100, 300], 128:329] = 0
    _map(private_settings, lines)
    found = brainmap.outlines()
    ml, ap = (np.concatenate([line[k] for line in found]) for k in (0, 1))
    assert len(found) == 3  # two outer ones and the midline, from corner to corner
    assert (ml.min(), ml.max()) == (pytest.approx(-2.5, abs=0.03), pytest.approx(2.5, abs=0.03))
    assert (ap.min(), ap.max()) == (pytest.approx((371 - 300) * 0.025, abs=0.03), pytest.approx((371 - 100) * 0.025, abs=0.03))
    _map(private_settings, np.ones((10, 10)))
    with pytest.raises(ValueError):
        brainmap.outlines()


def test_more_sets_of_regions(private_settings):
    folder = private_settings / "pyris" / "brain-map"
    folder.mkdir(parents=True)
    (folder / "regions_grid.csv").write_text("name,ml_mm,ap_mm,size_mm,shape\nVISp L,-2.5,0.5,0.25,square\n", encoding="utf-8")
    assert brainmap.region_sets() == [FOURTEEN, "grid"]
    assert places_of("grid") == [Place("VISp L", -2.5, 0.5, 0.25, "square")]
    (square,) = brainmap.on_sensor(places_of("grid"), Placement(500 + 800j, 500 + 380j))
    assert square["corners"] == [[237.5, 762.5], [262.5, 762.5], [262.5, 737.5], [237.5, 737.5]]
    (folder / "regions_grid.csv").write_text("name,ml_mm\nx,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="regions_grid.csv"):
        places_of("grid")
    with pytest.raises(ValueError):
        places_of("another")


def test_a_set_of_the_lab_can_leave_the_size_to_the_window_and_replace_the_14_regions(private_settings):
    assert not brainmap.has_sizes(FOURTEEN)
    folder = private_settings / "pyris" / "brain-map"
    folder.mkdir(parents=True)
    before = places_of(FOURTEEN, 0.3)
    rows = "".join(f"{p.name},{p.ml},{p.ap},,circle\n" for p in before)
    (folder / f"regions_{FOURTEEN}.csv").write_text("name,ml_mm,ap_mm,size_mm,shape\n" + rows, encoding="utf-8")
    assert brainmap.region_sets() == [FOURTEEN]
    assert places_of(FOURTEEN, 0.3) == before and not brainmap.has_sizes(FOURTEEN)
    (folder / "regions_grid.csv").write_text("name,ml_mm,ap_mm,size_mm,shape\nVISp L,-2.5,0.5,0.25,square\n", encoding="utf-8")
    assert brainmap.has_sizes("grid")


# ---------------------------------------------------------------------- with an engine
def _engine(tmp_path, mouse="AB_261224_001"):
    cfg = {"hardware": {"camera": "simulated"}, "test_mouse_folder": str(tmp_path / "mice"), "mouse_folder": "", "mouse_folder_local": "",
           "mouse_folder_keep_days": 30, "_path": ""}
    e = SimpleNamespace(cfg=cfg, session={"subject_id": mouse}, said=[])
    e._msg = lambda text, level="INFO": e.said.append((level, text))
    return e


def test_the_first_day_is_kept_and_found_by_the_next_program(tmp_path, brain):
    b = BrainMap(_engine(tmp_path))
    found = b.look("ab_261224_001")
    assert not found.owners
    at, first = Placement(512 + 800j, 520 + 300j, "icv", True), photo(brain, roi=(0, 0, 1024, 1024), binning=2)
    day = b.save_first(found, "axxxb", at, first, "ch525")
    b.close()
    names = sorted(p.name for p in (tmp_path / "mice" / "server" / "axxxb" / "AB_261224_001" / "pyRIS").rglob("*.*"))
    assert names == sorted([day.name, day.name.replace(".json", ".png")])

    later = BrainMap(_engine(tmp_path))
    found = later.look("AB_261224_001")
    again = later.read(found, found.owners[0])
    assert again.placement.to_dict() == at.to_dict() and again.channel == "ch525" and again.shot.roi == ALL and again.shot.binning == 2
    np.testing.assert_array_equal(again.shot.image, first.image)
    fit = later.compare(again, photo(brain, np.exp(0.1j), 40 + 20j, seed=5))
    assert fit.good
    later.found(again, fit)
    middle = 512 + 512j
    assert later.placement.lam == pytest.approx(np.exp(0.1j) * (at.lam - middle) + middle + 40 + 20j, abs=1.5)
    assert later.record()["first_day"]["file"] == day.name
    later.close()


def test_a_recording_never_gets_the_brain_of_another_mouse(tmp_path):
    e = _engine(tmp_path, "")
    b = BrainMap(e)
    assert b.record() is None and not e.said
    b.place(Placement(500 + 800j, 500 + 380j))  # before the ID was entered
    e.session["subject_id"] = "AB_261224_001"
    r = b.record()
    assert r["mouse"] == "AB_261224_001" and len(r["regions"]) == 14 and r["first_day"] is None
    e.session["subject_id"] = "AB_261224_002"
    assert b.record() is None and e.said[-1][0] == "WARN"
    b.write(tmp_path / "file" / "x_brain.json", r)  # its folder is made
    _wait(lambda: (tmp_path / "file" / "x_brain.json").exists())
    (tmp_path / "no folder").write_text("")
    b.write(tmp_path / "no folder" / "x_brain.json", r)  # said, not raised
    _wait(lambda: "could not be saved" in e.said[-1][1])


def _wait(done):
    end = time.time() + 10
    while not done():
        assert time.time() < end
        time.sleep(0.02)


def test_regions_of_a_file_in_pixels_of_the_frames(tmp_path):
    e = _engine(tmp_path)
    b = BrainMap(e)
    b.place(Placement(500 + 800j, 500 + 380j))
    (tmp_path / "a_brain.json").write_text(json.dumps(b.record()), encoding="utf-8")
    regions = brainmap.regions_of_file(tmp_path / "a_brain.json", (100, 200, 800, 800), 2)
    v1 = next(r for r in regions if r.name == "rightV1")
    assert (v1.x, v1.y, v1.radius) == (pytest.approx((500 + 291 - 100) / 2), pytest.approx((800 - 4 - 200) / 2), pytest.approx(5))
