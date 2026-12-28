"""Recordings of people: what is read from files of EEG and of DeepLabCut, the heartbeat in the EEG, and how files are lined up. With made-up files whose content is known."""

import csv
import inspect
import json
import pickle
import sys
import types
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from pyris.engine.human import eeg, pose, together

TEN = ["Fp1", "Fp2", "C3", "C4", "Cz", "O1", "O2", "T7", "T8", "Pz"]


def raw(x, rate, names, types_, **more):
    """An EEG of MNE-Python in memory. x: [channels x samples], volts for the EEG."""
    mne = pytest.importorskip("mne")
    made = mne.io.RawArray(x, mne.create_info(names, rate, types_, verbose="ERROR"), verbose="ERROR", **more)
    return mne, made


# ------------------------------------------------------------------ files of the EEG
def test_triggers_places_and_units_of_a_fif_file(tmp_path):
    rate, rng = 200.0, np.random.default_rng(0)
    x = rng.normal(0, 20e-6, (12, 2000))
    x[10] = 0
    x[10, 400:410], x[10, 1000:1010], x[10, 1500:1510] = 5, 7, 5
    x[11] = 36.6
    mne, made = raw(x, rate, [*TEN, "STI 014", "Skin"], ["eeg"] * 10 + ["stim", "temperature"])
    made.set_montage("standard_1020", verbose="ERROR")
    made.info["bads"] = ["C4"]
    made.save(tmp_path / "a_raw.fif", verbose="ERROR")
    e = eeg.Eeg(tmp_path / "a_raw.fif")
    assert e.markers["STI 014 5"].tolist() == [2.0, 7.5] and e.markers["STI 014 7"].tolist() == [5.0] and len(e.markers) == 2
    np.testing.assert_allclose(e.data()[:, :10], 1e6 * x[:10].T, atol=0.01)
    np.testing.assert_allclose(e.data()[:, 11], 36.6, atol=1e-4)  # only voltages are turned into µV
    assert dict(e.channels)["Cz"] == "uV" and dict(e.channels)["Skin"] == "" and e.bads == {"C4"} and len(e.electrodes()) == 10
    assert set(e.positions) == set(TEN) and set(e.fiducials) == {"nasion", "lpa", "rpa"}
    assert all(60 < np.linalg.norm(p) < 160 for p in e.positions.values()) and e.positions["C3"][0] < -30 < 30 < e.positions["C4"][0]  # mm, left is negative


def test_markers_count_from_the_first_sample_of_a_file_that_was_cut(tmp_path):
    from datetime import datetime, timezone
    mne, made = raw(np.random.default_rng(0).normal(0, 1e-5, (4, 4000)), 100.0, TEN[:4], "eeg")
    made.set_meas_date(datetime(2026, 1, 1, tzinfo=timezone.utc))
    made.set_annotations(mne.Annotations([12.0, 20.0], [0.0, 3.0], ["go", "rest"], orig_time=made.info["meas_date"]))
    made.crop(10, 30).save(tmp_path / "cut_raw.fif", verbose="ERROR")
    e = eeg.Eeg(tmp_path / "cut_raw.fif")
    assert e.markers["go"] == pytest.approx([2.0]) and e.markers["rest"] == pytest.approx([10.0])
    e.put(100.0, 1.0, "", True)
    rest = next(r for r in e.events([]) if r.name == "rest")
    assert rest.on == pytest.approx([110.0]) and rest.off == pytest.approx([113.0])


def test_what_cannot_be_opened_says_why(tmp_path):
    pytest.importorskip("mne")
    (tmp_path / "a.vhdr").write_text("[Common Infos]\nDataFile=../../other.eeg\n")
    (tmp_path / "a.eeg").write_bytes(b"")
    (tmp_path / "b.edf").write_bytes(b"nothing")
    for name, words in (("a.eeg", "Open a.vhdr"), ("a.vhdr", "not in its folder"), ("b.edf", "b.edf cannot be read"), ("c.txt", "no EEG file")):
        with pytest.raises(ValueError, match=words):
            eeg.check(tmp_path / name)
    (tmp_path / "a.vhdr").write_bytes("[Common Infos]\nDataFile=größe.eeg\n[Comment]\n".encode("latin-1"))  # an old file, not UTF-8
    with pytest.raises(ValueError, match="cannot be read"):
        eeg.check(tmp_path / "a.vhdr")
    _, made = raw(np.zeros((1, 500)), 100.0, ["MEG 001"], "mag")
    made.save(tmp_path / "meg_raw.fif", verbose="ERROR")
    with pytest.raises(ValueError, match="no signals"):
        eeg.Eeg(tmp_path / "meg_raw.fif")


