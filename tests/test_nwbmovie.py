"""A movie that is recorded straight into an NWB file."""

import subprocess
import sys

import h5py
import numpy as np
import pytest

from pyris.engine import nwbmovie
from pyris.engine.formats.nwb import Nwb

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
    assert w.frames == 10 and [p.name for p, _ in w.files] == ["a_ch525.nwb", "a_ch525_2.nwb", "a_ch525_3.nwb"]
    parts = [_all(p) for p, _ in w.files]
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
