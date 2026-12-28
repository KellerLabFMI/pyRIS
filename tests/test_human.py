"""Recordings of people in the data viewer: fMRI, EEG and results of DeepLabCut, with small made-up files."""

import csv
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest
from PySide6 import QtWidgets

from pyris.engine import formats, helpers, recorded
from pyris.engine.human import pose, surface, together
from pyris.engine.viewer import Viewer
from test_playback import _wait

TR, VOLUMES, MM = 2.0, 90, 4.0
RATE, LATE = 250.0, 3.2  # of the EEG; it began so long before the first volume
ON, LONG = np.arange(20.0, 170.0, 40.0), 20.0
SPOT = np.array([6, 21, 16])  # voxel that follows the task
NAMES = ["Fp1", "Fp2", "F3", "F4", "C3", "C4", "P3", "P4", "O1", "O2", "Cz", "ECG"]


@pytest.fixture(scope="module")
def scan(tmp_path_factory):
    """A round brain in which one spot follows the task, with the EEG and the table of events that BIDS puts beside it."""
    nibabel, _ = pytest.importorskip("nibabel"), pytest.importorskip("mne")
    from pyris.engine.human.fmri import response
    folder, rng = tmp_path_factory.mktemp("sub-01"), np.random.default_rng(1)
    shape = (40, 44, 32)
    at = np.indices(shape).reshape(3, -1).T - np.array(shape) / 2 + 0.5
    inside = (np.linalg.norm(at * MM / np.array([65, 75, 52]), axis=1) < 1).reshape(shape)
    fine = np.arange(0, VOLUMES * TR, 0.1)
    box = ((fine[:, None] >= ON) & (fine[:, None] < ON + LONG)).any(1).astype(float)
    shown = np.convolve(box, response(np.arange(0, 32, 0.1)))[:len(fine)][::int(TR / 0.1)]
    spot = np.exp(-((np.indices(shape).T - SPOT) ** 2).sum(-1).T / (2 * 1.5 ** 2))
    data = np.where(inside, 1000.0, 20.0)[..., None] * (1 + 0.03 * spot[..., None] * shown / shown.max()) + rng.normal(0, 8, (*shape, VOLUMES))
    affine = np.diag([MM, MM, MM, 1.0])
    affine[:3, 3] = -MM * np.array(shape) / 2
    image = nibabel.Nifti1Image(data.astype(np.int16), affine)
    image.header.set_zooms((MM, MM, MM, TR))
    image.header.set_xyzt_units("mm", "sec")
    nibabel.save(image, folder / "sub-01_task-tap_bold.nii.gz")
    with open(folder / "task-tap_events.tsv", "w") as f:
        f.write("onset\tduration\ttrial_type\n" + "".join(f"{a}\t{LONG}\ttap\n{a + LONG}\t{LONG}\trest\n" for a in ON) + "n/a\tn/a\tbroken\n")
    t = np.arange(int((LATE + VOLUMES * TR + 1) * RATE)) / RATE
    x = rng.normal(0, 5, (len(t), len(NAMES)))
    x += rng.normal(0, 5, len(t))[:, None]
    x[:, NAMES.index("O1")] += 30 * np.sin(2 * np.pi * 10 * t)
    pulses = LATE + TR * np.arange(VOLUMES)
    write_eeg(folder / "sub-01_task-tap_eeg.vhdr", x, [*(("Response", "R128", p) for p in pulses), *(("Stimulus", "S  1", LATE + a) for a in ON)])
    return folder


def write_eeg(path, x, markers):
    """A file of BrainVision: x in µV [samples x channels]."""
    x.astype("<f4").tofile(path.with_suffix(".eeg"))
    lines = [f"Ch{k + 1}={n},,1,µV" for k, n in enumerate(NAMES)]
    path.write_text("\n".join(["BrainVision Data Exchange Header File Version 1.0", "[Common Infos]", "Codepage=UTF-8", f"DataFile={path.stem}.eeg", f"MarkerFile={path.stem}.vmrk",
                               "DataFormat=BINARY", "DataOrientation=MULTIPLEXED", f"NumberOfChannels={len(NAMES)}", f"SamplingInterval={1e6 / RATE:g}", "[Binary Infos]",
                               "BinaryFormat=IEEE_FLOAT_32", "[Channel Infos]", *lines, ""]), encoding="utf-8")
    rows = [f"Mk{k + 1}={kind},{name},{round(s * RATE) + 1},1,0" for k, (kind, name, s) in enumerate(sorted(markers, key=lambda m: m[2]))]
    path.with_suffix(".vmrk").write_text("\n".join(["BrainVision Data Exchange Marker File, Version 1.0", "[Common Infos]", "Codepage=UTF-8", f"DataFile={path.stem}.eeg", "[Marker Infos]",
                                                    *rows, ""]), encoding="utf-8")