@pytest.mark.parametrize("unit, k", [("m", 0.001), ("cm", 0.1), ("mm", 1.0), ("", 0.001), ("", 0.1), ("", 1.0)])
def test_digitised_places_are_in_mm(tmp_path, unit, k):
    """Without a unit in the file beside it, by the size of the head."""
    table = tmp_path / "sub-01_ses-2_electrodes.tsv"
    table.write_text("name\tx\ty\tz\n" + "".join(f"{n}\t{a * k}\t{b * k}\t{c * k}\n" for n, a, b, c in (("Cz", 0, 10, 90), ("C3", -70, 0, 50), ("NAS", 0, 95, 0))) + "Pz\tn/a\tn/a\tn/a\n")
    if unit:
        (tmp_path / "sub-01_ses-2_coordsystem.json").write_text(json.dumps({"EEGCoordinateUnits": unit}))
    found = eeg.read_electrodes(table)
    assert set(found) == {"Cz", "C3", "NAS"} and found["C3"] == pytest.approx((-70, 0, 50))
    assert eeg.electrodes_file(tmp_path / "sub-01_ses-2_task-rest_eeg.edf") == table and eeg.electrodes_file(tmp_path / "sub-02_ses-2_task-rest_eeg.edf") is None


def test_an_eeg_of_pyris_has_its_places_and_markers(tmp_path):
    """Eeg.of: the same functions for what pyRIS has recorded itself."""
    counts = np.arange(4000).reshape(1000, 4).astype(np.int16)
    (tmp_path / "S1_EEG_electrodes.tsv").write_text("name\tx\ty\tz\ncz\t0\t0\t90\nO1\t-30\t-80\t20\nNasion\t0\t95\t0\nlpa\t-80\t0\t0\nRPA\t80\t0\t0\n")
    source = SimpleNamespace(path=tmp_path / "S1_EEG.dat", rate=100, samples=1000, count=4, channels=[("Cz", "uV"), ("O1", "uV"), ("EOG", "uV"), ("Pulse", "V")], together=lambda k: k < 3,
                             data=lambda: counts, per_bit=np.array([0.5, 0.5, 0.5, 2.0]), time=lambda k: 3.0, stretch=1.5, words="known", exact=True,
                             events=lambda folders: [SimpleNamespace(name="go", on=[6.0, 9.0])])
    e = eeg.Eeg.of(source)
    assert e.types == ["eeg", "eeg", "misc", "misc"] and eeg.Eeg.of(e) is e
    np.testing.assert_allclose(e.data()[10], counts[10] * [0.5, 0.5, 0.5, 2.0])
    assert e.positions == {"Cz": (0, 0, 90), "O1": (-30, -80, 20)} and e.fiducials["nasion"] == (0, 95, 0) and len(e.fiducials) == 3
    assert e.markers["go"].tolist() == [2.0, 4.0]  # by the clock of the EEG, from its first sample
    assert e.events([])[0].on.tolist() == [6.0, 9.0]


# ------------------------------------------------------------------ where the electrodes are
def test_the_places_are_turned_so_that_the_nose_is_in_front():
    here = {"Fz": (0, 60, 70), "Cz": (0, 0, 95), "C3": (-60, 0, 60), "C4": (60, 0, 60), "Oz": (0, -90, 20)}
    marks = {"nasion": (0, 95, 0), "lpa": (-80, 0, 0), "rpa": (80, 0, 0)}

    def other(p):  # as EEGLAB has it: x to the front, y to the left; and not in the middle
        return p[1] + 5, -p[0] - 7, p[2] + 20
    found = eeg.layout(list(here), {n: other(p) for n, p in here.items()}, {n: other(p) for n, p in marks.items()})
    for n, p in here.items():
        assert found[n] == pytest.approx(p, abs=1e-6), n
    assert eeg.layout(list(here), here, {})["C3"].tolist() == [-60, 0, 60]


