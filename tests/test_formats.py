"""Files of other microscopes and NWB in the data viewer. All are made up here: tifffile writes TIFF, h5py Imaris and NWB, _czi() a small Zeiss file. A Nikon file
cannot be written, so nd2 has a stand-in that says what the real package says."""

import json
import pickle
import struct
import subprocess
import sys
import time
from types import SimpleNamespace as Some

import h5py
import numpy as np
import pytest
import tifffile

from pyris.engine import formats, helpers
from pyris.engine.formats import nwb, tiff
from pyris.engine.playback import Player, Recording, Region, find_recordings
from pyris.engine.recorded import everything, files_of, what_is
from pyris.engine.twophoton.zlayout import layout_of
from pyris.engine.listing import Listing
from test_playback import _wait


@pytest.fixture(autouse=True)
def nobody_records(monkeypatch):
    monkeypatch.setattr(helpers, "recording", lambda: False)


def _images(*shape, dtype=np.uint16):
    """Each image has other values, and so has each line and pixel of it."""
    n = int(np.prod(shape[:-2]))
    return (np.arange(n)[:, None, None] * 100 + np.arange(shape[-2])[:, None] * 10 + np.arange(shape[-1])).astype(dtype).reshape(shape)


def _same(movie, images):
    """All frames, as a whole and by lines, also after the way to another process."""
    assert movie.n == len(images) and (movie.height, movie.width) == images.shape[1:]
    away = pickle.loads(pickle.dumps(movie))
    for i in range(movie.n):
        assert np.array_equal(movie.frame(i), images[i]), i
        assert movie.frame(i).dtype == movie.dtype
        assert np.array_equal(next(away.rows([i], 1, 4)), images[i][1:4]), i


# ---------------------------------------------------------------------- TIFF
def test_imagej(tmp_path):
    images = _images(7, 2, 12, 16)
    tifffile.imwrite(tmp_path / "a.tif", images, imagej=True, resolution=(2.0, 4.0), metadata={"axes": "TCYX", "unit": "um", "finterval": 0.5})
    green, red = formats.movies_of(tmp_path / "a.tif")
    _same(green, images[:, 0])
    _same(red, images[:, 1])
    assert green.fps == 2 and green.layout is None and green.info["pyris.scan.um_per_px"] == "0.5 0.25" and green.aspect == 0.5
    assert not green.whole_frames


def test_imagej_calls_all_images_slices(tmp_path):
    """Many, with no step in z: nobody has told ImageJ that they are times. A real recording was taken for 2,000 depths."""
    images = _images(tiff.SLICES + 1, 4, 6)
    for name, how, series in (("times", {}, False), ("spaced", {"spacing": 2.0, "unit": "um"}, True)):
        tifffile.imwrite(tmp_path / f"{name}.tif", images, imagej=True, metadata={"axes": "ZYX", **how})
        movie, = formats.movies_of(tmp_path / f"{name}.tif")
        assert movie.n == len(images) and (movie.layout is not None) == series
    tifffile.imwrite(tmp_path / "few.tif", images[:20], imagej=True, metadata={"axes": "ZYX"})
    assert formats.movies_of(tmp_path / "few.tif")[0].layout is not None


@pytest.mark.parametrize("compression", [None, "zlib", "lzw"])
def test_z_series(tmp_path, compression):
    images = _images(2, 5, 12, 16)
    tifffile.imwrite(tmp_path / "z.ome.tif", images, ome=True, compression=compression,
                     metadata={"axes": "TZYX", "PhysicalSizeX": 0.4, "PhysicalSizeY": 0.4, "PhysicalSizeZ": 2.0, "Channel": {"Name": ["GCaMP 525"]}})
    movie, = formats.movies_of(tmp_path / "z.ome.tif")
    _same(movie, images.reshape(-1, 12, 16))
    assert movie.suffix == "GCaMP 525" and movie.layers == 1 and movie.whole_frames == (compression is not None)
    layout = layout_of(movie)
    assert (layout.frames, layout.stacks, layout.step_um, layout.known) == (1, 2, 2.0, True) and layout.um_per_px == pytest.approx((0.4, 0.4))


def test_more_times_than_depths(tmp_path):
    """As with a piezo: each depth is a time series that can be chosen."""
    images = _images(20, 3, 12, 16)
    tifffile.imwrite(tmp_path / "p.ome.tif", images, ome=True, metadata={"axes": "TZYX", "TimeIncrement": 0.1, "TimeIncrementUnit": "s"})
    rec = Recording({**formats.entry_of(tmp_path / "p.ome.tif"), "layer": 2})
    assert rec.layers == 3 and rec.layer_names[2] == "depth 3 of 3" and rec.fps == pytest.approx(10) and rec.movies[0].layout is None
    _same(rec.movies[0], images[:, 2])


def test_plain_stack_is_a_time_series(tmp_path):
    images = _images(15, 12, 16, dtype=np.uint8)
    tifffile.imwrite(tmp_path / "raw.tif", images, photometric="minisblack", metadata=None)
    rec = Recording.from_file(tmp_path / "raw.tif")
    _same(rec.movies[0], images)
    assert rec.base == "raw.tif" and not rec.rate_known and rec.movies[0].dtype == np.uint8 and rec.movies[0].layout is None


def test_scanimage(tmp_path, monkeypatch):
    """Two channels and a fast z scan, of whose 5 images in a volume the last one is flyback."""
    images = _images(4, 5, 2, 12, 16, dtype=np.int16) - 50
    about = {"SI.hChannels.channelSave": [[1], [3]], "SI.hChannels.channelName": ["green", "none", "red", "none"], "SI.hFastZ.enable": True,
             "SI.hFastZ.numFramesPerVolume": 5, "SI.hFastZ.discardFlybackFrames": True, "SI.hFastZ.numDiscardFlybackFrames": 1,
             "SI.hRoiManager.scanFrameRate": 30.0, "SI.hStackManager.framesPerSlice": 20, "SI.hStackManager.numSlices": 1}
    monkeypatch.setattr(tifffile.tifffile, "read_scanimage_metadata", lambda file: (about, {}, 4))  # it is before the first image, where tifffile cannot write
    with tifffile.TiffWriter(tmp_path / "si.tif", bigtiff=True) as tif:
        for k, image in enumerate(images.reshape(-1, 12, 16)):
            tif.write(image, contiguous=False, software="SI.VERSION_MAJOR = 2020", metadata=None, description=f"frameNumbers = {k // 2 + 1}")
    file = formats.open_file(tmp_path / "si.tif")
    part, = file.parts
    assert part.channels == ["green", "red"] and (part.times, part.depths) == (4, 4), part
    movies = formats.movies_of(tmp_path / "si.tif")
    _same(movies[1], images[:, :4, 1].reshape(-1, 12, 16))


