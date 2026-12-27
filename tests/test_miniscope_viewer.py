"""A miniscope recording in the data viewer: the head orientation in line with the images, and the corrected copy."""

import csv
import threading
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pyris.engine import helpers, recorded
from pyris.engine.ephys import trace
from pyris.engine.framevalues import ValuesFile
from pyris.engine.miniscope import corrected, orientation
from pyris.engine.miniscope.background import background
from pyris.engine.playback import Movie, Recording, find_recordings
from pyris.engine.widfile import WidWriter

FPS, SIZE = 20, 160


def neurons(size=SIZE, n=25):
    rng = np.random.default_rng(3)
    y, x = np.mgrid[0:size, 0:size]
    image = np.zeros((size, size))
    for cy, cx in rng.uniform(25, size - 25, (n, 2)):
        image += 35 * np.exp(-((y - cy) ** 2 + (x - cx) ** 2) / 18)
    return image


def moves(n):
    t = np.arange(n) / FPS
    return np.stack([np.round(5 * np.sin(1.9 * t)), np.round(4 * np.cos(1.1 * t))], 1).astype(int)


def make(folder, n=80, base="S1-T5", light=True):
    """An 8-bit movie: neurons that move, under an uneven light that does not."""
    rng, y, x = np.random.default_rng(1), *np.mgrid[0:SIZE, 0:SIZE]
    uneven = 90 * np.exp(-((y - 80) ** 2 + (x - 70) ** 2) / (2 * 60 ** 2)) + 20
    image, out = neurons(), WidWriter(folder / f"{base}_ch525.wid")
    for dy, dx in moves(n):
        out.write(np.clip(rng.poisson(uneven + np.roll(image, (dy, dx), (0, 1))), 0, 255).astype(np.uint16))
    out.close()
    own = "LED_percent = 20\nGain = Low\nFocus = 0\nNeuron_px = 10\nBits_per_pixel = 8\n" if light else ""
    (folder / f"{base}_ch525.wii").write_text(f"[widefield config]\nFrameRate = {FPS}\n{own}")
    return find_recordings(folder)[0]


def wait(until, seconds=60):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def test_the_copy_stands_still_and_the_recording_stays_as_it_is(tmp_path):
    rec = Recording(make(tmp_path))
    raw = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    copy = corrected.Copy(rec.movies[0], tmp_path / "records").start()
    wait(lambda: not copy.running())
    assert copy.finished and not copy.error and copy.unclear == 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.name in raw} == raw
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file() and p.name not in raw) == ["S1-T5_ch525-corrected.csv", "S1-T5_ch525-corrected.wid", "S1-T5_ch525-corrected.wii"]
    rows = list(csv.DictReader(open(tmp_path / "records" / "S1-T5_ch525-corrected.csv")))
    by, true = np.array([(int(r["lines"]), int(r["pixels"])) for r in rows]), moves(80)
    off = by + true
    assert np.abs(off - np.median(off, axis=0)).max() <= 1  # all of them onto one place
    movie = Movie(copy.path)
    assert movie.n == 80 and movie.fps == FPS and movie.top_count == 65535 and movie.info["Corrected_from"] == "S1-T5_ch525.wid"
    first, inner = Movie(rec.movies[0].path), np.s_[20:-20, 20:-20]

    def like_the_neurons(m):
        """The mean image, without light and photon noise. The place of the reference is not known: the best of the near ones."""
        mean = np.mean([m.frame(i) for i in range(80)], axis=0)
        mean, still = (a - background(a, 10) for a in (mean, neurons()))
        return max(np.corrcoef(np.roll(mean, (dy, dx), (0, 1))[inner].ravel(), still[inner].ravel())[0, 1]
                   for dy in range(-6, 7) for dx in range(-6, 7))
    assert like_the_neurons(movie) > 0.9 and like_the_neurons(first) < 0.8  # sharp again; 0.93 and 0.76, because the mean of the background has some of the neurons
    mean = np.mean([movie.frame(i)[inner] for i in range(80)]) / corrected.COUNTS
    assert mean == pytest.approx(np.mean([first.frame(i)[inner] for i in range(80)]), rel=0.03)  # the mean of the background is still there
    assert not corrected.fits(movie) and corrected.fits(first)
    assert list(find_recordings(tmp_path)[0]["channels"]) == ["ch525", "ch525-corrected"]
    assert recorded.what_is(copy.path.name) == "Images, ch525-corrected" and recorded.base_of("S1-T5_ch525-corrected.csv") == "S1-T5"
    again = corrected.Copy(rec.movies[0], tmp_path / "records").start()
    wait(lambda: not again.running())
    assert "there already" in again.error and Movie(copy.path).n == 80


