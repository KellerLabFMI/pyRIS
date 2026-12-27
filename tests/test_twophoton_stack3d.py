"""z series in 3D: reading the depths of a file, dendrites and spines, the process, the view and its window. The dendrite is made up,
and the network of the tests (tests/data/deepd3_small.onnx) was trained with such drawings only: it says nothing about real images."""

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.playback import open_movie
from pyris.engine.twophoton import corrected, headset, reconstruct, render, sharpen, spines, stackcheck, stacklook, zlayout, zstack
from pyris.engine.twophoton.binfile import BinWriter, write_ini

SIZE = (1.0, 0.1, 0.1)
NETWORK = Path(__file__).parent / "data" / "deepd3_small.onnx"


def test_the_data_viewer_opens_without_scipy():
    """It takes a third of a second to load, and 50 MB: only a z series needs it."""
    code = "import sys, pyris.gui.playback_page; print(*[name for name in sys.modules if name.startswith('scipy')])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and not done.stdout.strip(), done.stdout + done.stderr


def tube(grid, a, b, radius):
    """Voxels around the line from a to b; twice as long in z, as the microscope shows it."""
    a, b = np.array(a, float), np.array(b, float)
    d = b - a
    t = np.clip(sum((g - p) * v for g, p, v in zip(grid, a, d)) / max(d @ d, 1e-9), 0, 1)
    return sum(((g - p - t * v) / s) ** 2 for g, p, v, s in zip(grid, a, d, (2, 1, 1))) < radius ** 2


def neuron(shape=(16, 240, 400), size=SIZE):
    """(dendrite, spines, places of the spines z, y, x in µm). A dendrite of 36 µm with a branch of 11 µm and 11 spines."""
    grid = np.meshgrid(*((np.arange(n) + 0.5) * d for n, d in zip(shape, size)), indexing="ij")
    dendrite = tube(grid, (5, 10, 2), (11, 10, 38), 0.6) | tube(grid, (8, 10, 20.5), (8, 20, 25), 0.5)
    heads, places = np.zeros(shape, bool), []
    for i, x in enumerate(np.arange(5, 36, 3.0)):
        at = (5 + 6 * (x - 2) / 36, 10 + (1.5 if i % 2 else -1.5), x)
        heads |= tube(grid, at, at, 0.38)
        places.append(at)
    return dendrite, heads, places


def matched(found, places, z0=0.0) -> int:
    """How many of the places have a spine within 0.5 µm in the plane and 2 µm in z."""
    at = np.array([(s.z_um - z0, s.y_um, s.x_um) for s in found]).reshape(-1, 3)
    return sum(bool(((np.abs(at[:, 0] - z) < 2) & (np.hypot(at[:, 1] - y, at[:, 2] - x) < 0.5)).any()) for z, y, x in places)


def recording(folder, name="S1-T7", frames=6, extra=None, shake=3, up=False, stacks=1, lost=()):
    """A file as pyRIS writes it: 14 lines of flyback, noise, an animal that moves, depths from 100 µm on."""
    dendrite, heads, places = neuron()
    light = ndimage.gaussian_filter(dendrite * 400.0 + heads * 330.0, (0.6, 1.5, 1.5))
    rng = np.random.default_rng(5)
    order = range(len(light))[::-1] if up else range(len(light))
    folder.mkdir(exist_ok=True)
    w = BinWriter(folder / f"{name}_ch525.bin", (254, 400))
    for _ in range(stacks):
        for k in order:
            for _f in range(frames):
                by = rng.integers(-shake, shake + 1, 2)
                image = np.zeros((254, 400), np.int16) if w.frames in lost else \
                    np.pad(np.roll(light[k], by, (0, 1)) + rng.normal(100, 40, light[k].shape), ((14, 0), (0, 0))).astype(np.int16)
                w.write(image)
    w.close()
    write_ini(folder / f"{name}_ch525.ini", extra or {
        "piezo.nbrlayers": 1, "pyris.framerate_per_layer_hz": 60.0, "pyris.flyback_lines": 14, "pyris.first_frame_in_recording": 0,
        "pyris.roi_x0": 0, "pyris.roi_y0": 0, "pyris.roi_width": 400, "pyris.roi_height": 254, "pyris.full_width": 400, "pyris.full_height": 254,
        "pyris.scan.acquisition": "z" if stacks == 1 else "time_z", "pyris.scan.z_order": "stacks", "pyris.scan.um_per_px": [0.1, 0.1],
        "pyris.scan.z_depths_um": [100.0 + k for k in order], "pyris.scan.z_frames_per_depth": frames, "pyris.scan.z_stacks": stacks})
    return folder / f"{name}_ch525.bin", places


# ---------------------------------------------------------------------- the stack
def test_the_frames_of_each_depth():
    lay = zstack.Layout(4, (30.0, 20.0, 10.0), stacks=2, first=8, um_per_px=(0.5, 0.75))  # the file begins with the last depth of the first stack
    assert lay.step_um == 10 and lay.numbers(16, 0) == [(2, range(0, 4))]
    assert lay.numbers(16, 1) == [(0, range(4, 8)), (1, range(8, 12)), (2, range(12, 16))] and lay.stacks_in(16) == [1]
    assert lay.changed(16, 9, 5.0, (1, 1)).z_um == (30.0, 25.0, 20.0)  # the frames are known, the step is corrected
    iris = zstack.Layout(4, (0.0, 2.0, 4.0, 6.0), known=False).changed(16, 8, 3.0, (1, 1))
    assert iris.frames == 8 and iris.z_um == (0.0, 3.0)
    down = zstack.Layout(4, (0.0, -2.0, -4.0, -6.0), known=False)
    assert down.changed(16, 8, 2.0, (1, 1)).z_um == (0.0, -2.0) and down.changed(16, 8, 3.0, (1, 1)).z_um == (0.0, -3.0)


def test_only_z_series_have_a_layout(tmp_path):
    def of(n=60, **info):
        return zlayout.layout_of(SimpleNamespace(info=info, path=Path("a.bin"), n=n))
    assert of(**{"pyris.scan.acquisition": "time"}) is None and of() is None
    assert zlayout.layout_of(SimpleNamespace(info={}, path=Path("a.wid"), n=9)) is None
    lay = of(**{"FPGA.framesperzstep": "20", "FPGA.zstep": "5"})  # a file of Iris
    assert not lay.known and lay.z_um == (0.0, 5.0, 10.0) and lay.um_per_px == (0.0, 0.0)
    assert of(**{"FPGA.framesperzstep": "0", "FPGA.zstep": "5"}) is None and of(**{"FPGA.framesperlayer": "20", "FPGA.zstep": "5"}) is None
    lay = of(5000, **{"FPGA.framesperzstep": "2.0E+1", "FPGA.framesperlayer": "2.0E+2", "FPGA.zstep": "-2.0E+0"})  # as recorded with Iris
    assert lay.frames == 200 and lay.z_um[:2] == (0.0, -2.0) and len(lay.z_um) == 25


@pytest.mark.parametrize("up", (False, True))
def test_the_images_are_in_line_and_go_down(tmp_path, up):
    path, _ = recording(tmp_path, up=up, shake=8)
    before = path.read_bytes()
    movie = open_movie(path)
    lay = zlayout.layout_of(movie)
    s = zstack.read_stack(movie, lay)
    loose = zstack.read_stack(movie, lay, frames_in_line=False)
    dendrite, heads, _ = neuron()
    truth = ndimage.gaussian_filter(dendrite * 400.0 + heads * 330.0, (0.6, 1.5, 1.5))
    assert s.images.shape == (16, 240, 400) and s.z_um[0] == 100 and s.z_um[-1] == 115 and s.size_um == (1.0, 0.1, 0.1)
    inside = (slice(None), slice(10, -10), slice(10, -10))
    better, worse = (np.corrcoef(a.images[inside].ravel(), truth[inside].ravel())[0, 1] for a in (s, loose))
    assert better > 0.7 and better > worse + 0.05, (better, worse)  # 0.84 without any movement: the rest is noise
    part = zstack.read_stack(movie, lay, region=(200, 50, 300, 130), frames_in_line=False)
    assert np.array_equal(part.images, loose.images[:, 50:130, 200:300])
    assert path.read_bytes() == before


def test_lost_frames_are_left_out_and_a_lost_depth_is_filled(tmp_path):
    path, _ = recording(tmp_path, frames=2, shake=0, lost=(4, 10, 11))
    (tmp_path / f"{path.stem}_frames.csv").write_text("frame,status\n" + "".join(f"{k},{'blank' if k in (4, 10, 11) else 'ok'}\n" for k in range(32)))
    movie = open_movie(path)
    s = zstack.read_stack(movie, zlayout.layout_of(movie), frames_in_line=False)
    assert s.left_out == 3 and s.images.shape[0] == 16 and np.allclose(np.diff(s.z_um), 1)
    assert np.allclose(s.images[2], movie.frame(5)) and np.allclose(s.images[5], (s.images[4] + s.images[6]) / 2, atol=0.01)


def test_the_depths_are_moved_and_what_shows_nothing_is_left_out(tmp_path):
    rng = np.random.default_rng(1)
    cells = ndimage.gaussian_filter(rng.random((6, 160, 200)), (1.5, 2, 2)) * 5000
    shifts = np.array([(0, 0), (4, -3), (-3, 5), (2.5, 2), (-4, -4), (1, 0)], float)
    w = BinWriter(tmp_path / "S1-T8_ch525.bin", (160, 200))
    for k, by in enumerate(shifts):
        for a in (cells[max(0, k - 1)], cells[k]):  # the first frame of a depth still shows the one before
            w.write((ndimage.shift(a, -by, order=3, mode="wrap") * (k != 2)).astype(np.int16))
    w.close()
    movie, lay = open_movie(tmp_path / "S1-T8_ch525.bin"), zstack.Layout(2, tuple(range(6)), um_per_px=(0.5, 0.5))
    late = [(d, 0, 1, d - 1) for d in range(1, 6)]
    s = zstack.read_stack(movie, lay, shifts=shifts, elsewhere=late, without=(2,))
    inside = (slice(None), slice(8, -8), slice(8, -8))
    want = cells.copy()
    want[2] = (cells[1] + cells[3]) / 2  # a depth without light: between its neighbours
    assert np.abs(s.images[inside] - want[inside]).max() < 0.02 * cells.max() and np.array_equal(s.shifts, shifts) and len(s.z_um) == 6
    part = zstack.read_stack(movie, lay, region=(30, 20, 90, 70), shifts=shifts, elsewhere=late, without=(2,))
    assert np.abs(part.images - want[:, 20:70, 30:90]).max() < 0.02 * cells.max()  # with what was recorded beside the region
    s = zstack.read_stack(movie, lay, shifts=shifts, without=(0, 5))
    assert s.z_um.tolist() == [1, 2, 3, 4]  # nothing is made up at the ends


def test_frames_are_used_at_the_depth_that_they_show():
    movie = SimpleNamespace(n=40, width=30, height=20, blank=np.zeros(40, bool), rows=lambda frames, a, b: [np.full((b - a, 30), i) for i in frames])
    movie.blank[[3, 12]] = True
    lay = zstack.Layout(10, (0.0, 1.0, 2.0, 3.0), um_per_px=(1.0, 1.0))
    s = zstack.read_stack(movie, lay, elsewhere=((1, 0, 4, 0), (2, 0, 10, 1), (3, 0, 5, 9)), frames_in_line=False)
    assert s.left_out == 2 and s.z_um.tolist() == [0, 1, 2, 3]
    want = [np.mean([0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 13]), np.mean(range(14, 30)), 0, np.mean(range(30, 40))]
    want[2] = (want[1] + want[3]) / 2  # no frame shows it; and depth 9 is not in this file
    assert np.allclose(s.images.mean((1, 2)), want)


