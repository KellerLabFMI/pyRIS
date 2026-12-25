"""All files of one recording in one .h5 file, and out of it again: engine/combine.py. The recordings of all engines go through it too, see test_recorded.comes_back."""

import datetime
import json
import os

import h5py
import hdf5plugin  # noqa: F401
import numpy as np
import pytest
from pynwb import NWBHDF5IO
from test_ephys_traces import ephys

from pyris.engine import combine, notes
from pyris.engine.auxrec.lvdfile import LvdWriter
from pyris.engine.combine import CombineError
from pyris.engine.compression import compress_wid
from pyris.engine.playback import find_recordings
from pyris.engine.twophoton.binfile import BinWriter
from pyris.engine.widfile import WidWriter, write_wii

BASE = "S1-T350012"
SECONDS, FPS = 10.0, 5.0


def quiet(text):
    pass


def widefield(folder, base=BASE):
    rng = np.random.default_rng(1)
    movies = {}
    for channel in ("ch525", "ch610"):
        movies[channel] = rng.poisson(800, (round(SECONDS * FPS), 40, 50)).astype(np.uint16)
        w = WidWriter(folder / f"{base}_{channel}.wid")
        for frame in movies[channel]:
            w.write(frame)
        w.close()
        write_wii(folder / f"{base}_{channel}.wii", FPS, 10, [0, 0, 50, 40], (40, 50))
    (folder / f"{base}_acq.json").write_text(json.dumps({"started": "2026-12-25 12:00:00", "session": {"mouse_id": "M7", "experimenter": "somebody"}}))
    (folder / f"{base}_stim.csv").write_text("module,signal,on_s,off_s,shape\nopto,trigger,1.0,1.5,ttl\nopto,trigger,4.0,4.5,ttl\n")
    return movies


def auxiliary(folder, base=BASE, clock=1.0001, rate=1000):
    """Its clock is a ten thousandth too fast. The start trigger is its first channel, the second a sine."""
    before, high = 500, round(SECONDS * rate * clock)
    data = np.zeros((before + high + 300, 2))
    data[before:before + high, 0] = 5
    data[:, 1] = np.sin(np.arange(len(data)) / 100)
    data[7, 1] = np.nan
    w = LvdWriter(folder / f"{base}.lvd", rate, 2, datetime.datetime(2026, 12, 25, 12), 10)
    w.write(data)
    w.close()
    (folder / f"{base}.ach").write_text(f'[main]\nauxrec.channel0 = "Shutter"\nauxrec.channel1 = "Speed"\npyris.samples_before_trigger = "{before}"\n'
                                        f'pyris.samples_trigger_high = "{high}"\n')
    return data


@pytest.fixture
def recording(tmp_path):
    """Of three computers, each with a folder of its own."""
    out = [tmp_path / n for n in ("imaging", "aux_pc", "ephys_pc")]
    for f in out:
        f.mkdir()
    return out, widefield(out[0]), auxiliary(out[1]), ephys(out[2], BASE)


def files_in(*folders):
    return {p.name: p.read_bytes() for f in folders for p in f.iterdir()}


