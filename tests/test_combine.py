"""All files of one recording in one .h5 file, and out of it again: engine/combine.py. The recordings of all engines go through it too, see test_recorded.comes_back."""

import datetime
import json
import os
from types import SimpleNamespace

import h5py
import hdf5plugin  # noqa: F401
import numpy as np
import pytest
from pynwb import NWBHDF5IO, validate
from test_ephys_traces import ephys

from pyris.engine import checksums, combine, lineup, notes, nwbmovie
from pyris.engine.auxrec.lvdfile import LvdWriter
from pyris.engine.combine import CombineError
from pyris.engine.compression import compress_wid
from pyris.engine.playback import find_recordings
from pyris.engine.twophoton.binfile import BinWriter
from pyris.engine.widfile import WidWriter, encode_pco_timestamp, write_wii

BASE = "S1-T350012"
SECONDS, FPS = 10.0, 5.0


def quiet(text):
    pass


def whole(*args, **more):
    """With the .wid and .bin files in it."""
    return combine.combine(*args, images=True, **more)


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
    """Without the log of the checks."""
    return {p.name: p.read_bytes() for f in folders for p in f.iterdir() if not p.name.endswith(combine.LOG)}


def test_the_files_of_three_computers(recording, tmp_path):
    folders, movies, aux, eeg = recording
    before = files_in(*folders)
    out = tmp_path / "out"
    out.mkdir()
    made = whole(BASE, folders, out, say=quiet)
    assert made == out / f"{BASE}.h5" and sorted(p.name for p in out.iterdir()) == [made.name, f"{BASE}_check.log"]
    assert files_in(*folders) == before  # the originals are untouched
    with NWBHDF5IO(str(made), "r") as io:  # any program for NWB reads it
        f = io.read()
        assert f.session_id == "350012" and f.subject.subject_id == "M7" and f.experimenter == ("somebody",)
        assert f.session_start_time.replace(tzinfo=None) == datetime.datetime(2026, 12, 25, 12)
        a = f.acquisition
        assert all(np.array_equal(a[f"widefield_{c}"].data[:].swapaxes(1, 2), movies[c]) for c in movies)  # [image, x, y] in NWB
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
        assert not ours.attrs["complete"]  # nobody has noted what else there was
        assert ours["clocks/auxiliary"].attrs["lined_up"] and "its end" in ours["clocks/auxiliary"].attrs["words"]
        assert np.isclose(ours["clocks/auxiliary"].attrs["stretch"], 1 / 1.0001)
        assert [(n.decode(), u.decode(), k) for n, u, k in ours["channels/patch"][()]] == [("Vm", "mV", 0.01), ("Im", "pA", 0.05)]
        assert not json.loads(ours["about"][()])["problems"]
    back = combine.restore(made, tmp_path / "back", say=quiet)
    assert {p.name: p.read_bytes() for p in back} == before
    with pytest.raises(CombineError, match="already"):
        combine.restore(made, tmp_path / "back", say=quiet)


@pytest.mark.parametrize("two_photon", [False, True])
def test_the_images_stay_files_of_their_own(recording, tmp_path, two_photon):
    folders, movies, *_ = recording
    if two_photon:
        for p in folders[0].iterdir():
            p.unlink()
        iris(folders[0], 400)
        images = {f"{BASE}_ch525.bin"}
    else:
        images = {f"{BASE}_{channel}.wid" for channel in movies}
    before = files_in(*folders)
    made = combine.combine(BASE, folders, say=quiet)
    assert made.stat().st_size < 3e6 and {n: b for n, b in files_in(*folders).items() if n != made.name} == before
    with NWBHDF5IO(str(made), "r") as io:
        s = io.read().acquisition["twophoton_ch525" if two_photon else "widefield_ch525"]
        assert s.external_file[0] in {f"./{n}" for n in images} and s.num_samples == (400 if two_photon else 50) and s.rate == (1 if two_photon else FPS)
    assert images <= combine.check(made).keys() and all(combine.check(made).values())
    back = combine.restore(made, tmp_path / "back", say=quiet)
    assert {p.name: p.read_bytes() for p in back} == {n: b for n, b in before.items() if n not in images}
    for n in images:  # deleted, after the activity was taken from them
        (folders[0] / n).unlink()
    got = combine.check(made)
    assert not images & got.keys() and all(got.values())
    assert not validate(path=str(made))


