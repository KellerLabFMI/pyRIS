"""Playback of recordings: traces equal the raw data, files stay untouched, nothing reads during a recording."""

import subprocess
import sys
import time

import numpy as np
import pytest

from pyris.engine.playback import STAMP_PIXELS, Movie, Player, Recording, Region, find_recordings
from pyris.engine.widfile import WidWriter


def _make(folder, base="S1-T1", n=1234, shape=(40, 60), suffixes=("ch525", "ch610"), blank=()):
    rng = np.random.default_rng(1)
    out = {}
    for s in suffixes:
        frames = rng.integers(0, 60000, size=(n, *shape), dtype=np.uint16)
        for i in blank:
            frames[i] = 0
        w = WidWriter(folder / f"{base}_{s}.wid")
        for f in frames:
            w.write(f)
        w.close()
        (folder / f"{base}_{s}.wii").write_text("FrameRate = 50\nExpTime (90% duty cycle) = 9\n")
        with open(folder / f"{base}_{s}_frames.csv", "w") as f:
            f.write("frame,camera_counter,arrival_s,status\n")
            for i in range(n):
                f.write(f"{i},{i + 1},{i / 50},{'blank' if i in blank else 'ok'}\n")
        out[s] = frames
    return out


def _wait(cond, seconds=20):
    t = time.time()
    while not cond():
        assert time.time() - t < seconds, "timed out"
        time.sleep(0.01)


@pytest.fixture
def player():
    p = Player()
    yield p
    p.shutdown()


def test_traces_equal_the_mean_of_the_raw_pixels(tmp_path, player):
    data = _make(tmp_path, blank=(700,))
    regions = [Region("R1", "rect", x=20, y=15, width=10, height=6),
               Region("R2", "circle", x=30.5, y=20.5, radius=7),
               Region("R3", "rect", x=10, y=2, width=20, height=4)]  # holds the time stamp pixels
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    player.open(find_recordings(tmp_path)[0])
    player.set_regions(regions)
    _wait(lambda: all((t := player.trace(k, r)) is not None and t.complete for k in (0, 1) for r in regions))
    assert player.recording.fps == 50
    yy, xx = np.mgrid[0:40, 0:60] + 0.5
    masks = [(xx > 15) & (xx < 25) & (yy > 12) & (yy < 18), (xx - 30.5) ** 2 + (yy - 20.5) ** 2 <= 49,
             (xx < 20) & (yy < 4)]
    masks[2][0, :STAMP_PIXELS] = False
    for k, s in enumerate(("ch525", "ch610")):
        for r, m in zip(regions, masks):
            t = player.trace(k, r)
            assert t.n_pixels == m.sum()
            want = data[s][:, m].mean(axis=1)
            want[700] = np.nan  # a blank frame has no value
            np.testing.assert_allclose(t.values, want)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before  # nothing written


def test_downsampled_traces_read_only_the_kept_frames(tmp_path, player):
    data = _make(tmp_path)["ch525"]
    r = Region("R1", "rect", x=20, y=15, width=10, height=6)
    player.set_step(100)
    player.open(find_recordings(tmp_path)[0])
    player.set_regions([r])
    _wait(lambda: (t := player.trace(0, r)) is not None and not t.missing(100))
    time.sleep(0.1)
    t = player.trace(0, r)
    want = data[:, 12:18, 15:25].mean(axis=(1, 2))
    assert list(np.flatnonzero(t.done)) == list(range(0, 1234, 100))  # nothing else is read
    np.testing.assert_allclose(t.values[::100], want[::100])
    player.set_step(1)  # the values already read stay, the others are added
    _wait(lambda: player.trace(0, r).complete)
    assert player.trace(0, r) is t
    np.testing.assert_allclose(t.values, want)


def test_dff_is_the_trace_divided_by_its_median():
    from pyris.engine.playback import divide_by_median
    x = np.array([100.0, 110, np.nan, 90, 100, 250])  # a blank frame does not count
    np.testing.assert_allclose(divide_by_median(x), x / 100)
    assert np.isnan(divide_by_median(np.zeros(5))).all() and len(divide_by_median(np.zeros(0))) == 0


