"""Inscopix, Scanbox, Doric and OME-Zarr in the data viewer. The files are made up here, as real ones are written."""

import json
import time

import h5py
import numpy as np
import pytest
from scipy.io import savemat

from pyris.engine import formats, results
from pyris.engine.formats import inscopix
from pyris.engine.listing import Listing
from pyris.engine.playback import Recording
from pyris.engine.recorded import everything
from pyris.engine.results import Images

START = 1_600_000_000_000  # ms


def _ratio(num, den=1):
    return {"num": num, "den": den}


def _isxd(path, body: bytes, about: dict):
    text = json.dumps(about).encode()
    path.write_bytes(body + text + b"\0" + len(text).to_bytes(8, "little"))
    return path


def _about(kind, n, h, w, start=START, pixel=3, left=(0, 0), step=100, **more):
    return {"type": kind, "timingInfo": {"numTimes": n, "period": _ratio(step, 1000), "start": {"secsSinceEpoch": _ratio(start, 1000)}, "dropped": [], "cropped": [], "blank": []},
            "spacingInfo": {"numPixels": {"x": w, "y": h}, "pixelSize": {"x": _ratio(pixel), "y": _ratio(pixel)}, "topLeft": {"x": _ratio(left[1]), "y": _ratio(left[0])}}, **more}


def _images(n=12, h=20, w=30):
    return (np.arange(n)[:, None, None] * 1000 + np.arange(h)[:, None] * 10 + np.arange(w)).astype("<u2")


def _movie(path, images, focus=None, dropped=(), dual=False, **more):
    about = _about(0, len(images), *images.shape[1:], dataType=0, hasFrameHeaderFooter=focus is not None or dual, **more)
    about["timingInfo"]["dropped"] = list(dropped)
    if dual:
        about["extraProperties"] = {"microscope": {"dualColor": {"enabled": True, "mode": "multiplexing"}}}
    body = b""
    for k, image in enumerate(images):
        if k in dropped:
            continue
        head = np.full(2560, 0xA, "<u2")
        if focus is not None:
            head[1270], head[1271] = (focus[k] & 255) << 4 | 0xA, focus[k] >> 8 << 4 | 0xA
        body += (head.tobytes() + image.tobytes() + head.tobytes()) if about["hasFrameHeaderFooter"] else image.tobytes()
    return _isxd(path, body, about)


def _events(path, kind, channels: dict, start=START, seconds=2):
    some = np.array(sorted((us, k, v) for k, values in enumerate(channels.values()) for us, v in values), inscopix.EVENT)
    return _isxd(path, some.tobytes(), {"type": kind, "channel list": list(channels), "numSamples": [len(v) for v in channels.values()], "signalTypes": [0] * len(channels),
                                        "signalSteps": [_ratio(1, 1000)] * len(channels), "global times": [{"secsSinceEpoch": _ratio(t, 1000)} for t in (start, start + 1000 * seconds)]})


def _cells(path, n=12, status=(0, 2, 1), **more):
    """Each pixel of them is as large as four of the images. They were cut out at line 4 and pixel 6 of these."""
    body = b""
    for k in range(3):
        cell = np.zeros((6, 8), "<f4")
        cell[1:3, 2 * k:2 * k + 2] = 1
        body += cell.tobytes() + (np.arange(n, dtype="<f4") + 100 * k).tobytes()
    return _isxd(path, body, _about(1, n, 6, 8, pixel=6, left=(12, 18), CellNames=["C0", "C1", "C2"], CellStatuses=list(status), **more))


# ---------------------------------------------------------------------- Inscopix
def test_images_of_inscopix(tmp_path):
    images = _images()
    movie, = formats.movies_of(_movie(tmp_path / "a.isxd", images, dropped=(4, 5)))
    assert (movie.n, movie.fps, movie.dtype) == (12, pytest.approx(10), np.uint16)
    assert np.flatnonzero(movie.blank).tolist() == [4, 5]
    for k in (0, 3, 6, 11):
        assert np.array_equal(movie.frame(k), images[k])
    assert not movie.frame(4).any() and np.array_equal(next(movie.rows([6], 3, 5)), images[6][3:5])


def test_planes_by_the_electronic_focus(tmp_path):
    images = _images()
    path = _movie(tmp_path / "a.isxd", images, focus=[0, 300, 600] * 4, dropped=(7,))
    movie = formats.movies_of(path, layer=1)[0]
    assert movie.layers == 3 and movie.n == 4 and movie.fps == pytest.approx(10 / 3) and "0, 300, 600 µm" in movie.notes[0]
    assert np.array_equal(movie.frame(1), images[4]) and np.flatnonzero(movie.blank).tolist() == [2]
    assert formats.movies_of(_movie(tmp_path / "b.isxd", images, focus=[300] * 12))[0].layers == 1