def test_the_way_to_images_in_another_folder(recording, tmp_path):
    folders, movies, *_ = recording
    out = tmp_path / "out"
    out.mkdir()
    made = combine.combine(BASE, folders, out, say=quiet)
    with NWBHDF5IO(str(made), "r") as io:
        way = io.read().acquisition["widefield_ch525"].external_file[0]
    assert way == f"../imaging/{BASE}_ch525.wid" and (out / way).samefile(folders[0] / f"{BASE}_ch525.wid")
    assert {f"{BASE}_{channel}.wid" for channel in movies} <= combine.check(made).keys() and all(combine.check(made).values())
    with open(folders[0] / f"{BASE}_ch525.wid", "ab") as f:
        f.write(b"x")
    assert [n for n, right in combine.check(made).items() if not right] == [f"{BASE}_ch525.wid"]


@pytest.mark.parametrize("images", [False, True])
def test_the_reader_of_other_files_shows_it(recording, tmp_path, images):
    """engine/formats/nwb.py knows nothing of this program."""
    from pyris.engine.formats import nwb
    folders, movies, aux, _ = recording
    file = combine.combine(BASE, folders, say=quiet, images=images).rename(tmp_path / "other.nwb")
    f = nwb.open_file(file)
    assert f.mouse == "M7" and len(f.parts) == (2 if images else 0)
    for part in f.parts:
        assert part.hz == FPS and np.array_equal(f.plane(part, 0, 3, 0, 0, part.height), movies[part.channels[0]][3])
    f.close()
    sources, problems = nwb.signals_of(file)
    s = next(s for s in sources if s.kind == "auxiliary")
    assert not problems and np.array_equal(s.data()[:], aux, equal_nan=True) and abs(s.time(500)) < 1e-6


def test_zstd_and_plain_gzip(recording):
    folders, movies, *_ = recording
    with h5py.File(whole(BASE, folders, codec="zstd", say=quiet)) as f:
        assert f["acquisition/widefield_ch525/data"].compression != "gzip"
    made = whole(BASE, folders, again=True, say=quiet)
    assert made.parent == folders[0]
    with h5py.File(made) as f:
        assert f["acquisition/widefield_ch525/data"].compression == "gzip"
    assert all(combine.check(made).values()) and len(combine.check(made)) == len(files_in(*folders)) - 1
    assert [r["channels"].keys() for r in find_recordings(folders[0])] == [movies.keys()]  # the data viewer does not take it for a movie


def test_a_damaged_file_is_noticed(recording, tmp_path, monkeypatch):
    folders, *_ = recording
    made = whole(BASE, folders, say=quiet)
    with h5py.File(made, "r+") as f:
        f["acquisition/auxiliary/data"][100, 0] += 1
    assert [n for n, right in combine.check(made).items() if not right] == [f"{BASE}.lvd"]
    with pytest.raises(CombineError, match="damaged"):
        combine.restore(made, tmp_path / "back", say=quiet)
    assert not (tmp_path / "back" / f"{BASE}.lvd").exists()
    made.unlink()
    all_of_it = combine.take_apart
    monkeypatch.setattr(combine, "take_apart", lambda *a: all_of_it(*a)[:-1])  # a fault of the program, or of the disk
    with pytest.raises(CombineError, match="no file was made"):
        whole(BASE, folders, say=quiet)
    assert not [n for n in files_in(folders[0]) if ".h5" in n]


@pytest.mark.parametrize("cut", [1, 3000])
def test_files_that_were_cut_off(recording, tmp_path, cut):
    """The program ended in the middle of a frame."""
    folders, *_ = recording
    for f, name in ((folders[0], f"{BASE}_ch525.wid"), (folders[1], f"{BASE}.lvd"), (folders[2], f"{BASE}_patch.dat")):
        with open(f / name, "r+b") as file:
            file.truncate(os.path.getsize(f / name) - cut)
    before = files_in(*folders)
    made = whole(BASE, folders, tmp_path, say=quiet)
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
    made = whole(BASE, [a], tmp_path, say=said.append)
    assert {p.name: p.read_bytes() for p in combine.restore(made, tmp_path / "back", say=quiet)} == before
    assert sum("is kept only as it is" in s for s in said) == 4


