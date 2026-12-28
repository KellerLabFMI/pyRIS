"""What Suite2p, CaImAn, Kilosort and Phy have found in a recording, and the ROIs and units in an NWB file, in the data viewer. The files are made up here."""

import json
import os
import pickle

import h5py
import numpy as np
import pytest
import tifffile
from PySide6 import QtWidgets

from pyris.engine import helpers, results
from pyris.engine.formats import nwb
from pyris.engine.playback import Recording
from pyris.engine.recorded import everything
from pyris.engine.results import Images
from pyris.engine.viewer import Viewer
from test_formats import _images, _nwb
from test_formats_ephys import _open_ephys, _spikeglx
from test_playback import _wait

SIZE = Images(20, 30, 40, 10.0)
CELLS = {0: (slice(3, 8), slice(10, 16)), 2: (slice(20, 26), slice(30, 34))}  # lines and pixels; 1 is no cell


@pytest.fixture(autouse=True)
def nobody_records(monkeypatch):
    monkeypatch.setattr(helpers, "recording", lambda: False)


def _suite2p(folder, plane=0, n=20, **more):
    folder = folder / "suite2p" / f"plane{plane}"
    folder.mkdir(parents=True)
    stat = []
    for k in range(3):
        y, x = np.mgrid[CELLS.get(k, (slice(0, 4), slice(0, 4)))]
        stat.append({"ypix": y.ravel(), "xpix": x.ravel(), "npix": np.int64(y.size)})
    np.save(folder / "stat.npy", np.array(stat, dtype=object), allow_pickle=True)
    np.save(folder / "ops.npy", np.array({"Ly": 30, "Lx": 40, "nframes": n, "neucoeff": 0.5, **more}, dtype=object), allow_pickle=True)
    f = np.arange(3 * n, dtype=np.float32).reshape(3, n)
    for name, values in (("F", f), ("Fneu", np.full_like(f, 2)), ("spks", f * 0), ("iscell", np.array([[1, 0.9], [0, 0.1], [1, 0.8]]))):
        np.save(folder / f"{name}.npy", values)
    return folder


def _caiman(path, n=20):
    cells = np.zeros((2, 30, 40))
    cells[0][CELLS[0]], cells[1][CELLS[2]] = 1, 2
    columns = [c.ravel(order="F") for c in cells]
    where = [np.flatnonzero(c) for c in columns]
    with h5py.File(path, "w") as f:
        f["dims"] = [30, 40]
        f["estimates/A/data"], f["estimates/A/indices"] = np.concatenate([c[w] for c, w in zip(columns, where)]), np.concatenate(where).astype(np.int32)
        f["estimates/A/indptr"], f["estimates/A/shape"] = np.cumsum([0, *map(len, where)]), [1200, 2]
        f["estimates/C"] = np.arange(2.0 * n).reshape(2, n)
        f["estimates/idx_components"] = [0, 1]


def _kilosort(folder, dat, rate=1000, channels=2):
    folder.mkdir(parents=True)
    (folder / "params.py").write_text(f"dat_path = {str(dat)!r}\nn_channels_dat = {channels}\ndtype = 'int16'\noffset = 0\nsample_rate = {rate}.\nhp_filtered = False\n"
                                      f"import os\nos.system('echo 1 > {(folder / 'was_run').as_posix()}')\n", encoding="utf-8")
    np.save(folder / "spike_times.npy", np.array([[100], [300], [650], [700]], np.uint64))
    np.save(folder / "spike_clusters.npy", np.array([[4], [7], [4], [9]], np.uint32))
    (folder / "cluster_group.tsv").write_text("cluster_id\tgroup\n4\tmua\n7\tgood\n9\tnoise\n")
    return folder


def _box(region):
    return region.y - region.height / 2, region.y + region.height / 2, region.x - region.width / 2, region.x + region.width / 2


def _of(folder, base, images=SIZE):
    return everything(base, [folder], seconds=2.0, with_results=True, images=images)


# ---------------------------------------------------------------------- pickles and programs
def test_a_pickle_that_would_run_something_is_refused(tmp_path):
    class Bad:
        def __reduce__(self):
            return os.mkdir, (str(tmp_path / "was_run"),)
    np.save(tmp_path / "stat.npy", np.array([Bad()], dtype=object), allow_pickle=True)
    with pytest.raises(ValueError, match="no number and no text"):
        results.load(tmp_path / "stat.npy")
    assert not (tmp_path / "was_run").exists()


