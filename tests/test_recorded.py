"""Every file of a recording is found and called by what it is, whichever program wrote it."""

import tempfile
from pathlib import Path

import numpy as np
import pytest

from pyris.engine import recorded
from pyris.engine.files import stack_id_of
from pyris.engine.playback import Player, Recording, find_recordings


def found_of(base, *folders):
    """What Playback finds in these folders. Each file of the recording has to be there, and to be known."""
    got = recorded.everything(base, folders)
    there = {p for f in folders for p in Path(f).rglob(f"{base}[._]*")}
    assert set(got.files) == there and there
    names = {p.name for p in there}
    assert not [n for n in names if recorded.what_is(n, names) == recorded.OTHER] and {recorded.base_of(n) for n in names} == {base}
    if stack_id_of(base) is not None:
        comes_back(base, folders)
    return got


def comes_back(base, folders):
    """All files of the recording go into one .h5 (combine.py), and out of it again as they were."""
    from pyris.engine import combine
    with tempfile.TemporaryDirectory() as out:
        made = combine.combine(base, folders, out, say=lambda text: None, images=True)
        back = {p.name: p.read_bytes() for p in combine.restore(made, Path(out) / "back", say=lambda text: None)}
        originals = {p.name: p.read_bytes() for f in folders for p in recorded.files_of(base, [f])}
        videos = {n for n in originals if n.endswith(".avi")}
        assert back == {n: b for n, b in originals.items() if n not in videos and not (n.endswith(".h5") and n[:-3] + ".wid" in originals)}
        assert all((Path(out) / n).read_bytes() == originals[n] for n in videos)


NAMES = {name: words for name, words in [
    ("S1-T350012_ch525.wid", "Images, ch525"), ("S1-T350012_ch525.h5", "Images, ch525, compressed copy"), ("S1-T350012.h5", "All files of the recording in one"), ("S1-T350012_config.h5", "Fibers: settings, ROIs and trials"),
    ("S1-T350012_DIt.npy", "Digital inputs, EEG"), ("S1-T350012_LFP_DIt.npy", "Digital inputs, LFP"), ("S1-T350012_LFP.npy", "Time of every sample, LFP"),
    ("S1-T350012_patch_estim.csv", "Pulses given with the patch"), ("S1-T350012_estim.csv", "Pulses of the stimulation"),
    ("S1-T350012_ch1_frames.csv", "Lost and blank images"), ("S1-T350012.lvd", "Raw data, auxiliary recorder"),
    ("S1-T350012_acq.json", "All details of the recording"), ("S1-T350012_rois.json", "ROIs, and where the stage was"), ("S1-T350012_stim.csv", "Laser pulses"),
    ("S1-T350012_photometry.csv", "Fibre photometry: every pulse of light"),
    ("S1-T350012_eye.avi", "Images of the behaviour camera, eye"), ("S1-T350012_face_repaired.avi", "Images of the behaviour camera, face"),
    ("S1-T350012.eyeR", "Images of the behaviour camera, eyeR, uncompressed"),
    ("S1-T350012_eyeR_times.csv", "Time of every image of the behaviour camera, eyeR"),
    ("S1-T350012_eye_points.csv", "Body parts and pupil, eye"), ("S1-T350012_eye_tracked.csv", "Body parts and pupil, followed again after the recording, eye"),
    ("S1-T350012_eye_stim.csv", "Pulses at the inputs of the behaviour camera, eye"), ("S1-T350012_eye.json", "Details of the behaviour camera, eye")]}


@pytest.mark.parametrize("name, words", NAMES.items())
def test_the_names(name, words):
    assert recorded.what_is(name) == words and recorded.base_of(name) == "S1-T350012"


def test_a_recording_without_a_stack_id_keeps_its_date_and_time():
    names = {f"behaviour_20261225_043100_2{ending}" for ending in ("_eye.avi", "_eye_repaired.avi", ".eye", "_eye_times.csv", "_eye_points.csv", "_eye.json")}
    assert {recorded.base_of(name) for name in names} == {"behaviour_20261225_043100_2"}