def test_the_copy_waits_for_a_recording_and_leaves_nothing_behind_when_it_is_stopped(tmp_path):
    rec, held = Recording(make(tmp_path)), threading.Event()
    held.set()
    copy = corrected.Copy(rec.movies[0], tmp_path / "records", held.is_set).start()
    time.sleep(0.3)
    assert copy.running() and copy.done == 0
    held.clear()
    wait(lambda: copy.done > 3)
    held.set()
    time.sleep(0.3)
    at = copy.done
    time.sleep(0.3)
    assert copy.done == at < 80 and copy.running()
    copy.stop()
    wait(lambda: not copy.running())
    assert not copy.finished and not copy.error
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["S1-T5_ch525.wid", "S1-T5_ch525.wii"]


def test_a_full_disk_is_said_before_anything_is_written(tmp_path, monkeypatch):
    rec = Recording(make(tmp_path, n=5))
    monkeypatch.setattr(corrected, "RESERVE_GB", 1e9)
    copy = corrected.Copy(rec.movies[0], tmp_path / "records").start()
    wait(lambda: not copy.running())
    assert "Not enough disk space" in copy.error and "the copy needs" in copy.error and len(list(tmp_path.rglob("*.*"))) == 2


def test_only_for_a_miniscope(tmp_path):
    assert not corrected.fits(Recording(make(tmp_path, n=3, light=False)).movies[0])


def table(folder, n=60, first=100.0, held=()):
    f = ValuesFile(folder / "S1-T5_miniscope.csv", partial(orientation.columns, list(held), []))
    for i in range(n):
        turn = np.radians(i * 12) / 2  # once around in 30 frames
        f.add(i, {"counter": i, "values": {"time_s": first + i / FPS, "trigger": 0, "qw": float(np.cos(turn)), "qx": 0.0, "qy": 0.0, "qz": float(np.sin(turn)),
                                           "sound": int(i != 7), "led_percent": 20.0, "gain": "Low", "focus": 5.0}})
    f.close()


def test_the_head_orientation_is_in_line_with_the_images(tmp_path):
    table(tmp_path)
    (source,), problems = trace.find("S1-T5", [tmp_path])
    assert not problems and isinstance(source, trace.Head)
    assert [name for name, _ in source.channels] == ["Heading", "Pitch", "Roll", "Light", "Focus", "Trigger input"] and source.at_first == [0, 1, 2]
    source.line_up(60 / FPS * 1.01)  # the images last a little longer by their own clock
    assert source.exact and source.time(30) == pytest.approx(30 / FPS * 1.01)
    heading = source.data()[:, 0]
    assert np.isnan(heading[7]) and abs(abs(np.nanmax(heading) - np.nanmin(heading)) - 59 * 12) < 0.1  # goes on beyond 360 degrees
    assert np.nanmax(np.abs(source.data()[:, 1:3])) < 0.01


def test_a_table_without_a_sensor_and_an_empty_one(tmp_path):
    f = ValuesFile(tmp_path / "S1-T5_miniscope.csv", lambda values: orientation.columns([], [], values))
    for i in range(5):
        f.add(i, {"counter": i, "values": {"time_s": i / FPS, "led_percent": 20.0, "focus": 0.0}})
    f.close()
    (source,), _ = trace.find("S1-T5", [tmp_path])
    assert [name for name, _ in source.channels] == ["Light", "Focus"] and source.at_first is None
    (tmp_path / "S1-T5_miniscope.csv").write_text("frame,camera_counter,time_s\n")
    assert trace.find("S1-T5", [tmp_path]) == ([], [])


def test_the_button_in_the_data_viewer(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.viewer_window import ViewerWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    make(tmp_path)
    monkeypatch.setattr(helpers, "recording", lambda: False)  # another test, or a program on this computer, may record just now
    w = ViewerWindow()
    page = w.playback
    try:
        w.show()
        page.open(str(tmp_path / "S1-T5_ch525.wid"))

        def until(f):
            wait(lambda: app.processEvents() or f())
        line = page.corrected_copy
        until(lambda: page._rec is not None and line.button.isVisible())
        assert line.button.text() == "Corrected copy"
        line.button.click()
        assert line.button.text() == "Stop"
        until(lambda: line.button.text() == "Show it")
        assert "is written" in line.status.text() and not line.job.unclear
        line.button.click()
        until(lambda: page._rec is not None and len(page._rec.movies) == 2)
        app.processEvents()
        assert not line.isVisible()
    finally:
        w.close()
        app.processEvents()


def test_a_recording_with_an_ending_of_its_own_can_be_corrected_too():
    movie = SimpleNamespace(info={"Focus": "0", "LED_percent": "10"}, path=Path("S1-T5_ch525.raw"), format=".wid", other=False)
    assert corrected.fits(movie) and corrected.path_of(movie).name == "S1-T5_ch525-corrected.wid"
    movie.other = True  # a file of another program
    assert not corrected.fits(movie)