def test_names_of_electrodes_as_other_programs_write_them():
    pytest.importorskip("mne")
    assert [eeg.plain(n) for n in ("EEG Fp1-Ref", "Fp1.", "FP1-LE", " Cz ")] == ["fp1", "fp1", "fp1", "cz"]
    found = eeg.layout(["EEG T3-Ref", "T7", "T5", "P7", "X9"], {}, {})
    assert found["EEG T3-Ref"].tolist() == found["T7"].tolist() and found["T5"].tolist() == found["P7"].tolist() and "X9" not in found  # the old names


# ------------------------------------------------------------------ what is done with the EEG
def pulsing(seconds=120, rate=250.0):
    """(EEG without the artefact, with it, ECG, s of the beats)"""
    rng, n = np.random.default_rng(4), int(seconds * rate)
    t = np.arange(n) / rate
    beats = np.cumsum(rng.normal(0.9, 0.04, int(seconds / 0.9) + 5))
    beats = beats[(beats > 1) & (beats < seconds - 2)]
    ecg, artefact = rng.normal(0, 10, n), np.zeros(n)
    for b in beats:
        ecg += 1000 * np.exp(-((t - b) / 0.012) ** 2) - 150 * np.exp(-((t - b - 0.25) / 0.05) ** 2)
        artefact += 60 * np.exp(-((t - b - 0.2) / 0.05) ** 2) * np.sin(2 * np.pi * 5 * (t - b))
    brain = 15 * np.sin(2 * np.pi * 10.3 * t) + rng.normal(0, 3, n)
    return brain, brain + artefact, ecg, beats


def test_the_heartbeats_are_found_and_their_artefact_goes():
    rate = 250.0
    brain, with_it, ecg, beats = pulsing()
    found = eeg.heartbeats(ecg, rate) / rate
    late = found[:, None] - beats
    near = np.abs(late).min(1)
    assert len(beats) - 3 <= len(found) <= len(beats) and near.max() < 0.03
    x = np.column_stack([with_it, ecg]).astype(np.float32)
    clean = eeg.without_heart(x, rate, np.rint(found * rate).astype(int), [0])
    inside = slice(int(5 * rate), int(110 * rate))
    before, after = np.std((with_it - brain)[inside]), np.std((clean[:, 0] - brain)[inside])
    assert after < 0.55 * before and (clean[:, 1] == x[:, 1]).all()  # a part of the EEG goes with it. Only the electrodes are changed
    around = np.rint(beats[5:-5] * rate).astype(int)[:, None] + np.arange(100)
    assert np.abs((clean[:, 0] - brain)[around].mean(0)).max() < 0.15 * np.abs((with_it - brain)[around].mean(0)).max()  # nothing is left that comes with each beat
    with pytest.raises(ValueError, match="cannot be found in the ECG"):
        eeg.heartbeats(np.random.default_rng(0).normal(0, 1, 1000), rate)


def test_cleaning_says_what_was_done_and_what_is_missing(tmp_path):
    brain, with_it, ecg, _ = pulsing(60)
    rng = np.random.default_rng(1)
    _, made = raw(1e-6 * np.stack([with_it + rng.normal(0, 1, len(ecg)), with_it, ecg]), 250.0, ["Cz", "Pz", "ECG"], "eeg")
    made.save(tmp_path / "a_raw.fif", verbose="ERROR")
    e = eeg.Eeg(tmp_path / "a_raw.fif")
    assert e.heart_channel() == 2 and e.electrodes() == [0, 1]  # by its name: the file calls it EEG
    e.clean(heart=True)
    assert len(e.done) == 1 and "heartbeat artefact taken out" in e.done[0]
    assert np.std(e.data()[2500:12000, 1] - brain[2500:12000]) < 0.5 * np.std((with_it - brain)[2500:12000])
    for pulses, words in ((np.arange(5) * 2.0, "fewer than 8"), (np.arange(25) * 2.0, "250 samples per second are too few")):
        with pytest.raises(ValueError, match=words):
            e.clean(pulses)
    e.types[2] = "misc"
    with pytest.raises(ValueError, match="no channel with the heartbeat"):
        e.clean(heart=True)


