"""Olympus .oir, DICOM, .xdf and .snirf in the Data viewer (engine/formats), with files made here. Real ones were tried too: docs/data-viewer.md."""

import inspect
import struct
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from pyris.engine import formats
from pyris.engine.ephys.trace import find


def _signals(path):
    return find(path.name, [path.parent], 0.0)


def _dicom(path, image, **more):
    pydicom = pytest.importorskip("pydicom")
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid
    d = pydicom.Dataset()
    d.file_meta = pydicom.dataset.FileMetaDataset()
    d.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    d.file_meta.MediaStorageSOPClassUID = d.SOPClassUID = "1.2.840.10008.5.1.4.1.1.4"
    d.file_meta.MediaStorageSOPInstanceUID = d.SOPInstanceUID = generate_uid()
    d.Rows, d.Columns = image.shape[-2:]
    d.SamplesPerPixel, d.PhotometricInterpretation = 1, "MONOCHROME2"
    d.BitsAllocated = d.BitsStored = image.dtype.itemsize * 8
    d.HighBit, d.PixelRepresentation = d.BitsStored - 1, int(image.dtype.kind == "i")
    d.PatientName = "Not^Shown"
    for name, value in more.items():
        setattr(d, name, value)
    d.PixelData = image.tobytes()
    d.save_as(path, enforce_file_format=True)


def _series(folder, times=3, depths=2, **more):
    images = np.arange(times * depths * 12, dtype=np.int16).reshape(times, depths, 3, 4) - 5
    for t in range(times):
        for z in range(depths):
            _dicom(folder / f"IM{t * depths + (depths - 1 - z):03}.dcm", images[t, z], SeriesInstanceUID="1.2.3", InstanceNumber=t * depths + z + 1, AcquisitionNumber=t + 1,
                   ImagePositionPatient=[0, 0, 3.0 * z], ImageOrientationPatient=[1, 0, 0, 0, 1, 0], PixelSpacing=[2, 1], RepetitionTime=2000, ScanningSequence="EP", **more)
    return images


def test_a_dicom_series_is_one_recording(tmp_path):
    images = _series(tmp_path)
    _dicom(tmp_path / "other.dcm", np.zeros((5, 5), np.uint16), SeriesInstanceUID="1.2.3")  # another shape, as an overview has
    names = [p.name for p in tmp_path.iterdir()]
    assert len(formats.found_in(tmp_path, names)) == 2
    path = formats.main_of(tmp_path / "IM004.dcm")
    assert path.name == "IM000.dcm" and len(formats.files_of(path)) == 6
    movies = formats.movies_of(path)
    if movies[0].layers == 1:
        got = np.array([movies[0].frame(i) for i in range(6)]).reshape(images.shape)
    else:
        got = np.array([[formats.movies_of(path, layer=z)[0].frame(t) for z in range(2)] for t in range(3)])
        assert movies[0].fps == pytest.approx(0.5)
    np.testing.assert_array_equal(got, images)
    assert movies[0].info["pyris.scan.um_per_px"] == "1000 2000"
    assert "Not" not in str(movies[0].info) + str(movies[0].notes) + str(movies[0].layer_names)


def test_the_listing_stops_for_a_recording(tmp_path):
    _series(tmp_path)
    assert formats.found_in(tmp_path, [p.name for p in tmp_path.iterdir()], lambda: True) == []
    assert len(formats.found_in(tmp_path, [p.name for p in tmp_path.iterdir()])) == 1


def test_dicom_with_its_scale_and_with_several_images_in_a_file(tmp_path):
    images = np.arange(5 * 12, dtype=np.uint16).reshape(5, 3, 4)
    _dicom(tmp_path / "ct.dcm", images, NumberOfFrames=5, FrameTime=50, RescaleSlope=2, RescaleIntercept=-10)
    movie = formats.movies_of(tmp_path / "ct.dcm")[0]
    assert movie.n == 5 and movie.fps == pytest.approx(20)
    np.testing.assert_array_equal(movie.frame(3), images[3] * 2.0 - 10)