def test_two_photon_layers(tmp_path):
    frames = np.random.default_rng(0).integers(-50, 3000, (12, 16, 20)).astype(np.int16)
    w = BinWriter(tmp_path / f"{BASE}_ch525.bin", (16, 20))
    for f in frames:
        w.write(f)
    w.close()
    (tmp_path / f"{BASE}_ch525.ini").write_text('piezo.nbrlayers = "4"\npyris.framerate_per_layer_hz = "7.5"\n')
    with NWBHDF5IO(str(whole(BASE, [tmp_path], say=quiet)), "r") as io:
        s = io.read().acquisition["twophoton_ch525"]
        assert np.array_equal(s.data[:].swapaxes(1, 2), frames) and s.rate == 30 and "4 layers" in s.description


# ------------------------------------------------------------------ recordings of the older programs
def old_auxiliary(folder, seconds, rate, **channels):
    """A file of the LabVIEW program: only the shutter says when the start trigger came, 0.5 s after the beginning."""
    t = np.arange(round((seconds + 1.5) * rate)) / rate - 0.5
    w = LvdWriter(folder / f"{BASE}.lvd", rate, 1 + len(channels), datetime.datetime(2026, 12, 25, 12), 10)
    w.write(np.column_stack([5.0 * ((t >= 0) & (t < seconds)), *(make(t) for make in channels.values())]))
    w.close()
    (folder / f"{BASE}.ach").write_text("[main]\n" + "".join(f'auxrec.channel{k} = "{n}"\n' for k, n in enumerate(("Shutter", *channels))))


def galvo(first, period, images):
    """A sawtooth from -3 to 3 V, at 0 V before and after."""
    def volts(t):
        phase = (t - first) / period
        return np.where((phase >= 0) & (phase < images), -3 + 6 * np.minimum(phase % 1 / 0.92, (1 - phase % 1) / 0.08), 0.0)
    return volts


def iris(folder, images):
    w = BinWriter(folder / f"{BASE}_ch525.bin", (16, 20))
    for k in range(images):
        w.write(np.full((16, 20), k, np.int16))
    w.close()
    (folder / f"{BASE}_ch525.ini").write_text('[main]\ntime = "2026-12-25 11:59:58.25 "\npiezo.nbrlayers = "1"\n')


@pytest.mark.parametrize("more, right", [(0, True), (2, True), (50, False), (-3, None)])
def test_two_photon_images_get_their_times_from_the_galvo(tmp_path, more, right):
    period = 0.0166
    iris(tmp_path, 400)
    old_auxiliary(tmp_path, 12, 1000, FrameGalvo=galvo(2.0, period, 400 + more))
    said = []
    made = whole(BASE, [tmp_path], say=said.append)
    with NWBHDF5IO(str(made), "r") as io:
        f = io.read()
        s = f.acquisition["twophoton_ch525"]
        if right is None:
            assert s.rate == 1 and any("has seen only" in text for text in said)
        else:
            assert s.rate is None and np.abs(s.timestamps[:] - (2.0 + period * np.arange(400))).max() < 0.004
        assert f.session_start_time.replace(tzinfo=None).year == 2026 and not any("when the recording was made" in text for text in said)
    with h5py.File(made) as f:
        clock = f["general/pyris/clocks/twophoton_ch525"].attrs
        assert bool(clock["lined_up"]) is bool(right) and (right is None or abs(clock["own_rate_hz"] * period - 1) < 0.002)
    assert any("images fewer" in text for text in said) == (right is False)


def test_the_time_in_the_file_of_iris(tmp_path):
    iris(tmp_path, 5)
    with NWBHDF5IO(str(whole(BASE, [tmp_path], say=quiet)), "r") as io:
        assert io.read().session_start_time.replace(tzinfo=None) == datetime.datetime(2026, 12, 25, 11, 59, 58, 250000)