def test_numbers_text_and_lists_are_read(tmp_path):
    what = {"a": np.arange(5), "b": ["x", 2.5, None, True], "c": np.float32(1.5), "d": np.array([[1, 2]], np.uint8), "e": {"f": (1, 2)}}
    np.save(tmp_path / "ops.npy", np.array(what, dtype=object), allow_pickle=True)
    got = results.load(tmp_path / "ops.npy")
    assert got["a"].tolist() == [0, 1, 2, 3, 4] and got["b"] == what["b"] and got["c"] == 1.5 and got["d"].dtype == np.uint8 and got["e"] == what["e"]


@pytest.mark.parametrize("module, name", [("builtins", "eval"), ("numpy", "load"), ("os", "system"), ("numpy.core.multiarray", "fromfile")])
def test_nothing_else_is_allowed(module, name):
    import io
    with pytest.raises(pickle.UnpicklingError):
        results._Numbers(io.BytesIO(f"c{module}\n{name}\n.".encode())).load()


def test_params_are_read_and_not_run(tmp_path):
    folder = _kilosort(tmp_path / "ks", "a.dat")
    assert results.read_params(folder / "params.py") == {"dat_path": "a.dat", "n_channels_dat": 2, "dtype": "int16", "offset": 0, "sample_rate": 1000.0, "hp_filtered": False}
    assert not (folder / "was_run").exists()


# ---------------------------------------------------------------------- cells
def test_suite2p(tmp_path):
    tifffile.imwrite(tmp_path / "m1.tif", _images(20, 30, 40), imagej=True, metadata={"axes": "TYX", "finterval": 0.1})
    _suite2p(tmp_path, filelist=["C:\\data\\m1.tif"])
    found = _of(tmp_path, "m1.tif")
    result, = found.results
    assert not found.problems and result.program == "Suite2p" and [s.kind for s in found.sources] == ["Suite2p, brightness", "Suite2p, without 0.5 of the neuropil", "Suite2p, estimated spikes"]
    f, corrected, _ = found.sources
    assert [name for name, _ in f.channels] == ["cell 0", "cell 2"] and f[3:5].tolist() == [[3, 43], [4, 44]] and corrected[3:4].tolist() == [[2, 42]] and f.time(5) == 0.5
    first, second = result.regions()
    assert _box(first) == (3, 8, 10, 16) and _box(second) == (20, 26, 30, 34) and second.name == "cell 2"
    assert found.together == [{"path": str(tmp_path / "suite2p" / "plane0"), "how": "result"}]


def test_a_result_of_another_recording_is_not_shown(tmp_path):
    for name in ("m1.tif", "m2.tif"):
        tifffile.imwrite(tmp_path / name, _images(20, 30, 40), imagej=True, metadata={"axes": "TYX", "finterval": 0.1})
    plane = _suite2p(tmp_path, filelist=["/data/m1.tif"])
    assert not _of(tmp_path, "m2.tif").results  # as large and as long, but Suite2p has read the other one
    assert _of(tmp_path, "m1.tif").results
    assert not _of(tmp_path, "m1.tif", Images(19, 30, 40, 10.0)).results
    with pytest.raises(ValueError, match="is of 20 images, the recording has 19"):
        results.open_result(plane, Images(19, 30, 40, 10.0), ())
    with pytest.raises(ValueError, match="40 x 30 pixels"):
        results.open_result(plane, Images(20, 40, 30, 10.0), ())
    with pytest.raises(ValueError, match="no images"):
        results.open_result(plane, None, ())


def test_each_plane_belongs_to_its_layer(tmp_path):
    for k in (0, 1):
        _suite2p(tmp_path, plane=k)
    for k in (0, 1):
        found = results.find([tmp_path], "a.tif", Images(20, 30, 40, 5.0, layer=k, layers=2), ())
        assert [p.name for p in found] == [f"plane{k}"]
        assert results.open_result(tmp_path / "suite2p", Images(20, 30, 40, 5.0, k, 2), ()).regions()[0].layer == k


