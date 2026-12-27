"""The ephys starts the recordings, and the imaging on the other computer follows some tenths of a second later: its start trigger tells where the images
begin and end in the files, and Playback lines up by it."""

import json

import numpy as np
import pytest
from test_electrical_recording import DBS, armed, told_how_late
from test_electrodes import make, until  # noqa: F401
from test_ephys_files import SECOND, about, begin, ended, goes_on

from pyris.drivers.lines.simulated import SimulatedLines
from pyris.engine.auxrec.splitter import Part
from pyris.engine.ephys import oefile, trace
from pyris.engine.ephys.detectors import DEFAULTS
from pyris.engine.ephys.device import CATCH_UP_S
from pyris.engine.ephys.images import Images
from pyris.engine.recorded import everything

RATE = 30000
LATER = {"follows_s": 0.3, "first_s": 1000.0}  # after the samples that are read next
SLOW_S = 0.2  # so far behind may the reading be at the start on a busy computer
LINES = {"start_line": "Dev2/port0/line1"}


# ------------------------------------------------------------------ which trigger belongs to which file
@pytest.mark.parametrize("block", [7, 100])
@pytest.mark.parametrize("files, line, found", [
    ([(5000, 9000)], [(5300, 9300)], [[5300, 9300]]),
    ([(5000, 9000)], [], [None]),
    ([(5000, 9000)], [(0, 9300)], [None]),  # it was high before
    ([(5000, 9000)], [(k, k + 10) for k in range(0, 20000, 20)], [None]),  # a wire that hangs free: 50 Hz
    ([(5000, 9000)], [(5290, 5294), (5300, 9300)], [[5300, 9300]]),
    ([(5000, 9000)], [(5300, 19900)], [[5300, None]]),  # the images go on after the end of the file
    ([(5000, 9000)], [(2000, 3000), (5300, 9300), (9500, 9800)], [[5300, 9300]]),  # others before and after it
    ([(5000, 60000)], [(40000, 50000)], [None]),  # somebody has started the imaging much later
    ([(5000, 9000), (9015, 13015)], [(5300, 9290), (9300, 13290)], [[5300, 9290], [9300, 13290]]),
    ([(5000, 9000), (9015, 13015)], [(5300, 8990), (9000, 12990)], [[5300, 8990], [9000, 12990]]),  # their next file is a little sooner than ours
    ([(5000, 9000), (9015, 13015)], [(9300, 13290)], [None, [9300, 13290]]),  # the first one was missed
])
def test_the_images_of_a_file(files, line, found, block):
    """1000 samples are 1 s. files: (rise, fall) here. line: (rise, fall) of the imaging."""
    x, parts, at_end, told = Images(1000), [Part(a, a - 1000, False, True, b, b + 1000) for a, b in files], {}, []
    for first in range(0, max(p.end for p in parts) + block, block):
        i = np.arange(first, first + block)
        told += x.feed(sum(((i >= a) & (i < b) for a, b in line), np.zeros(block, bool)), first, [p for p in parts if p.rise < first <= p.end])
        for p in parts:
            if first >= p.end and p not in at_end:
                at_end[p] = list(x.of[p]) if p in x.of else None
    assert [at_end[p] for p in parts] == found and len(told) == len(set(told)) == sum(f is not None for f in found)
    assert x.feed(np.zeros(0, bool), 0, parts) == []


# ------------------------------------------------------------------ in the files
def began(tmp_path, k=1):
    """(details, raw data, what the .oebin says of the images)"""
    name = f"S1-T{k}"
    return (about(tmp_path, name), oefile.read(tmp_path / "raw" / f"{name}_LFP"),
            json.loads((tmp_path / "raw" / f"{name}_LFP.oebin").read_text(encoding="utf-8"))["start_trigger_of_images"])


def told_while_it_runs(folder) -> bool:
    try:
        return any(json.loads(f.read_text(encoding="utf-8"))["start_trigger_of_images"] for f in folder.glob("*.oebin"))
    except OSError:  # Windows refuses it at the moment when the file is written anew
        return False


@pytest.mark.parametrize("channel, start_in", [("TTL1", ""), ("ADC2", ""), ("", "Dev2/port0/line2")])
def test_the_files_say_where_the_images_begin_and_end(make, tmp_path, channel, start_in):  # noqa: F811
    e = make(started_by="here", simulation=LATER, trigger={"channel": channel}, lines={**LINES, "start_in": start_in}, recorder={"post_s": 0.6})
    begin(e)
    until(lambda: e.now["images"])
    until(lambda: told_while_it_runs(tmp_path / "raw"))
    until(lambda: e.now["seconds"] > 0.8)
    ended(e, 1)
    d, r, images = began(tmp_path)
    assert images == d["start_trigger_of_images"]
    after = (images["high_at_sample"] - d["start_trigger_at_sample"]) / RATE
    assert float(e.log[-1][2].split("the images began ")[1].split(" s ")[0]) == pytest.approx(after, abs=0.0051) and abs(after - 0.3) < SLOW_S
    volts = r["data"][:, [c["channel_name"] for c in r["channels"]].index("ADC2")] * 5.0 / 5.0 * r["channels"][-1]["bit_volts"]
    seen = np.flatnonzero(np.diff(volts > 2.0, prepend=False))
    if start_in:  # read with each block
        assert np.all(np.abs(np.array(list(images.values())) - seen) <= CATCH_UP_S * RATE)
    else:
        assert list(images.values()) == seen.tolist()


