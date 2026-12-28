"""The aligned copy of a widefield recording: all channels the same way round. The recorded files are not touched."""

import csv
import datetime

import numpy as np
import pytest
from test_coregister import TRUE, entry, opened, recorded, until  # noqa: F401  fixtures

from pyris.engine import aligned, combine, coregister as c
from pyris.engine.playback import Recording, find_recordings
from pyris.engine.recorded import files_of
from pyris.engine.widfile import WidReader, WidWriter, decode_pco_timestamp, encode_pco_timestamp, write_wii


@pytest.fixture(autouse=True)
def small_disk(monkeypatch):
    monkeypatch.setattr(aligned.Aligned, "reserve_gb", 0)


def all_files(folder) -> dict:
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def made(rec, flips, records=None):
    copy = aligned.Aligned(rec, flips, records).start()
    copy._thread.join(60)
    assert copy.finished, copy.error
    return copy


def test_only_flipped_changes_no_count(tmp_path):
    """Two regions of different size, with the time of the camera in the first pixels."""
    rng, when, frames = np.random.default_rng(0), datetime.datetime(2026, 12, 28, 15, 40, 1, 250), {}
    for name, shape in (("ch525", (20, 30)), ("ch610", (24, 32))):
        w = WidWriter(tmp_path / f"S1-T7_{name}.wid")
        frames[name] = [rng.integers(200, 60000, shape).astype(np.uint16) for _ in range(3)]
        for k, frame in enumerate(frames[name]):
            encode_pco_timestamp(frame, k + 1, when)
            w.write(frame)
        w.close()
        write_wii(tmp_path / f"S1-T7_{name}.wii", 25, 36, (8, 4, shape[1], shape[0]), shape, {"Bits_per_pixel": 16})
        with open(tmp_path / f"S1-T7_{name}_frames.csv", "w", newline="") as f:
            csv.writer(f).writerows([["status"], ["ok"], ["blank"], ["ok"]])
    before = all_files(tmp_path)
    copy = made(Recording(find_recordings(tmp_path)[0]), [(False, False), (True, True)])
    assert all(p.read_bytes() == data for p, data in before.items())
    for name, turn in (("ch525", 1), ("ch610", -1)):
        got = WidReader(tmp_path / f"S1-T7-aligned_{name}.wid")
        assert len(got) == 3
        for k, frame in enumerate(frames[name]):
            assert decode_pco_timestamp(got.frame(k)) == {"counter": k + 1, "time": when}
            assert (got.frame(k)[1:-1] == frame[::turn, ::turn][1:-1]).all() and (got.frame(k)[-1, :-14] == frame[::turn, ::turn][-1, :-14]).all()
    rec = Recording(next(r for r in find_recordings(tmp_path) if r["base"] == copy.base))
    assert rec.problems == [] and rec.fps == 25 and rec.movies[1].info["Aligned_from"] == "S1-T7_ch610.wid" and rec.movies[1].blank.tolist() == [False, True, False]
    assert rec.alignment == {}  # flipped is not aligned
    # it is no part of the recording, for the files of it and for its .h5, and another one gets another name
    assert not any("aligned" in p.name for p in files_of("S1-T7", [tmp_path]))
    assert not any("aligned" in name for name in combine.collect("S1-T7", [tmp_path], [], tmp_path).originals)
    assert made(Recording(find_recordings(tmp_path, base="S1-T7")[0]), [(True, False)] * 2).base == "S1-T7-aligned-b"


@pytest.mark.parametrize("flip", [(False, False), (True, False), (False, True)])
def test_aligned_channels_lie_on_the_first(recorded, flip):  # noqa: F811
    rec = Recording(entry(recorded))
    rec.align({"ch610": TRUE})
    made(rec, [flip, flip])
    a, b = (WidReader(recorded / f"S1-T1-aligned_{n}.wid").frame(1).astype(float) for n in ("ch525", "ch610"))
    assert a.shape == b.shape and (a == rec.movies[0].frame(1)[::-1 if flip[1] else 1, ::-1 if flip[0] else 1]).all()
    inside = np.s_[40:-40, 40:-40]
    assert np.abs(a - b)[inside].max() < 0.08 * a.max() and np.corrcoef(a[inside].ravel(), b[inside].ravel())[0, 1] > 0.99
    again = Recording(find_recordings(recorded, base="S1-T1-aligned")[0])
    assert again.alignment["ch610"] == pytest.approx(c.SAME)


def test_it_ends_without_a_trace(recorded, monkeypatch):  # noqa: F811
    before, held = all_files(recorded), []
    copy = aligned.Aligned(Recording(entry(recorded)), [(True, False)] * 2, waits=lambda: held.append(1) or True).start()
    until(lambda: held)
    copy.stop()
    assert not copy.running() and not copy.finished and all_files(recorded) == before
    monkeypatch.setattr(aligned.Aligned, "reserve_gb", 1e9)
    copy = aligned.Aligned(Recording(entry(recorded)), [(True, False)] * 2).start()
    copy._thread.join(20)
    assert "the copy needs" in copy.error and all_files(recorded) == before


def test_the_button(opened, recorded):  # noqa: F811
    page = opened
    until(lambda: page.panels[1].flip == (True, False))
    line = page.aligned_copy
    assert line.button.isVisible() and line.button.isEnabled() and not line.isVisible()
    page.panels[1].flip_btns[0].click()  # as the camera saw them, both
    assert not line.button.isEnabled() and "as they were recorded" in line.button.toolTip()
    page.panels[1].flip_btns[0].click()
    line.button.click()
    assert line.isVisible()
    until(lambda: line.button.text() == "Show it")
    assert "is written" in line.status._label.text()
    line.button.click()
    until(lambda: page._rec is not None and page._rec.base == "S1-T1-aligned")
    assert not line.button.isVisible() and all(p.flip == (False, False) for p in page.panels[:2]) and page._way_search is None and not page._ways_wanted