def test_after_the_scanner_the_clock_and_the_heart_still_fit(tmp_path):
    """The scanner leaves fewer samples per second. Times stay the same."""
    rate, tr = 1000.0, 2.0
    brain, with_it, ecg, _ = pulsing(60, rate)
    scanner = np.zeros(len(ecg))
    at = 1 + tr * np.arange(28)
    one = 800 * np.sin(2 * np.pi * 41 * np.arange(2000) / rate) * np.hanning(2000)
    for a in at:
        scanner[int(a * rate):int(a * rate) + 2000] += one
    _, made = raw(1e-6 * np.stack([with_it + scanner, brain + scanner, ecg + scanner]), rate, ["Cz", "Pz", "ECG"], "eeg")
    made.save(tmp_path / "a_raw.fif", verbose="ERROR")
    e = eeg.Eeg(tmp_path / "a_raw.fif")
    e.put(-1.0, 1.0, "", True)
    e.clean(at, True)
    assert e.rate == 250 and e.samples == len(e.data()) == 15000 and len(e.done) == 2
    assert e.time(2500) == pytest.approx(9.0) and e.start == pytest.approx(250)
    assert np.std(e.data()[2500:12000, 0] - brain[::4][2500:12000]) < 8  # 800 µV before


def test_the_eeg_of_a_volume_is_not_taken_off_with_the_scanner():
    """Each volume is left out of its own mean: otherwise a part of its EEG would be lost."""
    from scipy import signal
    rate, volumes, n = 1000.0, 60, 2000
    brain = signal.sosfiltfilt(signal.butter(2, (4, 20), "band", fs=rate, output="sos"), np.random.default_rng(4).normal(0, 100, volumes * n))
    one = 800 * np.sin(2 * np.pi * 41 * np.arange(n) / rate) * np.hanning(n)
    x = (brain + np.tile(one, volumes)).astype(np.float32)[:, None]
    clean, slow = eeg.without_scanner(x, rate, np.arange(volumes) * n / rate)
    real = brain[::round(rate / slow)]
    kept = float(clean[:, 0] @ real / (real @ real))
    assert kept == pytest.approx(1, abs=0.01)


def test_electrodes_that_look_bad():
    rng, rate = np.random.default_rng(3), 500.0
    common = rng.normal(0, 10, int(60 * rate))
    x = common[:, None] + rng.normal(0, 4, (len(common), 10))
    x[:, 2] = 0
    x[:, 5] *= 40
    x[:, 7] = rng.normal(0, 11, len(common))
    assert eeg.bad_electrodes(x, rate) == [2, 5, 7]
    assert eeg.bad_electrodes(x[:, :3], rate) == [2]  # too few to compare them


def test_power_over_time_and_what_no_band_can_be():
    rate = 250.0
    t = np.arange(int(60 * rate)) / rate
    x = np.where(t < 30, 10 * np.sin(2 * np.pi * 10 * t), 10 * np.sin(2 * np.pi * 20 * t))
    s, f, p = eeg.power_over_time(x, rate)
    assert f.max() <= 45 and f[p[:, s < 28].mean(1).argmax()] == pytest.approx(10, abs=0.5) and f[p[:, s > 32].mean(1).argmax()] == pytest.approx(20, abs=0.5)
    for low, high in ((0, 10), (12, 8), (10, 130)):
        with pytest.raises(ValueError, match="not possible"):
            eeg.band_power(x[:, None], rate, low, high)
    slow, less = eeg.fewer(np.column_stack([x, x]), 2000.0)
    assert less == 500 and len(slow) == len(x) / 4


# ------------------------------------------------------------------ results of DeepLabCut
def write_h5(path, columns, values, index=None):
    """As pandas writes a table: the names of the columns are pickled."""
    h5py = pytest.importorskip("h5py")
    rows = np.zeros(len(values), [("index", "<i8"), ("values_block_0", "<f8", (values.shape[1],))])
    rows["index"], rows["values_block_0"] = np.arange(len(values)) if index is None else index, values
    with h5py.File(path, "w") as f:
        table = f.create_dataset("df_with_missing/table", data=rows)
        table.attrs["values_block_0_kind"] = np.bytes_(pickle.dumps(columns, protocol=0))