def test_the_files_of_both_go_on_together(make, tmp_path):  # noqa: F811
    """The images' files last exactly a second, those here 10 ms longer. Without looking at them the difference would grow with every file."""
    e = make(started_by="here", simulation=LATER, lines=LINES, storage=SECOND, recorder={"post_s": 0.5})
    begin(e)
    goes_on(e, "S1-T4", 3.8)
    until(lambda: e.now["images"])  # those of the fourth file have begun, also on a slow computer
    ended(e, 4)
    later = []
    for k in (1, 2, 3, 4):
        d, r, images = began(tmp_path, k)
        assert images, (k, d)
        later.append((images["high_at_sample"] - d["start_trigger_at_sample"]) / RATE)
        if k < 4:
            assert images["low_at_sample"] - images["high_at_sample"] == 0.99 * RATE  # all of the images are in the file with their number
    assert abs(later[0] - 0.3) < SLOW_S and all(-SLOW_S < x < 0.005 for x in later[1:]), later


def test_without_the_wire_the_files_say_that_too(make, tmp_path):  # noqa: F811
    e = make(started_by="here", simulation={"first_s": 1000.0}, lines=LINES)
    begin(e)
    until(lambda: e.now["seconds"] > 0.3)
    assert e.now["images"] is False
    ended(e, 1)
    d, _, images = began(tmp_path)
    assert images is None and d["start_trigger_of_images"] is None and "the images" not in e.log[-1][2]


def test_a_line_that_cannot_be_read_any_more_does_not_end_the_recording(make, tmp_path, monkeypatch):  # noqa: F811
    e = make(started_by="here", simulation=LATER, trigger={"channel": ""}, lines={**LINES, "start_in": "Dev2/port0/line2"})
    begin(e)
    until(lambda: e.now["images"])

    def gone(self):
        raise RuntimeError("the board is gone")
    monkeypatch.setattr(SimulatedLines, "start_in", gone)
    until(lambda: any("the board is gone. The images can only be lined up roughly" in t for *_, t in e.log))
    e.end_recording()
    until(lambda: e.recordings)
    e.settle()
    assert [p.split(":")[0] for p in e.recordings[0]["problems"]] == ["the start trigger cannot be read any more"] and began(tmp_path)[2]


def test_what_is_known_is_in_the_file_at_once(tmp_path, monkeypatch):
    channels = [{"name": "A", "units": "uV", "per_bit": 0.1}]
    w = oefile.StreamWriter(tmp_path / "S1-T5", "EEG", 1000, channels, 700, "made up", "EEG", here=True, rise=1700)

    def said():
        return json.loads((tmp_path / "S1-T5_EEG.oebin").read_text(encoding="utf-8"))["start_trigger_of_images"]
    assert said() is None
    w.write(np.zeros((3000, 1), np.int16))
    w.images_began(2000)
    assert said() == {"high_at_sample": 1300, "low_at_sample": None}
    w.close(3000, (2000, 3300))
    assert said() == {"high_at_sample": 1300, "low_at_sample": 2600}


# ------------------------------------------------------------------ in Playback
@pytest.mark.parametrize("images", [True, False])
def test_playback_counts_from_the_first_image(make, tmp_path, images):  # noqa: F811
    """What was given and found is where the signals show it, and the images begin at 0 s."""
    rises = {**DEFAULTS["crossing"], "name": "Images", "kind": "crossing", "on": True, "channel": "ADC2", "threshold": 2.0}
    e = armed(make(started_by="here", simulation=LATER if images else {"first_s": 1000.0}, lines=LINES, event_detectors=[rises], recorder={"post_s": 0.6}),
              [{**DBS, "trains": 1}], ())
    begin(e)
    until(lambda: e.now["seconds"] > 1.2)
    ended(e, 1)
    d, r, of_images = began(tmp_path)
    seconds = (of_images["low_at_sample"] - of_images["high_at_sample"]) / RATE * 1.0001 if images else 1.2
    zero = of_images["high_at_sample"] if images else d["start_trigger_at_sample"]
    found = everything("S1-T1", [tmp_path / "raw", tmp_path / "records"], seconds=seconds)
    source, = found.sources
    assert found.problems == [] and source.exact == images and source.start == zero
    if images:
        assert source.words == "Lined up by the start trigger and its end" and source.stretch == pytest.approx(1.0001)
        event, = [x for x in found.events if x.name == "Images"]
        assert abs(event.on[0]) < 1 / RATE
    else:
        assert source.words.startswith("Lined up only roughly: it has started the recording")
    pulses, = found.stim
    volts = r["data"][:, 6] * r["channels"][6]["bit_volts"]
    first = np.flatnonzero(volts < -2500)[0]
    assert abs(pulses.on[0] - source.time(first)) < 2 / RATE and source.time(first) == pytest.approx((first - zero) / RATE, abs=1e-3)
    assert told_how_late(e, "starts", [first - d["start_trigger_at_sample"] - 0.2 * RATE])


def test_other_devices_are_lined_up_exactly_without_images(tmp_path):
    channels = [{"name": "A", "units": "uV", "per_bit": 0.1}]
    for ending, here in (("EEG", False), ("LFP", True)):
        w = oefile.StreamWriter(tmp_path / "S1-T5", ending, 1000, channels, 0, "made up", ending, here=here, rise=1000)
        w.write(np.zeros((12000, 1), np.int16))
        w.close(11000)
    for seconds, exact, words in ((None, True, "Lined up by the start trigger and its end"), (10.0, False, "Lined up only roughly")):
        found = everything("S1-T5", [tmp_path], seconds=seconds)
        started = next(s for s in found.sources if s.kind == "LFP")
        assert started.exact == exact and started.words.startswith(words) and isinstance(started, trace.Board)