@pytest.fixture
def cfg(tmp_path):
    return Viewer("Anna", tmp_path / "viewer").cfg


def write_pose(path, parts=("left_shoulder", "left_elbow", "left_wrist"), n=60):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scorer", *["net"] * 3 * len(parts)])
        w.writerow(["bodyparts", *[p for p in parts for _ in range(3)]])
        w.writerow(["coords", *["x", "y", "likelihood"] * len(parts)])
        for k in range(n):
            w.writerow([k, *[v for j in range(len(parts)) for v in (10 * j + k, 20 + j, 0.1 if k == 5 else 0.9)]])


# ------------------------------------------------------------------ files and their times
def test_images_eeg_and_events_come_together(scan, cfg):
    file = scan / "sub-01_task-tap_bold.nii.gz"
    assert "sub-01_task-tap_bold.nii.gz" in {e["base"] for e in formats.found_in(str(scan), os.listdir(scan))}
    movies = formats.movies_of(str(file), 20)
    assert movies[0].file.data.shape == (40, 44, 32, VOLUMES) and movies[0].n == VOLUMES and movies[0].fps == pytest.approx(1 / TR)
    found = recorded.everything(file.name, [str(scan)], cfg=cfg, seconds=VOLUMES * TR)
    assert not found.problems
    eeg, = found.sources
    assert "90 scanner pulses" in eeg.words and eeg.exact and eeg.offset_s == pytest.approx(-LATE, abs=0.005)
    rows = {r.name: r for r in found.events}
    assert np.allclose(rows["Stimulus/S  1"].on, ON, atol=0.005)
    assert np.allclose(rows["tap"].on, ON) and np.allclose(rows["tap"].off, ON + LONG) and "broken" not in rows


def test_the_clock_of_the_eeg_is_stretched_to_that_of_the_scanner():
    put = {}
    source = SimpleNamespace(markers={"R128": 5 + 2.0002 * np.arange(200), "S  1": np.array([9.0])}, put=lambda *a: put.update(zip(("at", "stretch", "words", "exact"), a)))
    together.by_pulses(source, 2.0, 200)
    assert put["stretch"] == pytest.approx(1 / 1.0001, rel=1e-6) and put["exact"]
    together.by_pulses(source, 2.0, 195)
    assert not put["exact"] and "5 pulses more than volumes" in put["words"]
    assert together.by_pulses(SimpleNamespace(markers={"S  1": np.array([9.0])}, put=source.put), 2.0, 200) is None and not put["exact"]


def test_choices_are_kept_for_each_recording(scan, cfg):
    file = str(scan / "sub-01_task-tap_bold.nii.gz")
    key = together.key_of("sub-01_task-tap_bold.nii.gz", [str(scan)])
    eeg = str(scan / "sub-01_task-tap_eeg.vhdr")
    assert together.items(cfg, key)[0]["path"] == eeg  # what lies beside it
    band = {"low": 8.0, "high": 12.0, "electrodes": ["O1"]}
    together.keep(cfg, key, [{"path": eeg, "how": "hand", "at_s": -1.5, "bands": [band]}])
    found = recorded.everything(os.path.basename(file), [str(scan)], cfg=cfg, seconds=VOLUMES * TR)
    assert found.sources[0].offset_s == -1.5 and "by hand" in found.sources[0].words
    assert np.nanmedian(found.sources[1].data()) == pytest.approx(450, rel=0.15)  # 30 µV: half of its square
    together.keep(cfg, key, [])
    assert not recorded.everything(os.path.basename(file), [str(scan)], cfg=cfg, seconds=VOLUMES * TR).sources


