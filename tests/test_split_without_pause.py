"""One auxiliary file for each file of images while the scan goes on (scanner.file_gap_ms): the start signal drops for a moment, some images late, and
the recorder counts the movements of the galvo, so that each of its files begins with image 1 (auxrec/movements.py)."""

import json
from pathlib import Path

import numpy as np
import pytest
from test_auxrec import ach, config, read_lvd, run, until  # noqa: F401  run is a fixture
from test_twophoton_faults import make
from test_twophoton_restart import run_of, signal_of, to_the_end  # noqa: F401  run_of is a fixture

from pyris.engine import stackid
from pyris.engine.auxrec.splitter import Splitter
from pyris.engine.twophoton.binfile import BinReader
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.scan import make_plan, waveforms_of

FPS = 58.7  # no whole number of samples


def frame_times(v):
    """As the lab's analysis does it (get_frame_times.m of calliope), counted from 0: when each image began."""
    high = np.flatnonzero(v > 0.75 * v.max())
    ends = high[np.flatnonzero(np.diff(high) > 10)].astype(float)
    period, first = np.median(np.diff(ends)), float(np.flatnonzero(v < 0.5 * v.min())[0])
    if abs(first - ends[0]) > period:
        first = ends[0] - period
    ends += first - ends[0]
    return np.append(ends, ends[-1] + period)


def galvo(n, rate, begin_s, rest, end_s=1e9, fps=FPS):
    """Volts of the frame galvo: at rest, then from begin_s on one movement for each image, with a quick way back at its start."""
    at = (np.arange(n) / rate - begin_s) * fps
    phase = at % 1
    v = np.where(phase < 0.06, 1.75 - 3.5 * phase / 0.06, -1.75 + 3.5 * (phase - 0.06) / 0.94)
    v[(at < 0) | (np.arange(n) / rate > end_s)] = rest
    return v + np.random.default_rng(1).normal(0, 0.01, n)


def split(files, late_s, rate=1000.0, rest=1.75, block=50, pre=1.0, tell=True, spoil=None, plan=None):
    """The parts of a recording with so many images in each file; the signal drops for 10 ms so long after each change."""
    begin, n = 3.0, int((3.0 + sum(files) / FPS + 3) * rate)
    t, plan = np.arange(n) / rate, plan or np.concatenate([[0], np.cumsum(files)[:-1]]).tolist()
    changes = [begin + c / FPS for c in np.cumsum(files)]
    level = (t >= begin + 0.05) & (t < changes[-1])
    for change, late in zip(changes, late_s):
        level[(t >= change + late) & (t < change + late + 0.01)] = False
    v = galvo(n, rate, begin, rest, changes[-1] + 0.1)
    if spoil:
        spoil(v, t)
    data = np.column_stack([5.0 * level, v, np.arange(n)])
    s, got = Splitter(0, 2.0, round(pre * rate), round(rate), round(rate), 1, rate), {}
    for a in range(0, n, block):
        for what, part, *d in s.feed(data[a:a + block]):
            if what == "start":
                got[part] = []
                if tell:
                    s.images(part.rise, plan)
            elif what == "data":
                got[part].append(d[0])
    return [(p, np.concatenate(d)) for p, d in got.items()], [begin, *changes[:-1]], data


@pytest.mark.parametrize("rest", [0.0, 1.75])  # parked, or at the first volts of the scan
@pytest.mark.parametrize("rate, block", [(1000.0, 1), (1000.0, 50), (1000.0, 733), (10000.0, 500), (25000.0, 1250)])
def test_each_file_begins_with_its_first_image(rest, rate, block):
    if block == 1 and rest:
        pytest.skip("slow, and the same as with the other rest")
    files = [400, 523, 301]
    parts, begins, data = split(files, [0.02, 1.3], rate, rest, block)
    assert len(parts) == 3 and [p.counted for p, _ in parts] == [False, True, True] and not any(p.why for p, _ in parts)
    for (part, d), images, begin in zip(parts, files, begins):
        at = part.first + frame_times(d[:, 1])[:images]  # where the analysis looks for the images of this file
        true = (begin + np.arange(images) / FPS) * rate
        assert len(at) == images and np.abs(at - true).max() < 0.15 * rate / FPS  # the way back is a part of it
        assert np.array_equal(d, data[part.first:part.first + len(d)])
    for (a, x), (b, _) in zip(parts, parts[1:]):
        assert b.first <= b.rise and a.first + len(x) >= b.first + rate  # nothing is missing, and 1 s is in both