def test_a_result_with_two_people(tmp_path):
    parts = ["left_shoulder", "left_elbow", "right_shoulder"]
    columns = [("net", who, p, c) for who in ("Anna", "Ben") for p in parts for c in ("x", "y", "likelihood")]
    values = np.random.default_rng(0).uniform(0.5, 1, (30, len(columns)))
    order = np.random.default_rng(1).permutation(30)
    write_h5(tmp_path / "aDLC.h5", columns, values[order], order)
    assert pose.is_result(tmp_path / "aDLC.h5")
    names, got = pose.read(tmp_path / "aDLC.h5")
    assert names == [f"{who} {p}" for who in ("Anna", "Ben") for p in parts]
    np.testing.assert_allclose(got.reshape(30, -1), values)  # in the order of the images
    assert sorted(map(sorted, pose.lines_of(names))) == [[0, 1], [0, 2], [3, 4], [3, 5]]  # nobody is joined with somebody else
    write_h5(tmp_path / "oneDLC.h5", [c for c in columns if c[1] == "Anna"], values[:, :9])
    assert pose.read(tmp_path / "oneDLC.h5")[0] == parts


def test_results_that_cannot_be_read(tmp_path):
    h5py = pytest.importorskip("h5py")
    with h5py.File(tmp_path / "old.h5", "w") as f:
        f.create_dataset("df_with_missing/block0_values", data=np.zeros(3))
    write_h5(tmp_path / "half.h5", [("net", "nose", "x"), ("net", "nose", "y")], np.zeros((4, 2)))
    (tmp_path / "other.csv").write_text("time,value\n1,2\n")
    (tmp_path / "none.csv").write_bytes(b"\xff\xfe\x00")
    for name, words in (("old.h5", "Save it as .csv"), ("half.h5", "no places of body parts"), ("other.csv", "no result of DeepLabCut"), ("none.csv", "cannot be read")):
        with pytest.raises(ValueError, match=words):
            pose.read(tmp_path / name)
    assert not pose.is_result(tmp_path / "other.csv") and not pose.is_result(tmp_path / "none.csv") and not pose.is_result(tmp_path / "gone.h5")


# ------------------------------------------------------------------ videos
def film(path, frames, rate=30):
    av = pytest.importorskip("av")
    with av.open(str(path), "w") as out:
        stream = out.add_stream("mpeg4", rate=rate)
        how = stream.codec_context
        how.height, how.width, how.pix_fmt, how.gop_size = *frames[0].shape[:2], "yuv420p", 12
        how.bit_rate = 4_000_000
        for f in frames:
            out.mux(stream.encode(av.VideoFrame.from_ndarray(f, format="rgb24")))
        out.mux(stream.encode(None))


def test_any_image_of_a_video_is_reached_in_any_order(tmp_path):
    film(tmp_path / "a.mp4", [np.full((48, 64, 3), 10 + 3 * k, np.uint8) for k in range(70)])
    m = pose.Movie(tmp_path / "a.mp4")
    assert m.count == 70 and m.fps == 30 and m.size == (64, 48)
    m.open()
    try:
        for k in (0, 1, 1, 50, 20, 21, 69, 5):
            assert m.image(k).mean() == pytest.approx(10 + 3 * k, abs=1.4), k
        assert m.image(5, gray=False).shape == (48, 64, 3)
    finally:
        m.close()