def test_a_file_that_is_missing_is_said(scan, cfg):
    key = together.key_of("sub-01_task-tap_bold.nii.gz", [str(scan)])
    together.keep(cfg, key, [{"path": str(scan / "gone.vhdr"), "how": "hand", "at_s": 0.0}])
    found = recorded.everything("sub-01_task-tap_bold.nii.gz", [str(scan)], cfg=cfg, seconds=VOLUMES * TR)
    assert not found.sources and "gone.vhdr" in found.problems[0]


def test_without_the_packages_it_says_which_command_is_missing(scan, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "nibabel", None)
    with pytest.raises(ValueError, match="uv sync --extra human-fmri-eeg"):
        formats.open_file(shutil.copy(scan / "sub-01_task-tap_bold.nii.gz", tmp_path / "other_bold.nii.gz"))


def test_mne_needs_no_matplotlib(scan):
    code = ("import sys; sys.modules['matplotlib'] = sys.modules['PIL'] = None; from pyris.engine.human.eeg import Eeg; "
            f"e = Eeg({str(scan / 'sub-01_task-tap_eeg.vhdr')!r}); print(len(e.electrodes()), len(e.markers['Response/R128']))")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.stdout.split() == ["11", "90"], done.stderr


# ------------------------------------------------------------------ body parts
def test_a_result_of_deeplabcut_without_its_video(tmp_path):
    write_pose(tmp_path / "walkDLC_net.csv")
    assert pose.is_result(tmp_path / "walkDLC_net.csv")
    p = pose.Pose(tmp_path / "walkDLC_net.csv", fps=20)
    p.put(3.0)
    assert p.parts == ["left_shoulder", "left_elbow", "left_wrist"] and p.span == pytest.approx((3.0, 3.0 + 59 / 20))
    assert sorted(map(sorted, p.joints)) == [[0, 1], [1, 2]]
    assert np.isnan(p.points(5)[0][:, 0]).all() and p.points(6)[0][1, 0] == 16  # unlikely ones have no place
    p.put_images(np.arange(61) * 0.1 + 1, "Camera")
    assert p.span == pytest.approx((1.0, 6.9)) and not p.exact and "1 more than images" in p.words
    with pytest.raises(ValueError, match="59 pulses"):
        p.put_images(np.arange(59.0), "Camera")


def test_two_cameras_beside_an_eeg(scan, tmp_path, cfg):
    av = pytest.importorskip("av")
    videos = []
    for k in range(2):
        path = tmp_path / f"cam{k}.mp4"
        with av.open(str(path), "w") as out:
            stream = out.add_stream("mpeg4", rate=30)
            how = stream.codec_context
            how.width, how.height, how.pix_fmt = 64, 48, "yuv420p"
            for i in range(60):
                frame = np.full((48, 64, 3), 40 + 2 * i, np.uint8)
                out.mux(stream.encode(av.VideoFrame.from_ndarray(frame, format="rgb24")))
            out.mux(stream.encode(None))
        write_pose(tmp_path / f"cam{k}DLC_net.csv")
        videos.append({"path": str(tmp_path / f"cam{k}DLC_net.csv"), "how": "hand", "at_s": 10.0 + k})
    base = "sub-01_task-tap_eeg.vhdr"
    together.keep(cfg, together.key_of(base, [str(scan)]), videos)
    found = recorded.everything(base, [str(scan)], cfg=cfg)
    cameras = [s for s in found.sources if s.film]
    assert not found.problems and len(cameras) == 2 and [c.span[0] for c in cameras] == [10.0, 11.0]


def test_no_code_in_a_result_is_run(tmp_path):
    import pickle

    class Bad:
        def __reduce__(self):
            return os.system, ("echo bad",)
    with pytest.raises(ValueError):
        import io
        pose._Names(io.BytesIO(pickle.dumps(Bad()))).load()


