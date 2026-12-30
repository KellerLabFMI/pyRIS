"""Lines of both scan directions that lie beside each other: measured and put in line in the Data viewer, and said in live view."""

import os
import threading
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_distortion_page import app_and_until  # noqa: E402
from test_twophoton_engine import e_folder, light, make  # noqa: E402

from pyris.engine.playback import Player, Recording, Region, dff_image, find_recordings  # noqa: E402
from pyris.engine.twophoton import lines  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.scan import line_shift  # noqa: E402


class Images:
    """Stands for a Movie: spots on lines of which every second one is off by px."""

    def __init__(self, px, skip=0, n=400, later=None, light=3000.0):
        rng = np.random.default_rng(3)
        self.skip, self.height, self.width, self.blank = skip, 120, 200, np.zeros(n, bool)
        y, x = np.mgrid[:120 + skip, :200]
        spots = sum(np.exp(-((x - a) ** 2 + (y - b) ** 2) / 18) for a, b in zip(rng.uniform(10, 190, 25), rng.uniform(5, 115, 25)))
        self.halves = [light * self._off(spots, p)[skip:] for p in (px, px if later is None else later)]
        self.read = 0

    @staticmethod
    def _off(image, px):
        at = np.arange(image.shape[1])
        return np.array([np.interp(at + (px if k % 2 else 0), at, line) for k, line in enumerate(image)])

    def rows(self, indices, first, last):
        for i in indices:
            self.read += 1
            noise = np.random.default_rng(int(i)).normal(0, 100, (self.height, self.width))
            yield (self.halves[int(i) >= len(self.blank) // 2] + noise).astype(np.int16)[first:last]


@pytest.mark.parametrize("skip", [0, 5, 10])
@pytest.mark.parametrize("px", [-2.6, 0.4, 1.8])
def test_the_shift_is_found_and_taken_out(px, skip):
    m = Images(px, skip)
    found = lines.measure(m)
    assert found.clear and abs(found.px - px) < 0.1
    image = m.halves[0].astype(np.int16)
    before = image.copy()
    straight = lines.straight(image, found.px, skip)
    assert abs(line_shift(straight, skip)[0]) < 0.1 and straight.dtype == image.dtype and straight.shape == image.shape
    assert np.array_equal(image, before)


def test_nothing_is_moved_without_a_good_reason():
    assert lines.measure(Images(0.03)) == lines.Found(0.0, True, pytest.approx(0.95, abs=0.06))  # it fits
    dark = lines.measure(Images(1.8, light=0.0))
    assert (dark.px, dark.clear) == (0.0, False)
    changed = lines.measure(Images(0.0, later=2.0))  # one shift would be wrong for a part of it
    assert (changed.px, changed.clear) == (0.0, False)
    m = Images(1.8)
    assert lines.measure(m, lambda n_bytes: m.read < 7) is None and m.read == 7
    m.blank[:] = True
    assert lines.measure(m).px == 0


def test_slow_changes_of_brightness_do_not_count():
    """Seen in recordings: one side of the image is brighter, and there every second line is brighter still."""
    m = Images(-1.7)
    glow = np.exp(-((np.arange(m.width) - 20) / 40) ** 2)
    for image in m.halves:
        image += 6000 * glow
        image[1::2] *= 1 + 0.1 * glow
    assert lines.measure(m).px == pytest.approx(-1.7, abs=0.1)


def test_a_faint_recording_is_measured():
    found = lines.measure(Images(1.8, n=900, light=60.0))
    assert found.clear and found.px == pytest.approx(1.8, abs=0.3)


def test_straight_lines_of_numbers_with_parts():
    image = np.tile(np.arange(20, dtype=np.float32), (4, 1))
    out = lines.straight(image, 1.0)
    assert out.dtype == np.float32
    np.testing.assert_allclose(out[:, 5], [5.5, 4.5, 5.5, 4.5])
    np.testing.assert_allclose(lines.straight(image, 1.0, 5)[:, 5], [4.5, 5.5, 4.5, 5.5])


# ------------------------------------------------------------------ recordings
def setup(tmp_path, off=6, **more):
    """off: samples by which the phase offset is wrong; four are a pixel, and they move the directions apart."""
    cfg = make(tmp_path, line_offset=off, noise=1)
    cfg["acquisition"].update(**{"duration_s": 1.0, "roi": [200, 100, 256, 160], **more})
    return cfg


def record(cfg):
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        light(e)
        e.start_recording()
        assert e.wait_idle(40)["problems"] == []
        return find_recordings(e_folder(e))[0]
    finally:
        e.shutdown()


@pytest.fixture(scope="module")
def off_by_three(tmp_path_factory):
    return record(setup(tmp_path_factory.mktemp("lines")))  # 6 samples of 4 a pixel, in both directions: 3 pixels


def wait(done, seconds=30):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def opened(p, found):
    p.open(found)
    wait(lambda: p.take_frames() is not None)


def shown(p, i):
    p.take_frames()
    p.request(i)
    got = []
    wait(lambda: (f := p.take_frames()) is not None and f[0] == i and (got.append(f[1]) or True))
    return got[0]


def test_a_recording_in_the_player(off_by_three):
    rec = Recording(off_by_three)
    files = {m.path: m.path.read_bytes() for m in rec.movies}
    p = Player()
    try:
        opened(p, off_by_three)
        raw = shown(p, 20)
        assert np.array_equal(raw[0], rec.movies[0].frame(20)) and p.line_shift is None  # nobody asked
        p.show_straight_lines(True)
        wait(lambda: p.line_shift is not None)
        assert p.line_shift.clear and abs(abs(p.line_shift.px) - 3) < 0.3
        skip = rec.movies[0].skip
        straight = shown(p, 20)
        assert np.array_equal(straight[0], lines.straight(raw[0], p.line_shift.px, skip)) and straight[0].dtype == raw[0].dtype
        p.show_flyback(True)  # with the flyback on top: the same lines go the same way
        whole = shown(p, 20)
        assert np.array_equal(whole[0][skip:], straight[0])
        p.show_flyback(False)
        p.show_dff(True)
        wait(lambda: len(p._medians) == len(rec.movies))
        assert np.array_equal(shown(p, 20)[0], lines.straight(dff_image(raw[0], p._medians[0][-len(raw[0]):], rec.movies[0].stamp), p.line_shift.px, skip))
        p.show_dff(False)
        r = Region("R1", "rect", x=60, y=30, width=10, height=6)  # the traces stay those of the file
        p.set_regions([r])
        wait(lambda: (t := p.trace(0, r)) is not None and t.complete)
        np.testing.assert_allclose(p.trace(0, r).values[[0, 20]], [rec.movies[0].frame(i)[27:33, 55:65].mean() for i in (0, 20)])
        p.show_straight_lines(False)
        assert np.array_equal(shown(p, 20)[0], raw[0])
    finally:
        p.shutdown()
    assert {f: f.read_bytes() for f in files} == files


def test_nothing_is_measured_during_a_recording(off_by_three):
    busy = [False]
    p = Player(busy=lambda: busy[0])
    try:
        opened(p, off_by_three)
        shown(p, 5)
        busy[0] = True
        p.show_straight_lines(True)
        time.sleep(1.0)
        assert p.line_shift is None
        busy[0] = False
        wait(lambda: p.line_shift is not None)
    finally:
        p.shutdown()


def test_a_recording_with_averaged_lines_is_left_alone(tmp_path):
    cfg = setup(tmp_path, line_average=2)
    cfg["averaging"] = {"lines": True, "frames": True}
    found = record(cfg)
    assert not Recording(found).movies[0].both_ways
    p = Player()
    try:
        p.show_straight_lines(True)
        opened(p, found)
        shown(p, 3)
        time.sleep(0.7)
        assert p.line_shift is None
    finally:
        p.shutdown()


def test_tick_box_of_the_data_viewer(tmp_path, off_by_three):
    from pyris.gui.playback_page import PlaybackPage
    _, until = app_and_until()
    e = TwoPhotonEngine(make(tmp_path))
    page = PlaybackPage(e)
    try:
        page.show()
        assert page.lines_box.isHidden() and page.lines_box.isChecked()
        page.open(off_by_three["channels"]["ch525"])
        until(lambda: page._rec is not None and "px" in page.lines_box.text())
        assert page.lines_box.isVisible() and page.lines_box.isEnabled()
        px = abs(e.player.line_shift.px)
        assert page.lines_box.text() == f"Straight lines ({px:.1f} px)" and f"{px:.1f} pixels beside" in page.lines_box.toolTip()
        assert len(page.lines_box.toolTip()) <= 200
        page.lines_box.click()
        assert not e.player._lines
    finally:
        page.close()
        e.shutdown()


# ------------------------------------------------------------------ live view
def give(watch, m, n, key=1):
    for image in m.rows(range(n), 0, m.height):
        watch.give([image], key, m.skip)
    if watch._thread is not None:
        watch._thread.join()


def test_said_only_after_two_measurements_that_agree():
    w, off, fits = lines.PhaseWatch(every_s=0), Images(1.8), Images(0.2)
    give(w, off, 15)
    assert w.apart is None  # once can be a movement of the animal
    give(w, off, 15)
    assert w.apart == pytest.approx(1.8, abs=0.1)
    give(w, Images(1.8, light=0.0), 15)
    assert w.apart is not None  # too dark to tell: what was said stays
    give(w, fits, 15)
    assert w.apart is None  # and it goes as soon as the lines fit
    for _ in range(2):
        give(w, off, 15)
    assert w.apart is not None
    give(w, off, 1, key=2)  # another phase offset, another region: from the start
    assert w.apart is None


def test_the_same_image_counts_once_and_there_is_a_pause():
    w, m = lines.PhaseWatch(every_s=60), Images(1.8)
    image = next(m.rows([0], 0, m.height))
    for _ in range(40):
        w.give([image], 1, 0)
    assert w._thread is None and w._n == 1
    give(w, m, 60)
    assert w._before == pytest.approx(1.8, abs=0.1) and w.apart is None  # the second one comes a minute later


def test_notice_in_live_view(tmp_path, monkeypatch):
    from pyris.gui.twophoton.window import TwoPhotonWindow
    _, until = app_and_until()
    e = TwoPhotonEngine(setup(tmp_path))
    w = TwoPhotonWindow(e)
    try:
        w.show()
        until(lambda: e.state == "idle")
        light(e)
        p = w.phase
        p.watch.every_s = 0.2
        assert p.notice.isHidden()
        e.start_live()
        until(lambda: not p.notice.isHidden())
        assert "pixels apart. Press Measure phase." in p.moved.text()
        assert threading.current_thread() is not p.watch._thread
        with monkeypatch.context() as patch:
            patch.setattr(p, "images", lambda: [])  # it takes what the notice says, also if one image alone is too faint
            p.auto.click()
        assert abs(e.cfg["acquisition"]["line_offset"] - 6) <= 1
        until(lambda: p.notice.isHidden())
        until(lambda: p.watch._before is None and p.watch._thread is not None and not p.watch._thread.is_alive())
        assert p.notice.isHidden()
        p.line.setValue(0)
        until(lambda: not p.notice.isHidden())
        e.stop()
        until(lambda: e.state == "idle" and p.notice.isHidden())
        e.start_recording()
        until(lambda: e.state == "recording")
        p.update_state()
        assert p.notice.isHidden() and p.watch._n == 0
        until(lambda: e.state == "idle")
    finally:
        w.close()
        until(lambda: not w.isVisible())
        e.shutdown()
