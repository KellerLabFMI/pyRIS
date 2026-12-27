"""The data viewer with the files of the behaviour camera and of the fibre photometry: traces in line with the images, and the image of the time in view."""

import json
import sys
import time

import numpy as np
import pytest
from test_acquire_layout import window  # noqa: F401
from test_ephys_traces import images, read, shown
from test_recorded import found_of

from pyris.engine import recorded
from pyris.engine.behaviour import film, video
from pyris.engine.behaviour.eyefile import EyeWriter, PointsWriter, PulseWriter, read_eye
from pyris.engine.ephys import trace
from pyris.engine.photometry.demultiplex import corrected
from pyris.engine.playback import divide_by_median, find_recordings

SHAPE = ("pupil_diameter", "pupil_long_axis", "pupil_short_axis", "pupil_angle")
SIZE = 40, 30


def camera(folder, base="S1-T5", word="eye", n=100, fps=10.0, delay=0.02, every=1, skip=(), writer=EyeWriter, about=True, tracked=True, crash=False, **more):
    """Every pixel of image k is k. The pupil is at (5 + k / 10, 7), its diameter 20 + k / 10; the nose is at (3, k / 10), and unsure in every tenth image.
    every: only so many images are in the file. skip: images that were not followed. tracked: any was. crash: the program ended before it closed the file."""
    ms, video = [1000 * (delay + k / fps) for k in range(n)], folder / f"{base}_{word}.avi"
    w = EyeWriter(folder / f"{base}.{word}") if writer is EyeWriter else writer(video, folder / f"{base}_{word}_times.csv", fps, 1)
    points = PointsWriter(folder / f"{base}_{word}_points.csv", ("pupil", "nose"), SHAPE) if tracked else None
    for k in range(n):
        if k % every == 0:
            w.write(np.full(SIZE[::-1], k % 256, np.uint8), ms[k], ms[k] + 5000, k)
        if tracked and k not in skip:
            d = 20 + k / 10
            points.write(k, k // every if k % every == 0 else -1, ms[k], ms[k] + 5000, 12.0,
                         np.array([(5 + k / 10, 7, 0.9), (3, k / 10, 0.1 if k % 10 == 9 else 0.8)]), (d, d + 1, d - 1, 30))
    cut = video.read_bytes() if crash else b""
    w.close()
    if crash:
        video.write_bytes(cut)
    if tracked:
        points.close()
    if about:
        tracking = {"parts": ["pupil", "nose"], "others": SHAPE, "pupil_points": [], "clicked": [], "settings": {"method": "network", "min_likelihood": 0.5}}
        told = {"program": "pyRIS behaviour camera", "started_by": "signal", "seconds": n / fps, "image_size": SIZE, "saved": {"region": None}, "problems": []}
        (folder / f"{base}_{word}.json").write_text(json.dumps({**told, "tracking": tracking if tracked else {}, **more}))


def one(*folders, base="S1-T5"):
    sources, problems = trace.find(base, folders)
    assert not problems
    source, = sources
    return source


def values(source, name, first=-10.0, last=1000.0, most=100_000):
    k = [n for n, _ in source.channels].index(name)
    r = trace.Reader(source)
    try:
        return read(r, (k,), first, last, most)[k]
    finally:
        r.close()


def image_of(reader, t):
    reader.want(t)
    end = time.monotonic() + 10
    while (got := reader.take()) is None:
        assert time.monotonic() < end and not reader.error, reader.error or "took too long"
        time.sleep(0.002)
    return got


# ------------------------------------------------------------------ fibre photometry
def photometry(folder, base="S1-T5", rounds=200, control=True, lvd=True, missing=()):
    """405 nm and 561 nm in turn, 10 ms apart, every 50 ms from 1 s before the start trigger, that was high for 8 s. missing: (round, light)."""
    from test_ephys_traces import aux
    lines, both = ["light,time_s,volts,dark_volts"], {}
    for r in range(rounds):
        for k, name in enumerate(("405 nm", "561 nm")):
            at, volts = 1 + 0.05 * r + 0.01 * k, (1 + k) * (1 + 0.1 * np.sin(r / 9)) * (1 + 0.2 * k * (r % 50 == 7))
            if (r, k) not in missing:
                lines.append(f"{name},{at:.6f},{volts:.6f},0.0")
                both.setdefault(name, []).append((round(at, 6), round(volts, 6)))
    (folder / f"{base}_photometry.csv").write_text("\n".join(lines) + "\n")
    if lvd:
        aux(folder, base)  # the start trigger was high from 2 s to 12 s
        with open(folder / f"{base}.ach", "a") as f:
            for k, name in enumerate(("405 nm", "561 nm")):
                f.write(f'pyris.photometry.light{k} = "{name}"\npyris.photometry.light{k}.wavelength_nm = "{(405, 560.5)[k]}"\n')
                f.write(f'pyris.photometry.light{k}.control = "{int(control and not k)}"\n')
    return {name: np.array(v).T for name, v in both.items()}