def test_numbered_files(tmp_path):
    images = _images(12, 12, 16)
    for k, image in enumerate(images):
        tifffile.imwrite(tmp_path / f"run_{k + 1}.tif", image)  # run_10 comes after run_9
    tifffile.imwrite(tmp_path / "figure.tif", images[0])
    movie, = formats.movies_of(tmp_path / "run_4.tif")
    _same(movie, images)
    assert len(formats.movies_of(tmp_path / "figure.tif")[0].blank) == 1
    names = [p.name for p in tmp_path.iterdir()]
    assert [e["base"] for e in formats.found_in(tmp_path, names)] == ["run_1.tif"]
    assert tiff.several_images(tmp_path / "figure.tif") == (False, True)


def test_decimals_and_32_bits(tmp_path):
    values = _images(12, 12, 16).astype(np.float32) / 1000
    values[3, 0, 0] = np.nan
    tifffile.imwrite(tmp_path / "f.tif", values, photometric="minisblack")
    movie, = formats.movies_of(tmp_path / "f.tif")
    assert movie.dtype == np.uint16 and movie.factor == 10_000 and movie.notes == ["values of channel 1 x 10000"]
    assert np.abs(movie.frame(5) / movie.factor - values[5]).max() < 1e-4 and movie.frame(3)[0, 0] == 0
    whole = _images(12, 12, 16).astype(np.int32) - 200
    tifffile.imwrite(tmp_path / "i.tif", whole, photometric="minisblack")
    movie, = formats.movies_of(tmp_path / "i.tif")
    assert movie.dtype == np.int16 and movie.factor == 1 and not movie.notes
    _same(movie, whole)


def test_fibers_stay_fibers(tmp_path):
    (tmp_path / "S1-T1.tif").write_bytes(b"")
    (tmp_path / "S1-T1_config.h5").write_bytes(b"")
    assert formats.kind_of(tmp_path / "S1-T1.tif") is None and formats.kind_of(tmp_path / "S1-T1_ch525.bin") is None
    assert formats.found_in(tmp_path, ["S1-T1.tif", "S1-T1_config.h5"]) == []


