"""What files and other computers say is only data: engine/foreign.py, and where it is used."""

import socket
import struct
import threading
import time
from types import SimpleNamespace

import h5py
import numpy as np
import pytest
import tifffile
from PySide6 import QtWidgets
from test_formats import _bruker

from pyris.engine import combine, formats, nwbmovie
from pyris.engine.compression import h5_to_wid
from pyris.engine.foreign import beside, is_inside, is_name, words
from pyris.engine.formats import nwb
from pyris.engine.formats.other import names_of
from pyris.engine.playback import Recording
from pyris.engine.recorded import everything
from pyris.engine.triggers import link
from pyris.engine.triggers.live import Hub
from pyris.gui import theme

ELSEWHERE = ["../a.tif", "..\\a.tif", "C:\\a.tif", "C:a.tif", "\\\\server\\share\\a.tif", "//server/share/a.tif", "/etc/a.tif", "a.tif:hidden", "sub/../../a.tif", "sub\\..\\..\\a.tif"]
NO_FILE = ["", ".", "..", "sub/", "nul", "COM1.txt", "a\0b", None, 3]
PICTURE = "Ch<img src='file://server/share/a.png'>"


def test_names_of_files(tmp_path):
    for name in ("a.tif", "S1-T350012_aux.h5", "aux_1.csv", ".hidden", "a..b", "Größe 1 (2).tif"):
        assert is_name(name) and is_inside(name)
    for name in ("sub/a.tif", "sub\\a.tif", "./a.tif"):
        assert is_inside(name) and not is_name(name)
    for name in ELSEWHERE + NO_FILE:
        assert not is_inside(name) and not is_name(name)
        with pytest.raises(ValueError, match="not in its folder"):
            beside(tmp_path / "a.xml", name)
    assert beside(tmp_path / "a.xml", "sub\\a.tif") == tmp_path / "sub" / "a.tif" and beside(tmp_path / "a.xml", "./a.tif") == tmp_path / "a.tif"


def test_words():
    assert words("dF < 5 % & x > 3") == "dF < 5 % & x > 3" and words(None) == "None"
    assert "<" not in words(PICTURE) and "<" not in words("< IMG src=x>") + words("</b>") + words("<!-- -->")


# ------------------------------------------------------------------ files
def test_bruker_reads_only_what_is_beside_it(tmp_path):
    folder = tmp_path / "recording"
    folder.mkdir()
    _bruker(folder, kind="TSeries Timed Element", volts=True)
    names = [f"TSeries-1_Cycle00001_{end}" for end in ("Ch2_000002.ome.tif", "VoltageRecording_001.csv")]
    text = (folder / "TSeries-1.xml").read_text()
    for name in names:
        (folder / name).rename(tmp_path / name)
        text = text.replace(f'"{name}"', f'"../{name}"')
    (folder / "TSeries-1.xml").write_text(text.replace('channelName="Red"', 'channelName="Red&lt;img src=x&gt;"'))
    rec = Recording.from_file(folder / "TSeries-1.xml")
    assert rec.movies[0].suffix == "Red‹img src=x>" and rec.movies[1].frame(0).any()
    with pytest.raises(ValueError, match="not in its folder"):
        rec.movies[1].frame(1)
    found = everything(rec.base, [folder], seconds=1.2)
    assert len(found.sources) == 1 and "not in its folder" in found.problems[0]


@pytest.mark.parametrize("far", [False, True])
def test_ome_tiff_reads_only_what_is_beside_it(tmp_path, monkeypatch, far):
    folder = tmp_path / "recording"
    folder.mkdir()
    images = np.arange(2 * 12 * 16, dtype=np.uint16).reshape(2, 12, 16)
    second = tmp_path / "b.ome.tif" if far else folder / "b.ome.tif"
    ids = ["urn:uuid:00000000-0000-0000-0000-00000000000" + k for k in "12"]
    where = "..&#47;b.ome.tif" if far else "b.ome.tif"
    planes = "".join(f'<TiffData IFD="0" FirstT="{t}" PlaneCount="1"><UUID FileName="{name}">{ids[t]}</UUID></TiffData>' for t, name in enumerate(("a.ome.tif", where)))
    for t, file in enumerate((folder / "a.ome.tif", second)):
        about = (f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" UUID="{ids[t]}"><Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" '
                 f'Type="uint16" SizeX="16" SizeY="12" SizeC="1" SizeZ="1" SizeT="2"><Channel ID="Channel:0:0" SamplesPerPixel="1"/>{planes}</Pixels></Image></OME>')
        tifffile.imwrite(file, images[t], description=about, metadata=None)
    opened, real = [], tifffile.TiffFile.__init__
    monkeypatch.setattr(tifffile.TiffFile, "__init__", lambda tif, file, *a, **k: opened.append(str(file)) or real(tif, file, *a, **k))
    f = formats.open_file(folder / "a.ome.tif")
    assert f.parts[0].times == (1 if far else 2) and np.array_equal(f.image(f.parts[0], 0, 0, 0, 0, 12), images[0])
    assert any("b.ome.tif" in path for path in opened) == (not far)