@pytest.mark.parametrize("missing", [(), ((3, 0), (20, 1), (21, 1), (100, 0))])
def test_the_photometry_has_a_trace_for_each_light(tmp_path, missing):
    lights = photometry(tmp_path, missing=missing)
    got = found_of("S1-T5", tmp_path)
    s, recorder = got.sources
    assert not got.problems and (s.kind, recorder.kind) == ("Photometry", "Aux") and s.nm == {0: 560.5, 1: 405, 2: 560.5}
    assert s.channels == [("561 nm ΔF/F", ""), ("405 nm", "V"), ("561 nm", "V")] and s.words == "Lined up by the start trigger" and s.high_s == 10
    for name, (at, volts) in lights.items():
        t, y = values(s, name)
        there = np.isfinite(y)
        assert len(t) == 200 and np.all(np.diff(t) > 0) and np.allclose(t[there], at - 2) and np.allclose(y[there], volts)
        assert np.count_nonzero(~there) == sum(name == ("405 nm", "561 nm")[k] for _, k in missing)
    t, y = values(s, "561 nm ΔF/F")
    assert np.allclose(y[np.isfinite(y)], corrected(*lights["561 nm"], *lights["405 nm"])) and np.nanmax(y) > 1.15
    for one_of_them in got.sources:  # both have the clock of the recorder: the images lasted a little longer by their own
        one_of_them.line_up(10.002)
    assert s.stretch == recorder.stretch == pytest.approx(1.0002) and values(s, "405 nm")[0][-1] == pytest.approx((lights["405 nm"][0][-1] - 2) * 1.0002)


def test_photometry_without_a_control_light_and_without_the_file_of_the_recorder(tmp_path):
    lights = photometry(tmp_path, control=False)
    s = trace.find("S1-T5", [tmp_path])[0][0]
    assert [n for n, _ in s.channels] == ["405 nm ΔF/F", "561 nm ΔF/F", "405 nm", "561 nm"]
    assert np.allclose(values(s, "405 nm ΔF/F")[1], divide_by_median(lights["405 nm"][1]))  # as in the live window
    (tmp_path / "S1-T5.lvd").unlink()
    s = one(tmp_path)
    assert not s.exact and s.words.startswith("Not lined up") and values(s, "405 nm")[0][0] == 1 and s.nm[1] == 561  # the wavelength is in its name
    (tmp_path / "S1-T5_photometry.csv").write_text("light,time_s,volts,dark_volts\n")
    assert trace.find("S1-T5", [tmp_path]) == ([], [])
    (tmp_path / "S1-T5_photometry.csv").write_text("light,volts\n405 nm,2\n")
    assert trace.find("S1-T5", [tmp_path])[1] == ["the fibre photometry cannot be read: S1-T5_photometry.csv is not a table of pulses: 'time_s'"]