def test_the_files_of_three_computers(recording, tmp_path):
    folders, movies, aux, eeg = recording
    before = files_in(*folders)
    out = tmp_path / "out"
    out.mkdir()
    made = combine.combine(BASE, folders, out, say=quiet)
    assert made == out / f"{BASE}.h5" and [p.name for p in out.iterdir()] == [made.name]
    assert files_in(*folders) == before  # the originals are untouched
    with NWBHDF5IO(str(made), "r") as io:  # any program for NWB reads it
        f = io.read()
        assert f.session_id == "350012" and f.subject.subject_id == "M7" and f.experimenter == ("somebody",)
        assert f.session_start_time.replace(tzinfo=None) == datetime.datetime(2026, 12, 25, 12)
        a = f.acquisition
        assert np.array_equal(a["widefield_ch525"].data[:], movies["ch525"]) and np.array_equal(a["widefield_ch610"].data[:], movies["ch610"])
        assert a["widefield_ch525"].rate == FPS and a["widefield_ch525"].imaging_plane.optical_channel[0].emission_lambda == 525
        assert np.array_equal(a["auxiliary"].data[:], aux, equal_nan=True) and np.array_equal(a["patch"].data[:], eeg)
        # the first and the last sample of the start trigger are at the beginning and the end of the images, whatever its own clock says
        s, first, last = a["auxiliary"], *np.flatnonzero(aux[:, 0] > 2)[[0, -1]]
        assert np.allclose([s.starting_time + first / s.rate, s.starting_time + (last + 1) / s.rate], [0, SECONDS])
        assert np.isclose(s.starting_time, -0.5, atol=1e-3) and s.unit == "volts"
        assert np.isclose(a["patch"].starting_time, -0.5)
        pulses, = f.stimulus.values()
        assert list(pulses.data[:]) == [1, -1, 1, -1] and np.allclose(pulses.timestamps[:], [1, 1.5, 4, 4.5])
    with h5py.File(made) as f:
        ours = f["general/pyris"]
        assert ours.attrs["complete"] and ours["clocks/auxiliary"].attrs["lined_up"] and "its end" in ours["clocks/auxiliary"].attrs["words"]
        assert np.isclose(ours["clocks/auxiliary"].attrs["stretch"], 1 / 1.0001)
        assert [(n.decode(), u.decode(), k) for n, u, k in ours["channels/patch"][()]] == [("Vm", "mV", 0.01), ("Im", "pA", 0.05)]
        assert not json.loads(ours["about"][()])["problems"]
    back = combine.restore(made, tmp_path / "back", say=quiet)
    assert {p.name: p.read_bytes() for p in back} == before
    with pytest.raises(CombineError, match="already"):
        combine.restore(made, tmp_path / "back", say=quiet)


def test_plain_gzip(recording):
    folders, movies, *_ = recording
    made = combine.combine(BASE, folders, codec="gzip", say=quiet)
    assert made.parent == folders[0]
    with h5py.File(made) as f:
        assert f["acquisition/widefield_ch525/data"].compression == "gzip"
    assert all(combine.check(made).values()) and len(combine.check(made)) == len(files_in(*folders)) - 1
    assert [r["channels"].keys() for r in find_recordings(folders[0])] == [movies.keys()]  # the data viewer does not take it for a movie


def test_a_damaged_file_is_noticed(recording, tmp_path, monkeypatch):
    folders, *_ = recording
    made = combine.combine(BASE, folders, say=quiet)
    with h5py.File(made, "r+") as f:
        f["acquisition/auxiliary/data"][100, 0] += 1
    assert [n for n, right in combine.check(made).items() if not right] == [f"{BASE}.lvd"]
    with pytest.raises(CombineError, match="damaged"):
        combine.restore(made, tmp_path / "back", say=quiet)
    assert not (tmp_path / "back" / f"{BASE}.lvd").exists()
    made.unlink()
    whole = combine.take_apart
    monkeypatch.setattr(combine, "take_apart", lambda *a: whole(*a)[:-1])  # a fault of the program, or of the disk
    with pytest.raises(CombineError, match="no file was made"):
        combine.combine(BASE, folders, say=quiet)
    assert not [n for n in files_in(folders[0]) if ".h5" in n]


@pytest.mark.parametrize("cut", [1, 3000])
def test_files_that_were_cut_off(recording, tmp_path, cut):
    """The program ended in the middle of a frame."""
    folders, *_ = recording
    for f, name in ((folders[0], f"{BASE}_ch525.wid"), (folders[1], f"{BASE}.lvd"), (folders[2], f"{BASE}_patch.dat")):
        with open(f / name, "r+b") as file:
            file.truncate(os.path.getsize(f / name) - cut)
    before = files_in(*folders)
    made = combine.combine(BASE, folders, tmp_path, say=quiet)
    assert {p.name: p.read_bytes() for p in combine.restore(made, tmp_path / "back", say=quiet)} == before