@pytest.mark.parametrize("fits", [True, False])
def test_an_eeg_that_does_not_know_the_start_trigger(tmp_path, fits):
    """Its board began 78 ms after the trigger, its clock is slower, and two pulses came before it."""
    begin, clock, rate = 0.078, 1 + 2e-5, 5000
    rng = np.random.default_rng(3)
    turns = np.cumsum(rng.uniform(0.2, 0.5, 200)) - 1.5
    turns = turns[turns < 40]

    def pulse(t, turns=turns):
        return 4.5 * (np.searchsorted(turns, t) % 2)
    old_auxiliary(tmp_path, 41, 1000, EEGsync=pulse)
    t = begin + np.arange(round(40 * rate)) / rate * clock
    from pyris.engine.ephys import oefile
    w = oefile.StreamWriter(tmp_path / BASE, "EEG", rate, [{"name": "CH1", "units": "uV", "per_bit": 0.195}, {"name": "ADC1", "units": "V", "per_bit": 0.00015258789}],
                            0, "made up", "EEG", rise=None)
    sync = pulse(t) if fits else pulse(t, np.cumsum(rng.uniform(0.2, 0.5, 100)))
    w.write(np.column_stack([1000 * np.sin(t), sync / 0.00015258789]).round().astype(np.int16))
    w.close(None)
    made = whole(BASE, [tmp_path], say=quiet)
    with h5py.File(made) as f:
        about, at = f["general/pyris/clocks/EEG"].attrs, f["acquisition/EEG/starting_time"]
        assert bool(about["lined_up"]) is fits and ("sync pulses" in about["words"]) and ("do not fit" in about["words"]) is not fits
        if fits:
            assert abs(at[()] - begin) < 0.002 and abs(at.attrs["rate"] - rate / clock) < 0.3


def test_sync_pulses_at_even_distances_say_nothing():
    even = np.arange(100) * 1.0
    assert lineup._match(even, even + 3) is None


@pytest.mark.parametrize("seen, high", [(True, 60), (True, 59.98), (False, 59.98)])
def test_the_exposures_give_the_clock(tmp_path, seen, high):
    """Two channels take turns. The trigger ends one image early, and the auxiliary recorder runs too fast by 2e-5."""
    for channel in ("ch525", "ch610"):
        w = WidWriter(tmp_path / f"{BASE}_{channel}.wid")
        for k in range(1500):
            w.write(np.full((4, 20), k, np.uint16))
        w.close()
        write_wii(tmp_path / f"{BASE}_{channel}.wii", 25, 10, [0, 0, 20, 4], (4, 20))
    old_auxiliary(tmp_path, high, 1000 * (1 + 2e-5), CamExp=lambda t: np.where((t >= 0.004) & (t < 60) & (((t - 0.004) % 0.02 < 0.01) | (not seen)), 3.3, 0))
    with h5py.File(combine.combine(BASE, [tmp_path], say=quiet)) as f:
        clock = f["general/pyris/clocks/auxiliary"].attrs
        assert clock["lined_up"] and ("exposures" in clock["words"]) is seen
        assert bool(abs(clock["stretch"] - 1) < 5e-5) is seen


@pytest.mark.parametrize("step", [1, 2])
def test_images_that_the_camera_has_lost(tmp_path, step):
    kept = [k for k in range(100) if k not in (40, 41, 70)]
    w = WidWriter(tmp_path / f"{BASE}_ch525.wid")
    for k in kept:
        frame = np.full((20, 30), k, np.uint16)
        encode_pco_timestamp(frame, 9990 + step * k, datetime.datetime(2026, 12, 25, 12) + datetime.timedelta(seconds=k / FPS))
        w.write(frame)
    w.close()
    write_wii(tmp_path / f"{BASE}_ch525.wii", FPS, 10, [0, 0, 30, 20], (20, 30))
    said = []
    made = whole(BASE, [tmp_path], say=said.append)
    assert any("counted 3 more images" in text and "after image 40, 68" in text for text in said)
    with NWBHDF5IO(str(made), "r") as io:
        assert np.allclose(io.read().acquisition["widefield_ch525"].timestamps[:], np.array(kept) / FPS)