# ------------------------------------------------------------------ behaviour camera: body parts and pupil
def test_body_parts_and_pupil_are_traces(tmp_path):
    camera(tmp_path, skip=(50,))
    pulses = PulseWriter(tmp_path / "S1-T5_eye_stim.csv")
    pulses.write("Laser 473", 2.0, 2.5)
    pulses.write("Sound, left", 3.0, 3.1)
    pulses.close()
    got = found_of("S1-T5", tmp_path)
    s, = got.sources
    assert not got.problems and not got.stim and s.kind == "Camera" and s.label == "Behaviour camera" and s.high_s == 10 and got.span() == (0, 10)
    assert s.channels == [("Pupil diameter", "px"), ("Pupil long axis", "px"), ("Pupil short axis", "px"), ("Pupil angle", "°"),
                          ("Pupil x", "px"), ("Pupil y", "px"), ("Nose x", "px"), ("Nose y", "px"), ("Pupil likelihood", ""), ("Nose likelihood", "")]
    assert s.at_first == [0, 4, 5, 6, 7] and [s.part[k] for k in range(10)] == [0, 0, 0, 0, 0, 0, 1, 1, 0, 1]
    t, y = values(s, "Pupil diameter")
    k = np.delete(np.arange(100), 50)
    assert np.allclose(t, 0.02 + k / 10) and np.allclose(y, 20 + k / 10)
    t, y = values(s, "Nose y")
    assert np.array_equal(np.isnan(y), k % 10 == 9) and np.allclose(y[k % 10 != 9], k[k % 10 != 9] / 10, atol=0.006)  # as in the live window
    assert [(r.name, r.nm, list(r.on)) for r in got.events] == [("Laser 473 (camera)", 473, [2.0]), ("Sound, left (camera)", None, [3.0])]
    s.line_up(10.002)
    assert s.words == "Lined up by the start trigger and its end" and values(s, "Pupil x")[0][-1] == pytest.approx(9.92 * 1.0002)


def test_body_parts_on_the_edge_of_the_pupil_are_not_drawn_at_first(tmp_path):
    camera(tmp_path, tracking={"pupil_points": ["nose"], "clicked": ["nose"], "settings": {"method": "pupil", "min_likelihood": 0.5}})
    s = one(tmp_path)
    assert s.at_first == [0, 4, 5]
    assert np.isnan(values(s, "Nose x")[1]).any() and np.isfinite(values(s, "Pupil x")[1]).all()  # it was clicked, the pupil was found without a network


def test_a_recording_that_the_program_did_not_finish(tmp_path):
    camera(tmp_path, base="behaviour_20261225_043100_2", about=False)
    with open(tmp_path / "behaviour_20261225_043100_2_eye_points.csv", "a") as f:
        f.write("100,100,10020.000,15")  # cut off
    s = found_of("behaviour_20261225_043100_2", tmp_path).sources[0]
    assert s.samples == 100 and s.high_s is None and s.exact and np.isfinite(values(s, "Nose x")[1]).all() and s.span == pytest.approx((0, 9.92))
    assert [(r["base"], list(r["signals"])) for r in find_recordings(tmp_path, signals=True)] == [("behaviour_20261225_043100_2", ["Camera"])]


def test_a_recording_by_hand_counts_from_its_own_beginning(tmp_path):
    camera(tmp_path, started_by="hand")
    s = one(tmp_path)
    assert s.high_s is None and s.exact and s.words == "Started by hand: its times count from its own beginning"
    s.line_up(10.0)
    assert not s.exact and s.stretch == 1


def test_a_long_time_without_a_line_is_a_gap_at_every_zoom(tmp_path):
    camera(tmp_path, n=3000, fps=100.0, skip=range(1000, 1400))
    s = one(tmp_path)
    for most in (100_000, 100):
        t, y = values(s, "Pupil x", most=most)
        inside = (t > 10.2) & (t < 13.8)
        assert inside.any() and np.isnan(y[inside]).all() and np.isfinite(y[(t < 9.8) | (t > 14.2)]).all() and np.all(np.diff(t) >= 0)
    assert np.allclose(np.diff(s.time(np.arange(s.samples))), 0.01, atol=1e-4)


def test_images_alone(tmp_path):
    """Nothing was followed: there is no trace, and the recording is as long as its images and the start signal."""
    camera(tmp_path, tracked=False)
    got = found_of("S1-T5", tmp_path)
    s, = got.sources
    assert not got.problems and s.channels == [] and s.samples == 0 and s.parts == [] and s.at_first == []
    assert got.span() == (0, 10) and s.words == "Lined up by the start trigger"
    places, outline = s.points(3)
    assert places.shape == (0, 3) and outline is None
    assert [(r["base"], list(r["signals"])) for r in find_recordings(tmp_path, signals=True)] == [("S1-T5", ["Camera"])]