def test_h5_copy_plays_the_same(tmp_path):
    from pyris.engine.compression import compress_wid
    data = _make(tmp_path, n=20, suffixes=("ch525",))
    compress_wid(tmp_path / "S1-T1_ch525.wid")
    assert find_recordings(tmp_path)[0]["channels"]["ch525"].endswith(".wid")
    (tmp_path / "S1-T1_ch525.wid").unlink()
    m = Movie(find_recordings(tmp_path)[0]["channels"]["ch525"])
    assert (m.n, m.fps) == (20, 50)
    assert np.array_equal(m.frame(7), data["ch525"][7])
    assert np.array_equal(next(iter(m.rows([7], 3, 9))), data["ch525"][7][3:9])


def test_playback_waits_while_recording(tmp_path):
    _make(tmp_path, n=50)
    busy = [False]
    p = Player(busy=lambda: busy[0])
    try:
        p.open(find_recordings(tmp_path)[0])
        _wait(lambda: p.take_frames() is not None)
        busy[0] = True
        time.sleep(0.05)
        r = Region("R1", "rect", 20, 20, width=5, height=5)
        p.set_regions([r])
        p.request(10)
        time.sleep(0.8)
        assert p.take_frames() is None and p.trace(0, r) is None  # nothing read
        with pytest.raises(RuntimeError):
            p.open(find_recordings(tmp_path)[0])
        busy[0] = False
        _wait(lambda: (got := p.take_frames()) is not None and got[0] == 10)
        _wait(lambda: (t := p.trace(1, r)) is not None and t.complete)
    finally:
        p.shutdown()


def test_damaged_recording_is_reported(tmp_path):
    _make(tmp_path, n=10)
    f = tmp_path / "S1-T1_ch610.wid"
    f.write_bytes(f.read_bytes()[:-100])
    text = "; ".join(Recording(find_recordings(tmp_path)[0]).problems)
    assert "ends inside a frame" in text and "different lengths" in text


@pytest.mark.skipif(sys.platform != "win32", reason="Windows priorities")
@pytest.mark.parametrize("call, expected", [("workers import _high_priority as f", 0x80),
                                            ("compression import _set_low_priority as f", 0x4000)])