def test_a_file_without_images_is_no_video(tmp_path):
    pytest.importorskip("av")
    with wave.open(str(tmp_path / "a.wav"), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(8000), f.writeframes(bytes(8000))
    (tmp_path / "a.wav").rename(tmp_path / "sound.avi")
    (tmp_path / "broken.mp4").write_bytes(b"nothing")
    for name, words in (("sound.avi", "has no images"), ("broken.mp4", "cannot be read")):
        with pytest.raises(ValueError, match=words):
            pose.Pose(tmp_path / name)
    write_h5(tmp_path / "brokenDLC.h5", [("n", "nose", c) for c in ("x", "y", "likelihood")], np.ones((5, 3)))
    p = pose.Pose(tmp_path / "brokenDLC.h5", fps=10)  # the traces are there without the video
    assert p.film is None and "broken.mp4 cannot be read" in p.problems[0] and p.span == pytest.approx((0, 0.4))
    assert np.isnan(p.points(99)[0]).all()


def test_the_video_of_a_result_is_found(tmp_path):
    for name in ("walk[1].MP4", "walk1.mp4", "other.avi"):
        (tmp_path / name).write_bytes(b"")
    assert pose.video_of(tmp_path / "walk[1]DLC_net.csv").name == "walk[1].MP4" and pose.video_of(tmp_path / "other.csv").name == "other.avi" and pose.video_of(tmp_path / "goneDLC.h5") is None


class Spots:
    """In the place of the network for people: finds the brightest place for all body parts, in what it is given."""

    class SessionOptions:
        pass

    def __init__(self, file, options=None, providers=()):
        self.file = file

    def get_inputs(self):
        return [SimpleNamespace(name="image")]

    def run(self, _, given):
        image = given["image"][0, 1]
        assert image.shape == (384, 288)
        h, w = np.unravel_index(np.argmax(image), image.shape)
        x, y = np.zeros((1, 17, 576), np.float32), np.zeros((1, 17, 768), np.float32)
        x[0, :, 2 * w], y[0, :, 2 * h] = 0.8, 0.9
        return [x, y] if self.file != "wrong" else [x[:, :5], y[:, :5]]


@pytest.mark.parametrize("wide, high", [(640, 360), (200, 480)])
def test_what_the_network_finds_is_at_its_place_in_the_video(tmp_path, monkeypatch, wide, high):
    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(InferenceSession=Spots, SessionOptions=Spots.SessionOptions))
    frames, at = [], []
    for k in range(6):
        x, y = 40 + 20 * k, high - 60 - 30 * k
        f = np.full((high, wide, 3), 20, np.uint8)
        f[y - 6:y + 7, x - 6:x + 7] = 240
        frames.append(f), at.append((x, y))
    film(tmp_path / "walk.mp4", frames)
    told = []
    out = pose.follow(tmp_path / "walk.mp4", tmp_path / f"walk{pose.MADE}.csv", "network", told.append)
    names, got = pose.read(out)
    assert names == list(pose.PARTS) and got.shape == (6, 17, 3) and told == pytest.approx(np.arange(1, 7) / 6)
    assert np.abs(got[:, 3, :2] - at).max() < 8.5 and (got[:, :, 2] == 0.8).all()  # in the square; the less certain of both directions counts
    p = pose.Pose(out)
    assert p.film.path.name == "walk.mp4" and p.fps == 30 and not p.problems


def test_following_that_is_stopped_or_fails_leaves_nothing(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(InferenceSession=Spots, SessionOptions=Spots.SessionOptions))
    film(tmp_path / "walk.mp4", [np.full((48, 64, 3), 90, np.uint8)] * 5)

    def stop():
        raise InterruptedError
    with pytest.raises(InterruptedError):
        pose.follow(tmp_path / "walk.mp4", tmp_path / "out.csv", "network", wait=stop)
    with pytest.raises(ValueError, match="17 body parts"):
        pose.follow(tmp_path / "walk.mp4", tmp_path / "out.csv", "wrong")
    assert [p.name for p in tmp_path.iterdir()] == ["walk.mp4"]
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    with pytest.raises(ValueError, match="uv sync --extra behaviour-camera"):
        pose.follow(tmp_path / "walk.mp4", tmp_path / "out.csv", "network")


# ------------------------------------------------------------------ lined up
def write_csv(path, n=20):
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows([["scorer", *["net"] * 3], ["bodyparts", *["nose"] * 3], ["coords", "x", "y", "likelihood"], *([k, k, 2 * k, 0.9] for k in range(n))])


def test_a_marker_for_each_slice_counts_once_for_a_volume():
    slices = 4 + 0.05 * np.arange(40 * 100)
    name, at = together.pulses_of({"T  1": slices, "beat": np.cumsum(np.full(80, 0.9))}, 2.0, 100)
    assert name == "T  1" and len(at) == 100 and at[:3] == pytest.approx([4, 6, 8])
    assert together.pulses_of({"T  1": slices[:2000]}, 2.0, 100) is None  # half of the volumes: these are not its pulses
    assert together.pulses_of({"a": np.zeros(9), "b": np.arange(3)}, 2.0, 100) is None
    put = []
    source = SimpleNamespace(markers={"R128": 1 + 2.0 * np.arange(95)}, put=lambda *a: put.append(a))
    assert len(together.by_pulses(source, 2.0, 100)) == 95 and "5 volumes have no pulse" in put[0][2] and not put[0][3]