# ---------------------------------------------------------------------- the check
UM = 0.27, 0.54  # of a pixel, x and y


def tissue(depths=12, shape=(200, 300), seed=1, upright=()):
    """Dendrites at all angles, [depth, line, pixel] in photons per frame, the depths 2 µm apart. upright: places (line, pixel) of some that go straight down."""
    rng = np.random.default_rng(seed)
    size = np.array([2.0, *UM[::-1]])
    out = np.zeros((depths, *shape), np.float32)
    for _ in range(50):
        angle = rng.uniform(0, 2 * np.pi)
        way = np.array([rng.normal(0, 0.3), np.sin(angle), np.cos(angle)])
        at = ((rng.uniform(0, 1, 3) * out.shape * size + np.arange(-200, 200, 0.1)[:, None] * way) / size).round().astype(int)
        at = at[((at >= 0) & (at < out.shape)).all(1)]
        np.add.at(out, tuple(at.T), 10 ** rng.uniform(-1, 0.3))
    for line, pixel in upright:
        out[:, line - 2:line + 3, pixel - 4:pixel + 5] += out.max() / 3
    out = ndimage.gaussian_filter(out, (0.76, 0.63, 1.26))
    return out / np.percentile(out, 99) * 1.3


BODY_UM = 1.0, 1.5  # the same in the images of cell bodies


def bodies(depths=12, shape=(200, 300), seed=1):
    """Cell bodies, 10 to 16 µm wide. Of one after the other its light in all depths, 2 µm apart, [depth, line, pixel]."""
    rng, (y, x) = np.random.default_rng(seed), np.ogrid[:shape[0], :shape[1]]
    for _ in range(140):
        r, at = rng.uniform(5, 8), rng.uniform(-10, 10 + np.array([2 * depths, shape[0] * BODY_UM[1], shape[1] * BODY_UM[0]]))
        disc = np.exp(-(((y * BODY_UM[1] - at[1]) ** 2 + (x * BODY_UM[0] - at[2]) ** 2) / r ** 2) ** 2)
        yield (0.45 * rng.gamma(4, 0.25) * np.exp(-((2 * np.arange(depths) - at[0]) / r) ** 2)[:, None, None] * disc).astype(np.float32)


class Frames:
    """A channel that is made while it is read: photons with their noise, 52 counts each. shifts: (lines, pixels) by which each depth has to be moved back.
    shows: {(depth, frame of it): depth that it shows}. ways: {the same: (lines, pixels) by which this frame has to be moved back too}.
    active: [(light of a cell, [depth, line, pixel], the frame in which it lights up, in how many frames it fades)]"""

    path, blank = Path("S1-T9_ch525.bin"), None

    def __init__(self, cells, shifts, per_depth=40, late=0, dark=(), stuck=(), light=1.0, seed=0, shows=None, ways=None, active=()):
        self.n, (_, self.height, self.width) = len(cells) * per_depth, cells.shape
        self.active = [(a * light, *when) for a, *when in active]
        self.per_depth, self.late, self.dark, self.shows, self.ways = per_depth, late, dark, shows or {}, ways or {}
        self.blank = np.zeros(self.n, bool)
        self.rng = np.random.default_rng(seed)
        self.seen = [np.clip(ndimage.shift(a * light, -np.array(by, float), order=1, mode="nearest"), 0, None) + 0.08 for a, by in zip(cells, shifts)]
        for d in stuck:
            self.seen[d] = self.seen[d - 1]

    def rows(self, indices, y0, y1):
        for i in indices:
            d, k = divmod(int(i), self.per_depth)
            a = self.seen[self.shows.get((d, k), max(0, d - 1) if k < self.late else d)] * (d not in self.dark)
            a = a + sum(np.exp((first - i) / fades) * cell[d] for cell, first, fades in self.active if first <= i < first + 4 * fades)
            if (d, k) in self.ways:
                a = ndimage.shift(a, -np.array(self.ways[d, k], float), order=1, mode="nearest")
            noise = self.rng.standard_normal((self.height, self.width), np.float32)
            yield (np.clip(a + np.sqrt(a) * noise, 0, None) * 52 + 3 * noise[::-1]).astype(np.int16)[y0:y1]


def checked(cells, shifts, um=UM, **how):
    movie = Frames(cells, shifts, **how)
    lay = zstack.Layout(movie.per_depth, tuple(-2.0 * k for k in range(len(cells))), um_per_px=um)
    found = stacklook.look([movie], lay)
    return found, *stackcheck.words(found, lay)


def test_what_is_in_order_is_left_alone():
    found, kind, text = checked(tissue(), np.zeros((12, 2)))
    assert not found.moves and not found.even_out and found.lost == 0 and not found.elsewhere + found.dark + found.same + found.unclear
    assert kind == "ok" and text == "z series checked, 12 depths. The depths lie in line."


def test_an_even_shift_and_jumps_are_measured():
    k = np.arange(12)[:, None]
    shifts = k * np.array([0.05, 0.9]) + (k > 4) * np.array([3, -5]) + (k > 8) * np.array([-2, 6])
    for light in (1.0, 0.15):
        found, kind, text = checked(tissue(), shifts, light=light)
        off = np.hypot(*((np.array(found.shifts) - shifts + np.median(shifts, axis=0)) * UM[::-1]).T)
        assert found.even_out and off.max() < 0.6 and kind == "ok", (light, off.round(2), text)
        assert 0.8 < found.even[1] < 1.0 and 1.8 < found.jump < 2.4 and "moved by 0.1" in text and "and jumped by up to 2" in text
        left = np.array(found.without_even()) - shifts + k * np.array([0.05, 0.9])
        assert np.hypot(*((left - np.median(left, axis=0)) * UM[::-1]).T).max() < 0.6


@pytest.mark.parametrize("light, frames", ((1.0, 40), (0.3, 40), (1.0, 10), (6.0, 1)))
def test_cell_bodies_are_not_moved_by_their_noise(light, frames):
    """What is finer in the images than a cell is noise, and must not say where the cells are."""
    cells, still = sum(bodies()), np.zeros((12, 2))
    found, kind, text = checked(cells, still, BODY_UM, light=light, per_depth=frames)
    assert kind == "ok" and text == "z series checked, 12 depths. The depths lie in line." and not found.moves, text
    jump = still + (np.arange(12) > 5)[:, None] * np.array([1.0, -2.0])  # 1.5 and 2 µm
    found, kind, text = checked(cells, jump, BODY_UM, light=light, per_depth=frames)
    off = (np.array(found.shifts) - jump) * BODY_UM[::-1]
    assert np.hypot(*(off - np.median(off, axis=0)).T).max() < 0.5 and 2.0 < found.jump < 3.0 and kind == "ok" and not found.elsewhere, text


def test_what_dim_images_cannot_show_is_said():
    jump = (np.arange(12) > 5)[:, None] * np.array([0.5, 0.0])  # 0.8 µm
    found, kind, text = checked(sum(bodies()), jump, BODY_UM, light=0.1)
    assert not found.moves and 1.5 < found.unseen < 3.5 and kind == "warning"
    assert text == f"z series checked, 12 depths. Look at it: the images are so dim that a jump of less than {found.unseen:.1f} µm between two depths cannot be seen."


def test_active_cells_are_not_taken_for_a_movement():
    cells, rng = bodies(seed=2), np.random.default_rng(0)
    some = [next(cells) for _ in range(40)]
    active = [(3 * some[k], int(rng.integers(0, 480)), 9) for k in rng.integers(0, 40, 80)]
    found, kind, text = checked(sum(some) + sum(cells), np.zeros((12, 2)), BODY_UM, active=active)
    assert kind == "ok" and text == "z series checked, 12 depths. The depths lie in line.", text


@pytest.mark.parametrize("light", (1.0, 0.15))
def test_frames_that_show_another_depth_are_found(light):
    shifts = np.arange(12)[:, None] * np.array([0.0, 0.9])
    found, kind, text = checked(tissue(seed=2), shifts, late=9, light=light)  # the stage arrives late
    assert found.elsewhere == tuple((d, 0, 10, d - 1) for d in range(1, 12)) and kind == "warning"
    assert "In 3D, 23 % of the frames, from depths 2 to 12, are used at the depth beside it, which they show" in text
    shows = {(3, k): 2 for k in range(24)} | {(7, k): 8 for k in range(10, 22)}  # the brain moves: most frames of a depth, and there and back
    found, kind, text = checked(tissue(seed=3), shifts, shows=shows, light=light)
    assert [(d, other) for d, _, _, other in found.elsewhere] == [(3, 2), (7, 8)] and "from depths 4 and 8," in text and kind == "ok" and not found.same
    assert max(abs(v - w) for (_, *a, _), b in zip(found.elsewhere, ((0, 24), (10, 22))) for v, w in zip(a, b)) <= 3


@pytest.mark.parametrize("part, moved", ((0.85, ()), (1.0, ((4, 20, 40, 5),))))
def test_frames_that_show_two_depths_stay_unless_they_look_more_like_the_other(part, moved):
    cells = tissue()
    cells[5] *= 0.1
    movie = Frames(cells, np.zeros((12, 2)), per_depth=80, shows={(4, k): 12 for k in range(20, 40)})
    movie.seen.append(part * movie.seen[5] + (1 - part) * movie.seen[4])  # of the dim depth so much, but its own is brighter
    assert stacklook.look([movie], zstack.Layout(80, tuple(-2.0 * k for k in range(12)), um_per_px=UM)).elsewhere == moved


def test_only_what_looks_most_like_another_depth_is_put_there():
    own = np.repeat(np.arange(4)[:, None], 6, axis=1)
    like = np.where(np.arange(4) == own[..., None], 1.0, 0.5)  # [depth, piece, image]: each looks most like its own
    seem = own.copy()
    seem[1, 1:4], seem[2, :2], seem[2, 4:], seem[0, 5] = 2, 3, 1, 1
    known = np.array([True, True, True, True])
    assert (stacklook._really(seem.copy(), like, known) == own).all()
    like[1, 1:4, 2], like[2, :2, 3], like[2, 4:, 1], like[0, 5, 1] = (0.9, 1.4, 0.9), 1.2, 1.2, 1.2  # those of depth 1 together, not each of them
    assert (stacklook._really(seem.copy(), like, known) == seem).all()
    like[2, :2, 1] = 1.3  # these look even more like the depth on the other side of their own
    left = seem.copy()
    left[2, :2] = 2
    assert (stacklook._really(seem.copy(), like, known) == left).all()
    known[1] = False  # of which there is no image
    assert (stacklook._really(seem.copy(), like, known) == seem).all()


def walk(n, seed, sd=0.35):
    """An animal that wanders about: (lines, pixels) of each frame, 0 on average."""
    way = ndimage.gaussian_filter1d(np.random.default_rng(seed).standard_normal((n, 2)), 8, axis=0, mode="nearest")
    way = (way - way.mean(0)) / way.std(0) * sd / UM[::-1]
    return way


@pytest.mark.parametrize("light", (1.0, 0.1))
def test_the_frames_of_a_depth_are_followed(light):
    cells, way = tissue(depths=1), walk(120, 4)
    seen = list(Frames(cells, [(0, 0)], per_depth=120, light=light, ways={(0, k): by for k, by in enumerate(way)}).rows(range(120), 0, 200))
    by = zstack.follow(seen, 19, UM[::-1])
    off = ((by - way) * UM[::-1]).std(0)
    assert off.max() < (0.08 if light == 1 else 0.15), (light, off)
    two = zstack.follow(seen[:2], 19, UM[::-1])
    assert (np.allclose(two.sum(0), 0) if light == 1 else two is None) and zstack.follow(seen[:1], 19) is None  # two dim ones have too little in common
    assert zstack.follow([np.full((90, 120), 7.0)] * 9, 19) is None  # nothing to see
    assert zstack.follow(list(np.random.default_rng(0).poisson(0.1, (40, 200, 300))), 19) is None