def test_two_colors_in_turn(tmp_path):
    images = _images(8)
    one, two = formats.movies_of(_movie(tmp_path / "a.isxd", images, dual=True))
    assert one.n == two.n == 4 and np.array_equal(one.frame(1), images[2]) and np.array_equal(two.frame(1), images[3]) and "green" in one.notes[0]


def test_a_file_that_was_cut_off(tmp_path):
    images, path = _images(), tmp_path / "a.isxd"
    whole = _movie(path, images).read_bytes()
    path.write_bytes(whole[20 * 30 * 2 * 3:])  # the details are there, some images are not
    movie, = formats.movies_of(path)
    assert np.flatnonzero(movie.blank).tolist() == [9, 10, 11] and "not complete" in movie.notes[0]
    path = tmp_path / "b.isxd"  # Windows writes nothing into a file that is still shown
    path.write_bytes(whole[:-20])
    assert formats.kind_of(path) and pytest.raises(ValueError, formats.open_file, path).match("damaged, or was cut off")


def test_inputs_of_the_same_time(tmp_path):
    _movie(tmp_path / "a.isxd", _images(20))
    _events(tmp_path / "a_gpio.isxd", 3, {"BNC": [(0, 0), (500_000, 1), (700_000, 0), (1_000_000, 0)], "LED": [(0, 0), (300_000, 1.5), (1_000_000, 1.5)]}, start=START + 200)
    _events(tmp_path / "other_gpio.isxd", 3, {"BNC": [(0, 1), (100_000, 0)]}, start=START + 100_000)
    found = everything("a.isxd", [tmp_path], seconds=2.0)
    (row,), (source,) = found.events, found.sources
    assert not found.problems and row.on == pytest.approx([0.7]) and row.off == pytest.approx([0.9])
    led = [name for name, _ in source.channels].index("LED")
    assert source[299:301, led].tolist() == [0, 1.5] and source.time(0) == pytest.approx(0.2)
    alone = everything("a_gpio.isxd", [tmp_path])
    assert alone.events[0].on == pytest.approx([0.5])


def test_cells_of_inscopix(tmp_path):
    path = _movie(tmp_path / "a.isxd", _images())
    _cells(tmp_path / "a_cells.isxd")
    _events(tmp_path / "a_events.isxd", 5, {"C0": [(300_000, 2), (900_000, 1)], "C1": []}, seconds=1.2)
    _cells(tmp_path / "later.isxd", start=START + 60_000)
    images = Images(12, 20, 30, 10.0, path=path)
    found = everything("a.isxd", [tmp_path], seconds=1.2, with_results=True, images=images)
    assert not found.problems and sorted(r.path.name for r in found.results) == ["a_cells.isxd", "a_events.isxd"]
    cells = next(r for r in found.results if r.path.name == "a_cells.isxd")
    first, last = cells.regions()  # the second one was rejected
    assert (first.name, first.x, first.y, first.width, first.height) == ("C0", 8, 8, 4, 4) and (last.name, last.x) == ("C2", 16)
    assert cells.sources[0][3:4].tolist() == [[3, 203]] and cells.sources[0].time(3) == pytest.approx(0.3)
    assert {r.name: r.on.tolist() for r in found.events} == {"events of C0": pytest.approx([0.3, 0.9])}
    with pytest.raises(ValueError, match="another time"):
        results.open_result(tmp_path / "later.isxd", images, ())
    with pytest.raises(ValueError, match="only be shown with the images in an .isxd"):
        results.open_result(tmp_path / "a_cells.isxd", Images(12, 20, 30, 10.0), ())


def test_results_are_not_listed_as_recordings(tmp_path):
    _movie(tmp_path / "a.isxd", _images())
    _cells(tmp_path / "a_cells.isxd")
    assert [e["base"] for e in formats.found_in(tmp_path, ["a.isxd", "a_cells.isxd"])] == ["a.isxd"]


# ---------------------------------------------------------------------- Scanbox
def _scanbox(folder, images, **info):
    """images: [frame, line, pixel, channel]"""
    (65535 - images).astype("<u2").tofile(folder / "a.sbx")
    savemat(folder / "a.mat", {"info": {"sz": np.array(images.shape[1:3]), "scanmode": 1, "resfreq": 8000, "channels": 2 if images.shape[3] == 1 else 1, "volscan": 0,
                                        "config": {"magnification": 2}, "calibration": np.array([{"x": 2.0, "y": 2.1}, {"x": 1.0, "y": 1.1}]), **info}})
    return folder / "a.sbx"