def test_files_that_nobody_can_read_are_kept(tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    widefield(a)
    (a / f"{BASE}.lvd").write_bytes(b"no such thing")
    (a / f"{BASE}_ch700.wid").write_bytes(b"")
    (a / f"{BASE}_EEG.dat").write_bytes(b"without its description")
    (a / f"{BASE}_notes.docx").write_bytes(b"something else")
    (a / f"{BASE}_ch1.bin").write_bytes(b"\x00\x00\x05\x00")
    before, said = files_in(a), []
    made = combine.combine(BASE, [a], tmp_path, say=said.append)
    assert {p.name: p.read_bytes() for p in combine.restore(made, tmp_path / "back", say=quiet)} == before
    assert sum("is kept only as it is" in s for s in said) == 4


def test_two_photon_layers(tmp_path):
    frames = np.random.default_rng(0).integers(-50, 3000, (12, 16, 20)).astype(np.int16)
    w = BinWriter(tmp_path / f"{BASE}_ch525.bin", (16, 20))
    for f in frames:
        w.write(f)
    w.close()
    (tmp_path / f"{BASE}_ch525.ini").write_text('piezo.nbrlayers = "4"\npyris.framerate_per_layer_hz = "7.5"\n')
    with NWBHDF5IO(str(combine.combine(BASE, [tmp_path], say=quiet)), "r") as io:
        s = io.read().acquisition["twophoton_ch525"]
        assert np.array_equal(s.data[:], frames) and s.rate == 30 and "4 layers" in s.description


def test_a_movie_that_is_there_only_compressed(recording, tmp_path):
    folders, *_ = recording
    before = files_in(*folders)
    for channel in ("ch525", "ch610"):
        compress_wid(folders[0] / f"{BASE}_{channel}.wid")
    (folders[0] / f"{BASE}_ch525.wid").unlink()
    made = combine.combine(BASE, folders, tmp_path, say=quiet)
    assert {p.name: p.read_bytes() for p in combine.restore(made, tmp_path / "back", say=quiet)} == before


def test_two_files_with_one_name(recording, tmp_path):
    folders, *_ = recording
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / f"{BASE}.lvd").write_bytes((folders[1] / f"{BASE}.lvd").read_bytes())
    made = combine.combine(BASE, [*folders, copy], say=quiet)  # the same: once
    made.unlink()
    with open(copy / f"{BASE}.lvd", "r+b") as f:
        f.seek(5000)
        f.write(b"x")
    with pytest.raises(CombineError, match="two different files"):
        combine.combine(BASE, [*folders, copy], say=quiet)
    assert not made.exists()


def note(kind, setup, folder, names, finished=True, expects=()):
    return {"kind": kind, "setup": setup, "finished": finished, "expects": list(expects),
            "files": [{"name": n, "folder": str(folder), "bytes": (folder / n).stat().st_size, "blake2b": notes.checksum(folder / n)} for n in names]}


def test_what_the_programs_have_noted(recording, tmp_path):
    folders, *_ = recording
    noted = [note("imaging", "rig9-wf", folders[0], [f"{BASE}_ch525.wid"], expects=[{"kind": "auxiliary", "setup": "rig9-aux"}, {"kind": "camera", "setup": "rig9-aux"}]),
             note("auxiliary", "rig9-aux", folders[1], [f"{BASE}.lvd"]), {"kind": "ephys", "setup": "rig9-ephys", "finished": False}]
    said = []
    made = combine.combine(BASE, [folders[0]], tmp_path, noted, say=said.append)  # the .lvd is found where its program has put it
    with h5py.File(made) as f:
        ours = f["general/pyris"]
        missing = json.loads(ours["about"][()])["missing"]
        assert not ours.attrs["complete"] and len(ours["notes"]) == 3 and ours[f"originals/{BASE}.lvd"].attrs["recorded_by"] == "rig9-aux auxiliary"
    assert missing == ["rig9-ephys (ephys) began to record and has not said that its files are complete", "rig9-aux (camera) belongs to this setup, and there is nothing of it"]
    assert [s for s in said if s.startswith("Not in it")] == [f"Not in it: {m}" for m in missing]
    # the rest comes later
    with pytest.raises(CombineError, match="--again"):
        combine.combine(BASE, folders, tmp_path, noted, say=quiet)
    combine.combine(BASE, folders, tmp_path, noted, again=True, say=quiet)
    assert f"{BASE}_patch.dat" in combine.check(made)
    # what is only in the .h5 by now is not thrown away
    (folders[2] / f"{BASE}_patch.dat").unlink()
    was = made.read_bytes()
    with pytest.raises(CombineError, match="S1-T350012_patch.dat"):
        combine.combine(BASE, folders, tmp_path, noted, again=True, say=quiet)
    assert made.read_bytes() == was