def test_the_movement_during_a_depth_is_measured_and_taken_out():
    cells, way = tissue(depths=6), np.stack([walk(40, d, 0.6) for d in range(6)])
    ways = {(d, k): by for d in range(6) for k, by in enumerate(way[d])}
    lay = zstack.Layout(40, tuple(-2.0 * k for k in range(6)), um_per_px=UM)
    for light in (1.0, 0.15):
        found, kind, text = checked(cells, np.zeros((6, 2)), light=light, ways=ways)
        assert abs(found.within - np.percentile(np.hypot(*(way * UM[::-1]).reshape(-1, 2).T), 90)) < 0.25, (light, found.within)
        assert kind == "ok" and f"moved during the depths, mostly by less than {found.within:.1f} µm." in text, text
        left = stackcheck.moved(lay, 240, {0: found}).reshape(6, 40, 2) - way
        assert ((left - left.mean(1, keepdims=True)) * UM[::-1]).std((0, 1)).max() < 0.2, light  # it was 0.6 µm
    found, _, text = checked(cells, np.zeros((6, 2)), light=0.15, ways={at: by for at, by in ways.items() if at[0] == 2})
    assert "Corrected: the image moved during depth 3." in text and [bool(w) for w in found.during] == [d == 2 for d in range(6)], text
    found = checked(cells, np.zeros((6, 2)), light=0.15)[0]
    assert found.within < 0.25 and not found.during


def test_frames_are_put_to_parts_of_a_pixel():
    cells, way, inside = tissue(depths=1)[0], walk(60, 1, 0.5), (slice(12, -12), slice(12, -12))
    seen = [zstack.placed(cells, -by) for by in way]
    exact, whole, still = (float((zstack._mean(seen, by, np.array(UM[::-1])) - cells)[inside].std()) for by in (way, np.round(way), None))
    assert exact < 0.25 * whole and whole < 0.25 * still, (exact, whole, still)
    noise = np.random.default_rng(0).standard_normal((60, 200, 300), np.float32)
    mean = zstack._mean(list(noise), way, np.array(UM[::-1]))[inside]  # it stays as fine as it was: the sharpening takes it from the images
    assert abs(sharpen.noise_of(mean[None]) * 60 - 1) < 0.05 and abs(mean.var() * 60 - 1) < 0.05
    aside = zstack.placed(cells, (3.0, -7.0), beside=-1.0)
    assert np.array_equal(aside[3:, :-7], cells[:-3, 7:]) and (aside[:3] == -1).all() and (aside[:, -7:] == -1).all()
    assert zstack.placed(cells, (0.5, -0.25)).shape == cells.shape


def test_frames_of_another_depth_are_put_where_its_own_lie():
    cells, shifts = tissue(depths=5, seed=3), np.arange(5)[:, None] * np.array([0.0, 0.9])
    shows = {(3, k): 2 for k in range(24)}  # up and to the side
    movie = Frames(cells, shifts, light=30, shows=shows, ways={at: (1.6, -3.0) for at in shows})
    lay = zstack.Layout(40, tuple(-2.0 * k for k in range(5)), um_per_px=UM)
    found = stacklook.look([movie], lay)
    assert [(d, other) for d, _, _, other in found.elsewhere] == [(3, 2)]
    inside = slice(12, -12), slice(12, -12)

    def like(elsewhere, depth, **how):
        s = zstack.read_stack(movie, lay, shifts=found.shifts, elsewhere=elsewhere, **how)
        by = zstack.Aligner(cells[depth], 9)(s.images[::-1][depth], fine=True)  # the stack goes up here, and 0 is its middle
        return np.corrcoef(ndimage.shift(s.images[::-1][depth], by, order=3)[inside].ravel(), cells[depth][inside].ravel())[0, 1]
    for how in ({}, {"frames_in_line": False}):
        assert like(found.elsewhere, 2, **how) > 0.98 and like(found.elsewhere, 3, **how) > 0.98, how
    assert like((), 3) < 0.95  # where they were recorded


def test_dark_and_stuck_depths_are_said():
    shifts = np.arange(12)[:, None] * np.array([0.0, 0.9])
    found, kind, text = checked(tissue(seed=2), shifts, dark=(6,), stuck=(3,))
    assert found.dark == (6,) and found.same == (3,) and kind == "warning" and found.even_out
    assert "hardly any light at depth 7" in text and "depth 4 shows nearly the same image" in text and not found.elsewhere
    assert checked(sum(bodies()), np.zeros((12, 2)), BODY_UM, stuck=(5,))[0].same == (5,)  # one after the other they are much more alike than dendrites
    found, _, text = checked(tissue(seed=2), shifts, dark=range(8, 12))
    assert found.dark == (8, 9, 10, 11) and "depths 9 to 12" in text
    movie = Frames(tissue(), shifts)
    movie.blank[[5, 90]] = True
    assert stacklook.look([movie], zstack.Layout(40, tuple(range(12)), um_per_px=UM)).lost == 2


def test_nothing_is_made_up_from_noise():
    found, kind, text = checked(np.zeros((12, 200, 300), np.float32), np.zeros((12, 2)))
    assert not found.moves and not found.elsewhere + found.dark + found.same and kind == "warning" and "cannot be measured" in text


def test_the_channel_with_most_to_see_is_taken():
    cells, shifts = tissue(), np.arange(12)[:, None] * np.array([0.0, 0.9])
    nothing, good = Frames(np.zeros_like(cells), shifts), Frames(cells, shifts)
    assert stacklook._clearest([nothing, good], zstack.Layout(40, tuple(range(12))), 0) is good


def test_every_frame_gets_the_shift_of_its_depth():
    lay = zstack.Layout(2, (0.0, 1.0, 2.0), stacks=2, first=1)
    found = stackcheck.Found(shifts=((-1, 0), (0, 0), (2, 1)), even=(1.5, 0.5), even_out=True, during=((), ((0, 0, -1), (1, 1, 1)), ()))
    moved = stackcheck.moved(lay, 13, {1: found})
    assert moved[:5].tolist() == [[-1.5, -0.5], [0, 0], [0, 0], [1.5, 0.5], [1.5, 0.5]]  # not looked at yet: what is the same in every stack
    assert moved[5:11].tolist() == [[-1, 0]] * 2 + [[0, -1], [1, 1]] + [[2, 1]] * 2


def test_the_check_waits_for_recordings_and_gives_up_what_was_left(tmp_path):
    path, _ = recording(tmp_path, frames=8)
    rec = SimpleNamespace(movies=[open_movie(path)], layer=0)
    held = [True]
    check = stackcheck.StackCheck(lambda: held[0])

    def until_it(done, seconds=30):
        end = time.time() + seconds
        while not done():
            assert time.time() < end
            time.sleep(0.01)
    try:
        job = check.look(rec, zlayout.layout_of(rec.movies[0]))
        until_it(lambda: job.waits)
        time.sleep(0.3)
        assert job.found is None and job.part == 0
        check.leave()
        held[0] = False
        time.sleep(0.5)
        assert job.found is None and not job.error  # it was given up
        job = check.look(rec, zlayout.layout_of(rec.movies[0]))
        until_it(lambda: job.rec is None)
        assert job.found is not None and not job.error
        again = check.look(rec, zlayout.layout_of(rec.movies[0]))
        until_it(lambda: again.rec is None)
        assert again.found is job.found  # known by now
        bad = check.look(rec, zstack.Layout(1000, (0.0, 1.0), um_per_px=UM))
        until_it(lambda: bad.rec is None)
        assert "fewer than two depths" in bad.error
    finally:
        check.shutdown()
    assert not check._thread.is_alive()


def z_file(folder, cells, shifts, per_depth=16, name="S1-T9", channel="ch525"):
    """The same as a file of pyRIS."""
    movie = Frames(cells, shifts, per_depth)
    folder.mkdir(exist_ok=True)
    w = BinWriter(folder / f"{name}_{channel}.bin", cells.shape[1:])
    for image in movie.rows(range(movie.n), 0, movie.height):
        w.write(image)
    w.close()
    write_ini(folder / f"{name}_{channel}.ini", {
        "piezo.nbrlayers": 1, "pyris.framerate_per_layer_hz": 30.0, "pyris.scan.acquisition": "z", "pyris.scan.z_order": "stacks", "pyris.scan.z_stacks": 1,
        "pyris.scan.um_per_px": list(UM), "pyris.scan.z_depths_um": [100 - 2.0 * k for k in range(len(cells))], "pyris.scan.z_frames_per_depth": per_depth})
    return folder / f"{name}_{channel}.bin"


def test_regions_stay_on_what_they_were_drawn_on(tmp_path):
    from pyris.engine.playback import Player, Region
    cells = np.zeros((5, 60, 80), np.float32)
    cells[:, 20:30, 40:50] = 10
    shifts = np.arange(-2, 3)[:, None] * np.array([3, -7])
    path = z_file(tmp_path, cells, shifts, 4)
    before = path.read_bytes()
    player = Player()
    try:
        player.open(str(path))
        end = time.time() + 20
        while player.recording is None:
            assert time.time() < end
            time.sleep(0.01)
        regions = [Region("1", "rect", 45, 25, width=6, height=6), Region("2", "circle", 45, 25, radius=3), Region("3", "rect", 5, 25, width=6, height=6)]
        player.set_regions(regions)

        def means(region):
            while (t := player.trace(0, region)) is None or not t.done.all():
                assert time.time() < end
                time.sleep(0.01)
            return t.values.reshape(5, 4).mean(1) / 52
        plain = means(regions[0])
        assert abs(plain[2] - 10) < 1 and plain[[0, 4]].max() < 1
        player.set_moved(np.repeat(shifts, 4, axis=0) + 0.2)
        for r in regions[:2]:
            assert np.abs(means(r) - 10).max() < 1.5, means(r)
        assert np.isnan(means(regions[2])[0]) and not np.isnan(means(regions[2])[1:]).any()  # beside the image of that depth
        player.set_moved(None)
        assert np.allclose(means(regions[0]), plain)
    finally:
        player.shutdown()
    assert path.read_bytes() == before