def test_scanbox(tmp_path):
    images = np.stack([_images(6, 16, 24), _images(6, 16, 24) + 7], -1)
    path = _scanbox(tmp_path, images, frame=np.array([1, 3]), line=np.array([8, 0]), event_id=np.array([1, 3]))
    one, two = formats.movies_of(path)
    assert (one.suffix, two.suffix, one.n, one.fps) == ("PMT 0", "PMT 1", 6, 500) and one.info["pyris.scan.um_per_px"] == "1 1.1"
    assert np.array_equal(one.frame(2), images[2, ..., 0]) and np.array_equal(two.frame(5), images[5, ..., 1])
    rows = {r.name: r.on for r in everything("a.sbx", [tmp_path], seconds=6 / 500).events}
    assert rows["TTL 0"] == pytest.approx([1.5 / 500, 3 / 500]) and rows["TTL 1"] == pytest.approx([3 / 500])
    assert Recording.from_file(tmp_path / "a.mat").base == "a.sbx"


def test_scanbox_with_the_optotune(tmp_path):
    images = _images(8, 16, 24)[..., None]
    movie = formats.movies_of(_scanbox(tmp_path, images, volscan=1, otwave=np.array([0, 10, 20]), otwave_um=np.array([0, 25, 50]), scanmode=0), layer=2)[0]
    assert movie.layers == 1 and movie.n == 9 and movie.fps == 1000 and movie.layout.known  # as many times as depths: a z series
    assert np.array_equal(movie.frame(7), images[7, ..., 0]) and movie.blank.tolist() == [False] * 8 + [True]


def test_scanbox_without_its_mat(tmp_path):
    _scanbox(tmp_path, _images(3, 16, 24)[..., None])
    (tmp_path / "a.mat").unlink()
    assert formats.found_in(tmp_path, ["a.sbx"]) == []