@pytest.mark.parametrize("word", ["body", "Pfote2", "eyeR"])
def test_a_camera_can_have_any_word_in_the_names_of_its_files(tmp_path, word):
    camera(tmp_path, word=word, base="S1-T5")
    camera(tmp_path, word=word, base="S1-T6", tracked=False)
    (tmp_path / "S1-T6.docx").write_text("notes")
    for base in ("S1-T5", "S1-T6"):
        s, = trace.find(base, [tmp_path])[0]
        assert s.label == f"Behaviour camera, {word}" and s.film.count == 100
        assert recorded.what_is(f"{base}.{word}", {f"{base}_{word}.json"}) == f"Images of the behaviour camera, {word}, uncompressed"
    assert found_of("S1-T5", tmp_path)
    assert {r["base"]: list(r["signals"]) for r in find_recordings(tmp_path, signals=True)} == {"S1-T5": ["Camera"], "S1-T6": ["Camera"]}


def test_two_cameras_and_files_of_others(tmp_path):
    camera(tmp_path)
    camera(tmp_path, word="eyeR", n=50)
    camera(tmp_path, base="S1-T51")
    (tmp_path / "S1-T5_notes.json").write_text("[1, 2]")
    (tmp_path / "S1-T5_acq.json").write_text("not read here")
    sources, problems = trace.find("S1-T5", [tmp_path])
    assert not problems
    assert [(s.kind, s.label, s.samples) for s in sources] == [("Camera", "Behaviour camera", 100), ("Camera eyeR", "Behaviour camera, eyeR", 50)]
    assert [s.film.path.name for s in sources] == ["S1-T5.eye", "S1-T5.eyeR"]
    (tmp_path / "S1-T5_eye_points.csv").write_text("image,ms\n1,2\n")
    assert trace.find("S1-T5", [tmp_path])[1] == ["the behaviour camera cannot be read: S1-T5_eye_points.csv has no column saved"]


# ------------------------------------------------------------------ behaviour camera: images
def test_the_image_of_a_time_is_found_with_few_looks():
    rng = np.random.default_rng(0)

    class Film:
        def __init__(self, at):
            self.times, self.count, self.looks = at, len(at), set()

        def at(self, k):
            self.looks.add(k)
            return self.times[k]
    regular, with_a_pause = np.arange(100_000) / 30 + rng.uniform(0, 0.01, 100_000), np.r_[np.arange(5000) / 30, 1e5 + np.arange(5000) / 30]
    for at, most in ((regular, 12), (np.sort(rng.uniform(0, 100, 5000)), 40), (with_a_pause, 40), (np.array([1.0]), 2)):
        for t in (-5, at[0], *rng.uniform(at[0], at[-1], 200), *at[rng.integers(0, len(at), 50)], at[-1], at[-1] + 1):
            f = Film(at)
            assert film.image_at(f, t) == max(0, np.searchsorted(at, t, side="right") - 1) and len(f.looks) <= most