def test_playback_checks_and_corrects_every_z_series(tmp_path):
    from PySide6 import QtWidgets

    from pyris.engine.playback import Region
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    shifts = (np.arange(10) - 4.5)[:, None] * np.array([0.0, 3.0])
    path = z_file(tmp_path / "data", tissue(10, (160, 220), upright=((80, 110),)), shifts)
    dim = np.zeros((10, 160, 220), np.float32)
    dim[:, 76:85, 104:117] = 1  # the other channel shows only one thing: its own images would not be enough
    z_file(tmp_path / "data", dim, shifts, channel="ch610")
    no_z = z_file(tmp_path / "other", np.ones((3, 40, 50), np.float32), np.zeros((3, 2)), 4, "S1-T10")
    no_z.with_suffix(".ini").unlink()
    write_ini(no_z.with_suffix(".ini"), {"piezo.nbrlayers": 1, "pyris.framerate_per_layer_hz": 30.0, "pyris.scan.acquisition": "time"})
    before = {p: p.read_bytes() for p in path.parent.iterdir()}
    e = TwoPhotonEngine(make(tmp_path))
    e.player.gentle = lambda: held[0]
    held = [True]  # something is recorded

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, page.stack_status.text()
            app.processEvents()
            time.sleep(0.01)
    page = PlaybackPage(e)
    try:
        page.resize(1200, 800)
        page.show()
        assert not page.stack_row.isVisible()
        page.open(str(path))
        pump(lambda: page._rec is not None and "waits until nothing is recorded" in page.stack_status.text())
        assert page.stack_row.isVisible() and page._moved is None
        assert not page.stack_btn.isEnabled() and page.stack_btn.toolTip() == "Can be opened when nothing is recorded any more"  # loading its window takes a moment
        held[0] = False
        pump(lambda: "z series checked" in page.stack_status.text())
        assert page.stack_btn.isEnabled() and "in 3D" in page.stack_btn.toolTip()
        assert "Corrected: the image moved by" in page.stack_status.text() and "one side with every µm in z" in page.stack_status.text()
        assert np.abs(page._moved[::16] - shifts).max() < 1.5 and len(page._moved) == 160
        page._go(159)
        pump(lambda: page._frame_text.get(0, "").startswith("frame 160"))
        assert "depth 10 of 10" in page._frame_text[0] and abs(page.panels[0]._rect.x() - 13.5) < 1.5
        assert len(page.panels) == 2 and page.panels[1]._rect.x() == page.panels[0]._rect.x()  # both channels
        page.keep.setCurrentIndex(page.keep.findData(1))  # all frames
        page.regions = [Region("1", "rect", 110, 80, width=5, height=3)]
        page._regions_changed()

        def traces():
            pump(lambda: all((t := e.player.trace(k, page.regions[0])) is not None and t.done.all() for k in (0, 1)))
            return [e.player.trace(k, page.regions[0]).values.reshape(10, 16).mean(1) for k in (0, 1)]
        for upright in traces():  # a dendrite that goes straight down stays in its ROI
            assert upright.min() > 0.5 * upright.max(), upright
        page.corrected.click()
        assert page._moved is None
        for slanted in traces():
            assert slanted[[0, -1]].max() < 0.5 * slanted.max(), slanted
        pump(lambda: page.panels[0]._rect.x() == 0 and "Not corrected: the image moved" in page.stack_status.text())
        page.corrected.click()
        pump(lambda: page.panels[0]._rect.x() > 10)
        page.open(str(no_z))
        pump(lambda: page._rec is not None)
        assert not page.stack_row.isVisible() and page._moved is None
        pump(lambda: page.panels[0]._rect is not None and page.panels[0]._rect.x() == 0)
    finally:
        page.close()
        e.shutdown()
    assert {p: p.read_bytes() for p in path.parent.iterdir()} == before


# ---------------------------------------------------------------------- dendrites and spines
def probabilities(mask, high=1.0):
    return np.clip(ndimage.gaussian_filter(mask.astype(np.float32), (0.3, 0.7, 0.7)) * 255 * 1.1 * high, 0, 255).astype(np.uint8)


def test_every_spine_is_found_once_and_the_lengths_are_right():
    dendrite, heads, places = neuron()
    f = spines.find(probabilities(dendrite), probabilities(heads), heads * 50.0, SIZE, np.arange(16) + 0.5)
    assert len(f.spines) == len(places) == matched(f.spines, places) and len(f.dendrites) == 1
    d = f.dendrites[0]
    assert abs(d.length_um - (np.hypot(36, 6) + 10.97)) < 3 and d.spines == 11 and np.isclose(d.spines_per_um, 11 / d.length_um)
    assert len(f.lines) == 2  # the dendrite and its branch
    for s in f.spines:
        assert s.dendrite == 1 and 0.8 < s.length_um < 2 and 0.1 < s.gap_um < 1 and s.brightness > 20
        assert np.isclose(s.volume_um3, (f.spine_labels == s.number).sum() * 0.01)


def test_what_is_no_spine_is_left_out():
    shape = (12, 200, 300)
    grid = np.meshgrid(*((np.arange(n) + 0.5) * d for n, d in zip(shape, SIZE)), indexing="ij")
    dendrite = tube(grid, (6, 10, 1), (6, 10, 29), 0.6)
    sure, faint = np.zeros(shape, bool), np.zeros(shape, bool)
    for y, x in ((8.4, 5), (8.4, 15), (8.4, 15.9), (3.0, 25)):  # one, two that touch, one far from the dendrite
        sure |= tube(grid, (6, y, x), (6, y, x), 0.45)
    faint |= tube(grid, (6, 11.6, 22), (6, 11.6, 22), 0.45)
    p = np.maximum(probabilities(sure), probabilities(faint, 0.35))
    f = spines.find(probabilities(dendrite), p, p.astype(float), SIZE, np.arange(12.0))
    assert len(f.spines) == 3 and matched(f.spines, [(6, 8.4, 5), (6, 8.4, 15), (6, 8.4, 15.9)], -0.5) == 3
    assert f.left_out == {"spine without a dendrite": 1, "spine not certain enough": 1}
    none = spines.find(np.zeros(shape, np.uint8), p, p.astype(float), SIZE, np.arange(12.0))
    assert not none.spines and not none.dendrites and not none.lines


@pytest.mark.parametrize("step_um, spines_there", ((2.0, 4), (0.5, 3)))
def test_a_spine_at_several_depths_is_marked_once(step_um, spines_there):
    """The network looks at each depth by itself, and may see nothing at one between two others."""
    dendrite, p = np.zeros((2, 12, 120, 400), np.uint8)
    dendrite[1:11, 50:62] = 255
    for depths, x, aside in (((4, 6), 60, 3), ((2, 7), 160, 0), ((4, 5), 260, 14)):  # one depth missing; 10 or 2.5 µm apart; one beside the other
        for k, right in zip(depths, (0, aside)):
            p[k, 40:46, x + right:x + right + 6] = 200
    f = spines.find(dendrite, p, p.astype(float), (step_um, 0.1, 0.1), np.arange(12) * step_um, spines.Settings(min_spine_um3=0.01))
    assert len(f.spines) == spines_there + 1 and f.dendrites[0].spines == spines_there + 1
    first = min(f.spines, key=lambda s: s.x_um)
    assert first.planes == 2 and abs(first.z_um - 5 * step_um) < 1e-6 and np.isclose(first.volume_um3, 72 * step_um / 100)
    assert set(np.unique(f.spine_labels[(4, 6), 40:46, 60:69])) == {0, first.number}


def test_pixels_of_another_size():
    rng = np.random.default_rng(0)
    a = ndimage.gaussian_filter(rng.random((2, 80, 120)), (0, 4, 4)).astype(np.float32)
    same, size = spines.resampled(a, (1, 0.2, 0.2), (0.2, 0.2))
    assert np.allclose(same, a, atol=1e-6) and np.allclose(size, (1, 0.2, 0.2))
    b, size = spines.resampled(a, (1, 0.2, 0.1), (0.1, 0.1))
    assert b.shape == (2, 160, 120) and np.allclose(size, (1, 0.1, 0.1))
    assert np.allclose(b.reshape(2, 80, 2, 120).mean(2)[:, 1:-1], a[:, 1:-1], atol=0.01)
    c, size = spines.resampled(a, (2, 0.2, 0.1), (0.4, 0.1))  # not square, as some networks were trained
    assert c.shape == (2, 40, 120) and np.allclose(size, (2, 0.4, 0.1))
    with pytest.raises(ValueError, match="Choose a region"):
        spines.resampled(np.zeros((60, 400, 750), np.float32), (1, 0.75, 0.5), (0.05, 0.05))


# ---------------------------------------------------------------------- the PSF
def blurred(fwhm, photons=60):
    """(what is there, its noisy image with an offset of 100): two dots 0.8 µm apart, one 4 µm below another, and a bar."""
    truth = np.zeros((20, 80, 100), np.float32)
    truth[8, 20, (20, 28)] = 40
    truth[(5, 11), 20, 60] = 40
    truth[8, 55:58, 15:85] = 1
    image = ndimage.gaussian_filter(truth, [w / sharpen.FWHM / d for w, d in zip(fwhm, SIZE)])
    rng = np.random.default_rng(3)
    return truth, (rng.poisson(image / image.max() * photons + 2) * 10.0 + 100).astype(np.float32)


def test_sharpened_images_are_nearer_to_what_was_there():
    fwhm = (3.0, 0.6, 0.6)
    truth, seen = blurred(fwhm)
    best = ndimage.gaussian_filter(truth, (0.5, 1, 1)).ravel()
    sharp, rounds = sharpen.sharpen(seen, SIZE, fwhm)
    before, after = (np.corrcoef(a.ravel(), best)[0, 1] for a in (seen, sharp))
    assert after > before + 0.1 and 2 <= rounds <= sharpen.MOST, (before, after, rounds)
    assert np.isfinite(sharp).all() and abs(sharp.mean() / seen.mean() - 1) < 0.01  # no light is made or lost
    dip = [a[5:12, 20, 60] - np.median(a) for a in (seen, sharp)]
    assert dip[1][3] / dip[1].max() < dip[0][3] / dip[0].max() - 0.1  # the two dots above each other come apart
    assert sharpen.sharpen(seen, SIZE, fwhm, 3)[1] == 3


def test_the_noise_is_measured_and_large_voxels_are_not_sharpened():
    noise = np.random.default_rng(0).normal(100, 5, (6, 60, 60)).astype(np.float32)
    assert abs(sharpen.noise_of(noise) - 25) < 2
    assert sharpen.axes((5.0, 0.1, 0.1), (3.5, 0.6, 0.55)) == (False, True, True) and sharpen.axes((1, 0.4, 0.1), (2, 0.6, 0)) == (True, False, False)
    with pytest.raises(ValueError, match="too large for the PSF"):
        sharpen.sharpen(noise, (5, 0.75, 0.75), (3.5, 0.6, 0.55))
    _, seen = blurred((3.0, 0.6, 0.6))
    flat = sharpen.sharpen(seen, (5, 0.1, 0.1), (3.0, 0.6, 0.6), 5)[0]  # only in the plane: depths do not mix
    assert np.allclose(flat[:3], sharpen.sharpen(seen, (5, 0.1, 0.1), (0, 0.6, 0.6), 5)[0][:3])


def test_a_stack_too_large_for_the_free_memory_is_not_begun(monkeypatch):
    """Said before the memory is taken: without any left, the computer would get slow for a recording as well."""
    _, seen = blurred((3.0, 0.6, 0.6))
    need = 8 * seen.size
    monkeypatch.setattr(sharpen, "free_memory", lambda: sharpen.SPARE + need - 1)
    with pytest.raises(ValueError, match="too large for the free memory"):
        sharpen.sharpen(seen, SIZE, (3.0, 0.6, 0.6))
    monkeypatch.setattr(sharpen, "free_memory", lambda: sharpen.SPARE + need)
    assert sharpen.sharpen(seen, SIZE, (3.0, 0.6, 0.6), 1)[1] == 1


def test_the_sharpening_takes_two_copies_of_the_stack():
    import tracemalloc
    seen = np.random.default_rng(0).poisson(50, (40, 300, 300)).astype(np.float32)
    tracemalloc.start()
    try:
        sharpen.sharpen(seen, SIZE, (3.0, 0.6, 0.6), 2)
        assert tracemalloc.get_traced_memory()[1] < 2.6 * seen.nbytes
    finally:
        tracemalloc.stop()