def test_a_file_that_went_on_because_there_was_no_stack_id():
    """No signal at the first change, so the second file begins with the third planned one."""
    parts, _, _ = split([700, 300], [0.05], plan=[0, 400, 700])
    assert len(parts) == 2 and parts[1][0].counted
    assert abs(parts[1][0].first - 1000 * (3 + 700 / FPS)) < 5


def still(v, t):
    v[(t > 6) & (t < 6.5)] = 0


@pytest.mark.parametrize("why, how", [("at rest", {"pre": 0.0}), ("evenly", {"spoil": still}), ("not said", {"plan": [0, 5000]}),
                                      ("up and down", {"spoil": lambda v, t: v.fill(0.0)})])
def test_what_cannot_be_counted_is_said_and_nothing_is_lost(why, how):
    parts, _, data = split([400, 600], [0.05], **how)
    (_, x), (b, y) = parts
    assert not b.counted and why in b.why
    assert b.first <= b.rise - round(1000 * how.get("pre", 1.0)) and np.array_equal(y, data[b.first:b.first + len(y)])


def test_a_signal_that_comes_too_late_is_not_counted():
    parts, _, _ = split([400, 900], [8.0])
    assert "too late" in parts[1][0].why


def test_without_a_word_of_the_main_everything_is_as_before():
    parts, _, _ = split([400, 300], [0.05], tell=False)
    b = parts[1][0]
    assert not b.counted and not b.why and b.first == b.rise - 1000


# ------------------------------------------------------------------ the Main
def test_the_scan_goes_on_and_the_line_drops_once_for_each_file(run_of):  # noqa: F811
    run, rig, told, saved = run_of([4, 4, 2], [])
    run.changes, run.gap_s = [], 0.001
    rig.scanner.blink = lambda s: rig.did.append("blink")
    run.writer.changed = 0
    while not run.ended:
        run.writer.changed = 0 if run.next < 4 else 1 if run.next < 8 else 2
        run.step()
    run.stop()
    assert saved == list(range(10)) and rig.did.count("scan") == 1 and rig.did.count("blink") == 2
    assert [d["index"] for k, d in told if k == "blinked"] == [1, 2] and not any(k == "between" for k, _ in told)


def test_a_drop_that_fails_leaves_the_shutter_open(run_of):  # noqa: F811
    run, rig, told, saved = run_of([2, 2], [])
    run.changes, run.gap_s = [], 0.001

    def fails(s):
        raise RuntimeError("the board is busy.")
    rig.scanner.blink, run.writer.changed = fails, 1
    to_the_end(run)
    assert saved == [0, 1, 2, 3] and rig.did[:3] == ["scan", "light", "light"] and any(k == "note" and "busy" in d for k, d in told)