def test_a_damaged_dicom_says_so(tmp_path):
    pytest.importorskip("pydicom", reason="uv sync --extra other-file-formats")
    (tmp_path / "a.dcm").write_bytes(b"no dicom")
    assert formats.found_in(tmp_path, ["a.dcm"]) == []
    (tmp_path / "b.dcm").write_bytes(bytes(128) + b"DICM" + b"\xff" * 50)
    with pytest.raises(ValueError, match="b.dcm"):
        formats.movies_of(tmp_path / "b.dcm")


def _chunk(tag: int, content: bytes) -> bytes:
    return b"\x04" + struct.pack("<IH", len(content) + 2, tag) + content


def _xdf(path):
    pytest.importorskip("pyxdf")
    about = ("<?xml version='1.0'?><info><name>{}</name><type>{}</type><channel_count>{}</channel_count><nominal_srate>{}</nominal_srate>"
             "<channel_format>{}</channel_format><desc>{}</desc></info>")
    labels = "<channels><channel><label>Cz</label><unit>microvolts</unit></channel><channel><label>Pz</label><unit>microvolts</unit></channel></channels>"
    out = b"XDF:" + _chunk(1, b"<?xml version='1.0'?><info><version>1.0</version></info>")
    out += _chunk(2, struct.pack("<I", 1) + about.format("Amplifier", "EEG", 2, 100, "float32", labels).encode())
    out += _chunk(2, struct.pack("<I", 2) + about.format("Marks", "Markers", 1, 0, "string", "").encode())
    values = np.arange(400, dtype=np.float32).reshape(200, 2)
    samples = b"".join(b"\x08" + struct.pack("<d", 50 + k / 100) + v.tobytes() for k, v in enumerate(values))
    out += _chunk(3, struct.pack("<IBI", 1, 4, 200) + samples)
    words = b"".join(b"\x08" + struct.pack("<d", at) + b"\x01" + bytes([len(w)]) + w for at, w in ((50.5, b"go"), (51.0, b"stop"), (51.5, b"go")))
    path.write_bytes(out + _chunk(3, struct.pack("<IBB", 2, 1, 3) + words))
    return values


def test_xdf_has_signals_and_markers_at_one_time(tmp_path):
    values = _xdf(tmp_path / "a.xdf")
    (source,), problems = _signals(tmp_path / "a.xdf")
    assert not problems and source.kind == "Amplifier" and source.rate == pytest.approx(100, rel=1e-3)
    assert source.channels == [("Cz", "uV"), ("Pz", "uV")] and source.samples == len(values)
    rows = {r.name: r.on for r in source.events(())}
    np.testing.assert_allclose(rows["go"], [0.5, 1.5], atol=1e-3)
    np.testing.assert_allclose(rows["stop"], [1.0], atol=1e-3)


def test_a_damaged_xdf_shows_what_can_be_read_and_says_it(tmp_path):
    _xdf(tmp_path / "a.xdf")
    whole = (tmp_path / "a.xdf").read_bytes()
    (tmp_path / "b.xdf").write_bytes(whole[:-10])
    sources, problems = _signals(tmp_path / "b.xdf")
    assert sources and any("damaged" in p for p in problems)


def test_a_file_that_is_no_xdf_says_so(tmp_path):
    (tmp_path / "a.xdf").write_bytes(b"something else")
    with pytest.raises(ValueError, match="a.xdf"):
        formats.open_file(tmp_path / "a.xdf")