# ------------------------------------------------------------------ calculations
def test_the_map_finds_what_follows_the_task(scan):
    from pyris.engine.human.fmri import Bold
    bold = Bold(formats.open_file(str(scan / "sub-01_task-tap_bold.nii.gz")))
    found = bold.follow(bold.expected(ON, ON + LONG), 6.0)
    best = bold.voxels[found.t.argmax()]
    assert np.abs(best - SPOT).max() <= 1 and found.t.max() > 2 * found.limit()
    far = np.linalg.norm(bold.voxels - SPOT, axis=1) > 10
    assert (np.abs(found.t[far]) > found.limit()).sum() <= 2
    nothing = bold.follow(bold.expected(ON + 13.0, ON + 13.5), 6.0)
    assert np.abs(nothing.t).max() < found.t.max() / 2


def moving(how):
    """A brain with some structure in it that moves as told: [volumes x 6] mm and degrees."""
    from pyris.engine.human import fmri, movement
    shape, rng = (30, 34, 26), np.random.default_rng(3)
    affine = np.diag([4.0, 4.0, 4.0, 1.0])
    affine[:3, 3] = -2 * np.array(shape)
    places = np.indices(shape).reshape(3, -1).T @ affine[:3, :3] + affine[:3, 3]
    blobs, sizes = rng.uniform(-35, 35, (12, 3)), rng.uniform(150, 400, 12)

    def at(p):
        ball = 1000 / (1 + np.exp((np.linalg.norm(p / np.array([48, 54, 40]), axis=1) - 1) * 12))
        return ball + sum(z * np.exp(-((p - b) ** 2).sum(1) / (2 * 9 ** 2)) for b, z in zip(blobs, sizes))

    class Volumes:
        pass
    v = Volumes()
    v.affine, v.mm, v.tr = affine, np.full(3, 4.0), 2.0
    images = []
    for row in how:
        back = np.linalg.inv(movement._matrix(np.r_[row[:3], np.deg2rad(row[3:])], np.zeros(3)))
        images.append((at(places @ back[:3, :3].T + back[:3, 3]) + rng.normal(0, 8, len(places))).reshape(shape))
    v.data = np.stack(images, -1).clip(0)
    return fmri.Bold(v)


def test_the_movement_of_the_head_is_found():
    from pyris.engine.human import movement
    rng = np.random.default_rng(5)
    how = np.column_stack([rng.normal(0, 0.5, (14, 3)), rng.normal(0, 0.7, (14, 3))])
    bold = moving(how)
    found = movement.find(bold)
    got = np.column_stack([found.shift, found.turn])
    off = np.abs((got - got.mean(0)) - (how - how.mean(0)))
    assert off[:, :3].max() < 0.06 and off[:, 3:].max() < 0.25  # mm, degrees: voxels of 4 mm, and seen from above this brain is nearly round
    size = np.column_stack([how[:, :3], np.deg2rad(how[:, 3:]) * movement.BALL_MM])
    assert np.abs(found.step[1:] - np.abs(np.diff(size, axis=0)).sum(1)).max() < 0.35 and found.step[0] == 0
    assert found.often == (found.step > movement.MUCH_MM).sum()