# ---------------------------------------------------------------------- the view
def test_the_view_from_all_sides():
    a = np.zeros((10, 50, 60), np.float32)
    a[8, 10, 20] = 500  # deep
    a[2, 10, 21:23] = 200
    scene = render.make_scene(a, (1.0, 0.2, 0.2))
    colors = {"volume": (255, 255, 255)}
    top = render.draw(scene, np.eye(3), colors)[..., 0]
    middle = scene.side / 2

    def at(z, y, x, turn):
        return (render.place_of(scene, *(np.array([z, y, x]) + 0.5) * (1.0, 0.2, 0.2)) @ np.asarray(turn).T)[:2] + middle
    x, y = at(8, 10, 20, np.eye(3))
    assert top[int(y), int(x)] > 200 or top[int(y) - 1:int(y) + 2, int(x) - 1:int(x) + 2].max() > 200
    side = render.turned(0, -90)  # the depth goes down
    assert at(8, 10, 20, side)[1] > at(2, 10, 20, side)[1]
    assert render.draw(scene, side, colors).max() > 200
    assert np.allclose(render.turned(30, 50) @ render.turned(30, 50).T, np.eye(3))


def test_the_surface_in_front_hides_the_other_and_a_click_finds_the_spine():
    labels = np.zeros((30, 40, 40), np.int32)
    labels[5:10, 15:25, 15:25] = 3
    big = np.zeros_like(labels)
    big[15:20, 5:35, 5:35] = 1
    scene = render.make_scene(labels.astype(np.float32), (1, 1, 1))
    scene.surfaces = {"dendrites": render.surface(big, (1, 1, 1), 1.0), "spines": render.surface(labels, (1, 1, 1), 1.0)}
    colors, c = {"dendrites": (0, 0, 255), "spines": (255, 0, 0)}, scene.side // 2
    top, below = render.draw(scene, np.eye(3), colors, volume=False), render.draw(scene, render.turned(0, 180), colors, volume=False)
    assert top[c, c, 0] > 100 and top[c, c, 2] == 0 and below[c, c, 0] == 0 and below[c, c, 2] > 50
    assert (render.draw(scene, np.eye(3), colors, volume=False, chosen=3, chosen_color=(0, 255, 0))[c, c] > 100).tolist() == [False, True, False]
    assert render.spine_at(scene, np.eye(3), c, c) == 3 and render.spine_at(scene, np.eye(3), 5, 5) == 0


def test_a_network_can_see_the_depths_beside():
    pytest.importorskip("onnxruntime")
    network = spines.Network(NETWORK.with_name("depth_above_and_below.onnx"), 1)  # it gives them back
    assert network.depths == 3 and network.um_per_z == 2
    images = np.broadcast_to(np.arange(7, dtype=np.float32)[:, None, None], (7, 130, 40)).copy()
    images[:, 60, 0] = np.arange(7)[::-1]  # every tile has the whole range
    for dz, apart in ((2.0, 1), (1.0, 2), (5.0, 1)):
        above, below = (np.array([p[k][100, 20] for p in network.planes(images, dz)]) for k in (0, 1))
        value = np.round(255 / (1 + np.exp(1 - np.arange(7) / 3)))
        assert above.tolist() == value[np.clip(np.arange(7) - apart, 0, 6)].tolist() and below.tolist() == value[np.clip(np.arange(7) + apart, 0, 6)].tolist()


def test_without_the_spread_in_z_only_the_picture_is_shorter():
    size, (z, y, _) = (2.0, 0.27, 0.27), np.meshgrid(np.arange(25) * 2.0, np.arange(120) * 0.27, np.arange(160) * 0.27, indexing="ij")
    um = np.array([24.0, 16.0, 20.0])
    tube = np.exp(-0.5 * (((y - um[1]) / 0.6) ** 2 + ((z - um[0]) / 0.6 * render.Z_DRAWN) ** 2)) * 200  # along x, blurred in z by as much as that takes away
    scene = render.make_scene(tube.astype(np.float32), size)
    scene.short = render.make_scene(tube.astype(np.float32), size, render.Z_DRAWN)
    front, colors = render.turned(0, -90), {"volume": (255, 255, 255), "spines": (255, 0, 0)}

    def extent(short):
        s = scene.seen(short)
        picture = render.draw(s, np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float), {"volume": (255, 255, 255)})[..., 0] > 120  # along the tube: y to the right, z down
        return [np.ptp(np.flatnonzero(picture.any(axis))) * s.cube_um for axis in (0, 1)]
    wide, high = extent(False)
    assert high > 7 * wide
    wide, high = extent(True)
    assert high == pytest.approx(wide, abs=2 * scene.short.cube_um)
    assert scene.deep_um == pytest.approx(scene.short.deep_um) and scene.short.cube_um <= scene.cube_um
    for s in (scene, scene.short):  # a place is the same one in both
        at = (render.place_of(s, *um) @ front.T)[:2] + (s.side - 1) / 2
        around = tuple(slice(int(v) - 2, int(v) + 4) for v in at[::-1])
        assert render.draw(s, front, colors)[around].max() > 200
    labels = (tube > 100).astype(np.int32) * 7
    points, ways, numbers = render.surface(labels, render.drawn(size, render.Z_DRAWN), scene.short.cube_um)
    scene.short.surfaces = {"spines": (points, ways, numbers)}
    assert np.ptp(points[:, 2]) == pytest.approx(np.ptp(points[:, 1]), abs=3) and np.allclose(np.linalg.norm(ways, axis=1), 1, atol=0.01)
    assert render.spine_at(scene.short, front, *at) == 7


# ---------------------------------------------------------------------- the process
def plan_for(path, **other):
    movie = open_movie(path)
    return reconstruct.Plan(str(path), "", zlayout.layout_of(movie), network=str(NETWORK), network_um=(0.1, 0.1), **other)