def test_caiman(tmp_path):
    _caiman(tmp_path / "m1_results.hdf5")
    result, = _of(tmp_path, "m1.tif").results
    first, second = result.regions()
    assert _box(first) == (3, 8, 10, 16)
    top, bottom, left, right = _box(second)  # nine tenths of its light
    assert 20 <= top and bottom <= 26 and 30 <= left and right <= 34
    assert result.sources[0].kind == "CaImAn, without noise" and result.sources[0][4:5].tolist() == [[4, 24]]


def test_damaged_results(tmp_path):
    _caiman(tmp_path / "a.hdf5")
    with h5py.File(tmp_path / "a.hdf5", "a") as f:
        f["estimates/A/indptr"][...] = [0, 10**6, 5]
    with pytest.raises(ValueError, match="contradict"):
        results.open_result(tmp_path / "a.hdf5", SIZE, ())
    plane = _suite2p(tmp_path)
    np.save(plane / "ops.npy", np.array({"Ly": 30}, dtype=object), allow_pickle=True)
    with pytest.raises(ValueError, match="damaged"):
        results.open_result(plane, SIZE, ())
    assert results.find([tmp_path], "a.tif", SIZE, ()) == []


# ---------------------------------------------------------------------- units
def test_kilosort_of_open_ephys(tmp_path):
    path = _open_ephys(tmp_path / "recording1", gap=500)
    folder = _kilosort(path.parent / "kilosort4", "D:/sorted/recording1/continuous/Rec-100.0/continuous.dat")
    found = everything("structure.oebin", [path.parent], with_results=True)
    result, = found.results
    assert result.program == "Kilosort" and not (folder / "was_run").exists()
    rows = {r.name: r.on for r in found.events}
    assert list(rows)[-2:] == ["unit 7 good", "unit 4 mua"]  # good ones first, noise not at all
    assert rows["unit 7 good"] == pytest.approx([0.3]) and rows["unit 4 mua"] == pytest.approx([0.1, 1.15])  # after the samples that were lost


def test_kilosort_of_several_files(tmp_path):
    probe = _spikeglx(tmp_path)
    own, before = probe / "run_g0_t0.imec0.ap.bin", probe / "first_g0_t0.imec0.ap.bin"
    folder = _kilosort(probe / "ks", own, rate=30000, channels=3)
    text = (folder / "params.py").read_text(encoding="utf-8").replace(repr(str(own)), repr([str(before), str(own)]))
    (folder / "params.py").write_text(text, encoding="utf-8")
    found = everything("run_g0_t0.imec0.ap.meta", [probe], with_results=True)
    assert not found.results and any("nobody can tell where this recording begins" in p for p in found.problems)
    np.zeros((200, 3), "<i2").tofile(before)
    result, = everything("run_g0_t0.imec0.ap.meta", [probe], with_results=True).results
    assert {r.name: len(r.on) for r in result.sources[0].events(())} == {"unit 7 good": 1, "unit 4 mua": 1}  # the spike at 100 is of the first file
    assert result.sources[0].events(())[0].on == pytest.approx([100 / 30000])


def test_a_sorting_of_other_data_is_not_shown(tmp_path):
    probe = _spikeglx(tmp_path)
    _kilosort(probe / "ks", "other.bin", rate=30000)
    assert not everything("run_g0_t0.imec0.ap.meta", [probe], with_results=True).results


