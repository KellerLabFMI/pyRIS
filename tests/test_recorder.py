"""Changing files during a recording: every frame once, in order, in the right file, and losses are found."""

import csv
import time

import numpy as np
import pytest

from pyris.engine.exposure_log import BLANK
from pyris.engine.recorder import Recorder
from pyris.engine.widfile import WidReader


def _part(tmp_path, index, n_out=1):
    return {"index": index, "lost_file": str(tmp_path / f"lost{index}.txt"), "outputs": [{"wid": str(tmp_path / f"p{index}_c{k}.wid"),
                                         "wii": str(tmp_path / f"p{index}_c{k}.wii"),
                                         "frames_csv": str(tmp_path / f"p{index}_c{k}_frames.csv")}
                                        for k in range(n_out)]}


def _recorder(tmp_path, per_file, n_out=1, **kw):
    sent, infos = [], {}
    r = Recorder(_part(tmp_path, 0, n_out), per_file, 100, lambda kind, d: sent.append((kind, d)),
                 lambda path, extra: infos.update({path: extra}), **kw)
    return r, sent, infos


def _frame(v):
    return np.full((4, 6), v, dtype=np.uint16)


@pytest.mark.parametrize("n_out", [1, 2])
def test_files_follow_without_a_gap(tmp_path, n_out):
    r, sent, infos = _recorder(tmp_path, 10, n_out, done_marker=True)
    for i in (1, 2):
        r.add_part(_part(tmp_path, i, n_out))
    for c in range(25 * n_out):
        r.put(c % n_out, _frame(c), {"frame": c // n_out, "counter": c + 1, "arrival": c * 0.01, "status": "ok"})
    r.close()
    assert r.error is None and r.written == [25] * n_out
    done = [d for kind, d in sent if kind == "part_done"]
    assert [d["written_per_channel"] for d in done] == [[10] * n_out, [10] * n_out, [5] * n_out]
    assert all(d["lost"] == 0 and d["gaps"] == 0 for d in done)
    for k in range(n_out):
        values = []
        for i in range(3):
            w = WidReader(tmp_path / f"p{i}_c{k}.wid")
            values += [int(w.frame(j)[2, 2]) for j in range(len(w))]
            assert (tmp_path / f"p{i}_c{k}.wid.done").read_text() == str(len(w))
        assert values == list(range(k, 25 * n_out, n_out))
    assert not list(tmp_path.glob("*_frames.csv")) and not list(tmp_path.glob("lost*.txt"))  # nothing was lost


def test_frames_csv_only_of_the_file_that_lost_some(tmp_path):
    r, sent, _ = _recorder(tmp_path, 10, 2)
    r.add_part(_part(tmp_path, 1, 2))
    r.add_part(_part(tmp_path, 2, 2))
    counter = 0
    for c in range(60):
        i, k = c // 2, c % 2
        blank = (i, k) == (13, 1)
        counter += 2 if (i, k) == (15, 0) else 0 if blank else 1  # one is missing before frame 15
        r.put(k, _frame(c), {"frame": i, "counter": "" if blank else counter, "arrival": "" if blank else c * 0.01,
                             "status": BLANK if blank else "ok"})
    r.close()
    assert r.error is None and [d["lost"] for kind, d in sent if kind == "part_done"] == [0, 1, 0]
    assert sorted(p.name for p in tmp_path.glob("*_frames.csv")) == ["p1_c0_frames.csv", "p1_c1_frames.csv"]
    with open(tmp_path / "p1_c1_frames.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [int(x["frame"]) for x in rows] == list(range(10)) and [x["status"] for x in rows].index("blank") == 3
    assert not list(tmp_path.glob("lost*.txt"))


def test_lost_frames_are_on_the_disk_while_it_runs(tmp_path):
    r, *_ = _recorder(tmp_path, 100)
    for i in range(20):
        r.put(0, _frame(i), {"frame": i, "counter": i + (i > 7), "arrival": i * 0.01, "status": "ok"})
    end = time.time() + 5
    while (tmp_path / "lost0.txt").read_text() != "8\n" and time.time() < end:
        time.sleep(0.01)
    assert (tmp_path / "lost0.txt").read_text() == "8\n"
    r.close()
    assert not (tmp_path / "lost0.txt").exists() and (tmp_path / "p0_c0_frames.csv").exists()


@pytest.mark.parametrize("saved", [0, 1])
def test_a_channel_that_is_not_saved_leaves_no_gap(tmp_path, saved):
    """Two channels on one camera, one of them only shown: its frames are not written, and are not taken for lost ones."""
    r, sent, _ = _recorder(tmp_path, 10)
    for i in (1, 2):
        r.add_part(_part(tmp_path, i))
    for c in range(50):
        lost = c > 41  # one frame, in the last file
        r.put(0 if c % 2 == saved else None, _frame(c) if c % 2 == saved else None,
              {"frame": c // 2, "counter": c + 1 + lost, "arrival": c * 0.01, "status": "ok"})
    r.close()
    done = [d for kind, d in sent if kind == "part_done"]
    assert r.error is None and r.written == [25]
    assert [d["written_per_channel"] for d in done] == [[10], [10], [5]]
    assert [d["lost"] for d in done] == [0, 0, 1]
    values = []
    for i in range(3):
        w = WidReader(tmp_path / f"p{i}_c0.wid")
        values += [int(w.frame(j)[2, 2]) for j in range(len(w))]
    assert values == list(range(saved, 50, 2))


def test_losses_belong_to_their_file(tmp_path):
    r, sent, _ = _recorder(tmp_path, 10)
    for i in (1, 2):
        r.add_part(_part(tmp_path, i))
    counter = 0
    for i in range(30):
        counter += 3 if i == 20 else 1  # two frames lost between file 2 and file 3
        blank = i in (3, 4)
        r.put(0, _frame(i), {"frame": i, "counter": "" if blank else counter, "arrival": "" if blank else i,
                             "status": BLANK if blank else "ok"})
    r.close()
    checked = [d for kind, d in sent if kind == "part_checked"]
    assert [d["lost"] for d in checked] == [2, 0, 2]
    assert r.lost == 4  # over the whole recording
    assert [d["first_bad"] for kind, d in sent if kind == "part_done"][2] == 0


def test_triggers_without_an_image_count_as_lost_also_when_the_camera_skipped_no_number(tmp_path):
    """The engine ends a recording by this number. A blank image stands in for each, and the .wii says how many."""
    r, _, infos = _recorder(tmp_path, 10, 2)
    counter = 0
    for c in range(20):
        blank = c in (4, 5, 9)
        counter += not blank
        r.put(c % 2, _frame(0 if blank else c), {"frame": c // 2, "counter": "" if blank else counter, "arrival": "", "status": BLANK if blank else "ok"})
    r.close()
    assert r.lost == 3 and r.written == [10, 10]
    said = {k: infos[str(tmp_path / f"p0_c{k}.wii")] for k in (0, 1)}
    assert [(said[k]["Frames_saved"], said[k]["Frames_blank"], said[k]["Frames_missing_camera_counter"]) for k in (0, 1)] == [(10, 1, 0), (10, 2, 0)]


def test_the_engine_is_asked_and_can_be_late(tmp_path):
    r, sent, _ = _recorder(tmp_path, 5)
    for i in range(7):
        r.put(0, _frame(i), {"frame": i, "counter": i, "arrival": i, "status": "ok"})
    time.sleep(0.3)
    assert r.written == [5] and r.error is None  # waits, frames stay in the queue
    assert ("part_wanted", {"unit": 1}) in sent
    r.add_part(_part(tmp_path, 1))
    r.close()
    assert r.error is None and len(WidReader(tmp_path / "p0_c0.wid")) == 5 and len(WidReader(tmp_path / "p1_c0.wid")) == 2


@pytest.mark.parametrize("told", [True, False])
def test_without_a_stack_id_it_goes_on_in_the_same_file(tmp_path, told):
    """told: the engine says so. False: nothing is heard of it."""
    r, sent, infos = _recorder(tmp_path, 5, 2)
    r.WAIT_S = 10 if told else 0.2
    if told:
        r.add_part({"index": 0, "unit": 1, "goes_on": True, "outputs": [{"wii_extra": {"Frames_planned": 10}}] * 2})
    third = {**_part(tmp_path, 1, 2), "unit": 2, "first": 10}
    r.add_part(third)
    for c in range(24):  # frame 7 is lost
        r.put(c % 2, _frame(c), {"frame": c // 2, "counter": c + 1 + 2 * (c >= 14), "arrival": c, "status": "ok"})
    r.close()
    assert r.error is None and r.written == [12, 12]
    assert (("part_kept", {"unit": 1}) in sent) != told
    done = [d for kind, d in sent if kind == "part_done"]
    assert [d["written_per_channel"] for d in done] == [[10, 10], [2, 2]] and [d["lost"] for d in done] == [2, 0]
    for k in range(2):
        values = [int(w.frame(j)[2, 2]) for i in (0, 1) for w in [WidReader(tmp_path / f"p{i}_c{k}.wid")] for j in range(len(w))]
        assert values == list(range(k, 24, 2))
    with open(tmp_path / "p0_c1_frames.csv", newline="") as f:
        assert [int(x["frame"]) for x in csv.DictReader(f)] == list(range(10))
    assert not told or infos[str(tmp_path / "p0_c0.wii")]["Frames_planned"] == 10


def test_an_answer_that_comes_too_late_changes_nothing(tmp_path):
    r, sent, _ = _recorder(tmp_path, 5)
    r.WAIT_S = 0.1
    for i in range(7):
        r.put(0, _frame(i), {"frame": i, "counter": i, "arrival": i, "status": "ok"})
    time.sleep(0.6)
    r.add_part(_part(tmp_path, 1))
    r.close()
    assert r.error is None and len(WidReader(tmp_path / "p0_c0.wid")) == 7 and not (tmp_path / "p1_c0.wid").exists()