@pytest.fixture
def engine(tmp_path):
    cfg = make(tmp_path)
    cfg["scanner"]["file_gap_ms"] = 60  # is seen by a test that looks every few ms
    cfg["digitizer"]["dark_ms"] = 60
    cfg["acquisition"]["duration_s"] = 2.5
    cfg["storage"]["max_file_min"] = 1 / 60
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def test_a_recording_without_a_pause(engine):
    e = engine
    changes, numbers = signal_of(e)
    details = sorted((json.loads(p.read_text(encoding="utf-8")) for p in Path(e.cfg["save_folder"]).glob("*_acq.json")), key=lambda m: m["stack_id"])
    assert len(details) == 3 and not any(m["result"]["problems"] for m in details)
    assert numbers == [m["stack_id"] for m in details]
    assert all(up[0] - down[0] < 0.5 for down, up in zip(changes[2::2], changes[3::2]))
    counts = [m["frames_per_channel"] for m in details]
    assert counts == [BinReader(m["files"]["ch525"]).total for m in details] and all(m["result"]["lost_frames"] == 0 for m in details if "lost_frames" in m["result"])
    assert e.read_leader()["movements"] == [0, counts[0], counts[0] + counts[1]]
    assert not any(m["recording"]["scan_of_its_own"] for m in details)
    assert "dark_images" not in details[0]["recording"] and all(0 <= m["recording"]["dark_images"][0] <= m["recording"]["dark_images"][1] for m in details[1:])


def test_where_it_does_not_apply_there_is_still_the_pause(engine):
    cfg, scan = engine.cfg, make_plan(engine.cfg)
    assert engine.blinks(cfg, scan)
    cfg["scanner"]["file_gap_ms"] = 0
    assert not engine.blinks(cfg, scan)
    for wrong in (-1, 1000):
        cfg["scanner"]["file_gap_ms"] = wrong
        with pytest.raises(ValueError, match="file_gap_ms"):
            engine.blinks(cfg, scan)


# ------------------------------------------------------------------ both together, from the voltages of the scanner to the files
@pytest.mark.parametrize("delay", [0, 4])  # as on rig4-2p: the voltage is given some lines earlier
def test_from_the_waveform_of_the_scanner_to_the_files_of_the_recorder(run, tmp_path, delay):  # noqa: F811
    main = make(tmp_path)
    main["acquisition"]["roi"], main["scan"]["regions"], main["scanner"]["galvo_delay_lines"] = None, False, delay  # the full field, 12 kHz
    main["scan"]["resonance_hz"] = 12000
    plan = make_plan(main)
    wave, line_hz, fps = waveforms_of(main, plan)["galvo_y"], plan.line_rate_hz, plan.scan_rate_hz
    images, begin = 240, 4.0
    second = begin + images / fps

    def high(i):
        t = i / 1000
        return (t >= begin + 0.03) & (t < begin + 2 * images / fps) & ~((t >= second + 0.04) & (t < second + 0.05))

    def wires(name, t):
        lines = np.floor((t - begin) * line_hz).astype(int)
        return np.where(lines < 0, wave[0], wave[lines % len(wave)]) if name == "FrameGalvo" else None
    cfg = config(tmp_path, speed=2.0)
    cfg["channels"][1] = {"name": "FrameGalvo", "input": "ai1", "key": "analog"}
    e = run(cfg, listen=False)
    e.device.high, e.device._wires = high, wires
    file = tmp_path / "current.json"
    e.device.leader = lambda: stackid.read_current(file)
    e.listen()
    until(lambda: e.follower.known)
    stackid.write_current(file, "S1-T70", "rig", [70], movements=[0, images])
    until(lambda: e.state == "recording")
    stackid.write_current(file, "S1-T70", "rig", [70, 71], movements=[0, images])
    until(lambda: len(e.recordings) == 2, 40)
    assert [(r["base"], r["problems"]) for r in e.recordings] == [("S1-T70", []), ("S1-T71", [])]
    data = [read_lvd(tmp_path / "data" / f"S1-T{n}.lvd")[1] for n in (70, 71)]
    before = [int(ach(tmp_path / "data" / f"S1-T{n}.ach")["pyris.samples_before_trigger"].strip('"')) for n in (70, 71)]
    assert before[0] == 1000 and 45 <= before[1] <= 55
    rises = [1000 * (begin + 0.03), 1000 * (second + 0.05)]
    for d, b, rise, start in zip(data, before, rises, (begin, second)):
        first = rise - b + frame_times(d[:, 1])[0]  # sample of the board at which the analysis finds image 1
        assert abs(first - 1000 * start) < 3