def test_a_file_that_is_not_known_is_listed_too(tmp_path):
    for name in ("S1-T5_ch525.wid", "S1-T5_notes.docx", "S1-T51_ch525.wid", "S1-T5.lvd"):
        (tmp_path / name).write_bytes(b"")
    assert [(p.name, recorded.what_is(p.name)) for p in recorded.files_of("S1-T5", [tmp_path, tmp_path / "nowhere"])] == [
        ("S1-T5_ch525.wid", "Images, ch525"), ("S1-T5.lvd", "Raw data, auxiliary recorder"), ("S1-T5_notes.docx", recorded.OTHER)]


ESTIM = "module,signal,on_s,off_s,shape,volts,current_ua\n"


def test_the_stimulation_of_all_computers_is_there_once(tmp_path):
    a, b = tmp_path / "records" / "0", tmp_path / "aux_data"
    for f in (a, b):
        f.mkdir(parents=True)
        (f / "S1-T5_estim.csv").write_text(ESTIM + "tms,trigger,1.0,1.1,ttl,,\n")  # both know of it
    with open(b / "S1-T5_estim.csv", "a") as f:
        f.write("sound,trigger,3.0,4.0,ttl,,\n")
    (a / "S1-T5_LFP_estim.csv").write_text(ESTIM + "dbs,A1-2,2.0,2.2,biphasic,,-80\n")
    rows = recorded.stimulation("S1-T5", [tmp_path / "records", b], [])
    assert [(r.name, list(r.on)) for r in rows] == [("TMS", [1.0]), ("Sound", [3.0])]  # without its raw data nobody knows of the LFP


def test_stimulation_alone_is_a_recording(tmp_path):
    (tmp_path / "S1-T5_estim.csv").write_text(ESTIM + "tms,trigger,1.0,1.1,ttl,,\ntms,trigger,8.0,8.5,ttl,,\n")
    look = lambda rec: recorded.everything(rec.base, [rec.folder])  # noqa: E731
    rec = Recording.from_file(tmp_path / "S1-T5_estim.csv", look=look)
    assert rec.movies == [] and rec.start_s == 0 and rec.n / rec.fps == 8.5 and rec.time(rec.index(3.0)) == 3.0
    with pytest.raises(ValueError, match="no images, no signals and no stimulation of S1-T6"):
        Recording({"base": "S1-T6", "folder": str(tmp_path), "channels": {}}, look=look)
    with pytest.raises(ValueError, match="no movie files"):
        Recording({"base": "S1-T5", "folder": str(tmp_path), "channels": {}})
    assert find_recordings(tmp_path, signals=True) == []  # only what has images or signals is listed


def test_a_fault_in_one_file_leaves_the_others(tmp_path):
    from test_ephys_traces import eeg
    eeg(tmp_path)
    (tmp_path / "S1-T5_estim.csv").write_text("no,such,columns\n1,2,3\n")
    (tmp_path / "S1-T5_DIt.npy").write_bytes(b"damaged")
    got = recorded.everything("S1-T5", [tmp_path], seconds=10.0)
    assert len(got.sources) == 1 and got.sources[0].words.endswith("and its end") and len(got.files) == 6
    assert [p.split(":")[0] for p in got.problems] == ["the stimulation cannot be read", "the events of the EEG cannot be read"]


def test_a_fiber_recording_without_rois_has_no_fault(tmp_path):
    from pyris.engine.fiber.fiberfile import AuxWriter, now_text
    AuxWriter(tmp_path / "S1-T5_aux.h5", "S1-T5", 50.0, now_text()).close()
    got = recorded.everything("S1-T5", [tmp_path], seconds=1.0)
    assert not got.sources and not got.problems and len(got.files) == 1


def test_nothing_is_looked_for_while_something_is_recorded(tmp_path):
    import time
    from test_ephys_traces import eeg
    eeg(tmp_path)
    busy = [True]
    look = recorded.Look("S1-T5", [tmp_path], busy=lambda: busy[0])
    player = Player(gentle=lambda: busy[0])
    player.look = lambda rec: recorded.everything(rec.base, [rec.folder])
    try:
        player.open({"base": "S1-T5", "folder": str(tmp_path), "channels": {}})
        time.sleep(0.7)
        assert look.take() is None and player.recording is None and player.opening
        busy[0] = False
        end = time.monotonic() + 10
        while not look.done or player.recording is None:
            assert time.monotonic() < end
            time.sleep(0.01)
        assert len(look.take().sources) == 1 and look.take() is None and np.isclose(player.recording.n / player.recording.fps, 20)
    finally:
        player.shutdown()