def test_what_only_moves_is_not_on_the_map():
    from pyris.engine.human import movement
    how = np.zeros((60, 6))
    how[:, 2] = 0.8 * (np.arange(60) // 6 % 2) + np.random.default_rng(2).normal(0, 0.05, 60)  # nods with the task
    bold = moving(how)
    task = (np.arange(60) // 6 % 2).astype(float)
    moved = movement.find(bold)
    plain, still = bold.follow(task, 6.0), bold.follow(task, 6.0, moved.regressors)
    assert (np.abs(plain.t) > plain.limit()).mean() > 0.1
    assert (np.abs(still.t) > still.limit()).mean() < 0.01
    with pytest.raises(ValueError, match="movement of the head"):
        bold.follow(moved.regressors[:, 2], 6.0, moved.regressors)


def test_the_scanner_artefact_goes_and_the_eeg_stays():
    from pyris.engine.human import eeg
    rng, rate, n = np.random.default_rng(0), 1000.0, 40
    t = np.arange(int((n * 2 + 2) * rate)) / rate
    brain = 10 * np.sin(2 * np.pi * 9.3 * t) + rng.normal(0, 2, len(t))
    shape = 1500 * np.sin(2 * np.pi * 37 * np.arange(2000) / rate) * np.hanning(2000)
    x = brain.copy()
    at = 0.5 + 2 * np.arange(n)
    for a in at:
        k = round(a * rate)
        x[k:k + 2000] += shape
    clean, slow = eeg.without_scanner(x[:, None].astype(np.float32), rate, at)
    inside = slice(int(slow), int(75 * slow))
    assert np.std(clean[inside, 0] - brain[::int(rate / slow)][:len(clean)][inside]) < 4  # of 1000 before


def write_edf(path, x, rate, unit):
    """x: [seconds * rate x channels], whole numbers."""
    n, seconds = x.shape[1], len(x) // rate

    def words(texts, size):
        return b"".join(str(t).encode().ljust(size) for t in texts)
    head = words(["0"], 8) + words(["X", "X"], 80) + words(["01.01.26", "00.00.00", 256 * (n + 1)], 8) + words([""], 44) + words([seconds, 1], 8) + words([n], 4)
    head += words(NAMES[:n], 16) + words([""] * n, 80) + words([unit] * n, 8) + words([-32768] * n, 8) + words([32767] * n, 8)
    head += words([-32768] * n, 8) + words([32767] * n, 8) + words([""] * n, 80) + words([rate] * n, 8) + words([""] * n, 32)
    path.write_bytes(head + x.reshape(seconds, rate, n).transpose(0, 2, 1).astype("<i2").tobytes())


@pytest.mark.parametrize("unit", ["uV", ""])
def test_an_edf_file_without_a_unit_is_in_microvolts(tmp_path, unit):
    pytest.importorskip("mne")
    from pyris.engine.human.eeg import Eeg
    x = np.random.default_rng(0).normal(0, 20, (10 * 128, 4)).round()
    write_edf(tmp_path / "a.edf", x, 128, unit)
    eeg = Eeg(tmp_path / "a.edf")
    assert eeg.rate == 128 and np.abs(eeg.data() - x).max() < 0.01
    assert any("unit" in w for w in eeg.done) == (not unit)


def test_a_file_whose_other_half_is_missing_is_said(tmp_path):
    nibabel = pytest.importorskip("nibabel")
    from pathlib import Path
    beside = Path(nibabel.__file__).parent / "tests" / "data" / "T1.PAR"
    if not beside.exists():
        pytest.skip("nibabel came without its example files")
    (tmp_path / "T1.PAR").write_bytes(beside.read_bytes())
    with pytest.raises(ValueError, match="T1.PAR needs T1.REC beside it"):
        formats.open_file(str(tmp_path / "T1.PAR"))


def test_bands_and_mean_around_events():
    from pyris.engine.human import eeg
    rng, rate = np.random.default_rng(2), 250.0
    t = np.arange(int(100 * rate)) / rate
    at = np.arange(5, 95, 1.0)
    x = rng.normal(0, 4, (len(t), 3))
    for a in at:
        x[:, 1] += 12 * np.exp(-((t - a - 0.1) / 0.02) ** 2)
    x[:, 2] += 20 * np.sin(2 * np.pi * 10 * t)
    s, mean, n, noise = eeg.evoked(x, rate, at, 0.2, 0.4)
    assert n == len(at) and s[mean[:, 1].argmax()] == pytest.approx(0.1, abs=0.01) and mean[:, 1].max() == pytest.approx(11, abs=3) and noise.shape[1] == 3
    assert eeg.band_power(x, rate, 8, 12)[10:-10, 2].mean() == pytest.approx(200, rel=0.1)
    f, p = eeg.spectrum(x, rate)
    assert f[p[:, 2].argmax()] == pytest.approx(10, abs=0.3)
    with pytest.raises(ValueError, match="large artefacts"):
        eeg.evoked(100 * x, rate, at, 0.2, 0.4)


# ------------------------------------------------------------------ the surface
@pytest.fixture(scope="module")
def ball():
    grid = np.indices((40, 40, 40)).T - 19.5
    affine = np.diag([4.0, 4, 4, 1])
    affine[:3, 3] = -78
    return surface.of_mask(np.linalg.norm(grid, axis=-1).T < 15, affine)


def test_a_solid_surface_is_drawn_and_an_area_of_it_taken(ball):
    assert np.linalg.norm(ball.places - ball.middle, axis=1) == pytest.approx(60, abs=5)
    values = np.where(ball.places[:, 2] > 30, 5.0, 0.0) + np.where(ball.places[:, 2] < -40, -5.0, 0.0)
    top = ball.connected(values > 1, int(ball.places[:, 2].argmax()))
    assert set(top) == set(np.flatnonzero(values > 1))
    table = np.column_stack([np.arange(256)] * 2 + [np.arange(256)[::-1]]).astype(np.uint8)
    turn = np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]])  # seen from behind
    got = surface.draw(ball, turn, (200, 200), 1.4, values=values, limit=1.0, top=5.0, table=table, signed=True, areas=[((0, 255, 0), top)])
    assert (got.rgb[0] == 0).all() and got.seen[100, 100] >= 0 and got.seen[0, 0] == -1
    assert got.rgb[30, 100, 0] > got.rgb[30, 100, 2] and got.rgb[170, 100, 2] > got.rgb[170, 100, 0]  # above and below 0
    assert surface.draw(ball, turn, (200, 200), 1.4, stop=lambda: True) is None