def test_brainvision_reads_only_what_is_beside_it(tmp_path):
    pytest.importorskip("mne")
    from pyris.engine.human.eeg import check
    head = ("Brain Vision Data Exchange Header File Version 1.0\n[Common Infos]\nDataFile={}\nDataFormat=BINARY\nDataOrientation=MULTIPLEXED\n"
            "NumberOfChannels=1\nSamplingInterval=1000\n[Binary Infos]\nBinaryFormat=INT_16\n[Channel Infos]\nCh1=Cz,,0.1,µV\n")
    folder = tmp_path / "recording"
    folder.mkdir()
    for place in (tmp_path, folder):
        np.arange(500, dtype="<i2").tofile(place / "a.eeg")
    (folder / "good.vhdr").write_text(head.format("a.eeg"), encoding="utf-8")
    check(folder / "good.vhdr")
    for name in ("../a.eeg", str(tmp_path / "a.eeg"), "\\\\server\\share\\a.eeg"):
        (folder / "far.vhdr").write_text(head.format(name), encoding="utf-8")
        with pytest.raises(ValueError, match="not in its folder"):
            check(folder / "far.vhdr")
    (folder / "far.vhdr").write_text(head.format("a.eeg").replace("DataFile=", " datafile : ../"), encoding="utf-8")  # it can be written so too
    with pytest.raises(ValueError, match="not in its folder"):
        check(folder / "far.vhdr")


def test_a_tiff_whose_images_go_round_in_a_circle(tmp_path):
    file = tmp_path / "a.tif"
    tifffile.imwrite(file, np.zeros((3, 12, 16), np.uint16), metadata=None, photometric="minisblack")
    data = bytearray(file.read_bytes())
    with tifffile.TiffFile(file) as tif:
        first, last = tif.pages[0].offset, tif.pages[2].offset
        entries = len(tif.pages[2].tags)
    struct.pack_into("<I", data, last + 2 + 12 * entries, first)
    file.write_bytes(data)
    with pytest.raises(ValueError, match="does not end"):
        formats.open_file(file)


def test_too_many_channels(tmp_path):
    with pytest.raises(ValueError, match="channels"):
        names_of([], 1, 60_000)
    assert len(names_of([], 1000)) == 1000


def test_hdf5_reads_only_what_is_beside_it(tmp_path):
    folder = tmp_path / "recording"
    folder.mkdir()
    images = np.arange(6 * 8 * 9, dtype=np.uint16).reshape(6, 8, 9)
    for place in (tmp_path, folder):
        with h5py.File(place / "other.h5", "w") as f:
            f["images"] = images
        images.tofile(place / "other.raw")

    def write(way, name):
        file = folder / f"{way}{len(name)}.nwb"
        with h5py.File(file, "w") as f:
            f.attrs["nwb_version"] = "2.7.0"
            g = f.create_group("acquisition/images")
            g["starting_time"] = 0.0
            g["starting_time"].attrs["rate"] = 5.0
            if way == "link":
                g["data"] = h5py.ExternalLink(name + ".h5", "images")
            elif way == "virtual":
                layout = h5py.VirtualLayout(images.shape, images.dtype)
                layout[:] = h5py.VirtualSource(name + ".h5", "images", images.shape)
                g.create_virtual_dataset("data", layout)
            else:
                g.create_dataset("data", images.shape, images.dtype, external=[(name + ".raw", 0, h5py.h5f.UNLIMITED)])
        return file
    for way in ("link", "virtual", "raw"):
        file = write(way, "other")
        if way != "raw":  # HDF5 looks for these beside the program, not beside the file
            f = formats.open_file(file)
            assert np.array_equal(f.image(f.parts[0], 0, 2, 0, 0, 9).T, images[2])
        for name in ("../other", str(tmp_path / "other"), "\\\\server\\share\\other"):
            file = write(way, name)
            with pytest.raises(ValueError, match="not in its folder"):
                formats.open_file(file)
            with pytest.raises(ValueError, match="not in its folder"):
                nwb.signals_of(file)


