"""Changing files during a recording: every frame once, in order, in the right file, and losses are found."""

import csv
import time

import numpy as np
import pytest

from pyris.engine.exposure_log import BLANK
from pyris.engine.recorder import Recorder
from pyris.engine.widfile import WidReader


def _part(tmp_path, index, n_out=1):
    return {"index": index, "outputs": [{"wid": str(tmp_path / f"p{index}_c{k}.wid"),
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
        values, frames = [], []
        for i in range(3):
            w = WidReader(tmp_path / f"p{i}_c{k}.wid")
            values += [int(w.frame(j)[2, 2]) for j in range(len(w))]
            assert (tmp_path / f"p{i}_c{k}.wid.done").read_text() == str(len(w))
            with open(tmp_path / f"p{i}_c{k}_frames.csv", newline="") as f:
                frames.append([int(x["frame"]) for x in csv.DictReader(f)])
        assert values == list(range(k, 25 * n_out, n_out))
        assert frames == [list(range(10)), list(range(10)), list(range(5))]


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


def test_late_and_missing_next_file(tmp_path):
    r, sent, _ = _recorder(tmp_path, 5)
    for i in range(7):
        r.put(0, _frame(i), {"frame": i, "counter": i, "arrival": i, "status": "ok"})
    time.sleep(0.3)
    assert r.written == [5] and r.error is None  # waits, frames stay in the queue
    r.add_part(_part(tmp_path, 1))
    r.WAIT_S = 0.2
    for i in range(7, 12):  # a third file is never announced
        r.put(0, _frame(i), {"frame": i, "counter": i, "arrival": i, "status": "ok"})
    r.close()
    assert r.written == [10] and "stack ID" in r.error
    assert len(WidReader(tmp_path / "p1_c0.wid")) == 5
