"""A movie that is recorded straight into an NWB file."""

import subprocess
import sys

import h5py
import numpy as np
import pytest

from pyris.engine import nwbmovie
from pyris.engine.formats.nwb import Nwb
from pyris.engine.playback import Recording, find_recordings, open_movie
from pyris.engine.recorder import InfoWriter, Recorder

SHAPE = (48, 70)  # lines, pixels


def _image(i, shape=SHAPE):
    a = np.arange(shape[0] * shape[1], dtype=np.uint16).reshape(shape)
    return a + np.uint16(i)


def _writer(path, images=20, shape=SHAPE):
    return nwbmovie.NwbWriter(path, "ch525", shape, images, 50.0, {"FrameRate": 50, "LED": "470 nm"})


def _all(path):
    with h5py.File(path) as f:
        return f["acquisition/ch525/data"][:], dict(f[nwbmovie.SETTINGS].attrs)


def _valid(path):
    from pynwb import NWBHDF5IO, validate
    with NWBHDF5IO(str(path), "r") as io:
        assert not validate(io=io)
        return io.read().acquisition["ch525"].rate


@pytest.mark.parametrize("saved", [0, 1, 13, 20])
def test_one_file_holds_images_and_settings(tmp_path, saved):
    path = tmp_path / "S1-T5_ch525.nwb"
    w = _writer(path)
    for i in range(saved):
        w.write(_image(i))
    w.close()
    w.finish({"Frames_saved": w.frames})
    images, settings = _all(path)
    assert len(images) == saved and all(np.array_equal(a, _image(i)) for i, a in enumerate(images))
    assert bool(settings.pop("Started", "")) == bool(saved)
    assert settings == {"FrameRate": "50", "Images_per_second": "50.0", "LED": "470 nm", "Frames_saved": str(saved)}
    assert _valid(path) == 50 and [p.name for p in tmp_path.iterdir()] == [path.name]
    if saved:
        movie = Nwb(path)
        assert np.array_equal(movie.plane(movie.parts[0], 0, saved - 1, 0, 0, SHAPE[0]), _image(saved - 1))
        movie.close()


def test_room_that_is_not_used_is_given_back(tmp_path):
    w = _writer(tmp_path / "a_ch525.nwb", images=2000)
    for i in range(10):
        w.write(_image(i))
    w.close()
    w.finish({})
    assert w.path.stat().st_size < 10 * 2 * 48 * 70 + 3_000_000 < 2000 * 2 * 48 * 70


def test_more_images_than_planned_go_into_another_file(tmp_path):
    w = _writer(tmp_path / "a_ch525.nwb", images=4)
    for i in range(10):
        w.write(_image(i))
    w.close()
    w.finish({"Frames_saved": w.frames})
    assert w.frames == 10 and [p.name for p, *_ in w.files] == ["a_ch525.nwb", "a_ch525_2.nwb", "a_ch525_3.nwb"]
    parts = [_all(p) for p, *_ in w.files]
    assert np.array_equal(np.concatenate([a for a, _ in parts]), [_image(i) for i in range(10)])
    assert [s.get("First_frame_in_movie") for _, s in parts] == [None, "4", "8"]


KILLED = """
import sys, os
sys.path.insert(0, {tests!r})
from test_nwbmovie import _image, _writer
from pathlib import Path
w = _writer(Path(sys.argv[1]), 500)
for i in range(37):
    w.write(_image(i))
os._exit(1)
"""


def test_a_program_that_is_killed_leaves_a_readable_file(tmp_path):
    from pathlib import Path
    path = tmp_path / "a_ch525.nwb"
    assert subprocess.run([sys.executable, "-c", KILLED.format(tests=str(Path(__file__).parent)), str(path)]).returncode == 1
    with h5py.File(path) as f:
        assert nwbmovie.written(f) == 37 and f[nwbmovie.SETTINGS].attrs["LED"] == "470 nm"
    assert all(np.array_equal(a, _image(i)) for i, a in enumerate(nwbmovie.images_by_places(path)))  # also without the HDF5 library
    assert nwbmovie.complete(path) == 37
    images, _ = _all(path)
    assert len(images) == 37 and np.array_equal(images[-1], _image(36)) and _valid(path) and not nwbmovie.beside(path).exists()


def test_lost_images_do_not_end_a_file_that_was_cut_off(tmp_path):
    """They are saved as zeros. Nothing was noted: it is killed in the first second."""
    w = _writer(tmp_path / "a_ch525.nwb", 900)
    for i in range(60):
        w.write(_image(i) * (not 20 <= i < 50))
    w._shut(False)
    with h5py.File(w.path, "r+") as f:
        f[nwbmovie.WRITTEN][0] = 0
    assert len(list(nwbmovie.images_by_places(w.path))) == 60 and nwbmovie.complete(w.path) == 60


def test_nothing_is_written_over(tmp_path):
    (tmp_path / "a_ch525.nwb").write_bytes(b"there")
    with pytest.raises(FileExistsError):
        _writer(tmp_path / "a_ch525.nwb")
    assert (tmp_path / "a_ch525.nwb").read_bytes() == b"there"


def _spec(tmp_path, index, planned, channels=("ch525",)):
    names = [str(tmp_path / f"S1-T{5 + index}_{c}") for c in channels]
    return {"index": index, "lost_file": str(tmp_path / f"lost{index}.txt"), "outputs": [
        {"wid": f"{n}.nwb", "wii": f"{n}.nwb", "frames_csv": f"{n}_frames.csv", "wii_extra": {"Channel": c, "Frames_planned": planned}}
        for n, c in zip(names, channels)]}