def test_also_in_a_file_that_is_called_like_one_of_pyris(tmp_path):
    for name in ("S1-T350012_ch525.nwb", "sub-T350012_ch525.nwb"):
        with h5py.File(tmp_path / name, "w") as f:
            f["general"] = h5py.ExternalLink("../other.h5", "general")
            f["acquisition"] = h5py.ExternalLink("../other.h5", "acquisition")
        with pytest.raises(ValueError, match="not in its folder"):
            Recording.from_file(tmp_path / name)
        assert nwbmovie.settings_of(tmp_path / name) == ({}, False)
        with pytest.raises(combine.CombineError, match="not in its folder"):
            combine.how_many(tmp_path / name)


@pytest.mark.parametrize("name", ["..\\..\\a.txt", "C:\\a.txt", "nul"])
def test_restore_writes_only_into_its_folder(tmp_path, name):
    file, out = tmp_path / "S1-T350012.h5", tmp_path / "out"
    with h5py.File(file, "w") as f:
        f.create_group(f"{combine.OURS}/originals")[name] = np.zeros(4, np.uint8)
    with pytest.raises(combine.CombineError, match="no name of a file"):
        combine.restore(file, out, say=lambda text: None)
    assert not list(out.iterdir()) and sorted(p.name for p in tmp_path.iterdir()) == ["S1-T350012.h5", "out"]


def test_notes_name_only_files(tmp_path):
    noted = [{"setup": "x", "kind": "camera", "files": [{"name": "../secret.avi", "folder": str(tmp_path / "raw")}]}]
    (tmp_path / "raw").mkdir()
    (tmp_path / "secret.avi").write_bytes(b"x")
    with pytest.raises(combine.CombineError, match="no name of a file"):
        combine.collect("S1-T350012", [tmp_path / "raw"], noted, tmp_path, say=lambda text: None)


def test_a_compressed_movie_does_not_choose_any_ending(tmp_path):
    for ending in ("bat", "x.exe", "raw"):
        with h5py.File(tmp_path / "a.h5", "w") as f:
            f["frames"] = np.zeros((1, 2, 2), np.uint16)
            f.attrs["Raw_ending"] = ending
        if ending == "raw":
            assert h5_to_wid(tmp_path / "a.h5").name == "a.raw"
        else:
            with pytest.raises(ValueError, match="ending"):
                h5_to_wid(tmp_path / "a.h5")


# ------------------------------------------------------------------ what is shown
def test_no_label_opens_a_file():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    short = theme.ShortText()
    short.resize(900, 60)
    for text in (PICTURE, "<b>a</b><img src='x'>", "<p style='background-image: url(x)'>a</p>", "<table background='x'><tr><td>a</td></tr></table>"):
        short.setText(text)
        assert not short._rich and short.text() == text
    short.setText("<b>Background</b> of the url")
    assert short._rich
    app.processEvents()


# ------------------------------------------------------------------ other computers
def until(true, seconds=20.0):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end
        time.sleep(0.01)


@pytest.fixture
def giver():
    said = []
    g = link.Giver(0, lambda words, level="INFO": said.append(level), hub=Hub())
    g.said = said
    yield g
    g.close()


def test_only_so_many_connections(giver, monkeypatch):
    socks = [socket.create_connection(("127.0.0.1", giver.port)) for _ in range(link.MOST_CLIENTS + 20)]
    until(lambda: "WARN" in giver.said)
    until(lambda: len(giver._clients) == link.MOST_CLIENTS)
    assert giver.said == ["INFO", "WARN"]  # not a line for each
    monkeypatch.setattr(link, "GONE_S", 0.0)  # none of them has ever asked for anything: a new one gets their place
    begun = threading.Event()
    giver.begin([{"name": "Running"}], 1000.0)
    taker = link.Taker("127.0.0.1", giver.port, begun.set, lambda *block: None, hub=Hub())
    assert begun.wait(20)
    taker.close()
    for s in socks:
        s.close()