def test_a_video_of_another_program(tmp_path):
    a, out = tmp_path / "a", tmp_path / "out"
    a.mkdir(), out.mkdir()
    widefield(a)
    head = b"RIFF" + bytes(4) + b"AVI LIST" + bytes(4) + b"hdrlavih" + bytes(4) + (40000).to_bytes(4, "little") + bytes(12) + (7).to_bytes(4, "little") + bytes(100)
    (a / f"{BASE}.avi").write_bytes(head)
    said = []
    made = whole(BASE, [a], out, say=said.append)
    assert (out / f"{BASE}.avi").read_bytes() == head and any("when its images were taken" in text for text in said)
    with NWBHDF5IO(str(made), "r") as io:
        s = io.read().acquisition["video"]
        assert s.external_file[0] == f"./{BASE}.avi" and s.rate == 25 and s.num_samples == 7


def test_a_video_of_the_behaviour_camera_without_its_times(tmp_path):
    pytest.importorskip("av")
    from test_viewer_camera import camera

    from pyris.engine.behaviour.video import AviWriter
    a = tmp_path / "a"
    a.mkdir()
    camera(a, BASE, writer=AviWriter)
    (a / f"{BASE}_eye_times.csv").unlink()
    with NWBHDF5IO(str(whole(BASE, [a], tmp_path, say=quiet)), "r") as io:
        s = io.read().acquisition["camera_eye"]
        assert s.timestamps is None and s.rate > 0


def test_a_movie_that_is_there_only_compressed(recording, tmp_path):
    folders, *_ = recording
    before = files_in(*folders)
    for channel in ("ch525", "ch610"):
        compress_wid(folders[0] / f"{BASE}_{channel}.wid")
    (folders[0] / f"{BASE}_ch525.wid").unlink()
    made = whole(BASE, folders, tmp_path, say=quiet)
    assert {p.name: p.read_bytes() for p in combine.restore(made, tmp_path / "back", say=quiet)} == before


def own_endings(folders):
    """The same recording, made with raw_ending: raw. Only the names and the settings files are others."""
    for f in folders:
        for usual, settings, words in ((".wid", ".wii", "Raw_ending = raw\n"), (".lvd", ".ach", 'pyris.raw_ending = "raw"\n'), (".dat", ".oebin", None)):
            for raw in f.glob(f"*{usual}"):
                about = raw.with_suffix(settings)
                text = about.read_text()
                about.write_text(json.dumps({**json.loads(text), "raw_ending": "raw"}) if words is None else text.rstrip("\n") + "\n" + words)
                raw.rename(raw.with_suffix(".raw"))


@pytest.mark.parametrize("compressed", [False, True])
def test_raw_files_with_an_ending_of_their_own(recording, tmp_path, compressed):
    folders, movies, aux, eeg = recording
    own_endings(folders)
    before = files_in(*folders)
    assert sum(name.endswith(".raw") for name in before) == 4
    if compressed:
        raw = folders[0] / f"{BASE}_ch525.raw"
        compress_wid(raw)
        raw.unlink()
    noted = [note("imaging", "rig1", folders[0], [f"{BASE}_ch525.raw", f"{BASE}_ch610.raw"])] if not compressed else []
    made = whole(BASE, folders, tmp_path, say=quiet, noted=noted)
    with NWBHDF5IO(str(made), "r") as io:
        a = io.read().acquisition
        assert all(np.array_equal(a[f"widefield_{c}"].data[:].swapaxes(1, 2), movies[c]) and a[f"widefield_{c}"].rate == FPS for c in movies if c == "ch610" or not compressed)
        assert np.array_equal(a["widefield_ch525"].data[:].swapaxes(1, 2), movies["ch525"])
        assert np.array_equal(a["auxiliary"].data[:], aux, equal_nan=True) and np.array_equal(a["patch"].data[:], eeg)
    assert {p.name: p.read_bytes() for p in combine.restore(made, tmp_path / "back", say=quiet)} == before


def test_the_viewer_lists_the_recording_and_not_also_its_nwb_file(recording):
    from pyris.engine.playback import find_recordings
    folders, *_ = recording
    own_endings(folders)
    whole(BASE, folders, folders[0], say=quiet, ending=".nwb")
    found, = find_recordings(folders[0])
    assert list(found["channels"]) == ["ch525", "ch610"]