def _snirf(path, times, unit="s"):
    with h5py.File(path, "w") as f:
        f["nirs/metaDataTags/TimeUnit"] = unit
        f["nirs/probe/wavelengths"] = [690.0, 830.0]
        f["nirs/probe/sourceLabels"] = [b"F1"]
        f["nirs/data1/dataTimeSeries"] = np.arange(200.0).reshape(100, 2)
        f["nirs/data1/time"] = times
        for k in (1, 2):
            for name, value in dict(sourceIndex=1, detectorIndex=k, wavelengthIndex=k, dataType=1).items():
                f[f"nirs/data1/measurementList{k}/{name}"] = value
        f["nirs/stim1/name"] = "tap"
        f["nirs/stim1/data"] = [[2.0, 1.0, 1.0], [5.0, 1.0, 1.0]] if unit == "s" else [[2000.0, 1000.0, 1.0], [5000.0, 1000.0, 1.0]]
        f["nirs/aux1/name"], f["nirs/aux1/time"], f["nirs/aux1/dataTimeSeries"] = "breath", times, np.arange(100.0)


@pytest.mark.parametrize("times, unit", [(np.arange(100) / 10, "s"), (np.array([0, 0.1]), "s"), (np.arange(100) * 100.0, "ms")])
def test_snirf_has_light_stimuli_and_other_inputs(tmp_path, times, unit):
    _snirf(tmp_path / "a.snirf", times, unit)
    (light, breath), problems = _signals(tmp_path / "a.snirf")
    assert not problems and light.channels == [("F1-D1 690", ""), ("F1-D2 830", "")] and light.rate == pytest.approx(10)
    row, = light.events(())
    assert row.name == "Stimulus tap"
    np.testing.assert_allclose(row.on, [2, 5])
    np.testing.assert_allclose(row.off, [3, 6])
    assert breath.kind == "Input breath" and breath.samples == 100


def test_snirf_with_times_that_do_not_fit_tells_it(tmp_path):
    _snirf(tmp_path / "a.snirf", np.arange(7.0))
    sources, problems = _signals(tmp_path / "a.snirf")
    assert not sources and any("7 times" in p for p in problems)


def test_oir_images_by_time_depth_and_channel(tmp_path, monkeypatch):
    """With an own stand-in for the package, which cannot write such files."""
    images = np.arange(2 * 3 * 2 * 20, dtype=np.uint16).reshape(2, 3, 2, 4, 5)
    data = images.tobytes()

    class OirFile:
        sizes, is_linescan, dtype = {"T": 2, "Z": 3, "C": 2, "Y": 4, "X": 5}, False, np.dtype("<u2")
        coord_units = {"T": "second", "Z": "nanometer", "Y": "micrometer", "X": "micrometer"}
        coord_scales, coords = {"T": 0.5, "Z": 2000.0, "Y": 0.4, "X": 0.4}, {"C": ["CH1", "CH2"]}
        _axis_extents, _companion_files, _file_cache = [(0, 2), (0, 1), (0, 3)], [], SimpleNamespace()
        _pixel_map = {(t, 0, z, f"g{c}"): [(0, ((t * 3 + z) * 2 + c) * 40, 40)] for t in range(2) for z in range(3) for c in range(2) if (t, z) != (1, 2)}

        def __init__(self, path):
            pass

        def _get_ordered_channel_guids(self):
            return ["g0", "g1"]

        def _read_at(self, at, n):
            return data[at:at + n]

        def close(self):
            pass

    from pyris.engine.formats import oir
    monkeypatch.setattr(oir, "library", lambda name: SimpleNamespace(OirFile=OirFile))
    (tmp_path / "a.oir").write_bytes(b"")
    movies = formats.movies_of(tmp_path / "a.oir")
    assert [m.suffix for m in movies] == ["CH1", "CH2"] and movies[0].layout.z_um == (0, 2, 4)
    np.testing.assert_array_equal(movies[1].frame(4), images[1, 1, 1])
    assert not movies[1].frame(5).any() and movies[1].blank[5]


def test_the_package_for_oir_still_has_what_is_used_of_it():
    oirfile = pytest.importorskip("oirfile")
    code = inspect.getsource(oirfile.OirFile)
    for name in ("_axis_extents", "_pixel_map", "_get_ordered_channel_guids", "_read_at", "_companion_files", "_file_cache"):
        assert name in code