def test_process_priority_takes_effect(call, expected):
    code = (f"from pyris.engine.{call}; f(); import ctypes; k = ctypes.WinDLL('kernel32'); "
            "k.GetCurrentProcess.restype = ctypes.c_void_p; "
            "print(k.GetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess())))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert int(out) == expected


def test_preview_never_disturbs_the_reader():
    from pyris.engine.workers import PreviewFeeder

    class Bad:
        def put(self, *a):
            raise OSError("no shared memory")

    f = PreviewFeeder([Bad()], max_rate_hz=1000)
    f.offer(0, np.zeros((2, 2), np.uint16), 1, 1)
    _wait(lambda: f.error)
    f.offer(0, np.zeros((2, 2), np.uint16), 2, 2)  # no exception, nothing copied
    f.close()

    class Count:
        n = 0

        def put(self, *a):
            self.n += 1

    c, waiting = Count(), [50]
    f = PreviewFeeder([c], waiting=lambda: waiting[0], max_rate_hz=10)
    f.HOLD_S = f.LONGEST_HOLD_S = f.RECOVER_S = 0.1
    f.offer(0, None, 1, 1)
    time.sleep(0.05)
    assert c.n == 0 and f.rate_now() == 0 and f.rate == 5  # the recording is behind: skipped, then slower
    f.offer(0, None, 2, 2)
    assert f.rate == 5  # the same delay counts once
    for _ in range(10):  # many separate delays: never below the lowest rate, never negative
        time.sleep(0.11)
        f.offer(0, None, 3, 3)
    assert f.rate == f.MIN_RATE_HZ and c.n == 0
    waiting[0] = 0
    t = time.time()
    while f.rate < 10 and time.time() - t < 5:
        f.offer(0, None, 4, 4)
        time.sleep(0.01)
    assert f.rate == 10 and c.n > 0  # back to the full rate
    f.close()


def test_the_live_view_of_a_camera_pauses_only_while_frames_really_wait(monkeypatch):
    from pyris.engine import workers
    now, unwritten, unread = [100.0], [0], [0]
    monkeypatch.setattr(workers.time, "perf_counter", lambda: now[0])
    f = workers.PreviewFeeder([], waiting=lambda: unwritten[0], unread=lambda: unread[0], fps=100.0)
    f._last, f._slots = [0.0], [None]

    def offer(written_late=0, read_late=0, after=0.2):
        now[0] += after
        unwritten[0], unread[0], f._slots[0] = written_late, read_late, None
        f.offer(0, None, 1, 1)
        return f._slots[0] is not None
    assert offer() and offer(30) and not f.slowed  # 0.3 s of frames: a hiccup of the disk
    assert not offer(60) and f.slowed == 1 and f.rate_now() == 0 and not offer(0, after=0.4) and offer(0)
    assert not offer(0, 7) and f.slowed == 2  # in the camera there is less room
    assert not offer(0, after=0.9) and offer(0)  # again so soon: twice as long
    for _ in range(5):
        offer(60, after=1)
        offer(0, after=6)
    assert f._hold_s == f.LONGEST_HOLD_S and offer(0, after=60)
    assert not offer(60, after=60) and f._hold_s == f.HOLD_S  # a long time later: short again
    f.close()


def test_images_that_are_not_drawn_are_not_copied_but_the_last_one_is():
    from pyris.engine.workers import PreviewFeeder

    class Keep(list):
        def put(self, *a):
            self.append(a[2])

    shown = Keep()
    f = PreviewFeeder([shown], max_rate_hz=1000)
    f.offer(0, None, 1, 1)
    _wait(lambda: shown == [1])
    f.limit(0)
    for n in range(2, 6):
        f.offer(0, None, n, n)
        time.sleep(0.005)
    assert shown == [1] and f.rate_now() == 1000  # it is not the recording that needs the time
    f.limit(5)
    t, n = time.time(), 6
    while time.time() - t < 0.5:
        f.offer(0, None, n, n)
        n += 1
        time.sleep(0.005)
    assert 2 <= len(shown) - 1 <= 4
    f.limit(0)
    f.offer(0, None, 1000, 1000)
    f.offer(0, None, 1001, 1001)
    f.close()
    assert shown[-1] == 1001 and 1000 not in shown


def test_each_camera_can_have_its_own_folder(tmp_path):
    from pyris.engine.files import check_disks, recording_folders, recording_names
    cfg = {"save_folder": str(tmp_path / "main"), "file_prefix": "S1-T", "camera_folders": ["", str(tmp_path / "b")], "records_folder": str(tmp_path / "records"),
           "cameras": [{"suffix": "ch525"}, {"suffix": "ch610"}]}
    n = recording_names(cfg, 7)
    assert n["wid0"] == tmp_path / "main" / "S1-T7_ch525.wid"
    assert (n["wid1"], n["wii1"]) == tuple(tmp_path / "b" / f"S1-T7_ch610{x}" for x in (".wid", ".wii"))
    assert n["json"].parent == tmp_path / "main"
    assert {n[k].parent for k in ("frames0", "frames1", "stim", "opto", "calibration")} == {tmp_path / "records" / "0"}
    assert recording_names(cfg, 350012)["stim"] == tmp_path / "records" / "350" / "S1-T350012_stim.csv"
    # both channels of a multiplexed camera 1 go to the folder of camera 1
    n = recording_names(cfg, 8, ["ch525", "ch610"], [1, 1])
    assert n["wid0"].parent == n["wid1"].parent == tmp_path / "b"
    assert recording_folders(cfg) == [tmp_path / "main", tmp_path / "b"]
    # two folders on one drive share its space
    import shutil
    free = shutil.disk_usage(tmp_path).free
    one = [(tmp_path / "main", free * 0.6)]
    assert check_disks(one, 0) is None
    assert "Not enough disk space" in check_disks(one + [(tmp_path / "b", free * 0.6)], 0)


def test_recording_split_over_two_folders_plays_as_one(tmp_path):
    import json
    main, b = tmp_path / "main", tmp_path / "b"
    main.mkdir(), b.mkdir()
    _make(main, n=10, suffixes=("ch525",))
    _make(b, n=10, suffixes=("ch610",))
    r = find_recordings([main, b])
    assert len(r) == 1 and list(r[0]["channels"]) == ["ch525", "ch610"]
    files = {"ch525": str(main / "S1-T1_ch525.wid"), "ch610": str(b / "S1-T1_ch610.wid")}
    (main / "S1-T1_acq.json").write_text(json.dumps({"base": "S1-T1", "files": files}))
    assert find_recordings(main)[0]["channels"] == files  # found from the file list, folder b not given
    rec = Recording.from_file(b / "S1-T1_ch610.wid", [main])
    assert len(rec.movies) == 2 and rec.meta["base"] == "S1-T1" and not rec.problems
    (b / "S1-T1_ch610.wid").unlink()
    assert "no movie file found for ch610" in "; ".join(Recording(find_recordings(main)[0]).problems)


def test_frame_lists_and_rois_are_found_in_their_own_folder(tmp_path):
    """records_folder. A test number may be there twice: a frame list of another length does not belong to the movie."""
    import json
    save, records = tmp_path / "save", tmp_path / "records" / "0"
    save.mkdir(), records.mkdir(parents=True)
    _make(save, n=10, suffixes=("ch525",), blank=(3,))
    listed = records / "S1-T1_ch525_frames.csv"
    (save / listed.name).replace(listed)
    (records / "S1-T1_rois.json").write_text(json.dumps({"stage": {"mouse": "M7"}}))
    (entry,) = find_recordings(save)
    for rec in (Recording(entry, records.parent), Recording.from_file(save / "S1-T1_ch525.wid", [], records.parent)):
        assert np.flatnonzero(rec.movies[0].blank).tolist() == [3] and rec.mouse == "M7" and rec.own_rois.parent == records
    listed.write_text(listed.read_text() + "10,11,0.2,ok\n")
    assert not Recording(entry, records.parent).movies[0].blank.any()


def test_files_beside_a_movie_count_only_where_there_is_no_records_folder(tmp_path):
    import json
    save = tmp_path / "save"
    save.mkdir()
    _make(save, n=10, suffixes=("ch525",), blank=(3,))
    for end in ("rois", "brain"):
        (save / f"S1-T1_{end}.json").write_text(json.dumps({"stage": {"mouse": "M7"}}))
    (entry,) = find_recordings(save)
    rec = Recording(entry, tmp_path / "records")
    assert not rec.movies[0].blank.any() and rec.own_rois is rec.brain_regions is None and rec.mouse == ""
    rec = Recording(entry)  # the data viewer without a setup
    assert rec.movies[0].blank[3] and rec.mouse == "M7" and rec.brain_regions.parent == save


def test_recordings_of_today_without_the_file_with_the_details(tmp_path):
    from pyris.engine.files import recordings_today
    cfg = {"save_folder": str(tmp_path), "records_folder": str(tmp_path / "records"), "cameras": [{"suffix": "ch525"}]}
    _make(tmp_path, n=10, suffixes=("ch525",))
    (r,) = recordings_today(cfg)
    assert (r["base"], r["frames"], r["frames_planned"], r["status"], r["channels"]) == ("S1-T1", 10, 10, "Saved", ["ch525"])
    with open(tmp_path / "S1-T1_ch525.wii", "a") as f:
        f.write("Frames_planned = 12\n")
    (r,) = recordings_today(cfg)
    assert r["status"] == "Problem" and r["problems"] == ["10 of 12 frames saved"]


def test_a_recording_faster_than_the_drive_is_told(tmp_path):
    from pyris.engine import files
    cfg = {"save_folder": str(tmp_path), "camera_folders": [], "storage": {"disk_mb_per_s": 1000}}
    use = files.drive_use(cfg, {0: (240e9, 800e6), 1: (240e9, 800e6)})  # 5 min at 1.6 GB/s on one drive
    assert abs(use[0]["waits"] - 180e9) < 1e6
    assert files.drive_use(cfg, {0: (240e9, 800e6)})[0]["waits"] == 0


def test_drive_use_adds_up_cameras_on_one_drive(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    from pyris.engine import files
    cfg = {"save_folder": str(tmp_path / "a"), "camera_folders": ["", str(tmp_path / "b")], "cameras": [{}, {}]}
    loads = {0: (10, 1), 1: (20, 2)}
    use = files.drive_use(cfg, loads)
    assert [(use[c]["need"], use[c]["rate"], use[c]["shared"]) for c in (0, 1)] == [(30, 3, [1]), (30, 3, [0])]
    assert not (tmp_path / "a").exists() and use[0]["free"] > 0
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    real = os.stat
    monkeypatch.setattr(files, "SPACE", files.DriveSpace())  # nothing is known from before
    monkeypatch.setattr(files, "os", SimpleNamespace(stat=lambda p: SimpleNamespace(st_dev=str(p)[-1])))
    use = files.drive_use(cfg, loads)
    assert [(use[c]["need"], use[c]["shared"]) for c in (0, 1)] == [(10, []), (20, [])] and os.stat is real


def test_polygon_holds_the_pixels_whose_centre_is_inside():
    square = Region.polygon("R1", [(5, 4), (15, 4), (15, 10), (5, 10)])
    y0, y1, m = square.mask(40, 50)
    a0, a1, want = Region("R2", "rect", x=10, y=7, width=10, height=6).mask(40, 50)
    assert (y0, y1) == (a0, a1) and np.array_equal(m, want) and m.sum() == 60
    # a concave shape and one partly outside the frame, against a point by point test
    for corners in ([(3.2, 2.1), (30.7, 6), (12, 12.5), (28, 33.3), (6, 25)], [(-8, 5), (20, -6), (60, 20), (18, 55)]):
        y0, y1, m = Region.polygon("R", corners).mask(40, 50)
        full = np.zeros((40, 50), bool)
        full[y0:y1] = m
        for y in range(40):
            for x in range(50):
                inside, px, py = False, x + 0.5, y + 0.5
                for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
                    if (ay > py) != (by > py) and px < ax + (py - ay) * (bx - ax) / (by - ay):
                        inside = not inside
                assert full[y, x] == (inside and not (y == 0 and x < 14)), (x, y)
    with pytest.raises(ValueError):
        Region.polygon("R", [(1, 1), (2, 2)])
    assert Region.polygon("R", [(0, 0), (9, 0), (9, 9)]).key != Region.polygon("R", [(0, 0), (9, 0), (0, 9), (9, 9)]).key


@pytest.mark.parametrize("h5", [False, True])
def test_dff_images_are_the_frames_divided_by_the_median_image(tmp_path, player, h5):
    raw = _make(tmp_path, n=61, blank=(3,))
    if h5:
        from pyris.engine.compression import compress_wid
        for s in raw:
            compress_wid(tmp_path / f"S1-T1_{s}.wid")
            (tmp_path / f"S1-T1_{s}.wid").unlink()
    player.open(find_recordings(tmp_path)[0])
    _wait(lambda: player.recording)
    player.request(7)
    _wait(lambda: (got := player.take_frames()) and got[0] == 7 and got[1][0].dtype == np.uint16)
    player.show_dff(True)  # the frame on screen comes again, as ΔF/F, once both medians are there
    seen = []
    _wait(lambda: seen.append(player.take_frames()) or (seen[-1] and seen[-1][1][0].dtype == np.float32))
    index, frames = seen[-1]
    assert index == 7 and player.median_progress() is None
    for k, s in enumerate(raw):
        ok = np.delete(raw[s], 3, axis=0)
        want = raw[s][7] / np.median(ok, axis=0)
        want[0, :STAMP_PIXELS] = 1
        assert np.allclose(frames[k], want, rtol=1e-5)
    player.show_dff(False)
    _wait(lambda: (got := player.take_frames()) and np.array_equal(got[1][0], raw["ch525"][7]))


def test_no_median_image_is_read_while_a_recording_needs_the_disk(tmp_path):
    _make(tmp_path, n=61)
    busy = [False]
    p = Player(busy=lambda: busy[0])
    try:
        p.open(find_recordings(tmp_path)[0])
        _wait(lambda: p.recording)
        busy[0] = True
        p.show_dff(True)
        time.sleep(0.7)
        assert not p._medians and p.median_progress() == 0
        busy[0] = False
        _wait(lambda: p.median_progress() is None)
    finally:
        p.shutdown()


@pytest.mark.parametrize("h5", (False, True))
def test_the_average_of_frames_on_screen(tmp_path, player, h5):
    raw = _make(tmp_path, n=61, blank=(3,))
    if h5:
        from pyris.engine.compression import compress_wid
        for s in raw:
            compress_wid(tmp_path / f"S1-T1_{s}.wid")
            (tmp_path / f"S1-T1_{s}.wid").unlink()
    region = Region("R1", "rect", x=20, y=15, width=10, height=6)
    player.open(find_recordings(tmp_path)[0])
    player.set_regions([region])
    _wait(lambda: player.recording and (t := player.trace(0, region)) is not None and t.complete)
    trace = player.trace(0, region).values.copy()

    def shown(index, want):
        """want: numbers of the frames that are averaged"""
        player.request(index)
        got = []
        _wait(lambda: got.append(player.take_frames()) or (got[-1] and got[-1][0] == index))
        assert len(got[-1][1]) == 2
        for k, s in enumerate(raw):
            mean = np.round(raw[s][want].mean(0, dtype=np.float64))
            mean[0, :STAMP_PIXELS] = raw[s][index][0, :STAMP_PIXELS]  # the number of the frame stays readable
            image = got[-1][1][k]
            assert image.dtype == np.uint16 and np.abs(image - mean).max() <= 1  # half a count is rounded up or down
    player.set_average(10)
    for index in (20, 21, 22, 30, 29, 55, 0, 60):  # step by step, back, far away, at both ends
        shown(index, range(max(0, index - 9), index + 1))
    shown(8, [0, 1, 2, 4, 5, 6, 7, 8])  # not the blank one
    player.set_average(200)
    shown(60, [i for i in range(61) if i != 3])
    player.set_average(1)
    shown(3, [3])
    player.set_average(2)
    shown(4, [4])
    player.set_average(10, (12, 6))  # a z series with 12 frames per depth, whose first six are in the file before
    shown(8, [6, 7, 8])
    shown(17, range(8, 18))
    shown(18, [18])
    assert np.array_equal(player.trace(0, region).values, trace, equal_nan=True) and player.average_progress() is None


def test_the_running_mean_reads_only_what_is_new():
    from pyris.engine.runningmean import RunningMean

    class Movie:
        skip, height, n, blank, read = 0, 4, 1000, np.zeros(1000, bool), []

        def rows(self, frames, y0, y1):
            for i in frames:
                self.read.append(i)
                yield np.full((4, 5), i, np.int16)
    movie = Movie()
    mean = RunningMean(movie, False)
    assert mean.of(0, 199).max() == 99.5 and len(movie.read) == 200
    movie.read.clear()
    assert mean.of(1, 200).min() == 100.5 and sorted(movie.read) == [0, 200]
    movie.read.clear()
    assert mean.of(500, 520, lambda n, part: part < 0.5) is None and not mean.blank  # something else came first
    assert mean.of(500, 520).max() == 510
    movie.blank = movie.blank | True
    assert mean.of(700, 710) is None and mean.blank