def until(job, done, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        job.poll()
        if done():
            return
        time.sleep(0.02)
    raise AssertionError(f"{job.state} {job.step} {job.part} {job.error}")


def test_from_the_file_to_the_tables(tmp_path):
    pytest.importorskip("onnxruntime")
    path, places = recording(tmp_path / "data")
    before = {p.name: p.stat().st_mtime_ns for p in path.parent.iterdir()}
    held = [True]
    job = reconstruct.Reconstruction(lambda: held[0])
    plan = plan_for(path)
    try:
        job.start(plan, True)
        until(job, lambda: job.state == "waits")  # something is recorded: nothing is calculated
        time.sleep(0.5)
        job.poll()
        assert job.state == "waits" and not job.has("read")
        held[0] = False
        until(job, lambda: job.state == "idle")
        assert job.error == "" and job.has("find")
        r = job.result
        assert len(r["dendrites"]) == 1 and matched(r["spines"], places, 100 - 0.5) == len(places) == len(r["spines"]), r["left_out"]
        network = (job.folder / "network.npz").stat().st_mtime_ns
        job.start(reconstruct.replace_settings(plan, spine_peak=0.95), True)  # another threshold does not need the network again
        until(job, lambda: job.state == "idle")
        assert (job.folder / "network.npz").stat().st_mtime_ns == network and len(job.result["spines"]) <= len(r["spines"])
        scene = reconstruct.load_scene(job.folder, True)
        assert set(scene.surfaces) == {"dendrites", "spines"} and len(scene.points)
        out = [reconstruct.save(job.folder, tmp_path / "records" / "a_3d", plan, job.result) for _ in range(2)]
        assert [o.name for o in out] == ["a_3d", "a_3d_2"]
        names = {p.name for p in out[0].iterdir()}
        assert names == {"stack.tif", "training_stack.tif", "training_dendrites.tif", "training_spines.tif", "spine_numbers.tif", "spines.csv",
                         "dendrites.csv", "about.json"}
        import tifffile
        with tifffile.TiffFile(out[0] / "spine_numbers.tif") as t:
            assert t.asarray().shape == (16, 240, 400) and t.asarray().max() == len(job.result["spines"]) and t.imagej_metadata["spacing"] == 1.0
        assert len((out[0] / "spines.csv").read_text().splitlines()) == 1 + len(job.result["spines"])
        assert str(tmp_path) not in (out[0] / "about.json").read_text()  # no paths of this computer
        assert {p.name: p.stat().st_mtime_ns for p in path.parent.iterdir()} == before
        folder = job.folder
    finally:
        job.close()
    assert not folder.exists() and job._process is None


def test_the_job_sharpens_and_keeps_the_plain_images(tmp_path):
    pytest.importorskip("onnxruntime")
    path, _ = recording(tmp_path / "data")
    job, plan = reconstruct.Reconstruction(), plan_for(path)

    def run(plan, find=True):
        job.start(plan, find)
        until(job, lambda: job.state == "idle")
        assert job.error == ""
        return {k: (job.folder / f"{k}.npz").stat().st_mtime_ns for k in ("images", "scene", "network") if (job.folder / f"{k}.npz").exists()}
    try:
        first = run(plan)
        sharp = reconstruct.replace(plan, psf_um=(2.0, 0.35, 0.35), psf_name="20261224_100000")
        second = run(sharp)
        assert second["images"] == first["images"] and second["network"] == first["network"] and second["scene"] != first["scene"]
        plain = [s.brightness for s in job.result["spines"]]
        third = run(reconstruct.replace(sharp, sharp_network=True))
        assert third["scene"] == second["scene"] and third["network"] != second["network"] and plain
        import json

        import tifffile
        out = reconstruct.save(job.folder, tmp_path / "out", job.plan, job.result)
        a, b, c = (tifffile.imread(out / f"{k}.tif") for k in ("stack", "stack_sharpened", "training_stack"))
        assert a.shape == b.shape and b.max() > 1.2 * a.max() and np.allclose(b, c, rtol=1e-3)
        about = json.loads((out / "about.json").read_text())
        assert about["psf_name"] == "20261224_100000" and about["psf_um"] == [2.0, 0.35, 0.35] and about["sharpened_rounds"] > 0
        run(plan, False)
        assert not (job.folder / "sharp.npz").exists()
    finally:
        job.close()


def test_a_recording_ends_the_process_and_what_was_finished_stays(tmp_path):
    pytest.importorskip("onnxruntime")
    path, places = recording(tmp_path / "data")
    records, was = [False], None
    job = reconstruct.Reconstruction(lambda: records[0])
    try:
        for after in ("view", "network"):
            job.start(plan_for(path, region=(0, 0, 400, 240 if after == "view" else 239)), True)
            until(job, lambda: job.has(after))
            process, records[0] = job._process, True
            begins = time.perf_counter()
            job.poll()
            assert time.perf_counter() - begins < 0.1 and job.state == "waits"  # the thread of the window does not wait for the end of it
            process.join(timeout=5)
            assert not process.is_alive()
            files = {p.name: p.stat().st_mtime_ns for p in job.folder.iterdir()}
            for _ in range(5):
                job.poll()
            assert job.state == "waits" and job._process is process and not job.has("find")
            records[0] = False
            until(job, lambda: job.state == "idle")
            assert job.error == "" and job.has("find") and matched(job.result["spines"], places, 100 - 0.5) == len(places)
            kept = ("images.npz", "scene.npz") + ("network.npz",) * (after == "network")
            assert {k: (job.folder / k).stat().st_mtime_ns for k in kept} == {k: files[k] for k in kept}
        records[0], was = True, job.scene_number  # nothing is begun either, and nobody waits for a process that a file server may hold
        job._process = SimpleNamespace(kill=lambda: None, join=lambda timeout: pytest.fail("The window waits."))
        job.start(plan_for(path, region=(0, 0, 300, 200)), False)
        job.poll()
        assert job.state == "waits" and job._process is None and job.scene_number == was
    finally:
        job.close()


def test_nothing_is_saved_while_something_is_recorded(tmp_path):
    import tifffile
    data, at = np.arange(5 * 16 * 24, dtype=np.float32).reshape(5, 16, 24), []
    spines.save_tif(tmp_path / "a.tif", data, (1.0, 0.5, 0.25), lambda: at.append((tmp_path / "a.tif").stat().st_size))
    assert len(at) == 5 and (tifffile.imread(tmp_path / "a.tif") == data).all()
    tifffile.imwrite(tmp_path / "b.tif", data, imagej=True, resolution=(4, 2), metadata={"axes": "ZYX", "spacing": 1.0, "unit": "um"})
    assert (tmp_path / "a.tif").read_bytes() == (tmp_path / "b.tif").read_bytes()


def test_errors_are_said_and_stop_ends_the_process(tmp_path):
    path, _ = recording(tmp_path, frames=1)
    job = reconstruct.Reconstruction()
    try:
        job.start(plan_for(path, region=(0, 0, 5, 5)), False)
        until(job, lambda: job.state == "idle")
        assert "16 pixels" in job.error and not job.has("read")
        job.start(plan_for(path), False)
        process = job._process
        job.stop()
        assert job.state == "idle" and not process.is_alive()
    finally:
        job.close()


# ---------------------------------------------------------------------- the window
def test_the_window_in_playback(tmp_path, monkeypatch):
    pytest.importorskip("onnxruntime")
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.engine.twophoton.psf import LOG
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path, places = recording(tmp_path / "data")
    e = TwoPhotonEngine(make(tmp_path))
    e.cfg["psf"]["folder"] = str(tmp_path / "psf")
    for day, fwhm, usable in (("20", [0.35, 0.4, 2.0], True), ("21", None, False)):
        name = f"202001{day}_100000"
        (e.psf.log.folder / name).mkdir(parents=True)
        e.psf.log.save({**dict.fromkeys(LOG), "id": name, "measured": f"2020-01-{day} 10:00:00", "rig": e.psf.log.rig, "usable": usable, "fwhm_um": fwhm,
                        "wavelength_nm": 920.0, "beads": [], "um_per_px": [0.1, 0.1], "simulated": ["stage"]})

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, (w.job.state, w.job.error, w.status.text()) if w else "nothing opened"
            app.processEvents()
            time.sleep(0.01)
    w = None
    page = PlaybackPage(e)
    e.cfg["stack3d"].update(network=str(NETWORK), auto=False)
    try:
        page.resize(1200, 800)
        page.show()
        page.open(str(path))
        pump(lambda: page._rec is not None)
        assert page.stack_btn.isVisible()
        page.stack_btn.click()
        w = page.stack_window
        assert w.height() < w.screen().availableGeometry().height()  # with its title bar it fits on the screen
        pump(lambda: w.view._image is not None and w.network_um[0].value() > 0 and page._checked)
        assert [x.value() for x in w.network_um] == [0.1, 0.1] and not w.frames.isEnabled() and w.frames.value() == 6
        assert not w.show_parts["spines"].isEnabled() and not w.table.isVisible()
        assert w.psf.count() == 4 and [x.value() for x in w.psf_um] == [0.35, 0.4, 2.0] and not w.psf_um[0].isEnabled()
        assert w.job.has("shown")  # the plain images, while these are sharpened
        pump(lambda: w.job.state == "idle" and w.job.has("view") and not w._stale and w._shown == (w.whole, w.whole.scene_number))
        assert "Sharpened with the PSF, 0.35 µm wide and 2 µm long in z." in w.status.text()
        own, of_page = w.job.plan.found, page._checked[0]  # calculated twice, in two processes: the last digit may differ (number of threads)
        assert "z series checked, 16 depths" in w.checked.text() and own.unclear == of_page.unclear and np.allclose(own.shifts, of_page.shifts, atol=0.002)
        assert all(np.allclose(a, b, atol=0.002) for a, b in zip(own.during, of_page.during, strict=True))
        assert w.job.plan.psf_um == (2.0, 0.4, 0.35) and w.job.plan.psf_name == "20200120_100000" and not w.job.plan.sharp_network
        w.scale_btn.click()  # what is entered now goes there, and what was found comes back
        assert "0.1 × 0.1" in w.scale_window.known.text() and w.scale_window.isVisible() and not page.scale_btn.isVisible()
        w.scale_window.close()
        w.step.setValue(5.0)
        assert "Not in z" in w.psf_words.text() and "simulated" in w.psf_words.text()
        w.step.setValue(1.0)
        w.psf.setCurrentIndex(2)
        assert w._psf_plan() == ((0.0, 0.0, 0.0), "inferred") and "measure the PSF" in w.psf_words.text() and not w.psf_um[2].isEnabled()
        w.psf.setCurrentIndex(3)
        assert w.psf_um[2].isEnabled() and w._psf_plan()[1] == "entered"
        w.psf.setCurrentIndex(0)
        assert w._psf_plan() == ((0.0, 0.0, 0.0), "") and not w.sharp_network.isEnabled()
        first = w.view._data.copy()
        QtTest.QTest.mousePress(w.view, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(100, 100))
        w.view.mouseMoveEvent(SimpleNamespace(position=lambda: QtCore.QPointF(180, 140), buttons=lambda: QtCore.Qt.MouseButton.LeftButton))
        QtTest.QTest.mouseRelease(w.view, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(180, 140))
        pump(lambda: not np.array_equal(first, w.view._data))
        assert w.short_z.isChecked() and w.view.z_drawn == render.Z_DRAWN
        short = w.view.um_per_px
        w.short_z.click()  # at once, from the same side
        pump(lambda: w.view.z_drawn == 1)
        assert w.view.um_per_px >= short and w.job.state == "idle" and not w.cfg["short_z"]
        w.short_z.click()
        pump(lambda: w.view.z_drawn < 1)
        w.grab()
        w.find_btn.click()
        pump(lambda: w.working.isVisible())
        assert w.working.text().endswith(" %") and not w.find_btn.isEnabled()
        pump(lambda: w.job.state == "idle" and w.table.rowCount() > 0)
        assert w.table.rowCount() == len(w.job.result["spines"]) >= 10 and "on 1 dendrite." in w.status.text()
        assert not w.working.isVisible() and w.numbers.text().startswith("Dendrite 1: ")
        w.table.selectRow(2)
        pump(lambda: not w._stale)
        assert w._chosen == 3
        w.save_btn.click()
        pump(lambda: w._saving is None and "Saved" in w.status.text())
        assert list((tmp_path / "records").rglob("spines.csv"))
        found = w.job.result
        w.flat.click()  # only the picture is made anew
        pump(lambda: not w.job.plan.flat and w.job.state == "idle")
        assert w.job.has("find") and w.job.result is found and w.table.rowCount() == len(found["spines"])

        # the headset shows what the window shows, and one can switch there
        monkeypatch.setattr(headset, "PORT", 0)
        monkeypatch.setattr(headset, "own_folder", lambda: tmp_path / "key")
        w.headset_btn.click()
        offer = w.headset_window.offer
        pump(lambda: offer._shown is not None and len(offer._shown.channels) == 3)
        before, load, loads, asked = offer._shown, w.painter.load, w.painter._loads, []

        def numbered(folder, surfaces, number):
            scene = loads(folder, surfaces)
            scene.number = scene.seen(True).number = number
            return scene
        w.painter._loads = numbered  # so that it is known whether the last one has come: they are loaded several times, in a thread
        w.painter.load = lambda *what: (asked.append(what), load(*what, len(asked)))
        w.flat.click()  # the images are made and loaded again while the headset looks: it gets the new ones
        pump(lambda: w.job.plan.flat and w.job.state == "idle" and w._shown == (w.job, w.job.scene_number)
             and getattr(w._seen, "number", 0) == len(asked) > 0 and offer._shown.channels[0].scene is w._seen)
        assert not offer._shown.same_points(before)
        now, look = offer._shown, lambda: headset.about(offer._shown)
        assert [(c.name, c.shape) for c in now.channels] == [("Images", False), ("Dendrites", True), ("Spines", True)] and now.look.way == "brightest"
        assert look()["ways"] == [["brightest", "Images"], ["solid", "Model"]] and all(np.allclose(c.scene.extent_um, w._seen.extent_um) and len(c.scene.points) for c in now.channels)
        offer._wish(b'{"done": 3, "way": "solid", "channels": {"volume": [0.1, 0.5, 2]}}')
        pump(lambda: offer._shown.look.way == "solid")
        assert w.as_model.isChecked() and w.lut.levels() == pytest.approx((25.5, 127.5)) and look()["done"] == 3 and offer._shown.same_points(now)
        w.show_parts["spines"].click()
        pump(lambda: len(offer._shown.channels) == 2)
        w.show_parts["spines"].click()
        w.as_images.click()
        w.lut.put(None)
        pump(lambda: offer._shown.look.way == "brightest" and len(offer._shown.channels) == 3)
        w.headset_window.close()
        assert w.headset_window.offer is None
        w.view.look(render.turned(0, 0))

        # one dendrite: a click on it is enough
        def screen(y, x):
            at = render.place_of(w._seen, 0, y, x)[:2]
            return w.view._on_screen(at)

        def drag(*places, button=QtCore.Qt.MouseButton.LeftButton):
            for kind, at in ((QtCore.QEvent.Type.MouseButtonPress, places[0]), *((QtCore.QEvent.Type.MouseMove, p) for p in places[1:]),
                             (QtCore.QEvent.Type.MouseButtonRelease, places[-1])):
                held = QtCore.Qt.MouseButton.NoButton if kind == QtCore.QEvent.Type.MouseButtonRelease else button
                app.sendEvent(w.view, QtGui.QMouseEvent(kind, screen(*at), w.view.mapToGlobal(screen(*at)), button if kind != QtCore.QEvent.Type.MouseMove else QtCore.Qt.MouseButton.NoButton, held,
                                                        QtCore.Qt.KeyboardModifier.NoModifier))

        def followed(n):
            pump(lambda: not w._follows and w.alone_btn.isEnabled() == (n > 0) and len(w._found) == n)
        w.keeper.folder = tmp_path / "shared"
        w.only.click()
        assert w.picking and w.view.still and not w.alone_btn.isEnabled()
        pump(lambda: np.allclose(w.view._drawn, np.eye(3)) and "Click on a dendrite" in w.status.text())
        assert w.one_box.isVisible() and not w.change.isVisible() and not w.find_btn.isEnabled() and not any(b.isEnabled() for b in w.from_sides)
        drag((300, 4)), drag((10, 18))  # the first lies outside
        followed(1)
        way = w._found[0]
        assert w.status.text().startswith("1 dendrite, ") and np.abs(way[:, 1] - 10).max() < 0.8 and 28 < reconstruct.dendrite.length_um(way) < 42
        assert len(w.view.lines[0]) > 40 and len(w.view.dots) == len(w._picked[0][1]) >= 3
        w.grab()
        w.alone_btn.click()
        pump(lambda: w.job.has("view") and w.job.state == "idle" and w._shown == (w.one, w.one.scene_number))
        assert w.job is w.one and not w.view.still and not len(w.view.dots) and not w.table.isVisible() and w.whole.has("find")
        w.find_btn.click()
        pump(lambda: w.job.has("find") and w.job.state == "idle" and w.table.isVisible())
        here = [p for p in places if 4 < p[2] < 34]
        assert matched(w.job.result["spines"], here, 100) >= len(here) - 1 and len(w.job.result["dendrites"]) == 1  # at the same places as in everything
        assert not any(s.y_um > 13 for s in w.job.result["spines"])  # the branch is not there
        less = w.view.extent[1]
        w.around.setValue(4.0)  # at once
        pump(lambda: w.job.plan.around_um == 4 and w.job.has("find") and w.job.state == "idle" and w._shown == (w.one, w.one.scene_number) and not w._stale)
        pump(lambda: w.view.extent[1] > less)
        w.around.setValue(3.0)
        pump(lambda: w.job.plan.around_um == 3 and w.job.has("find") and w.job.state == "idle")
        w.save_btn.click()
        pump(lambda: w._saving is None and "Saved" in w.status.text())
        about = next((tmp_path / "records").rglob("*_3d_dendrites/*.json")).read_text()
        assert str(w.whole.folder) not in about and '"around_um": 3.0' in about
        w.change.click()  # the branch too
        assert w.picking and w._picked and w.one.folder is None
        w.view.clicked.emit(100, 100)
        assert len(w._picked) == 1  # the picture of the dendrite alone is still there: not the places of the whole one
        pump(lambda: w.view.still and w._seen.folder == w.whole.folder)
        followed(1)
        drag((12, 21), (15, 22.5), (19, 24.5))  # drawn over it
        followed(2)
        assert w.status.text().startswith("2 dendrites, ") and len(w.view.lines) == 2 and w._found[1][0, 1] < 13 and w._found[1][-1, 1] > 18
        drag((12, 21), (13, 28), button=QtCore.Qt.MouseButton.RightButton)  # moves the picture
        assert len(w._picked) == 2 and w.view.moved.x() > 0
        points = w._picked[0][1]
        k = len(points) // 2
        x = (points[k - 1][2] + points[k][2]) / 2
        drag((points[k][1], x))  # one more point on the line
        followed(2)
        assert len(w._picked[0][1]) == len(points) + 1 and abs(w._picked[0][1][k][2] - x) < 0.6
        end = points[-1]
        drag(end[1:], (10, end[2] - 2), (10, end[2] - 5))  # shorter
        followed(2)
        assert abs(w._picked[0][1][-1][2] - end[2] + 5) < 1.5
        drag(w._picked[0][1][k][1:], button=QtCore.Qt.MouseButton.RightButton)
        followed(2)
        assert len(w._picked[0][1]) == len(points)
        for n in (2, 2, 2, 1):
            w.take_back.click()
            followed(n)
        assert w._picked[0][1] == points
        drag((12, 21), (15, 22.5), (19, 24.5))
        followed(2)
        w.alone_btn.click()
        pump(lambda: w.job is w.one and w.job.has("view") and w.job.state == "idle" and w._shown == (w.one, w.one.scene_number))
        assert len(w.job.plan.ways) == 2 and w.view.extent[1] > 14
        pump(lambda: not w.keeper.busy)
        (images, size, lines, person), = corrected.read(w.keeper.folder)  # kept for a network
        assert len(images) == 16 and len(size) == 3
        assert [line["begun"] for line in lines] == ["whole", "along"] and person == "somebody"
        w.find_btn.click()
        pump(lambda: w.job.has("find") and w.job.state == "idle")
        w.everything.click()
        assert w.job is w.whole and w.table.rowCount() == len(found["spines"])
        w.only.click()
        assert w.job is w.one and w.table.rowCount() == len(w.one.result["spines"])
        w.change.click()
        pump(lambda: w.view.still and w._seen.folder == w.whole.folder and w.clear_btn.isEnabled())
        followed(2)
        at = w._found[1][len(w._found[1]) // 2 + 6]
        drag(at[1:], button=QtCore.Qt.MouseButton.RightButton)  # beside its points: the whole line
        pump(lambda: not w._follows)
        assert len(w._picked) == 1
        w.clear_btn.click()
        assert not w._picked and not w.view.lines and not len(w.view.dots)
        w.take_back.click()
        followed(1)
        w.clear_btn.click()
        w.everything.click()
        pump(lambda: w.find_btn.isEnabled())
        assert w._there is None and w.short_z.isEnabled()
        w.as_model.click()  # what was found, as solid shapes
        pump(lambda: w.job.has("find") and w.job.state == "idle" and w._there is not None and not w._coarse)
        assert e.cfg["stack3d"]["solid"] and not w.short_z.isEnabled() and w.view.turn[2, 2] < 0.9  # the grey picture is seen below
        w.view.look(render.turned(0, 0))
        pump(lambda: w._there is not None and np.allclose(w.view._drawn, np.eye(3)) and not w._coarse)
        w.grab()
        assert w.lut.color == "grey" and w.lut.levels() == (0, 204)
        w.lut.color_chosen.emit("", "blue")  # of the flat picture, and of the images
        pump(lambda: not w._stale and (w.view._data[w._there == 0][:, 2] > w.view._data[w._there == 0][:, 0] + 50).any())
        w.lut.color_chosen.emit("", "grey")
        s = w.job.result["spines"][0]
        seen = np.argwhere(w._there == -s.number)
        assert len(seen)
        w.view.clicked.emit(*seen[len(seen) // 2][::-1])
        assert w._chosen == s.number
        w.as_images.click()
        pump(lambda: w._there is None and w.short_z.isEnabled())
        e.player.busy = lambda: True  # a recording has started
        w.find_btn.click()
        app.processEvents()
        assert w.job.state == "idle" and "being recorded" in w._note[1]
        w.close()
        assert w.job.folder is None and not w.timer.isActive()
    finally:
        page.close()
        e.shutdown()


def test_spines_are_found_by_themselves_with_the_newest_network(tmp_path, monkeypatch):
    pytest.importorskip("onnxruntime")
    from PySide6 import QtWidgets

    from pyris.engine.quests import networks, sources
    from pyris.engine.twophoton import secondlook
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(networks, "COPIES", tmp_path / "copies")
    monkeypatch.setattr(sources, "shared_folder", lambda: (tmp_path / "nas", False))
    path, places = recording(tmp_path / "data")
    e = TwoPhotonEngine(make(tmp_path))
    assert e.cfg["stack3d"]["network"] == "" and e.cfg["stack3d"]["auto"]

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, (w.job.state, w.job.error, w.status.text()) if w else "nothing opened"
            app.processEvents()
            time.sleep(0.01)
    w, page, free = None, PlaybackPage(e), e.player.busy
    try:
        page.show()
        page.open(str(path))
        pump(lambda: page._rec is not None)
        page.stack_btn.click()
        w = page.stack_window
        pump(lambda: w.view._image is not None and w.job.state == "idle" and not w.newest.looks)
        assert w._path() == "" and "zoom" in w.status.text()  # no network yet: only the images
        file = tmp_path / "with a second look.onnx"
        file.write_bytes(NETWORK.read_bytes())
        secondlook.put(file, secondlook.Look((0.0,) * 5, (1.0,) * 5, (0.0,) * 5, 2.0, 123))
        there = networks.put(tmp_path / "nas", "spines", file, {})
        w.newest._looked = -w.newest.LOOK_S
        e.player.busy = lambda: True  # something is recorded
        w.newest.look()
        assert not w.newest.looks and w.newest.file is None
        e.player.busy = free
        w.newest.look()
        pump(lambda: w.job.state == "idle" and w.job.has("find"))
        assert len(w.job.result["spines"]) >= 10 and Path(w.job.plan.network) == tmp_path / "copies" / "spines" / there.name
        assert w.network.text() == "" and "newest" in w.network.placeholderText() and [x.value() for x in w.network_um] == [0.1, 0.1]
        assert "a second look at each mark, learned from 123 answers" in w.remarks.text()
        for _ in range(3):
            app.processEvents()
        assert w.remarks.height() >= w.remarks.heightForWidth(w.remarks.width())  # no line is cut off
        limit = w.limits["spine_peak"]  # such a network has a limit of its own
        assert limit.value() == e.cfg["stack3d"]["spine_likely"] != e.cfg["stack3d"]["spine_peak"]
        limit.setValue(0.75)
        assert (e.cfg["stack3d"]["spine_likely"], e.cfg["stack3d"]["spine_peak"]) == (0.75, 0.4)
        w.auto.setChecked(False)
        w.show_btn.click()  # only the images again
        pump(lambda: w.job.state == "idle")
        for _ in range(20):
            app.processEvents()
            time.sleep(0.01)
        assert not e.cfg["stack3d"]["auto"] and not w.job.has("find") and w.job.state == "idle"
        w.auto.setChecked(True)
        pump(lambda: w.job.state == "idle" and w.job.has("find"))
        assert w.job.plan.settings.spine_likely == 0.75
        for network, value in ((str(NETWORK), 0.4), ("", 0.75)):
            w.network.setText(network)
            w.network.editingFinished.emit()
            pump(lambda: w._opened == w._path())
            assert limit.value() == value
    finally:
        e.player.busy = free
        page.close()
        e.shutdown()


def test_the_deconvolve_button_of_the_data_viewer(tmp_path):
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.engine.twophoton.psf import LOG
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path, _ = recording(tmp_path / "data", frames=12)
    other, _ = recording(tmp_path / "other", name="S1-T8", extra={
        "piezo.nbrlayers": 1, "FPGA.framesperzstep": 2, "FPGA.framesperlayer": 6, "FPGA.zstep": 1.0})  # as Iris writes it: no size of a pixel
    before = {p: p.read_bytes() for p in path.parent.iterdir()}
    e = TwoPhotonEngine(make(tmp_path))
    e.cfg["psf"]["folder"] = str(tmp_path / "psf")
    held = [False]
    e.player.gentle = lambda: held[0]

    def measured(day, fwhm):
        name = f"202001{day}_100000"
        (e.psf.log.folder / name).mkdir(parents=True)
        e.psf.log.save({**dict.fromkeys(LOG), "id": name, "measured": f"2020-01-{day} 10:00:00", "rig": e.psf.log.rig, "usable": True, "fwhm_um": fwhm,
                        "wavelength_nm": 920.0, "beads": [], "um_per_px": [0.1, 0.1], "simulated": ["stage"]})

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, (page.deconvolve.status.text(), page.deconvolve.job.state, page.deconvolve.job.error)
            app.processEvents()
            time.sleep(0.01)
    page = PlaybackPage(e)
    d = page.deconvolve
    try:
        page.resize(1300, 800)
        page.show()
        page.open(str(path))
        pump(lambda: page._checked and page._frames)
        pump(d.button.isEnabled)
        assert d.button.isVisible() and d.button.text() == "Deconvolve" and "No PSF was measured" in d.button.toolTip() and not d.status.isVisible()
        d.button.click()  # it asks first
        assert d.box.isVisible() and d.box.words[0].text() == "No PSF found. Do you want to proceed with inferred PSF from the data?" and "recommend measuring the PSF" in d.box.words[1].text()
        assert not d.box.um  # the file says it
        assert not d.button.isChecked() and d.job.task is None
        d.box.cancel.click()
        assert not d.box.isVisible() and not d.button.isChecked() and d.job.task is None
        d.button.click()
        d.box.go.click()
        assert d.button.isChecked()
        pump(lambda: d.job.state == "idle" and d.job.images)
        pump(lambda: "Measuring the PSF with beads is recommended" in d.status.text())
        assert d.job.why[0] or "inferred from this z series" in d.status.text()
        measured("20", [0.35, 0.4, 2.0])  # it is found without opening the recording again
        pump(lambda: d.job.task and d.job.task.psf_name.startswith("202001"))  # and takes the place of the inferred one
        d.button.click()
        pump(lambda: "0.35" in d.button.toolTip())
        assert d.button.text() == "Deconvolve" and "0.35 x 0.40 x 2.00 µm" in d.button.toolTip()
        d.average.click()
        page._go(100)  # depth 9
        pump(lambda: page._frame_text[0].startswith("frame 101"))
        plain, moved = page._frames[0], page._moved
        d.button.click()
        pump(lambda: "deconvolved" in page._frame_text[0])
        assert d.button.text() == "Show without it" and d.average.isChecked() and "PSF of 2020-01-20" in d.status.text() and "simulated" in d.status.text() and "file and the traces are not changed" in d.status.text()
        shown = page.panels[0]._frame
        assert shown.shape == (240, 400) and shown.dtype == plain.dtype and page._frames[0] is not None and page.panels[0]._rect.topLeft().isNull()
        light = ndimage.gaussian_filter(neuron()[0] * 400.0 + neuron()[1] * 330.0, (0.6, 1.5, 1.5))
        bright = [k for k in range(16) if light[k].std() > 15]

        def like(image):
            return bright[int(np.argmax([np.corrcoef(image.ravel(), light[k].ravel())[0, 1] for k in bright]))]
        assert len(bright) > 5 and like(shown) == 8 and [like(d.job.image(0, 12 * k + 3)[0]) for k in bright] == bright  # each depth at its own place
        assert shown.max() > 1.1 * light[8].max() + 100
        same = page._moved
        assert (same is None) == (moved is None)  # the traces are read as before

        d.button.click()  # the plain mean at once, for comparison, and back
        pump(lambda: page._frame_text[0] == "mean of 12 frames  depth 9 of 16")
        mean = page.panels[0]._frame
        assert mean.shape == shown.shape and like(mean) == 8 and shown.max() > 1.05 * mean.max() and d.job.state == "idle" and "mean of all frames of each depth" in d.status.text()
        d.button.click()
        pump(lambda: "deconvolved" in page._frame_text[0])
        assert d.job.state == "idle" and np.array_equal(page.panels[0]._frame, shown)
        page.show_images.setCurrentIndex(1)
        pump(lambda: page.panels[0]._frame.dtype.kind == "f" and "ΔF/F is shown of the recorded" in d.status.text())
        page.show_images.setCurrentIndex(0)
        pump(lambda: np.array_equal(page.panels[0]._frame, shown))
        page.corrected.click()  # as recorded: calculated anew
        pump(lambda: d.job.state == "working")
        process, held[0] = d.job._jobs[0]._process, True  # something is recorded: the process is gone, also when nobody looks at this page
        page.hide()
        pump(lambda: not process.is_alive() and d.job.state == "waits")
        page.show()
        pump(lambda: "waits until nothing is recorded" in d.status.text())
        held[0] = False
        pump(lambda: d.job.state == "idle" and d.job.images and "Deconvolved with" in d.status.text())
        assert not d.job.task.in_line and not d.timer.isActive()
        folder = d.job._jobs[0].folder
        assert folder.exists()
        d.average.click()  # and every frame as recorded
        pump(lambda: page._frame_text[0].startswith("frame "))
        pump(lambda: d.button.text() == "Deconvolve")
        assert not d.button.isChecked() and not d.status.isVisible() and not d.job.images and not d.job.means and not folder.exists()

        measured("21", [0.1, 0.1, 0.5])
        pump(lambda: "0.10 x 0.10 x 0.50" in d.button.toolTip())
        d.button.click()
        assert not d.button.isChecked() and "too large for this PSF" in d.status.text()
        pump(lambda: "too large for this PSF" in d.status.text() and "mean of all frames of each depth is shown" in d.status.text())
        page.open(str(other))
        pump(lambda: page._rec is not None and page._rec.base == "S1-T8" and page._checked)
        assert not d.status.isVisible() and page.scale_btn.isVisible()
        page.scale_btn.click()  # beside the check of the z series
        assert "does not say the size" in page.scale_window.known.text() and page.scale_window.step.value() == 1
        page.scale_window.found.emit(0.3, 0.6)
        page.scale_window.close()
        assert e.cfg["stack3d"]["um_per_px"] == [0.3, 0.6] and d._size() == (1.0, 0.6, 0.3)
        e.cfg["stack3d"]["um_per_px"] = [0.0, 0.0]
        d.button.click()
        assert not d.button.isChecked() and d.job.task is None and "How large is a pixel" in d.box.words[0].text() and not d.box.go.isEnabled()
        d.box.help.click()
        d.scale_window.found.emit(0.3, 0.6)
        assert d.scale_window.isVisible() and [b.value() for b in d.box.um] == [0.3, 0.6] and d.box.go.isEnabled()
        d.box.um[1].setValue(0)
        d.box.um[0].setValue(0.1)
        assert not d.box.go.isEnabled()
        d.box.um[1].setValue(0.2)
        d.box.go.click()  # it is asked right there, and goes on
        assert e.cfg["stack3d"]["um_per_px"] == [0.1, 0.2] and d._size() == (1.0, 0.2, 0.1)
        pump(lambda: "too large for this PSF" in d.status.text())
        d.button.click()  # it is not asked again
        assert not d.box.isVisible()
        d.leave()
        d._known, d.psf, e.psf.log.entries[:] = None, None, []  # neither a PSF nor a size: both in one question
        e.cfg["stack3d"]["um_per_px"] = [0.0, 0.0]
        d.button.click()
        assert "No PSF found" in d.box.words[0].text() and "does not say the size" in d.box.words[2].text() and len(d.box.um) == 2 and not d.box.go.isEnabled()
    finally:
        page.close()
        e.shutdown()
    assert {p: p.read_bytes() for p in path.parent.iterdir()} == before


def test_several_processes_find_the_same_and_stop_for_a_recording(tmp_path, monkeypatch):
    path, _ = recording(tmp_path, frames=12, shake=2)
    movie = open_movie(path)
    lay = zlayout.layout_of(movie)
    alone = stacklook.look([movie], lay)
    made = []

    class Two(stacklook.Together):
        def __init__(self, *args):
            monkeypatch.setattr(stacklook, "cores", lambda: 4)
            super().__init__(*args)
            made.append(self)
    assert stacklook.look([movie], lay, by=Two) == alone and alone.within is not None

    # something is recorded in this program: the others see its mark, and do nothing until it has ended
    from pyris.engine import helpers
    me, asked = object(), []

    def step(k, of):
        asked.append(k)
        if k == 3 and asked.count(3) < 15:
            helpers.tell(me, True)
            if asked.count(3) > 4:
                assert made[-1].under_way[4].done() and made[-1].under_way[4].result() is None or 4 not in made[-1].under_way
        else:
            helpers.tell(me, False)
    try:
        assert stacklook.look([movie], lay, step=step, by=Two) == alone
    finally:
        helpers.tell(me, False)

    def ends(k, of):  # another recording was opened
        if k == 2:
            raise stackcheck._Dropped
    with pytest.raises(stackcheck._Dropped):
        stacklook.look([movie], lay, step=ends, by=Two)
    with pytest.raises(RuntimeError):
        made[-1].pool._pool.submit(len, ())  # it was closed

    class Broken(Two):  # one of them is ended from outside
        def get(self, k, again):
            if k == 5:
                [f.result() for f in self.under_way.values()]
                for p in list(self.pool._pool._processes.values()):
                    p.kill()
            return super().get(k, again)
    assert stacklook.look([movie], lay, by=Broken) == alone


def test_the_frame_in_the_middle_of_each_depth():
    from pyris.engine.twophoton.deconvolve import depths_in
    lay = zlayout.Layout(4, (30.0, 20.0, 10.0), stacks=2)
    assert depths_in(lay, 24) == [2, 6, 10, 14, 18, 22] and depths_in(lay, 26) == [2, 6, 10, 14, 18, 22]  # what follows the last stack is none
    assert depths_in(lay, 9) == [2, 6, 8]  # the last depth is not whole
    assert depths_in(zlayout.Layout(4, (30.0, 20.0, 10.0), stacks=2, first=8), 16) == [2, 6, 10, 14]


def test_the_data_viewer_goes_through_averaged_depths(tmp_path):
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.playback_page import PlaybackPage
    from test_twophoton_engine import make
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path, _ = recording(tmp_path / "data", name="S1-T8", shake=0, extra={  # as Iris writes it: no size of a pixel, which an average does not need
        "piezo.nbrlayers": 1, "FPGA.framesperzstep": 2, "FPGA.framesperlayer": 6, "FPGA.zstep": 1.0})
    before = path.read_bytes()
    e = TwoPhotonEngine(make(tmp_path))
    page = PlaybackPage(e)
    d = page.deconvolve

    def pump(done, seconds=90):
        end = time.time() + seconds
        while not done():
            assert time.time() < end, (d.status.text(), page._frame_text)
            app.processEvents()
            time.sleep(0.01)
    try:
        page.resize(1300, 800)
        page.show()
        page.open(str(path))
        pump(lambda: page._checked and page._frames)
        assert page.slider.maximum() == 95 and page.frame_label.text() == "Frame"
        d.average.click()
        assert (page.slider.minimum(), page.slider.maximum(), page.frame_box.minimum(), page.frame_box.maximum()) == (0, 15, 1, 16)
        assert page.frame_label.text() == "Depth" and d.box is None
        pump(lambda: "The mean of all frames of each depth is shown" in d.status.text())
        page.slider.setValue(8)
        pump(lambda: page._frame_text[0] == "mean of 6 frames  depth 9 of 16")
        raw = np.mean([page._rec.movies[0].frame(k).astype(float) for k in range(48, 54)], 0)
        assert page._index == 51 and page.frame_box.value() == 9
        if page._moved is None:
            assert np.abs(page.panels[0]._frame[20:-20, 20:-20] - raw[20:-20, 20:-20]).max() < 60  # the frames are followed by parts of a pixel
        page.frame_box.setValue(3)
        pump(lambda: page._frame_text[0] == "mean of 6 frames  depth 3 of 16")
        assert page._index == 15 and page.slider.value() == 2
        page.speed.setCurrentIndex(page.speed.findData(5.0))
        page._toggle_play()  # through the depths, to the last one
        pump(lambda: page._play_from is None, 20)
        assert page.slider.value() == 15 and page._index == 93
        d.average.click()
        pump(lambda: page._frame_text[0].startswith(f"frame {page._index + 1} "))
        assert page.slider.maximum() == 95 and page.slider.value() == page._index and page.frame_box.value() == page._index + 1 and page.frame_label.text() == "Frame"
        assert page.average.isEnabled()
        page.average.setValue(4)
        page._go(20)  # the third of its depth
        pump(lambda: page._frame_text[0] == "mean of frames 19 to 21  depth 4 of 16")
        assert np.abs(page.panels[0]._frame - np.mean([page._rec.movies[0].frame(k).astype(float) for k in (18, 19, 20)], 0)).max() <= 0.51
        d.average.click()
        assert not page.average.isEnabled()  # it is the mean of all of them
        page.open(str(path))  # another recording: frame by frame again
        assert not d.average.isChecked() and not page._depths
        pump(lambda: page._rec is not None and page._frames)
        assert page.slider.maximum() == 95
    finally:
        page.close()
        e.shutdown()
    assert path.read_bytes() == before


def test_the_files_go_as_soon_as_nobody_holds_them(tmp_path, monkeypatch):
    folder, delete, tries = tmp_path / "job", reconstruct.shutil.rmtree, []
    folder.mkdir()
    (folder / "images.npz").write_bytes(b"1")

    def held(path, **how):  # as on Windows, while a virus scanner reads the file
        tries.append(path)
        if len(tries) > 2:
            delete(path, **how)
    monkeypatch.setattr(reconstruct.shutil, "rmtree", held)
    reconstruct._delete(folder)
    assert folder.exists()  # it does not wait
    end = time.time() + 10
    while folder.exists() and time.time() < end:
        time.sleep(0.05)
    assert not folder.exists() and len(tries) == 3