def test_two_files_with_one_name(recording, tmp_path):
    folders, *_ = recording
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / f"{BASE}.lvd").write_bytes((folders[1] / f"{BASE}.lvd").read_bytes())
    made = whole(BASE, [*folders, copy], say=quiet)  # the same: once
    made.unlink()
    with open(copy / f"{BASE}.lvd", "r+b") as f:
        f.seek(5000)
        f.write(b"x")
    with pytest.raises(CombineError, match="two different files"):
        whole(BASE, [*folders, copy], say=quiet)
    assert not made.exists()


def note(kind, setup, folder, names, finished=True, expects=()):
    return {"kind": kind, "setup": setup, "finished": finished, "expects": list(expects),
            "files": [{"name": n, "folder": str(folder), "bytes": (folder / n).stat().st_size, "blake3": checksums.of(folder / n)} for n in names]}


def test_what_the_programs_have_noted(recording, tmp_path):
    folders, *_ = recording
    noted = [note("imaging", "rig9-wf", folders[0], [f"{BASE}_ch525.wid"], expects=[{"kind": "auxiliary", "setup": "rig9-aux"}, {"kind": "camera", "setup": "rig9-aux"}]),
             note("auxiliary", "rig9-aux", folders[1], [f"{BASE}.lvd"]), {"kind": "ephys", "setup": "rig9-ephys", "finished": False}]
    said = []
    made = whole(BASE, [folders[0]], tmp_path, noted, say=said.append)  # the .lvd is found where its program has put it
    with h5py.File(made) as f:
        ours = f["general/pyris"]
        missing = json.loads(ours["about"][()])["missing"]
        assert not ours.attrs["complete"] and len(ours["notes"]) == 3 and ours[f"originals/{BASE}.lvd"].attrs["recorded_by"] == "rig9-aux auxiliary"
    assert missing == ["rig9-ephys (ephys) began to record and has not said that its files are complete", "rig9-aux (camera) belongs to this setup, and there is nothing of it"]
    assert [s for s in said if s.startswith("Not in it")] == [f"Not in it: {m}" for m in missing]
    # the rest comes later
    with pytest.raises(CombineError, match="--again"):
        whole(BASE, folders, tmp_path, noted, say=quiet)
    whole(BASE, folders, tmp_path, noted, again=True, say=quiet)
    assert f"{BASE}_patch.dat" in combine.check(made)
    # what is only in the .h5 by now is not thrown away
    (folders[2] / f"{BASE}_patch.dat").unlink()
    was = made.read_bytes()
    with pytest.raises(CombineError, match="S1-T350012_patch.dat"):
        whole(BASE, folders, tmp_path, noted, again=True, say=quiet)
    assert made.read_bytes() == was


def test_every_kind_of_checksum(recording, tmp_path):
    """Each file keeps the kind of its note, also that from before, and gets the chosen one."""
    folders, *_ = recording
    def noted(kind, name, folder):
        return {"kind": "imaging", "setup": "rig9", "finished": True, "expects": [], "files": [{"name": name, "folder": str(folder), kind: checksums.of(folder / name, kind)}]}
    told = [noted("blake2b", f"{BASE}_ch525.wid", folders[0]), noted("blake3", f"{BASE}.lvd", folders[1])]
    made = whole(BASE, folders, tmp_path, told, say=quiet, checksum="sha256")
    with h5py.File(made) as f:
        kinds = {name: tuple(checksums.told(g.attrs)) for name, g in f["general/pyris/originals"].items()}
    assert kinds.pop(f"{BASE}_ch525.wid") == ("sha256", "blake2b") and kinds.pop(f"{BASE}.lvd") == ("blake3", "sha256") and set(kinds.values()) == {("sha256",)}
    assert all(combine.check(made).values())
    whole(BASE, folders, tmp_path, say=quiet, again=True)  # with another kind it is still seen that nothing is lost
    with h5py.File(made) as f:
        assert {tuple(checksums.told(g.attrs)) for g in f["general/pyris/originals"].values()} == {("blake3",)}
    whole(BASE, folders, tmp_path, say=quiet, again=True, checksum="both")
    assert all(set(c.before) == set(c.now) == {"blake3", "sha256"} and c.right for c in combine.examine(made))
    out = tmp_path / "back"
    for path in combine.restore(made, out, say=quiet):
        assert any((folder / path.name).is_file() and (folder / path.name).read_bytes() == path.read_bytes() for folder in folders)