def _recorder(tmp_path, per_file, planned):
    sent = []
    info = InfoWriter({"fps": 50.0, "exposure_s": 0.01, "roi": [0, 0, SHAPE[1], SHAPE[0]]}, SHAPE, False)
    return Recorder(_spec(tmp_path, 0, planned), per_file, 200, lambda kind, d: sent.append((kind, d)), info), sent


def _put(r, frames):
    for i in frames:
        r.put(0, _image(i), {"frame": i, "counter": i + 1, "arrival": i * 0.02, "status": "ok"})


def test_a_recording_in_two_files_is_opened_by_the_data_viewer(tmp_path):
    r, sent = _recorder(tmp_path, 10, 10)
    r.add_part(_spec(tmp_path, 1, 10))
    _put(r, range(17))
    r.close()
    assert r.error is None and [d["written"] for kind, d in sent if kind == "part_done"] == [10, 7]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["S1-T5_ch525.nwb", "S1-T6_ch525.nwb"]
    found = {f["base"]: f for f in find_recordings(tmp_path)}
    assert set(found) == {"S1-T5", "S1-T6"}
    rec = Recording(found["S1-T6"])
    movie, = rec.movies
    assert (rec.n, rec.fps, movie.suffix, rec.problems) == (7, 50.0, "ch525", [])
    assert movie.info["Frames_saved"] == "7" and movie.sensor_region() == [0, 0, SHAPE[1], SHAPE[0]]
    assert all(np.array_equal(movie.frame(i), _image(10 + i)) for i in range(7))
    lines = list(open_movie(movie.source).rows([6, 0, 3], 5, 9))
    assert all(np.array_equal(a, _image(10 + i)[5:9]) for a, i in zip(lines, (6, 0, 3)))
    assert Recording.from_file(movie.path).base == "S1-T6"


def test_a_file_that_was_made_ahead_and_is_not_needed_is_gone(tmp_path):
    r, _ = _recorder(tmp_path, 10, 10)
    r.add_part(_spec(tmp_path, 1, 10))
    _put(r, range(4))
    r.close()
    assert r.error is None and [p.name for p in tmp_path.iterdir()] == ["S1-T5_ch525.nwb"]


def test_a_recording_that_went_on_in_its_file_is_one_movie(tmp_path):
    r, _ = _recorder(tmp_path, 10, 10)
    r.add_part({**_spec(tmp_path, 0, 20), "unit": 1, "goes_on": True})
    _put(r, range(15))
    r.close()
    assert r.error is None and (tmp_path / "S1-T5_ch525_2.nwb").exists()
    (found,) = find_recordings(tmp_path)
    movie, = Recording(found).movies
    assert movie.n == 15 and all(np.array_equal(a, _image(i)) for i, a in enumerate(movie.rows(range(15), 0, SHAPE[0])))


def test_the_data_viewer_says_that_a_recording_was_cut_off(tmp_path):
    w = _writer(tmp_path / "S1-T5_ch525.nwb")
    for i in range(1, 6):
        w.write(_image(i))
    w._shut(False)  # as after a kill: never finished
    rec = Recording(find_recordings(tmp_path)[0])
    assert rec.n == 5 and "cut off" in rec.problems[0]


def test_lost_images_are_noted_in_the_file(tmp_path):
    r, _ = _recorder(tmp_path, 10, 10)
    for i in range(8):
        lost = i in (2, 5)
        r.put(0, np.zeros(SHAPE, np.uint16) if lost else _image(i), {"frame": i, "counter": "" if lost else i + 1, "arrival": "" if lost else i * 0.02, "status": "blank" if lost else "ok"})
    r.close()
    assert r.error is None and [p.name for p in tmp_path.iterdir()] == ["S1-T5_ch525.nwb"]
    movie = open_movie(tmp_path / "S1-T5_ch525.nwb")
    assert np.flatnonzero(movie.blank).tolist() == [2, 5] and movie.n == 8
    with h5py.File(movie.path) as f:
        assert f["general/pyris/frames/camera_counter"][:].tolist() == [1, 2, -1, 4, 5, -1, 7, 8]


def test_a_prefix_of_the_lab_and_files_of_others_with_such_a_name(tmp_path):
    """With a prefix of its own a recording is found and opened, and sub-01_ophys.nwb of another laboratory stays one of theirs."""
    from pyris.engine import formats
    from pyris.engine.playback import find_recordings
    w = nwbmovie.NwbWriter(tmp_path / "Lab-A12_ch525.nwb", "ch525", SHAPE, 4, 50.0, {"Images_per_second": 50.0})
    for i in range(4):
        w.write(_image(i))
    w.close()
    w.finish({"Frames_saved": 4})
    with h5py.File(tmp_path / "sub-01_ophys.nwb", "w") as f:
        f["acquisition/x"] = np.zeros(3)
    assert formats.is_recorded(tmp_path / "Lab-A12_ch525.nwb") and not formats.is_recorded(tmp_path / "sub-01_ophys.nwb")
    assert formats.kind_of(tmp_path / "sub-01_ophys.nwb") == ("NWB", "nwb") and formats.kind_of(tmp_path / "Lab-A12_ch525.nwb") is None
    assert open_movie(tmp_path / "Lab-A12_ch525.nwb").n == 4
    found = {r["base"]: set(r["channels"]) for r in find_recordings(tmp_path)}
    assert found["Lab-A12"] == {"ch525"} and "sub-01" not in found