@pytest.mark.parametrize("every", [1, 7])
def test_the_images_come_with_their_body_parts(tmp_path, every, monkeypatch):
    monkeypatch.setattr(film.FilmReader, "IDLE_S", 0.1)
    camera(tmp_path, every=every, skip=(14,), saved={"region": [100, 50, 40, 30]})
    s = one(tmp_path)
    assert s.film.size == SIZE and s.corner == (100, 50) and s.film.ends == pytest.approx((0.02, 0.02 + (99 // every * every) / 10))
    s.line_up(10.002)
    r = film.FilmReader(s)
    for t, k in ((5.0, 49 // every * every), (-1.0, 0), (99.0, 99 // every * every), (1.43, 14)):  # the last one at or before it
        got = image_of(r, t)
        assert got.number == k // every and np.all(got.image == k) and got.image.shape == SIZE[::-1] and got.time == pytest.approx((0.02 + k / 10) * 1.0002)
        places, outline = s.points(got.number)
        if k == 14:
            assert np.isnan(places).all() and outline is None  # it was not followed
        else:
            assert np.allclose(places[0], (5 + k / 10, 7, 0.9)) and outline == pytest.approx((5 + k / 10, 7, 21 + k / 10, 19 + k / 10, 30))
            assert np.isnan(places[1, 0]) == (k % 10 == 9)
    r.want(1.44)
    end = time.monotonic() + 10
    while r._thread is not None:
        assert time.monotonic() < end
        time.sleep(0.01)
    assert r.take() is None and s.film._data is None  # it was the same image, and the file is closed when nobody looks at it
    assert image_of(r, 5.0).number == 49 // every
    r.close()


def test_no_image_is_read_while_something_is_recorded(tmp_path):
    camera(tmp_path)
    busy = [True]
    r = film.FilmReader(one(tmp_path), lambda: busy[0])
    r.want(1.0)
    time.sleep(0.3)
    assert r.take() is None
    r.want(3.0)
    busy[0] = False
    assert image_of(r, 3.0).number == 29
    busy[0] = True
    r.want(5.0)
    r.close()
    r._thread.join(5)
    assert not r._thread.is_alive()


def test_what_is_wrong_with_the_images_is_told(tmp_path):
    camera(tmp_path)
    with open(tmp_path / "S1-T5.eye", "r+b") as f:
        f.seek(50 * (72 + 1200) + 4 * 8)
        f.write(np.array([41.0, 30.0]).tobytes())
    r = film.FilmReader(one(tmp_path))
    assert image_of(r, 1.0).number == 9
    r.want(5.05)
    r._thread.join(5)
    assert r.error == "S1-T5.eye cannot be read: the size of the images changes within the file"
    (tmp_path / "S1-T5.eye").write_bytes(b"something else, and longer than nine numbers of eight bytes, so that it could be a file with images")
    assert trace.find("S1-T5", [tmp_path])[1] == ["the behaviour camera cannot be read: S1-T5.eye is not an .eye file, or one from before the present format"]


def test_a_file_that_was_cut_off_in_its_first_image_has_none(tmp_path):
    camera(tmp_path, n=1, tracked=False)
    file = tmp_path / "S1-T5.eye"
    file.write_bytes(file.read_bytes()[:500])
    meta, all_of_them = read_eye(file)
    assert meta.shape == (0, 9) and all_of_them.shape == (0, *SIZE[::-1])
    r = film.FilmReader(one(tmp_path))
    r.want(0)
    r._thread.join(5)
    assert r.error == "S1-T5.eye cannot be read: it has no images"


def test_a_video_without_its_library_is_told_and_its_traces_are_there(tmp_path, monkeypatch):
    camera(tmp_path)
    (tmp_path / "S1-T5.eye").unlink()
    (tmp_path / "S1-T5_eye.avi").write_bytes(b"RIFF")
    (tmp_path / "S1-T5_eye_times.csv").write_text("saved,image,ms,clock_ms\n0,0,20,1\n")
    monkeypatch.setitem(sys.modules, "av", None)
    s = one(tmp_path)
    r = film.FilmReader(s)
    r.want(1.0)
    r._thread.join(5)
    assert s.samples == 100 and r.error == ("S1-T5_eye.avi cannot be read: the library for videos is not installed. In the folder of pyRIS: "
                                            "uv sync --extra behaviour-camera")


@pytest.mark.parametrize("known", ["all", "no details", "no times"])
def test_the_images_of_a_video(tmp_path, known):
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    camera(tmp_path, writer=video.AviWriter, about=known == "all", tracked=known != "no times")
    if known == "no times":
        (tmp_path / "S1-T5_eye_times.csv").unlink()  # as a video of another program
    s = one(tmp_path)
    r = film.FilmReader(s)
    got = image_of(r, 5.0)
    k = 50 if known == "no times" else 49
    assert got.number == k and np.abs(got.image.astype(int) - k).max() <= 2 and got.image.shape == SIZE[::-1] and got.time == pytest.approx(5.0, abs=0.1)
    assert not s.film.slow
    r.close()


def test_a_video_that_was_cut_off_stays_open_and_waits_for_a_recording(tmp_path, monkeypatch):
    """To open it, all of it has to be read."""
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    monkeypatch.setattr(film.FilmReader, "IDLE_S", 0.05)
    camera(tmp_path, writer=video.AviWriter, about=False, crash=True)
    s, asked = one(tmp_path), []
    r = film.FilmReader(s, lambda: asked.append(1) and False)
    assert image_of(r, 5.0).number == 49 and s.film.slow and len(asked) > 90
    time.sleep(0.3)
    assert r._thread is not None and image_of(r, 2.0).number == 19
    r.close()
    r._thread.join(5)
    assert s.film._images is None


# ------------------------------------------------------------------ on the page
def open_page(w, page, base):
    """Opens a recording, and waits until everything of it is there."""
    page.open(str(base))
    page._rec = None  # so that the one that comes is the new one
    end = time.monotonic() + 15
    while page._rec is None or not page.ephys.found:
        assert time.monotonic() < end, "took too long"
        w.pump(0.05)
    page.keep.setCurrentIndex(0)  # every image can be gone to


def until(w, ready):
    end = time.monotonic() + 10
    while not ready():
        assert time.monotonic() < end, "took too long"
        w.pump(0.02)


def test_the_behaviour_camera_beside_the_images(window, tmp_path):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    images(tmp_path)  # 10 s
    camera(tmp_path, base="S1-T6", n=50, every=5)
    camera(tmp_path, problems=["3 images were not saved"], saved={"region": [100, 50, 40, 30]})  # the newest one is opened first
    shown(w, page, lambda: page.cameras.views and page.cameras.views[0].shown and e.lines["dff"].getData()[0] is not None)
    view, = page.cameras.views
    assert view.isVisible() and view.panel.title.text() == "Behaviour camera"
    assert {page.table.text(k, "channels") for k in range(2)} == {"ch525, Behaviour camera", "Behaviour camera"}
    assert [page.images.indexOf(p) for p in (page.panels[0], view)] == sorted(page.images.indexOf(p) for p in (page.panels[0], view))
    assert page.status.text().endswith("Problems in this recording: behaviour camera: 3 images were not saved") and e.channel.text() == "Pupil diameter"
    page.keep.setCurrentIndex(0)
    page._go_time(5.0)
    until(w, lambda: view.shown.number == 49)
    # places count in the whole image of the camera, and only a part of it was saved
    assert view.panel.info.text() == "image 50, 4.92 s" and view._place == (100, 50, 40, 30)
    assert [p.pos().toTuple() for p in view.marks.points.points()] == [(5 + 4.9 + 0.5, 7.5)] and view.marks.pupil.isVisible()  # the nose is not sure here
    page._go_time(3.0)
    until(w, lambda: view.shown.number == 29)
    page._go_time(2.0)
    until(w, lambda: view.shown.number == 19)
    view.parts_btn.click()
    assert not view.marks.points.points().size and not view.marks.pupil.isVisible() and w.cfg["display"]["body_parts"] is False
    page.keep.setCurrentIndex(page.keep.count() - 1)  # one frame of the microscope in 5 s: the camera is played with all of its images meanwhile
    page._go(0)
    until(w, lambda: view.shown.number == 0)
    page._toggle_play()
    seen = set()
    until(w, lambda: seen.add(view.shown.number) or max(seen) > 12)
    assert page._index % 100 == 0 and len(seen) > 2
    page._pause()
    until(w, lambda: view.shown.number == 0)  # that of the cursor again
    view.parts_btn.click()
    assert view.marks.points.points().size
    # another one, that has no images of the microscope
    open_page(w, page, tmp_path / "S1-T6.eye")
    until(w, lambda: view.shown is not None)
    assert page.status.text() == "Images of the behaviour camera only, 5.0 s" and view.isVisible()
    assert not page.panels[0].isVisible() and not page.show_images.isVisible()
    page._go_time(2.7)
    until(w, lambda: view.shown.number == 5)
    assert view.panel.info.text() == "image 6, 2.52 s" and view.marks.points.points().size == 2
    # and one without a camera
    images(tmp_path, "S1-T7")
    open_page(w, page, tmp_path / "S1-T7_ch525.wid")
    until(w, lambda: not view.isVisible())
    assert page.panels[0].isVisible() and view.reader is None and page.cameras.problems == []


def test_a_second_camera_and_one_that_cannot_be_read(window, tmp_path):  # noqa: F811
    w, page = window, window.playback
    camera(tmp_path)
    camera(tmp_path, word="face")
    (tmp_path / "S1-T5.face").unlink()
    (tmp_path / "S1-T5_face.avi").write_bytes(b"not a video")
    shown(w, page, lambda: len(page.cameras.views) == 2 and page.cameras.views[0].shown and page.cameras.views[1].reader.error)
    assert [v.panel.title.text() for v in page.cameras.views] == ["Behaviour camera", "Behaviour camera, face"] and page.cameras.views[1].isVisible()
    assert "Problems in this recording: S1-T5_face.avi cannot be read: " in page.status.text()
    assert "Camera Nose x" in page.ephys.names and "Camera face Nose x" in page.ephys.names and len(page.ephys.data) == 10