def test_a_raw_file_that_has_changed_since(recording, tmp_path):
    folders, *_ = recording
    noted = [note("auxiliary", "rig9-aux", folders[1], [f"{BASE}.lvd", f"{BASE}.ach"])]
    with open(folders[1] / f"{BASE}.ach", "a") as f:
        f.write("more\n")
    said = []
    whole(BASE, folders, tmp_path, noted, say=said.append)  # settings may be corrected by hand
    assert any("changed since then" in s for s in said)
    with open(folders[1] / f"{BASE}.lvd", "ab") as f:
        f.write(b"x")
    with pytest.raises(CombineError, match="changed since then. Nothing was combined"):
        whole(BASE, folders, tmp_path, noted, again=True, say=quiet)


def test_a_video_stays_beside(tmp_path):
    pytest.importorskip("av")
    from test_viewer_camera import camera

    from pyris.engine.behaviour.video import AviWriter
    a, out = tmp_path / "a", tmp_path / "out"
    a.mkdir(), out.mkdir()
    camera(a, BASE, writer=AviWriter)
    made = whole(BASE, [a], out, say=quiet)
    video = out / f"{BASE}_eye.avi"
    assert video.read_bytes() == (a / video.name).read_bytes()
    with NWBHDF5IO(str(made), "r") as io:
        s = io.read().acquisition["camera_eye"]
        assert s.external_file[0] == f"./{video.name}" and len(s.timestamps) == 100
    assert combine.check(made)[video.name]
    video.write_bytes(b"x")
    assert not combine.check(made)[video.name]
    with pytest.raises(CombineError, match="another file"):
        whole(BASE, [a], out, again=True, say=quiet)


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
    monkeypatch.setattr(combine, "time", SimpleNamespace(sleep=slept.append))  # only here: threads of other tests sleep too
    whole(BASE, folders, say=quiet)
    assert len(slept) == 2


@pytest.mark.parametrize("dtype", [nwbmovie.WIDEFIELD, nwbmovie.TWO_PHOTON])
def test_images_that_were_recorded_straight_into_nwb(tmp_path, dtype):
    """They come back byte for byte, with the images turned as NWB wants them, and the rest of a file that went on has its own time."""
    folder = tmp_path / "in"
    folder.mkdir()
    images = np.random.default_rng(2).integers(0, 4000, (30, 40, 50)).astype(dtype)
    w = nwbmovie.NwbWriter(folder / f"{BASE}_ch525.nwb", "ch525", images.shape[1:], 20, FPS, {"FrameRate": FPS, "pyris.framerate_per_layer_hz": FPS}, dtype)
    for image in images:
        w.write(image)
    w.close()
    w.finish({"Frames_saved": 30})
    before = files_in(folder)
    assert len(before) == 2
    out = whole(BASE, [folder], ending=".nwb", say=quiet)
    assert all(combine.check(out).values())
    compared = list(combine.examine(out, "both", apart=True))  # before the separate files may be deleted
    assert len(compared) == 2 and all(c.right and c.apart is not None and len(c.now) == 2 for c in compared)
    with NWBHDF5IO(str(out), "r") as io:
        assert not validate(io=io)
        got = io.read()
        series = sorted(got.acquisition.values(), key=lambda s: s.starting_time)
        assert [s.starting_time for s in series] == [0, 20 / FPS] and {s.rate for s in series} == {FPS}
        assert type(series[0]).__name__ == ("TwoPhotonSeries" if dtype == nwbmovie.TWO_PHOTON else "OnePhotonSeries")
        assert np.array_equal(np.concatenate([s.data[:] for s in series]), images.swapaxes(1, 2))
        assert abs((got.session_start_time - datetime.datetime.now().astimezone()).total_seconds()) < 60
    combine.restore(out, tmp_path / "back", say=quiet)
    assert files_in(tmp_path / "back") == before
    small = combine.combine(BASE, [folder], again=True, say=quiet)  # without the images: they stay files of their own
    assert small.suffix == ".h5" and all(combine.check(small).values())