@pytest.fixture
def cfg(tmp_path):
    from pyris.engine.viewer import Viewer
    return Viewer("Anna", tmp_path / "viewer").cfg


def saved(path, markers, rate=250.0, seconds=60):
    mne, made = raw(np.random.default_rng(0).normal(0, 1e-5, (4, int(seconds * rate))), rate, TEN[:4], "eeg")
    made.set_annotations(mne.Annotations([s for s, _ in markers], 0, [n for _, n in markers]))
    made.save(path, verbose="ERROR")
    return str(path)


def read(cfg, *more):
    """The sources of what was chosen. together.sources() takes the files themselves since pull request 718, before it the key of the recording."""
    by_files = "files" in inspect.signature(together.sources).parameters
    return together.sources(together.items(cfg, "key"), *more) if by_files else together.sources("key", cfg, *more)


def test_a_video_is_put_to_the_pulses_of_its_camera(tmp_path, cfg):
    file = saved(tmp_path / "a_raw.fif", [(5 + 0.1 * k, "frame") for k in range(20)] + [(9.0, "go")])
    write_csv(tmp_path / "walkDLC.csv")
    write_csv(tmp_path / "longDLC.csv", 30)
    videos = [{"path": str(tmp_path / f"{n}DLC.csv"), "how": "images", "marker": m} for n, m in (("walk", "frame"), ("long", "frame"), ("walk", "gone"))]
    together.keep(cfg, "key", [{"path": file, "how": "event", "marker": "go", "at_s": 2.0}, *videos, {"path": file, "how": "event", "marker": "gone"}])
    (e, walk), problems = read(cfg, [])
    assert e.offset_s == pytest.approx(-7.0) and "its first go" in e.words
    assert walk.span == pytest.approx((-2.0, -0.1), abs=0.003)
    assert len(problems) == 3 and "20 pulses (frame) for 30 images" in " ".join(problems) and "no signal has the marker gone" in " ".join(problems) and "it has no marker gone" in problems[0]


def test_artefacts_that_cannot_be_taken_out_are_said_and_the_eeg_is_shown(tmp_path, cfg):
    file = saved(tmp_path / "a_raw.fif", [(2.0 * k, "R128") for k in range(28)])
    for markers, words in (("R128", "250 samples per second are too few"), ("other", "it has no scanner pulses")):
        together.keep(cfg, "key", [{"path": file, "how": "pulses", "marker": markers, "scanner": True}])
        (e,), problems = read(cfg, [], 2.0, 28)
        assert e.samples == 15000 and words in " ".join(problems)
    together.keep(cfg, "key", [{"path": file, "how": "pulses"}])
    (e,), problems = read(cfg, [])
    assert not problems and not e.exact and "not of a scanner" in e.words
    together.file_of(cfg).write_text("[1, 2]")
    assert together.items(cfg, "key") == []  # a damaged file of choices is as none


def test_files_that_bids_names_alike_are_found(tmp_path):
    func, beside = tmp_path / "sub-1" / "func", tmp_path / "sub-1" / "eeg"
    func.mkdir(parents=True), beside.mkdir()
    image = func / "sub-1_task-a_acq-x_bold.nii.gz"
    image.write_bytes(b""), (beside / "sub-1_task-a_eeg.edf").write_bytes(b""), (beside / "sub-1_task-b_eeg.edf").write_bytes(b"")
    write_csv(func / "sub-1_task-a_acq-x_boldDLC.csv")
    assert [(i["path"], i["how"]) for i in together.beside(str(image))] == [(str(beside / "sub-1_task-a_eeg.edf"), "pulses"), (str(func / "sub-1_task-a_acq-x_boldDLC.csv"), "hand")]
    (tmp_path / "task-a_events.tsv").write_text("onset\tduration\tvalue\n1.5\tn/a\t7\n4\t2\t7\n3\t1\tn/a\nn/a\t1\t7\n")
    rows = {r.name: r for r in together.events_beside(str(image))}
    assert rows["7"].on.tolist() == [1.5, 4] and rows["7"].off.tolist() == [1.5, 6] and rows["event"].off.tolist() == [4]
    assert together.events_beside(str(func / "gone_bold.nii")) == [] and together.beside("S1-T350012") == []