# ---------------------------------------------------------------------- NWB
@pytest.mark.parametrize("kind", ["image_mask", "pixel_mask"])
def test_rois_and_units_in_nwb(tmp_path, kind):
    _nwb(tmp_path / "a.nwb", _images(20, 30, 40))
    with h5py.File(tmp_path / "a.nwb", "a") as f:
        group = f.create_group("processing/ophys/ImageSegmentation/cells")
        group.attrs["neurodata_type"] = "PlaneSegmentation"
        group["imaging_plane"] = h5py.SoftLink("/general/optophysiology/plane")
        masks = np.zeros((2, 30, 40))
        masks[0][CELLS[0]], masks[1][CELLS[2]] = 1, 0.5
        if kind == "image_mask":
            group[kind] = np.swapaxes(masks, 1, 2)  # [ROI, x, y]
        else:
            pixels = [np.argwhere(m) for m in masks]
            table = np.zeros(sum(map(len, pixels)), [("x", "<u4"), ("y", "<u4"), ("weight", "<f4")])
            table["y"], table["x"] = np.concatenate(pixels).T
            group[kind], group["pixel_mask_index"] = table, np.cumsum([*map(len, pixels)])
        f["units/spike_times"], f["units/spike_times_index"], f["units/id"] = 100 + np.array([0.5, 1.0, 0.2]), [2, 3], [11, 12]
        f["units/quality"] = ["good", "mua"]
    rec = Recording.from_file(tmp_path / "a.nwb")
    found = everything("a.nwb", [tmp_path], seconds=2.0, zero=rec.movies[0].first_s, with_results=True, images=SIZE)
    assert not found.problems
    first, second = found.results[0].regions()
    assert _box(first) == (3, 8, 10, 16) and _box(second) == (20, 26, 30, 34)
    rows = {r.name: r.on for r in found.events}
    assert rows["unit 11 good"] == pytest.approx([0.5, 1.0]) and rows["unit 12 mua"] == pytest.approx([0.2])


def test_units_alone_in_nwb(tmp_path):
    with h5py.File(tmp_path / "a.nwb", "w") as f:
        f.attrs["nwb_version"] = "2.7.0"
        f["units/spike_times"], f["units/spike_times_index"] = [0.5, 1.0], [2]
    (source,), problems = nwb.signals_of(tmp_path / "a.nwb")
    assert not problems and source.events(())[0].on.tolist() == [0.5, 1.0] and source.span[1] >= 1


# ---------------------------------------------------------------------- in the window
@pytest.fixture
def page(tmp_path):
    from labstyle import apply_style
    from pyris.gui.viewer_window import ViewerWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    w = ViewerWindow("Anna", Viewer("Anna", tmp_path / "viewer"))
    w.show()
    w.playback.until = lambda done: _wait(lambda: app.processEvents() or done(), 60)
    yield w.playback
    w.playback.close_all()
    w.close()


def _open(page, file):
    page.open(str(file))
    page.until(lambda: page._rec is not None and page._rec.base == file.name and page.ephys.look is not None and page.ephys.look.done and page.ephys.look._new is None)


def test_rois_with_one_button_and_only_for_their_recording(tmp_path, page):
    data = tmp_path / "data"
    data.mkdir()
    for name in ("m1.tif", "m2.tif"):
        tifffile.imwrite(data / name, _images(20, 30, 40), imagej=True, metadata={"axes": "TYX", "finterval": 0.1})
    _suite2p(data, filelist=["m1.tif"])
    _open(page, data / "m1.tif")
    page.until(lambda: page.results_btn.isVisibleTo(page.rois))
    assert page.results_btn.text() == "ROIs of Suite2p" and not page.regions
    page.results_btn.click()
    page.results_btn.click()  # once is enough
    assert [r.name for r in page.regions] == ["cell 0", "cell 2"]
    _open(page, data / "m2.tif")
    assert not page.results_btn.isVisibleTo(page.rois) and not page.regions


def test_chosen_by_hand_and_taken_out_again(tmp_path, page):
    from test_hover_texts import wrong
    data, away = tmp_path / "data", tmp_path / "elsewhere"
    data.mkdir()
    tifffile.imwrite(data / "m1.tif", _images(20, 30, 40), imagej=True, metadata={"axes": "TYX", "finterval": 0.1})
    plane = _suite2p(away)
    _open(page, data / "m1.tif")
    page._show_together()
    w = page.together_window
    w.add([str(plane / "stat.npy")])
    page.until(lambda: page.results_btn.isVisibleTo(page.rois) and not w.status.busy())
    assert w.table.item(0, 1).text() == "Suite2p" and w.table.item(0, 2).text() == results.BY_IMAGES and not wrong(w)
    kept = json.loads(next(tmp_path.rglob("together.json")).read_text(encoding="utf-8"))
    assert kept[str(data / "m1.tif")]["files"] == [{"path": str(plane), "how": "result"}]
    w._remove()
    page.until(lambda: not page.results_btn.isVisibleTo(page.rois))
    w.close()