# ---------------------------------------------------------------------- microscopes
def _segment(kind: bytes, data: bytes) -> bytes:
    size = -(-len(data) // 32) * 32
    return struct.pack("<16sqq", kind, size, len(data)) + data.ljust(size, b"\0")


def _czi(path, images, step_um=2.0):
    """images [scene, depth, channel, line, pixel]"""
    out, entries = bytearray(_segment(b"ZISRAWFILE", bytes(512))), []
    for at in np.ndindex(images.shape[:3]):
        image = images[at]
        h, w = image.shape
        dims = [(b"X", at[0] * 100, w), (b"Y", 0, h), (b"C", at[2], 1), (b"Z", at[1], 1), (b"S", at[0], 1)]
        entry = struct.pack("<2siqiiB5xi", b"DV", 1, len(out), 0, 0, 0, len(dims)) + b"".join(struct.pack("<4siifi", d, a, n, 0.0, n) for d, a, n in dims)
        entries.append(entry)
        out += _segment(b"ZISRAWSUBBLOCK", (struct.pack("<iiq", 0, 0, image.nbytes) + entry).ljust(256, b"\0") + image.tobytes())
    directory = len(out)
    out += _segment(b"ZISRAWDIRECTORY", struct.pack("<i124x", len(entries)) + b"".join(entries))
    meta = len(out)
    channels = "".join(f'<Channel Id="Channel:{k}" Name="Track{k}"><Fluor>{name}</Fluor><EmissionWavelength>{nm}</EmissionWavelength></Channel>'
                       for k, (name, nm) in enumerate((("EGFP", 509), ("mCherry", 610))))
    steps = "".join(f'<Distance Id="{a}"><Value>{um * 1e-6}</Value></Distance>' for a, um in (("X", 0.5), ("Y", 0.5), ("Z", step_um)))
    xml = (f"<ImageDocument><Metadata><Information><Image><Dimensions><Channels>{channels}</Channels></Dimensions></Image></Information>"
           f"<Scaling><Items>{steps}</Items></Scaling></Metadata></ImageDocument>").encode()
    out += _segment(b"ZISRAWMETADATA", struct.pack("<ii248x", len(xml), 0) + xml)
    out[32:32 + 80] = struct.pack("<iiii16s16siqqiq", 1, 0, 0, 0, bytes(16), bytes(16), 0, directory, meta, 0, 0).ljust(80, b"\0")
    path.write_bytes(out)


def test_zeiss(tmp_path):
    images = _images(2, 5, 2, 12, 16)
    _czi(tmp_path / "a.czi", images)
    rec = Recording.from_file(tmp_path / "a.czi")
    assert [m.suffix for m in rec.movies] == ["EGFP 509 nm", "mCherry 610 nm"] and rec.layer_names == ["scene 1", "scene 2"]
    _same(rec.movies[1], images[0, :, 1])
    layout = layout_of(rec.movies[0])
    assert (len(layout.z_um), layout.step_um, layout.known) == (5, pytest.approx(2), True) and layout.um_per_px == pytest.approx((0.5, 0.5))
    _same(formats.movie_of(rec.movies[1].source, 1), images[1, :, 1])


def test_nikon(tmp_path, monkeypatch):
    nikon = pytest.importorskip("pyris.engine.formats.nikon")
    images = _images(3, 2, 2, 12, 16)  # time, position, channel; stopped before the last position

    class File:
        sizes, dtype, is_rgb = {"T": 3, "P": 2, "C": 2, "Y": 12, "X": 16}, np.dtype(np.uint16), False
        experiment = [Some(type="TimeLoop", parameters=Some(periodMs=250.0, periodDiff=Some(avg=0))),
                      Some(type="XYPosLoop", parameters=Some(points=[Some(name="left"), Some(name=None)]))]
        metadata = Some(channels=[Some(channel=Some(name="GFP", emissionLambdaNm=525.0)), Some(channel=Some(name="Dye 610", emissionLambdaNm=610.0))])
        loop_indices = tuple({"T": t, "P": p} for t in range(3) for p in range(2))[:5]

        def __init__(self, path):
            pass

        def voxel_size(self):
            return Some(x=0.3, y=0.3, z=1.0)

        def read_frame(self, number):
            return images.reshape(-1, 2, 12, 16)[number]

        def close(self):
            pass
    monkeypatch.setattr(nikon.nd2, "ND2File", File)
    (tmp_path / "a.nd2").write_bytes(b"")
    rec = Recording({**formats.entry_of(tmp_path / "a.nd2"), "layer": 1})
    assert rec.layer_names == ["left", "position 2"] and rec.fps == 4 and [m.suffix for m in rec.movies] == ["GFP 525 nm", "Dye 610"]
    movie = rec.movies[1]
    assert movie.blank.tolist() == [False, False, True] and not movie.frame(2).any() and np.array_equal(movie.frame(1), images[1, 1, 1])


def test_leica_images_each_a_layer(tmp_path, monkeypatch):
    leica = pytest.importorskip("pyris.engine.formats.leica")
    images = _images(6, 4, 12, 16)

    def image(name, k):
        coords = {"T": np.arange(6) * 0.2, "X": np.arange(16) * 5e-7, "Y": np.arange(12) * 5e-7}
        return Some(name=name, sizes={"T": 6, "Y": 12, "X": 16}, coords=coords, timestamps=None, dtype=np.dtype(np.uint16), frame=lambda T: images[T, k])
    monkeypatch.setattr(leica, "LifFile", lambda path: Some(images=[image("Series 1", 0), image("Series 2", 1)], close=lambda: None))
    (tmp_path / "a.lif").write_bytes(b"")
    movie, = formats.movies_of(tmp_path / "a.lif", 1)
    assert movie.layer_names == ["Series 1", "Series 2"] and movie.fps == pytest.approx(5) and movie.info["pyris.scan.um_per_px"] == "0.5 0.5"
    assert np.array_equal(movie.frame(3), images[3, 1])


def _bruker(folder, name="TSeries-1", cycles=3, frames=4, kind="TSeries ZSeries Element", pages=False, volts=False, trigger="Start with next scan (PFI0)", both_ways=False):
    """The same values as _images(cycles, frames, 2 channels). pages: all images of a cycle and channel in one file."""
    images = _images(cycles, frames, 2, 12, 16)
    parts = []
    for c in range(cycles):
        depths = range(frames)[::-1] if both_ways and c % 2 else range(frames)
        rows = []
        for k, z in enumerate(depths):
            files = ""
            for ch in range(2):
                file = f"{name}_Cycle{c + 1:05d}_Ch{ch + 1}_{1 if pages else k + 1:06d}.ome.tif"
                if not pages:
                    tifffile.imwrite(folder / file, images[c, z, ch])
                elif not k:
                    tifffile.imwrite(folder / file, images[c, list(depths), ch], photometric="minisblack")
                files += f'<File channel="{ch + 1}" channelName="{("Red", "Green")[ch]}" page="{k + 1 if pages else 1}" filename="{file}" />'
            where = f'<PVStateValue key="positionCurrent"><SubindexedValues index="ZAxis"><SubindexedValue subindex="1" value="{z * 2.5 if "ZSeries" in kind else 0}" /></SubindexedValues></PVStateValue>'
            rows.append(f'<Frame relativeTime="{k * 0.1}" absoluteTime="{0.5 + (c * frames + k) * 0.1}" index="{k + 1}">{files}<PVStateShard>{where}</PVStateShard></Frame>')
        volt = ""
        if volts:
            data = f"{name}_Cycle{c + 1:05d}_VoltageRecording_001"
            (folder / f"{data}.csv").write_text("Time(ms), Lick, Speed\n" + "".join(f"{t}, {c}, {t / 10}\n" for t in range(100)))
            (folder / f"{data}.xml").write_text("<VRecSessionEntry><VRecSignal><Name>Lick</Name><Unit><UnitName>Volt</UnitName></Unit></VRecSignal>"
                                                "<VRecSignal><Name>Speed</Name><Unit><UnitName>cm/s</UnitName></Unit></VRecSignal></VRecSessionEntry>")
            volt = f'<VoltageRecording triggerMode="{trigger}" configurationFile="{data}.xml" dataFile="{data}.csv" relativeTime="0" absoluteTime="{0.4 + c * frames * 0.1}" />'
        parts.append(f'<Sequence type="{kind}" cycle="{c + 1}"><PVStateShard />{volt}{"".join(rows)}</Sequence>')
    (folder / f"{name}.xml").write_text('<?xml version="1.0" encoding="utf-8"?>\n<PVScan version="5.4.64.700"><PVStateShard><PVStateValue key="micronsPerPixel"><IndexedValue index="XAxis" value="0.6" />'
                                        '<IndexedValue index="YAxis" value="0.6" /><IndexedValue index="ZAxis" value="1" /></PVStateValue><PVStateValue key="positionCurrent">'
                                        '<SubindexedValues index="ZAxis"><SubindexedValue subindex="0" value="-100" /></SubindexedValues></PVStateValue></PVStateShard>' + "".join(parts) + "</PVScan>")
    return images


@pytest.mark.parametrize("pages", [False, True])
@pytest.mark.parametrize("both_ways", [False, True])
def test_bruker_z_series(tmp_path, pages, both_ways):
    images = _bruker(tmp_path, pages=pages, both_ways=both_ways)
    rec = Recording.from_file(tmp_path / "TSeries-1_Cycle00002_Ch1_000001.ome.tif")  # any file of it
    assert rec.base == "TSeries-1.xml" and [m.suffix for m in rec.movies] == ["Red", "Green"]
    _same(rec.movies[1], images[:, :, 1].reshape(-1, 12, 16))
    layout = layout_of(rec.movies[0])
    assert (layout.stacks, len(layout.z_um), layout.step_um, layout.um_per_px, layout.known) == (3, 4, 2.5, (0.6, 0.6), True)


@pytest.mark.parametrize("trigger", ["Start with next scan (PFI0)", "None"])
def test_bruker_time_series_with_voltage(tmp_path, trigger):
    images = _bruker(tmp_path, kind="TSeries Timed Element", volts=True, trigger=trigger)
    (tmp_path / "TSeries-1_Cycle00002_Ch2_000003.ome.tif").unlink()
    (tmp_path / "TSeries-1_Cycle00002_Ch1_000003.ome.tif").unlink()
    rec = Recording.from_file(tmp_path / "TSeries-1_Cycle00001_VoltageRecording_001.csv")
    movie = rec.movies[1]
    assert rec.n == 12 and rec.fps == pytest.approx(10) and rec.movies[0].layout is None
    assert np.flatnonzero(movie.blank).tolist() == [6] and rec.notes == ["1 image is missing"]
    assert np.array_equal(movie.frame(11), images[2, 3, 1]) and not movie.frame(6).any()
    found = everything(rec.base, [tmp_path], seconds=1.2, zero=movie.first_s)
    volts, = found.sources
    assert not found.problems and volts.channels == [("Lick", "V"), ("Speed", "")] and volts.exact == (trigger != "None")
    assert volts.span[0] == pytest.approx(0 if volts.exact else -0.1)
    at = volts.sample(0.45 if volts.exact else 0.35)  # 50 ms after the start of the second one
    assert np.allclose(volts.data()[at], [1, 5]) and len(found.files) == 1 + 2 * 3


def test_bruker_in_a_list(tmp_path):
    _bruker(tmp_path, volts=True)
    (tmp_path / "other.xml").write_text("<html></html>")
    assert [e["base"] for e in formats.found_in(tmp_path, [p.name for p in tmp_path.iterdir()])] == ["TSeries-1.xml"]
    assert formats.kind_of(tmp_path / "other.xml") is None
    for path in tmp_path.glob("*.tif"):
        path.unlink()
    (tmp_path / "CYCLE_000001_RAWDATA_000001").write_bytes(b"")
    with pytest.raises(ValueError, match="raw data"):
        Recording.from_file(tmp_path / "TSeries-1.xml")


def test_olympus(tmp_path):
    images = _images(2, 5, 12, 16)  # channel, depth
    (tmp_path / "a.oif.files").mkdir()
    for c, z in np.ndindex(2, 4):  # stopped before the last depth
        tifffile.imwrite(tmp_path / "a.oif.files" / f"a_C{c + 1:03d}Z{z + 1:03d}.tif", images[c, z])
    text = ['[ProfileSaveInfo]', 'Name="a"', 'Version="1.2.6.0"', '[Axis Parameter Common]', 'AxisCount=4', 'AxisOrder="XYCZ"', '[Reference Image Parameter]', 'ValidBitCounts=12']
    axes = {"X": (16, 0.0, 8.0, "um"), "Y": (12, 0.0, 6.0, "um"), "C": (2, 0.0, 0.0, ""), "Z": (5, 1000.0, 7000.0, "nm")}
    for k in range(8):
        code, (count, first, last, unit) = list(axes.items())[k] if k < 4 else ("", (0, 0.0, 0.0, ""))
        text += [f"[Axis {k} Parameters Common]", f'AxisCode="{code}"', f"MaxSize={count}", f"StartPosition={first}", f"EndPosition={last}", f'UnitName="{unit}"']
    for k, dye in enumerate(("EGFP", "Alexa 594")):
        text += [f"[GUI Channel {k + 1} Parameters]", f'DyeName="{dye}"']
    (tmp_path / "a.oif").write_text("\r\n".join(text), encoding="utf-16")
    movies = formats.movies_of(tmp_path / "a.oif")
    assert [m.suffix for m in movies] == ["EGFP", "Alexa 594"] and movies[0].blank.tolist() == [False] * 4 + [True]
    assert np.array_equal(movies[1].frame(3), images[1, 3]) and not movies[1].frame(4).any()
    layout = layout_of(movies[0])
    assert layout.step_um == pytest.approx(1.5) and layout.um_per_px == pytest.approx((0.5, 0.5)) and layout.known
    (tmp_path / "a.oif.files").rename(tmp_path / "gone")
    (tmp_path / "b.oif").write_bytes((tmp_path / "a.oif").read_bytes())
    with pytest.raises(ValueError, match="b.oif.files"):
        formats.movies_of(tmp_path / "b.oif")


def _letters(attrs, **values):
    for key, value in values.items():
        attrs[key] = np.array(list(str(value).encode()), np.uint8).view("S1")


def _codes(text: str, dtype=np.uint16) -> np.ndarray:
    return np.array([*text.encode("utf-16-le")[::2], 0], np.uint16) if dtype == np.uint16 else np.frombuffer(text.encode() + b"\0", np.uint8)


def _mesc_unit(f, name: str, images, role: int, step: float, offsets=(-786.0, -1170.0), **more):
    """images [channel, image, line, pixel]"""
    g = f.create_group(name)
    g.attrs.update({"XAxisConversionConversionLinearScale": 0.5, "XAxisConversionUnitName": _codes("µm"), "YAxisConversionConversionLinearScale": 0.25,
                    "YAxisConversionUnitName": _codes("µm", np.uint8), "ZAxisConversionConversionLinearScale": step, "ZAxisGeomRole": role,
                    "ZAxisConversionUnitName": _codes("µm" if role else "ms"), **more})
    for c, some in enumerate(images):
        g.create_dataset(f"Channel_{c}", data=some, chunks=(1, *some.shape[1:]), compression="gzip")
        g.attrs[f"Channel_{c}_Name"] = _codes(("UG", "UR")[c])
        if offsets:
            g.attrs.update({f"Channel_{c}_Conversion_ConversionLinearOffset": offsets[c], f"Channel_{c}_Conversion_ConversionLinearScale": 1.0})
    return g


def test_femtonics(tmp_path):
    films = np.random.default_rng(2).integers(0, 65536, (2, 9, 12, 16), np.uint16)
    films[0, 0, 0, :2] = 0, 65535
    with h5py.File(tmp_path / "a.mesc", "w") as f:
        g = _mesc_unit(f, "MSession_0/MUnit_2", films, 0, 32.0, Comment=_codes("before\nmore"))
        times = np.arange(1, 11) * 1_600_000
        times[4:] += 16_000_000  # ten images long
        g.create_group("Curve_0")["CurveDataYRawData"] = times
        g["Curve_0"].attrs["Comment"] = _codes("INPUT;TIMESTAMP")
        _mesc_unit(f, "MSession_0/MUnit_10", films[:1, :6], 3, 2.0, offsets=None)
        f.create_group("MSession_0/MUnit_3")  # broken off
    movies = formats.movies_of(tmp_path / "a.mesc")
    assert movies[0].layer_names == ["MUnit_2 before", "MUnit_10"] and [m.suffix for m in movies] == ["UG", "UR"]
    for movie, some, dark in zip(movies, films, (786, 1170)):
        assert movie.dtype == np.int16 and movie.factor == 0.5
        assert np.array_equal(np.stack([movie.frame(i) for i in range(movie.n)]), np.round((some[:, ::-1].astype(float) - dark) / 2))  # MESc has its first line at the bottom
    assert movies[0].fps == pytest.approx(31.25) and movies[0].info["pyris.scan.um_per_px"] == "0.5 0.25" and layout_of(movies[0]) is None
    assert any("after image 4: later images were taken up to 0.32 s later" in note for note in movies[0].notes)
    stack, = formats.movies_of(tmp_path / "a.mesc", 1)
    _same(stack, films[0, :6, ::-1])
    layout = layout_of(stack)
    assert (len(layout.z_um), layout.step_um, layout.stacks) == (6, 2.0, 1) and layout.z_um[-1] == -10 and stack.fps is None


def test_femtonics_upside_down(tmp_path):
    """As in files of MESc 1.0 and 3.3."""
    films = np.random.default_rng(2).integers(0, 65536, (1, 5, 12, 16), np.uint16)
    films[0, 0, 0, :2] = 0, 65535
    with h5py.File(tmp_path / "a.mesc", "w") as f:
        g = _mesc_unit(f, "MSession_0/MUnit_0", films, 0, 32.0)
        g.attrs.update({"Channel_0_Conversion_ConversionLinearOffset": 65535.0, "Channel_0_Conversion_ConversionLinearScale": -1.0})
    movie, = formats.movies_of(tmp_path / "a.mesc")
    _same(movie, 65535 - films[0, :, ::-1])
    assert movie.dtype == np.uint16 and not movie.notes


def _new_mesc(f, number: int, method: int, images, **more):
    """As MESc 4.5 and later write it: text in JSON, no roles of the axes."""
    g = f.create_group(f"MSession_0/MUnit_{number}")
    g.attrs.update({"MethodType": method, "ImageRole": 0, "TStepInMs": 0.5, "MeasurementDatePosix": 1_700_000_000 + 10 * number, "MeasurementDateNanoSecs": 500_000_000, **more})
    if images is not None:
        g.create_dataset("Channel_0", data=images)
        g.attrs["Channel_0_Name"] = "UG"
    return g


def _curve(unit, number: int, name: str, y, **more):
    g = unit.create_group(f"Curve_{number}")
    g["CurveDataYRawData"] = y
    g.attrs.update({"Name": name, "CurveDataXType": 1, "CurveDataXRawX0": 0.0, "CurveDataXRawDelta": 1.0, "CurveDataXConversionUnitName": "ms",
                    "CurveDataYConversionUnitName": "V", "CurveDataYConversionConversionLinearScale": 0.5, "CurveDataYConversionConversionLinearOffset": 1.0, **more})
    return g


VIEW = json.dumps({"viewports": [{"width": 8.0, "height": 3.0, "geomTransTransl": [0, 0, 0], "geomTransRot": [0, 0, 0, 1]}]})


def test_femtonics_every_kind_of_scan(tmp_path):
    pattern = json.dumps({"scanPatterns": {"patterns": [{}, {"pixelSizeX": 3, "pixelSizeY": 2}]}})
    lines, tiles, films, volume = _images(40, 24), _images(5, 8, 24), _images(6, 12, 16), _images(7, 3, 12, 16)
    with h5py.File(tmp_path / "a.mesc", "w") as f:
        _new_mesc(f, 0, 1, films[:1], ImageRole=1, ReferenceViewportJSON=VIEW)
        _new_mesc(f, 1, 6, lines[None], MultiROIProtocolJSON=json.dumps({"scanPatterns": {"patterns": [{"pixelSize": 0.7}]}}), T0InMs=2.0)
        _new_mesc(f, 2, 8, tiles, MultiROIProtocolJSON=pattern)
        _new_mesc(f, 3, 1, films, ReferenceViewportJSON=VIEW, YAxisInvertedDisplay=1, XAxisInvertedDisplay=1)
        _new_mesc(f, 4, 2, films, ReferenceViewportJSON=VIEW, MinZ=-10.0, MaxZ=0.0, ScanningDirection="topToBottom", Empty=h5py.Empty("f"))
        _new_mesc(f, 5, 3, volume, ReferenceViewportJSON=VIEW, MinZ=0.0, MaxZ=8.0, Comment="four axes")
        _new_mesc(f, 6, 3, volume.reshape(-1, 12, 16), Slices=3, MinZ=0.0, MaxZ=8.0, Comment="three axes")
        _new_mesc(f, 7, 12, volume.reshape(-1, 12, 16), LogicalDimSizes=[16, 12, 3, 7])
        _new_mesc(f, 8, 11, volume.reshape(-1, 12, 16))
        _new_mesc(f, 9, 5, lines[:, :3])
        _new_mesc(f, 10, 1, np.zeros((2, 2, 2, 12, 16), np.uint16))
    of = {name: k for k, name in enumerate(formats.movies_of(tmp_path / "a.mesc")[0].layer_names)}
    assert list(of) == ["MUnit_1 lines", "MUnit_2 chessboard", "MUnit_3", "MUnit_4", *(f"MUnit_5 volume four axes, depth {d} of 3" for d in (1, 2, 3)),
                        *(f"MUnit_6 volume three axes, depth {d} of 3" for d in (1, 2, 3)), *(f"MUnit_7 snake, depth {d} of 3" for d in (1, 2, 3)), "MUnit_8 cubes",
                        "MUnit_9 points", "MUnit_0 reference"]

    def movie(name):
        return formats.movies_of(tmp_path / "a.mesc", of[name])[0]
    line = movie("MUnit_1 lines")
    _same(line, np.repeat(lines[:, None], 16, 1))
    assert line.fps == pytest.approx(2000) and line.first_s == pytest.approx(10.502) and line.info["pyris.scan.um_per_px"] == "0.7 0.7"
    assert "16 pixels high" in line.notes[0] and "MUnit_10" in line.notes[-1]
    board = movie("MUnit_2 chessboard")
    _same(board, tiles)
    assert board.info["pyris.scan.um_per_px"] == "3 2"
    _same(movie("MUnit_3"), films[:, :, ::-1])
    assert movie("MUnit_3").info["pyris.scan.um_per_px"] == "0.5 0.25" and movie("MUnit_3").fps == pytest.approx(2000)
    stack = movie("MUnit_4")
    _same(stack, films[:, ::-1])
    assert layout_of(stack).z_um[-1] == pytest.approx(10) and stack.fps is None
    for kind in ("MUnit_5 volume four axes", "MUnit_6 volume three axes"):
        for d in range(3):
            _same(movie(f"{kind}, depth {d + 1} of 3"), volume[:, d, ::-1])
    _same(movie("MUnit_7 snake, depth 2 of 3"), volume[:, 1])
    assert movie("MUnit_8 cubes").n == 21 and "how many depths" in movie("MUnit_8 cubes").notes[0]
    _same(movie("MUnit_9 points"), np.repeat(lines[:, None, :3], 16, 1))
    _same(movie("MUnit_0 reference"), films[:1, ::-1])


def test_femtonics_signals(tmp_path):
    with h5py.File(tmp_path / "a.mesc", "w") as f:
        _curve(_new_mesc(f, 0, 1, _images(4, 12, 16)), 0, "Analog 1", np.arange(20, dtype=np.int16))
        g = _new_mesc(f, 1, 1, _images(4, 12, 16))
        _curve(g, 0, "UG", np.arange(5), Comment="INPUT;TIMESTAMP")
        _curve(g, 1, "Analog 1", np.arange(1000, dtype=np.float32))
        held = _curve(g, 2, "Trigger", np.array([0, 4, 0], np.uint8), CurveDataYType=2)
        held["CurveDataYIdxNextSample"] = np.array([5000, 5001, 9000])
        given = _curve(g, 3, "Velocity", np.array([2.0, 4.0]), CurveDataXType=0)
        given["CurveDataXRawData"] = np.array([10.0, 30.0])
        _curve(g, 4, "Spectrum", np.arange(5), CurveDataXConversionUnitName="nm")
    movie, = formats.movies_of(tmp_path / "a.mesc", 1)
    found = everything("a.mesc", [tmp_path], zero=movie.first_s, seconds=1.0)
    assert found.problems == ["MUnit_1 Spectrum cannot be shown: it is not a signal over time"]
    steady, trigger, velocity, before = found.sources
    assert {s.words for s in found.sources} == {"The times are those in the file"}
    assert [s.kind for s in found.sources] == ["MUnit_1 Analog 1", "MUnit_1 Trigger", "MUnit_1 Velocity", "MUnit_0 Analog 1"]
    assert steady.time(100) == pytest.approx(0.1) and np.allclose(steady.data()[2:4] * steady.per_bit, [[2.0], [2.5]]) and steady.channels == [("MUnit_1 Analog 1", "V")]
    assert np.allclose(trigger.data()[:, 0], [1, 1, 3, 1, 1]) and np.allclose([trigger.time(k) for k in range(5)], [0, 4.999, 5, 5.001, 8.999])
    assert np.allclose([velocity.time(0), velocity.time(1)], [0.01, 0.03]) and before.time(0) == pytest.approx(-10)


def test_femtonics_with_signals_only(tmp_path):
    with h5py.File(tmp_path / "a.mesc", "w") as f:
        _curve(_new_mesc(f, 0, 4, None), 0, "Patch", np.arange(20, dtype=np.float32))
    assert formats.movies_of(tmp_path / "a.mesc") == []
    source, = everything("a.mesc", [tmp_path]).sources
    assert source.samples == 20


def _save_mes(path, variables: dict, kind: str):
    """As MATLAB of version 5 writes it, or 7.3: there each field of several entries is a list of references, and texts are numbers."""
    if kind != "7.3":
        from scipy.io import savemat
        return savemat(path, variables, do_compression=kind == "packed")
    with h5py.File(path, "w", userblock_size=512) as f:
        def put(where, name, value):
            if isinstance(value, dict):
                g = where.create_group(name)
                for k, v in value.items():
                    put(g, k, v)
            elif isinstance(value, str):
                where.create_dataset(name, data=np.array([[ord(c)] for c in value], np.uint16)).attrs["MATLAB_class"] = np.bytes_("char")
            else:
                where.create_dataset(name, data=np.atleast_2d(np.asarray(value)).T)
        for name, value in variables.items():
            if not isinstance(value, list):
                put(f, name, value)
                continue
            for key in value[0]:
                for k, entry in enumerate(value):
                    put(f.require_group("#refs#"), f"{name}_{key}_{k}", entry[key])
                f.require_group(name).create_dataset(key, data=np.array([[f[f"#refs#/{name}_{key}_{k}"].ref] for k in range(len(value))], h5py.ref_dtype), dtype=h5py.ref_dtype)
    with open(path, "r+b") as f:
        f.write(b"MATLAB 7.3 MAT-file, Platform: PCWIN64".ljust(126) + b"\x00\x02")


@pytest.mark.parametrize("kind", ("plain", "packed", "7.3"))
def test_femtonics_mes(tmp_path, kind):
    """The format before .mesc: a z series with two channels, a time series folded into one image, a line scan, and one that is not whole."""
    stack, films, lines = _images(2, 5, 12, 16), _images(6, 12, 16), _images(40, 24)
    um = {"WidthStep": 0.5, "WidthUnit": "um", "HeightStep": 0.25, "HeightUnit": "um", "HeightDirection": "normal", "Comment": ""}
    out = {}

    def entry(name, image, **more):
        out[name] = image.T  # pixels of a line first
        return {"Type": "XY", "Context": "Zstack", "Channel": "UG", "IMAGE": name, "Zlevel": 0.0, **um, **more}
    out["DF0002"] = [entry(f"IF0002_{2 * z + c + 1:04}", stack[c, z], Channel=("UG", "UR")[c], Zlevel=-100.0 + 2 * z) for z in range(5) for c in range(2)]
    before = np.full((3, 16), 9, np.uint16)
    folded = {"firstFramePos": 4.0, "numFrameLines": 12.0, "numFrames": 6.0, "frameTimeLength": 40.0}
    out["DF0010"] = [entry("IF0010_0001", np.concatenate([before, films.reshape(-1, 16), before]), Type="FF", Context="Measure", FoldedFrameInfo=folded, HeightUnit="ms")]
    out["DF0011"] = [entry("IF0011_0001", lines, Type="Line2", Context="Measure", HeightStep=2.0, HeightUnit="ms")]
    out["DF0012"] = [entry("IF0012_0001", films[0], Context="Photo", HeightDirection="reverse")]
    out["DF0013"] = [entry("IF0013_0001", films[0], Type="FF", FoldedFrameInfo={**folded, "numFrames": 0.0})]
    path = tmp_path / "a.mes"
    _save_mes(path, out, kind)
    green, red = formats.movies_of(path)
    assert green.layer_names == ["DF0002 Zstack", "DF0010 Measure", "DF0011 Measure lines", "DF0012 Photo"] and (green.suffix, red.suffix) == ("UG", "UR")
    for movie, images in ((green, stack[0]), (red, stack[1])):
        _same(movie, images[:, ::-1])
    assert layout_of(green).z_um[-1] == pytest.approx(-8) and green.info["pyris.scan.um_per_px"] == "0.5 0.25" and "DF0013" in green.notes[-1]
    film, = formats.movies_of(path, 1)
    _same(film, films[:, ::-1])
    assert film.fps == pytest.approx(25) and film.layout is None
    line, = formats.movies_of(path, 2)
    _same(line, np.repeat(lines[:, None], 16, 1))
    assert line.fps == pytest.approx(500) and "16 pixels high" in line.notes[0]
    _same(formats.movies_of(path, 3)[0], films[:1])


def test_a_mes_file_that_is_cut_off_or_none(tmp_path):
    path = tmp_path / "a.mes"
    entry = {"Type": "XY", "Context": "Photo", "Channel": "UG", "Zlevel": 0.0}
    _save_mes(path, {"DF0001": [{**entry, "IMAGE": "IF0001_0001"}], "IF0001_0001": _images(12, 16).T, "DF0002": [{**entry, "IMAGE": "IF0002_0001"}], "IF0002_0001": _images(12, 16).T}, "plain")
    path.write_bytes(path.read_bytes()[:-50])
    assert formats.movies_of(path)[0].layer_names == ["DF0001 Photo"]
    path.write_bytes(b"something else" * 20)
    with pytest.raises(ValueError, match="not a file of MES"):
        formats.movies_of(path)


def test_other_hdf5_is_not_femtonics(tmp_path):
    with h5py.File(tmp_path / "a.mesc", "w") as f:
        f["x"] = 1
    with pytest.raises(ValueError, match="is not a file of MESc"):
        formats.movies_of(tmp_path / "a.mesc")


def test_imaris(tmp_path):
    images = _images(2, 3, 6, 12, 16)  # time, channel, depth
    with h5py.File(tmp_path / "a.ims", "w") as f:
        _letters(f.create_group("DataSetInfo/Image").attrs, X=16, Y=12, Z=6, Unit="um", ExtMin0=0, ExtMin1=0, ExtMin2=0, ExtMax0=8, ExtMax1=6, ExtMax2=9)
        for c in range(3):
            _letters(f.create_group(f"DataSetInfo/Channel {c}").attrs, Name=f"dye {c}")
        _letters(f.create_group("DataSetInfo/TimeInfo").attrs, TimePoint1="2026-01-01 10:00:00.000", TimePoint2="2026-01-01 10:00:20.000")
        for t, c in np.ndindex(2, 3):
            g = f.create_group(f"DataSet/ResolutionLevel 0/TimePoint {t}/Channel {c}")
            _letters(g.attrs, ImageSizeX=16, ImageSizeY=12, ImageSizeZ=6)
            g["Data"] = np.pad(images[t, c], ((0, 2), (0, 4), (0, 0)))  # whole chunks
    movies = formats.movies_of(tmp_path / "a.ims")
    _same(movies[1], images[:, 1].reshape(-1, 12, 16))
    layout = layout_of(movies[2])
    assert (layout.stacks, layout.step_um, layout.um_per_px) == (2, 1.5, (0.5, 0.5)) and movies[0].fps == pytest.approx(0.05 * 6)


# ---------------------------------------------------------------------- NWB
def _nwb(path, images=None, start=100.0):
    with h5py.File(path, "w") as f:
        f.attrs["nwb_version"] = "2.7.0"
        f["general/subject/subject_id"] = "M7"

        def series(name, kind, data, unit="", rate=None, at=None, conversion=1.0, first=start):
            g = f.create_group(name)
            g.attrs["neurodata_type"] = kind
            g["data"] = data
            g["data"].attrs.update(unit=unit, conversion=conversion)
            if at is None:
                g["starting_time"] = first
                g["starting_time"].attrs["rate"] = rate
            else:
                g["timestamps"] = at
            return g
        if images is not None:
            plane = f.create_group("general/optophysiology/plane")
            plane["grid_spacing"] = [0.5e-6, 1e-6]
            plane["grid_spacing"].attrs["unit"] = "meters"
            light = plane.create_group("green")
            light.attrs["neurodata_type"] = "OpticalChannel"
            light["emission_lambda"] = 525.0
            series("acquisition/movie", "TwoPhotonSeries", np.swapaxes(images, 1, 2), rate=10.0)["imaging_plane"] = plane
        series("stimulus/presentation/screen", "ImageSeries", np.zeros((3, 4, 5), np.uint8), rate=1.0)
        series("processing/ophys/rois", "RoiResponseSeries", np.arange(60.0).reshape(20, 3), rate=10.0)
        series("processing/behavior/running", "TimeSeries", np.arange(200, dtype=np.int16), "cm/s", rate=100.0, conversion=0.1)
        series("processing/behavior/licks", "TimeSeries", np.ones(4), at=start + np.array([0.1, 0.2, 0.9, 1.7]))
        f["intervals/trials/start_time"], f["intervals/trials/stop_time"] = start + np.array([0.5, 1.0]), start + np.array([0.6, 1.1])


def test_nwb(tmp_path):
    images = _images(20, 12, 16)
    _nwb(tmp_path / "a.nwb", images)
    rec = Recording.from_file(tmp_path / "a.nwb")
    movie, = rec.movies
    _same(movie, images)  # NWB has them as [time, x, y]
    assert rec.mouse == "M7" and rec.fps == 10 and movie.suffix == "green 525 nm" and movie.info["pyris.scan.um_per_px"] == "0.5 1"
    found = everything(rec.base, [tmp_path], seconds=2.0, zero=movie.first_s)
    assert not found.problems and [s.kind for s in found.sources] == ["rois", "licks", "running"]
    rois, licks, running = found.sources
    assert rois.count == 3 and rois.time(0) == 0 and rois.span[1] == 2 and np.array_equal(rois.data()[5:7], [[15, 16, 17], [18, 19, 20]])
    assert running.dtype == np.int16 and running.per_bit[0] == 0.1 and running.channels == [("running", "cm/s")] and running.sample(1.0) == 100
    assert licks.time(0) == pytest.approx(0.1) and licks.sample(0.8) == 2
    trials, = found.events
    assert trials.name == "trials" and np.allclose(trials.on, [0.5, 1.0]) and np.allclose(trials.off, [0.6, 1.1])
    assert files_of("a.nwb", [tmp_path]) == [tmp_path / "a.nwb"]
    assert what_is("a.nwb") == "Everything of the session, NWB" and what_is("a.czi") == "Images, Zeiss CZI"
    assert what_is("S1-T1.tif", ["S1-T1_config.h5"]) == "Images of the fibers" and what_is("a.tif", ["a.tif"]) == "Images, TIFF"


def test_nwb_without_images(tmp_path):
    _nwb(tmp_path / "b.nwb")

    def look(rec):
        return everything(rec.base, [rec.folder])
    rec = Recording.from_file(tmp_path / "b.nwb", look=look)
    assert not rec.movies and rec.time(rec.n) == pytest.approx(102) and rec.mouse == "M7" and len(rec.found.sources) == 3


def test_nwb_that_does_not_say_enough(tmp_path):
    _nwb(tmp_path / "c.nwb")
    with h5py.File(tmp_path / "c.nwb", "a") as f:
        f["processing/behavior/running/starting_time"].attrs["rate"] = 0.0
    sources, problems = nwb.signals_of(tmp_path / "c.nwb")
    assert len(sources) == 2 and problems == ["running cannot be shown: it does not say when its samples were taken"]


# ---------------------------------------------------------------------- in the data viewer
@pytest.mark.parametrize("compression", [None, "zlib"])
def test_traces_and_dff(tmp_path, compression):
    images = np.random.default_rng(1).integers(100, 200, (60, 40, 50), np.uint16)
    tifffile.imwrite(tmp_path / "a.tif", images, compression=compression, photometric="minisblack")
    player = Player()
    try:
        player.open(tmp_path / "a.tif")
        _wait(lambda: player.recording is not None)
        assert not player.take_errors()
        region = Region("R1", "rect", 20, 15, width=10, height=8)
        player.set_regions([region])
        _wait(lambda: (t := player.trace(0, region)) is not None and t.done.all())
        assert np.allclose(player.trace(0, region).values, images[:, 11:19, 15:25].mean((1, 2)))
        player.show_dff(True)
        _wait(lambda: player.median_progress() is None and not player.take_errors())
        assert np.allclose(player._medians[0], np.median(images, 0))
    finally:
        player.shutdown()


def test_a_damaged_file_is_said(tmp_path):
    for ending in formats.KINDS:
        (tmp_path / f"bad{ending}").write_bytes(b"not at all what it should be" * 9)
        with pytest.raises((OSError, ValueError)):
            Recording.from_file(tmp_path / f"bad{ending}")


def test_listed_in_any_folder_and_not_on_a_setup(tmp_path):
    (tmp_path / "day 1").mkdir()
    _czi(tmp_path / "day 1" / "S1-T350001_ch525.czi", _images(1, 2, 1, 12, 16))
    tifffile.imwrite(tmp_path / "day 1" / "movie.tif", _images(5, 12, 16), photometric="minisblack")
    tifffile.imwrite(tmp_path / "day 1" / "figure.tif", _images(1, 12, 16)[0])
    _nwb(tmp_path / "session.nwb")
    listing = Listing()
    listing.look(tmp_path)
    _wait(lambda: not listing.looking())
    entries = listing.take()
    assert sorted(e["base"] for e in entries) == ["S1-T350001_ch525.czi", "movie.tif", "session.nwb"] and not listing.problem
    assert {e["base"]: e["where"] for e in entries}["movie.tif"] == "day 1"
    assert [e["base"] for e in find_recordings(tmp_path / "day 1", signals=True) if ".czi" in e["base"]] == []


def test_the_program_starts_without_them():
    """The packages are loaded with the first file that needs them, and nd2 is used without the large ones that it asks for."""
    code = ("import sys, pyris.engine.playback, pyris.engine.viewer, pyris.engine.recorded\n"
            "names = 'czifile nd2 liffile oiffile ptufile sdtfile tifffile imagecodecs h5py'.split()\n"
            "assert not (there := [n for n in names if n in sys.modules]), there\n"
            "import pyris.engine.formats.nikon, pyris.engine.formats.bruker, pyris.engine.formats.zeiss, pyris.engine.formats.leica, pyris.engine.formats.olympus\n"
            "assert not (there := [n for n in ('dask', 'ome_types', 'pydantic', 'PIL', 'matplotlib') if n in sys.modules]), there\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr


def test_a_file_is_opened_once_and_closed(tmp_path):
    tifffile.imwrite(tmp_path / "a.tif", _images(5, 2, 12, 16), imagej=True, metadata={"axes": "TCYX"})
    movies = formats.movies_of(tmp_path / "a.tif")
    assert movies[0].file is movies[1].file
    del movies
    time.sleep(0.05)
    (tmp_path / "a.tif").unlink()  # Windows would refuse it if it was still open