def test_the_map_of_the_electrodes_goes_through_their_values():
    from pyris.engine.human import eeg
    pytest.importorskip("mne")
    places = eeg.layout(NAMES[:-1], {}, {})
    assert list(places) == NAMES[:-1]
    inside, weights, flat = surface.flat_map(np.array(list(places.values())))
    assert flat[0][1] > 0.5 and flat[0][0] < 0 and flat[NAMES.index("O2")][1] < -0.5 and np.hypot(*flat[NAMES.index("Cz")]) < 0.15  # nose at the top, left is left
    assert weights @ np.full(len(places), 7.0) == pytest.approx(7, abs=0.1)
    values = np.zeros(len(places))
    values[NAMES.index("C3")] = 1
    x, y = np.meshgrid(np.linspace(-1, 1, inside.shape[0]), np.linspace(1, -1, inside.shape[0]))
    for k, n in enumerate(NAMES[:-1]):  # each electrode has its own value there
        near = np.hypot(x[inside] - flat[k][0], y[inside] - flat[k][1]).argmin()
        assert weights[near] @ values == pytest.approx(values[k], abs=0.15), n


# ------------------------------------------------------------------ the windows
@pytest.fixture
def page(tmp_path, monkeypatch):
    from labstyle import apply_style
    from pyris.engine.human import template
    from pyris.gui.viewer_window import ViewerWindow
    monkeypatch.setattr(helpers, "recording", lambda: False)
    monkeypatch.setattr(template, "FOLDER", tmp_path / "heads")  # none
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    w = ViewerWindow("Anna", Viewer("Anna", tmp_path / "viewer"))
    w.show()
    w.playback.until = lambda done: _wait(lambda: app.processEvents() or done(), 60)
    yield w.playback
    w.playback.close_all()
    w.close()


def opened(page, file):
    page.open(str(file))
    page.until(lambda: page._rec is not None and (page.ephys.look is None or page.ephys.look.done) and page.responses.rows)
    return page


def hovers(window):
    from test_hover_texts import wrong
    assert not wrong(window)


def test_brain_window(scan, page):
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    assert page.human_brain_btn.isVisibleTo(page) and page.eeg_btn.isVisibleTo(page)
    page.human_brain_btn.click()
    w = page.brain_window
    page.until(lambda: "fmri" in w.values and w.view.picture is not None and not w._dirty)
    assert w.follows.currentText() == "tap" and [w.shown.itemData(k) for k in range(w.shown.count())] == ["fmri", "quality"]  # the EEG needs the template head
    assert w.head_btn.isVisibleTo(w)
    w._clicked(int(np.nanargmax(w.values["fmri"])))
    area, = w.areas
    assert len(area["voxels"]) >= 5 and w.table.item(0, 0).text() == "Area 1"
    trace = w.bold.changes(area["voxels"])
    on = np.interp(w.bold.t, *zip(*[(a + d, v) for a in ON for d, v in ((0, 0), (8, 1), (LONG, 1), (LONG + 10, 0))]))
    assert np.corrcoef(trace, on)[0, 1] > 0.8
    w.follows.setCurrentIndex(w.follows.findText("Area 1"))
    before = w.map
    w.map_btn.click()
    page.until(lambda: w.map is not before)
    hovers(w)
    w.shown.setCurrentIndex(w.shown.findData("quality"))
    page.until(lambda: "quality" in w.values and not w._dirty)
    assert w.quality.shape == (len(w.bold.voxels),) and len(w.course.getPlotItem().listDataItems()) == 6 and "Signal quality" in w.status._said[1]
    w.shown.setCurrentIndex(0)
    before = w.map
    w.still_box.setChecked(True)
    w.map_btn.click()
    page.until(lambda: w.map is not before)
    assert w.map.dof == before.dof - 6 and "without head movement" in w.map_words.text()
    w.none_btn.click()
    assert w.table.rowCount() == 0