# ---------------------------------------------------------------------- Doric
def test_doric(tmp_path):
    with h5py.File(tmp_path / "a.doric", "w") as f:
        f["Configurations/x/Time"] = np.arange(5.0)
        group = f.create_group("DataAcquisition/BBC300/ROISignals/Series0001/CAM1EXC1")
        group["Time"], group["ROI01"], group["ROI02"] = np.round(0.001 + np.arange(60) / 30, 3), np.arange(60.0), np.arange(60.0) * 2
        inputs = f.create_group("DataAcquisition/BBC300/Signals/Series0001/DigitalIO")
        inputs["Time"], inputs["Camera1"] = np.arange(2000) / 1000, (np.arange(2000) // 500 % 2).astype(float)
        inputs["Camera1"].attrs.update(Unit="ON/OFF", Username="TTL <b>1")
        lost = f.create_group("DataAcquisition/BBC300/Signals/Series0001/AnalogIn")
        lost["Time"], lost["AIN01"] = np.r_[np.arange(50), np.arange(500, 550)] / 100, np.arange(100.0)
        lost["AIN01"].attrs["Unit"] = "Voltage(V)"
        camera = f.create_group("DataAcquisition/BBC300/Images/Series0001/Camera")
        camera["Time"], camera["ImageStack"] = np.arange(12) / 10, np.moveaxis(_images(), 0, 2)
    found = everything("a.doric", [tmp_path], seconds=1.2)
    kinds = {s.kind: s for s in found.sources}
    assert not found.problems and set(kinds) == {"ROISignals CAM1EXC1", "DigitalIO", "AnalogIn"}
    assert kinds["ROISignals CAM1EXC1"][3:5].tolist() == [[3, 6], [4, 8]] and kinds["ROISignals CAM1EXC1"].rate == pytest.approx(30, rel=1e-3)
    row, = found.events
    assert row.name == "TTL <b>1".replace("<", "‹") and row.on == pytest.approx([0.5, 1.5], abs=2e-3)
    assert kinds["AnalogIn"].channels == [("AIN01", "V")] and kinds["AnalogIn"].span[1] == pytest.approx(5.49, abs=0.02)
    movie, = formats.movies_of(tmp_path / "a.doric")
    assert movie.fps == pytest.approx(10) and np.array_equal(movie.frame(3), _images()[3])


def test_doric_of_the_older_studio(tmp_path):
    with h5py.File(tmp_path / "a.doric", "w") as f:
        f["Traces/Console/AIn-1 - Raw/AIn-1 - Raw"], f["Traces/Console/DI--O-1/DI--O-1"] = np.arange(100.0), np.r_[np.zeros(20), np.ones(30), np.zeros(50)]
        f["Traces/Console/Time(s)/Console_time(s)"] = np.arange(100) / 1000
    assert Recording.from_file(tmp_path / "a.doric", look=lambda rec: everything(rec.base, [rec.folder])).movies == []
    found = everything("a.doric", [tmp_path])
    assert found.sources[0].channels == [("AIn-1 - Raw", ""), ("DI--O-1", "")] and found.events[0].on == pytest.approx([0.02]) and found.events[0].off == pytest.approx([0.05])


# ---------------------------------------------------------------------- OME-Zarr
def _zarr(folder, images, version=2, axes="tczyx", **array):
    """images: [time, channel, depth, line, pixel], in a folder that is one image"""
    zarr = pytest.importorskip("zarr")
    group = zarr.open_group(str(folder), mode="w", zarr_format=version)
    for k, some in enumerate((images, images[..., ::2, ::2])):
        x = group.create_array(str(k), shape=some.shape, chunks=(1, 1, 1, 16, 16)[-some.ndim:], dtype=some.dtype, **array)
        x[...] = some
    units = {"t": {"type": "time", "unit": "second"}, "c": {"type": "channel"}}
    about = {"multiscales": [{"axes": [{"name": a, **units.get(a, {"type": "space", "unit": "micrometer"})} for a in axes],
                              "datasets": [{"path": str(k), "coordinateTransformations": [{"type": "scale", "scale": [0.5, 1, 2, 0.4 * (k + 1), 0.3 * (k + 1)][-len(axes):]}]} for k in range(2)]}],
             "omero": {"channels": [{"label": "GCaMP"}, {"label": "tdTomato"}]}}
    group.attrs.update({"ome": {"version": "0.5", **about}} if version == 3 else about)
    return folder


@pytest.mark.parametrize("version", [2, 3])
def test_ome_zarr(tmp_path, version):
    images = np.stack([_images(10), _images(10) + 5], 1).reshape(5, 2, 2, 20, 30)
    top = _zarr(tmp_path / "a.zarr", images, version)
    one, two = formats.movies_of(top, layer=1)
    assert (one.suffix, two.suffix, one.layers, one.n, one.fps) == ("GCaMP", "tdTomato", 2, 5, 2) and one.info["pyris.scan.um_per_px"] == "0.3 0.4"
    assert np.array_equal(two.frame(3), images[3, 1, 1])
    chosen = top / ("zarr.json" if version == 3 else ".zattrs")
    assert Recording.from_file(chosen).base == "a.zarr"


def test_ome_zarr_in_a_list(tmp_path):
    _zarr(tmp_path / "day 1" / "a.ome.zarr", _images(10).reshape(5, 1, 2, 20, 30))
    (tmp_path / "day 1" / "nothing.zarr").mkdir()
    listing = Listing()
    listing.look(tmp_path)
    end = time.monotonic() + 20
    while listing.looking() and time.monotonic() < end:
        time.sleep(0.01)
    entry, = listing.take()
    assert entry["base"] == "a.ome.zarr" and entry["where"] == "day 1" and listing.folders == 3  # not each piece of it


def test_series_and_plates(tmp_path):
    zarr = pytest.importorskip("zarr")
    top = tmp_path / "a.zarr"
    zarr.open_group(str(top), mode="w", zarr_format=2).attrs["bioformats2raw.layout"] = 3
    for k in (0, 1, 10):
        _zarr(top / str(k), _images(4, 20, 30 + k), axes="tyx")
    assert [(p.name, p.width) for p in formats.open_file(top).parts] == [("series 1", 30), ("series 2", 31), ("series 11", 40)]
    plate = tmp_path / "plate.zarr"
    zarr.open_group(str(plate), mode="w", zarr_format=2).attrs["plate"] = {"wells": [{"path": "A/1"}]}
    zarr.open_group(str(plate / "A" / "1"), mode="w", zarr_format=2).attrs["well"] = {"images": [{"path": "0"}]}
    _zarr(plate / "A" / "1" / "0", _images(4), axes="tyx")
    assert [p.times for p in formats.open_file(plate).parts] == [4]


def test_zarr_that_could_run_a_program_or_lies_elsewhere(tmp_path):
    top = _zarr(tmp_path / "a.zarr", _images(4), axes="tyx")
    about = json.loads((top / "0" / ".zarray").read_text())
    (top / "0" / ".zarray").write_text(json.dumps({**about, "filters": [{"id": "pickle"}]}))
    with pytest.raises(ValueError, match="pickle"):
        formats.open_file(top)
    (top / "0" / ".zarray").write_text(json.dumps(about))
    where = json.loads((top / ".zattrs").read_text())
    where["multiscales"][0]["datasets"][0]["path"] = "../b.zarr/0"
    (top / ".zattrs").write_text(json.dumps(where))
    with pytest.raises(ValueError, match="outside of itself"):
        formats.open_file(top)