def test_a_connection_can_only_ask(giver):
    s = socket.create_connection(("127.0.0.1", giver.port))
    until(lambda: giver._clients)
    s.sendall(struct.pack(">II", 20, link.MOST_RAW) + b'{"ping": 1}         ')
    until(lambda: giver._clients[0].over)  # nothing of it is waited for, or kept
    s.close()


def test_what_another_computer_says_stays_small(monkeypatch):
    monkeypatch.setattr(link, "MOST_KEPT", 10_000)
    told = iter([({"names": [PICTURE] * 100, "about": [{"description": PICTURE}] * 100, "rate": 1e7}, b"")])
    t = link.Taker("x", 1, lambda: t._over.set(), lambda *block: None, hub=Hub(), start=False)
    monkeypatch.setattr(link, "_receive", lambda sock: next(told))
    t._take(SimpleNamespace())
    assert t._ring.shape == (100, 100) and "<" not in t.channels[0]["name"] + t.channels[0]["description"]


def _set(file, values: str, samples: int = 500):
    from scipy.io import savemat
    file.parent.mkdir(exist_ok=True)
    places = np.array([(n, 0.0, 0.0, 0.0) for n in ("Cz", "Pz")], [("labels", object), ("X", float), ("Y", float), ("Z", float)])
    savemat(file, {"EEG": {"nbchan": 2, "pnts": samples, "trials": 1, "srate": 250.0, "data": values, "chanlocs": places, "event": np.zeros((0, 0))}})


@pytest.mark.parametrize("name", ["../{}", "{far}", "\\\\server\\share\\{}", "C:\\{}"])
def test_eeglab_reads_only_what_is_beside_it(tmp_path, name):
    pytest.importorskip("mne", reason="uv sync --extra human-fmri-eeg")
    from pyris.engine.human.eeg import Eeg
    far = tmp_path / "a.fdt"
    np.full((500, 2), 7, "<f4").tofile(far)
    file = tmp_path / "in" / "x.set"
    _set(file, name.format("a.fdt", far=far))
    with pytest.raises(ValueError):
        Eeg(file)
    np.full((500, 2), 3, "<f4").tofile(file.with_name("a.fdt"))  # the folder in it is often the one where it was saved: the file beside it counts
    assert np.allclose(Eeg(file)._values, 3)


def test_the_parts_of_a_fif_are_beside_it_and_not_in_a_circle(tmp_path):
    mne = pytest.importorskip("mne", reason="uv sync --extra human-fmri-eeg")

    from pyris.engine.human.eeg import Eeg
    raw = mne.io.RawArray(np.random.default_rng(1).normal(0, 1e-5, (2, 400_000)), mne.create_info(["Cz", "Pz"], 250.0, "eeg"), verbose="ERROR")
    first, second = tmp_path / "in" / "abcde_raw.fif", tmp_path / "in" / "abcde_raw-1.fif"
    first.parent.mkdir()
    raw.save(first, split_size="2MB", verbose="ERROR")
    assert second.exists() and Eeg(first).samples == 400_000
    good = first.read_bytes()
    assert good.count(second.name.encode()) == 1
    (tmp_path / "cde_raw-.fif").write_bytes(second.read_bytes())
    first.write_bytes(good.replace(second.name.encode(), b"../cde_raw-.fif"))
    with pytest.raises(ValueError, match="not in its folder"):
        Eeg(first)
    itself = first.with_name("abcde_raw-0.fif")
    itself.write_bytes(good.replace(second.name.encode(), itself.name.encode()))
    with pytest.raises(ValueError, match="circle"):
        Eeg(itself)


def test_a_new_matlab_file_of_eeglab(tmp_path):
    pytest.importorskip("mne", reason="uv sync --extra human-fmri-eeg")
    from pyris.engine.human.eeg import check
    with h5py.File(tmp_path / "x.set", "w") as f:
        f["EEG"] = h5py.ExternalLink("../far.h5", "/EEG")
    with pytest.raises(ValueError, match="not in its folder"):
        check(tmp_path / "x.set")