def test_eeg_window_and_a_band_as_a_signal(scan, page):
    opened(page, scan / "sub-01_task-tap_eeg.vhdr")
    page.eeg_btn.click()
    w = page.eeg_window
    page.until(lambda: w._band is not None and w._shown_time is not None)
    assert w.list.count() == 11 and "ECG" not in w.chosen_names()
    assert w.map.names[int(w._band.mean(0).argmax())] == "O1"
    w.list.clearSelection()
    w.list.item(NAMES.index("O1")).setSelected(True)
    w.put_btn.click()
    page.until(lambda: any(s.kind != "EEG" for s in page.ephys.sources))
    page.until(lambda: w.eeg is not None and not w.worker.doing)
    hovers(w)
    w.none_btn.click()
    page.until(lambda: page.ephys.sources and all(s.kind == "EEG" for s in page.ephys.sources))


def test_files_shown_together(scan, page, tmp_path):
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    write_pose(tmp_path / "walkDLC_net.csv")
    page.files.more_btn.click()
    w = page.together_window
    assert w.table.rowCount() == 1 and w.how.currentData() == "pulses" and w.scanner.isVisibleTo(w)
    w.add([str(tmp_path / "walkDLC_net.csv")])
    page.until(lambda: len(page.ephys.sources) == 2 and w.table.rowCount() == 2 and not w.status.busy())
    assert w.table.currentRow() == 1 and not w.scanner.isVisibleTo(w)
    w.own.setValue(1.0)
    w.at.setValue(31.0)
    w.show_btn.click()
    page.until(lambda: any(getattr(s, "span", (0,))[0] == 30.0 for s in page.ephys.sources))
    hovers(w)
    kept = json.loads(together.file_of(page.engine.cfg).read_text(encoding="utf-8"))
    assert next(iter(kept.values()))["files"][1]["at_s"] == 30.0
    w.remove_btn.click()
    page.until(lambda: len(page.ephys.sources) == 1)
    w.add([str(tmp_path / "nothing.txt")])
    assert "no EEG" in w.status._label.text()


def test_body_parts_are_followed_in_a_video_that_is_open_itself(page, tmp_path, monkeypatch):
    av = pytest.importorskip("av")
    from pyris.engine.human import pose
    video = tmp_path / "walk.mp4"
    with av.open(str(video), "w") as f:
        stream = f.add_stream("mpeg4", rate=30)
        stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = 64, 48, "yuv420p"
        for k in range(20):
            for packet in stream.encode(av.VideoFrame.from_ndarray(np.full((48, 64, 3), 10 * k, np.uint8), format="rgb24")):
                f.mux(packet)
        for packet in stream.encode():
            f.mux(packet)

    def follow(path, out, network, tell, wait):
        write_pose(out, n=20)
        return out
    monkeypatch.setattr(pose, "follow", follow)
    page.open(str(video))
    page.until(lambda: page._rec is not None and (page.ephys.look is None or page.ephys.look.done))
    page._show_together()
    w = page.together_window
    assert not w.files and w.follow_btn.isVisibleTo(w)
    hovers(w)
    out = tmp_path / "walkDLC.csv"
    for _ in range(2):  # once more takes the place of the first
        w.follow(w.movie, "network.onnx", str(out))
        page.until(lambda: not w.worker.doing and w.status._said[0] == "ok")
        assert [f["path"] for f in w.files] == [str(out)]
    assert any(s.path == out for s in page.ephys.sources)