def test_a_raw_file_that_has_changed_since(recording, tmp_path):
    folders, *_ = recording
    noted = [note("auxiliary", "rig9-aux", folders[1], [f"{BASE}.lvd", f"{BASE}.ach"])]
    with open(folders[1] / f"{BASE}.ach", "a") as f:
        f.write("more\n")
    said = []
    combine.combine(BASE, folders, tmp_path, noted, say=said.append)  # settings may be corrected by hand
    assert any("changed since then" in s for s in said)
    with open(folders[1] / f"{BASE}.lvd", "ab") as f:
        f.write(b"x")
    with pytest.raises(CombineError, match="changed since then. Nothing was combined"):
        combine.combine(BASE, folders, tmp_path, noted, again=True, say=quiet)


def test_a_video_stays_beside(tmp_path):
    pytest.importorskip("av")
    from test_viewer_camera import camera

    from pyris.engine.behaviour.video import AviWriter
    a, out = tmp_path / "a", tmp_path / "out"
    a.mkdir(), out.mkdir()
    camera(a, BASE, writer=AviWriter)
    made = combine.combine(BASE, [a], out, say=quiet)
    video = out / f"{BASE}_eye.avi"
    assert video.read_bytes() == (a / video.name).read_bytes()
    with NWBHDF5IO(str(made), "r") as io:
        s = io.read().acquisition["camera_eye"]
        assert s.external_file[0] == f"./{video.name}" and len(s.timestamps) == 100
    assert combine.check(made)[video.name]
    video.write_bytes(b"x")
    assert not combine.check(made)[video.name]
    with pytest.raises(CombineError, match="another file"):
        combine.combine(BASE, [a], out, again=True, say=quiet)


def test_the_command(recording, own_notes, tmp_path, capsys):
    folders, *_ = recording
    folder = notes.folder_of(own_notes / "shared", 350012)
    folder.mkdir(parents=True)
    (folder / "rig9-aux_auxiliary_out.json").write_text(json.dumps(note("auxiliary", "rig9-aux", folders[1], [f"{BASE}.lvd"])))
    assert combine.main([str(folders[0] / f"{BASE}_ch525.wid"), str(folders[2])]) == 0
    made = folders[0] / f"{BASE}.h5"
    assert "checked" in capsys.readouterr().out and f"{BASE}.lvd" in combine.check(made)
    assert combine.main(["--check", str(made)]) == 0
    assert combine.main(["--restore", str(made), "--out", str(tmp_path / "back")]) == 0 and (tmp_path / "back" / f"{BASE}.lvd").exists()
    assert combine.main([BASE, str(folders[0])]) == 1 and "--again" in capsys.readouterr().err
    assert combine.main(["S1-T9", str(folders[0])]) == 1 and "no files of S1-T9" in capsys.readouterr().err
    assert combine.main(["aux_20261225_120000", str(folders[0])]) == 1 and "no stack ID" in capsys.readouterr().err


def test_it_waits_for_a_recording(recording, monkeypatch):
    folders, *_ = recording
    slept, busy = [], [True, True, False]
    monkeypatch.setattr(combine.helpers, "recording", lambda: busy.pop(0) if busy else False)
    monkeypatch.setattr(combine.time, "sleep", slept.append)
    combine.combine(BASE, folders, say=quiet)
    assert len(slept) == 2
