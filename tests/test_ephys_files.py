"""A long recording that is started by the ePhys goes on in other files with stack IDs of their own: nothing is missing between them, and what runs goes on."""

import json
import threading
import time

import numpy as np
import pytest
from test_electrical_recording import DBS, armed, follows, listed, rules_of, told_how_late
from test_electrodes import make, until  # noqa: F401
from test_ephys_page import KINDS, start  # noqa: F401
from test_ephys_safe import taken  # noqa: F401
from test_who_starts import choose, quick

from pyris.engine import stackid
from pyris.engine.ephys import core, oefile, series
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.series import Series
from pyris.engine.ephys.settings import EPHYS

RATE = 30000
SECOND = {"limit_file": True, "max_file_min": 1 / 60}


def about(tmp_path, base, ending="LFP"):
    return json.loads(next((tmp_path / "records").rglob(f"{base}_{ending}_ephys.json")).read_text(encoding="utf-8"))


def begin(e):
    """Record, once the time before the start is there."""
    e.listen()
    until(lambda: e.now.get("pos", 0) > (e.cfg["recorder"]["pre_s"] + 0.1) * e.rate)
    e.record()


def goes_on(e, name, seconds):
    """This file runs, at least so long after the start of the recording: on a busy computer the stack ID of a file comes later, and so does the file."""
    until(lambda: e.now.get("total_s", 0) > seconds and e.current_name() == name)
    assert e.state == "recording" and e.alone


def ended(e, count):
    e.end_recording()
    until(lambda: len(e.recordings) == count and e.state in ("live", "idle"))
    e.settle()
    assert [(r["base"], r["problems"]) for r in sorted(e.recordings, key=lambda r: r["base"])] == [(f"S1-T{k + 1}", []) for k in range(count)]


# ------------------------------------------------------------------ the numbers
class Asked:
    """What a series asks for."""

    def __init__(self, limit_s=0.2, longest_s=0.0):
        self.numbers, self.told, self.divided, self.said, self.broken = iter(range(101, 200)), [], [], [], None
        self.series = Series(100, limit_s, longest_s, self.take, self.tell, lambda *a: self.divided.append(a), lambda *a: self.said.append(a))

    def take(self):
        if self.broken == "take":
            raise RuntimeError("the file server is away")
        return next(self.numbers)

    def tell(self, numbers):
        if self.broken == "tell":
            raise RuntimeError("the file server is away")
        self.told.append(list(numbers))


def test_the_number_of_the_next_file_is_there_before_it_begins():
    a = Asked()
    assert a.series.began(7) == (100, 1)
    until(lambda: a.divided == [(7, 0.2)])
    assert a.told == [[100, 101]] and a.series.began(8) == (101, 2)
    until(lambda: a.divided == [(7, 0.2), (8, 0.2)])
    assert a.told[-1] == [100, 101, 102]
    a.series.end()
    a.series.end()
    assert a.said == [("The stack ID 102 stays unused: the recording ended before it needed another file.", "INFO")]


@pytest.mark.parametrize("what", ["take", "tell"])
def test_without_a_number_the_file_goes_on(monkeypatch, what):
    monkeypatch.setattr(series, "AGAIN_S", 0.02)
    a = Asked()
    a.broken = what
    a.series.began(1)
    until(lambda: a.said)
    time.sleep(0.2)
    assert a.divided == [] and len(a.said) == 1 and "the recording goes on in this one: the file server is away" in a.said[0][0]
    a.broken = None
    until(lambda: a.divided == [(1, 0.2)])
    assert a.series.began(2) == (101, 2) and a.said[-1] == ("There is a stack ID for the next file now.", "INFO")  # the same number, taken once
    a.series.end()


def test_no_number_is_taken_for_a_file_that_never_comes():
    a = Asked(longest_s=0.4)
    a.series.began(1)
    until(lambda: a.divided)
    a.series.began(2)
    b = Asked(limit_s=0.0)
    b.series.began(1)
    time.sleep(0.3)
    assert a.told == [[100, 101]] and b.told == []
    a.series.end()
    b.series.end()
    assert a.said == b.said == []


def test_a_recording_that_ends_while_the_number_is_taken():
    a, go = Asked(), threading.Event()
    take = a.take
    a.series._take = lambda: go.wait(5) and take()
    a.series.began(1)
    time.sleep(0.2)
    a.series.end()
    go.set()
    until(lambda: a.said)
    assert "stack ID 101 stays unused" in a.said[0][0] and a.divided == []


# ------------------------------------------------------------------ the files
@pytest.mark.parametrize("process, started_by, times", [
    (False, "here", (0.5, 0.25)), (True, "here", (0.0, 0.0)), (True, "trigger", (0.5, 0.25)), (False, "trigger", (0.0, 0.0))])
def test_every_sample_is_in_a_file(make, tmp_path, monkeypatch, taken, process, started_by, times):  # noqa: F811
    monkeypatch.setattr(EphysEngine, "leader_file", property(lambda self: tmp_path / "current.txt"))
    e = make(process, started_by=started_by, simulation={"first_s": 1000.0}, storage=SECOND, recorder=dict(zip(("pre_s", "post_s"), times)))
    begin(e)
    goes_on(e, "S1-T3", 2.3)
    assert e.now["seconds"] < e.now["total_s"] - 0.9  # not those since the start of the recording
    ended(e, 3)
    e.stop()
    files, details = [oefile.read(tmp_path / "raw" / f"S1-T{k}_LFP") for k in (1, 2, 3)], [about(tmp_path, f"S1-T{k}") for k in (1, 2, 3)]
    assert [d["recording"] for d in details] == [{"file": k, "first_stack_id": 1} for k in (1, 2, 3)]
    first = [d["first_sample"] for d in details]
    rise = [d["first_sample"] + d["start_trigger_at_sample"] for d in details]
    fall = [d["first_sample"] + d["start_trigger_low_at_sample"] for d in details]
    pre, post = (round(t * RATE) for t in times)
    for k in (0, 1):
        assert first[k + 1] <= first[k] + details[k]["samples"]  # nothing is missing
        common = first[k] + details[k]["samples"] - first[k + 1]
        assert np.array_equal(files[k]["data"][len(files[k]["data"]) - common:], files[k + 1]["data"][:common])
        if started_by == "here":  # low for a moment, so that others can follow
            assert 0.01 * RATE <= rise[k + 1] - fall[k] < 2 * RATE and fall[k] - rise[k] >= RATE
        else:
            assert rise[k + 1] == fall[k] >= rise[k] + RATE  # later if the stack ID came later
        assert details[k]["samples"] == fall[k] - first[k] + post and first[k + 1] == min(rise[k + 1] - pre, fall[k] + post)
    if not process:
        given = np.concatenate(taken)
        for r, a in zip(files, first):
            assert np.array_equal(r["data"], given[a:a + len(r["data"]), :r["data"].shape[1]])
            assert np.array_equal(np.rint(r["times"] * RATE), a + np.arange(len(r["times"])))
    said = stackid.read_current(tmp_path / "current.txt")
    assert (said is None) if started_by == "trigger" else (said["recording"], said["stack_ids"][:3], said["file_min"]) == ("S1-T1", [1, 2, 3], 1 / 60)


def test_without_the_limit_there_is_one_file(make):  # noqa: F811
    e = make(started_by="here", storage={"limit_file": False, "max_file_min": 0.5 / 60})
    begin(e)
    goes_on(e, "S1-T1", 1.2)
    ended(e, 1)


def test_the_longest_time_of_a_recording_counts_over_its_files(make, tmp_path):  # noqa: F811
    e = make(started_by="here", storage=SECOND, recorder={"longest_s": 2.5})
    begin(e)
    until(lambda: len(e.recordings) == 3 and e.state == "live", 30)
    last = about(tmp_path, "S1-T3")
    first = about(tmp_path, "S1-T1")
    seconds = (last["first_sample"] + last["start_trigger_low_at_sample"] - first["first_sample"] - first["start_trigger_at_sample"]) / RATE
    assert 2.5 <= seconds < 2.8 and e.log[-1][1] == "INFO"
    e.record()  # the next one counts from its own start
    until(lambda: e.current_name() == "S1-T4")
    time.sleep(0.5)
    e.end_recording()
    until(lambda: len(e.recordings) == 4)
    assert about(tmp_path, "S1-T4")["recording"] == {"file": 1, "first_stack_id": 4}


def test_it_goes_on_in_one_file_as_long_as_there_is_no_stack_id(make, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(series, "AGAIN_S", 0.05)
    take, away = stackid.take_next, threading.Event()

    def may_fail(*a, **k):
        if away.is_set():
            raise RuntimeError("The folder with the stack IDs cannot be reached")
        return take(*a, **k)
    monkeypatch.setattr(stackid, "take_next", may_fail)
    e = make(started_by="here", storage=SECOND)
    begin(e)
    away.set()
    goes_on(e, "S1-T1", 1.5)
    assert any("the recording goes on in this one: The folder with the stack IDs cannot be reached" in t for *_, t in e.log)
    away.clear()
    until(lambda: e.current_name() == "S1-T2")
    ended(e, 2)
    assert about(tmp_path, "S1-T1")["samples"] > 1.9 * RATE


def test_stop_between_two_files(make, monkeypatch):  # noqa: F811
    monkeypatch.setattr(core, "LOW_S", 1000.0)  # the next file does not begin here, also on a slow computer
    e = make(started_by="here", storage=SECOND, recorder={"post_s": 0.0})
    begin(e)
    until(lambda: e.recordings)
    assert e.state == "recording" and e.alone and not e._files  # the next file has not begun
    with pytest.raises(RuntimeError, match="is running"):
        e.record()
    e.end_recording()
    until(lambda: e.state == "live" and not e.alone)
    assert any("The stack ID 2 stays unused" in t for *_, t in e.log)
    monkeypatch.setattr(core, "LOW_S", 0.01)
    e.record()
    until(lambda: e.current_name() == "S1-T3")
    e.end_recording()
    until(lambda: len(e.recordings) == 2)
    e.record()
    e.stop()  # and all of it
    until(lambda: e.state == "idle")


# ------------------------------------------------------------------ what runs goes on
@pytest.mark.parametrize("started_by, post_s, low_s", [("here", 0.25, 0.01), ("here", 0.0, 0.4), ("trigger", 0.0, 0.01)])
def test_the_current_goes_on_in_the_next_files(make, tmp_path, monkeypatch, started_by, post_s, low_s):  # noqa: F811
    """0.4 s: a computer that stood still between two files."""
    monkeypatch.setattr(core, "LOW_S", low_s)
    e = armed(make(started_by=started_by, simulation={"first_s": 1000.0}, storage=SECOND, recorder={"post_s": post_s}),
              [{**DBS, "train_on_s": 3.0, "trains": 1}], ())
    begin(e)
    until(lambda: e.stim.given() and not e.stim.given()[0][2] and e.stim.given()[0][0])
    until(lambda: e.now.get("total_s", 0) > 3.3)  # four files or three, fewer on a busy computer
    assert e.state == "recording" and e.alone
    e.end_recording()
    until(lambda: e.state in ("live", "idle"))
    e.settle()
    assert [r["problems"] for r in e.recordings] == [[]] * len(e.recordings)
    names = sorted(r["base"] for r in e.recordings)
    details, pulses = [about(tmp_path, n) for n in names], [listed(tmp_path, n) for n in names]
    samples = [d["first_sample"] + d["start_trigger_at_sample"] + np.array([int(r["on_sample"]) for r in p], int) for d, p in zip(details, pulses)]
    assert sum(len(s) > 5 for s in samples) >= 2 and len(np.concatenate(samples)) == 390
    assert set(np.diff(np.concatenate(samples))) == {231}  # each pulse in one file, none missing, and not one late
    for d, s in zip(details, samples):
        assert all(d["first_sample"] <= s) and all(s < d["first_sample"] + d["samples"])
        r = oefile.read(tmp_path / "raw" / f"S1-T{d['stack_id']}_LFP")
        data = r["data"][:, 6] * r["channels"][0]["bit_volts"]
        assert (data[s - d["first_sample"]] < -2500).all()
    assert details[-1]["stimulation"][0]["pulses_given"] == 390 and e.stim.armed == {"dbs"}


def test_the_rules_go_on_and_count_over_all_files(make, tmp_path):  # noqa: F811
    e = follows(make, most=9)
    e.apply({"storage": SECOND})
    e.stim.arm("dbs")
    begin(e)
    until(lambda: e.now["loop"]["done"] == 9)
    until(lambda: e.now["total_s"] > 2.8)
    e.end_recording()
    until(lambda: e.state == "live" and len(e.recordings) >= 3)
    e.settle()
    names = sorted(r["base"] for r in e.recordings)
    begun = {d["first_sample"] + a for n in names for d in [about(tmp_path, n)] for a, *_ in rules_of(tmp_path, n)}
    assert len(begun) == 9 and max(begun) - min(begun) > 1.0 * RATE  # over more than one file
    assert sum(len(listed(tmp_path, n)) for n in names if (tmp_path / f"records/0/{n}_LFP_estim.csv").exists()) == 9 * 4


# ------------------------------------------------------------------ patch clamp
def test_a_protocol_goes_on_and_one_that_waits_starts_once(make, tmp_path):  # noqa: F811
    e = make(cfg=EPHYS, started_by="here", storage=SECOND, recorder={"pre_s": 0.2, "post_s": 0.1},
             protocol={"sweeps": 3, "before_ms": 100, "on_ms": 300, "after_ms": 100, "start": "recording", "start_after_s": 1.3})
    e.listen()
    until(lambda: e.now.get("pos", 0) > 0.3 * e.rate)
    e.start_protocol()
    e.record()
    goes_on(e, "S1-T3", 2.9)
    ended(e, 3)
    details = [about(tmp_path, f"S1-T{k}", "patch") for k in (1, 2, 3)]
    start = details[0]["first_sample"] + details[0]["start_trigger_at_sample"]
    begun = [[(d["first_sample"] + p["at_sample"] - start, p["found_in_the_recorded_command"]) for p in d["protocols"]] for d in details]
    assert begun[0] == [] and begun[1] == begun[2] and len(begun[1]) == 1  # it began in the second file and went on in the third
    at, exact = begun[1][0]
    assert exact and told_how_late(e, "starts", [at - 1.3 * e.rate], 1.01) and details[2]["protocols"][0]["at_sample"] < 0


# ------------------------------------------------------------------ the imaging listens to an ePhys on the other computer
class Says:
    """The file of the leader."""

    def __init__(self, **told):
        self.told, self.broken = told, False  # a server that is away

    def __call__(self):
        if self.broken:
            raise RuntimeError("The folder cannot be reached")
        return dict(self.told) if self.told else None


def test_what_the_leader_says_about_its_files():
    says = Says(stack_ids=[41], recording="S1-T41", file_min=5.0)
    said = []
    assert stackid.Led.of(None, says, None) is None  # nobody leads
    led = stackid.Led.of(41, says, said.append)
    assert led.minutes == 5.0 and led.number(0, 0.0) == 41 and led.number(1, 0.0) is None and led.may_tell()
    says.told["stack_ids"] = [41, 42]
    assert led.number(1, 0.0) == 42
    says.broken = True
    assert led.number(1, 0.3) is None  # it goes on asking
    says.broken = False
    assert led.number(2, 5.0, lambda: True) is None
    says.told["stack_ids"] = [50]
    start = time.monotonic()
    assert led.number(1, 5.0) is None and time.monotonic() - start < 1 and not led.may_tell()  # it has gone on to another recording
    assert stackid.Led.of(50, Says(stack_ids=[50], recording="S1-T50"), None) is None  # an older pyRIS, or one that does not divide
    assert stackid.Led.of(50, Says(stack_ids=[50], recording="S1-T50", file_min=0), None) is None
    assert stackid.Led.of(50, Says(), None) is None
    says.broken = True
    assert stackid.Led.of(50, says, lambda *a: said.append(a)) is None and "is not known" in said[-1][0] and said[-1][1] == "WARN"


@pytest.mark.parametrize("kind", ["widefield", "twophoton"])
def test_the_images_have_the_files_of_the_leader(start, tmp_path, monkeypatch, kind):  # noqa: F811
    small = {"acquisition": {**KINDS["widefield"]["acquisition"], "binning": 4}} if kind == "widefield" else {}  # else 3.6 GB: a slow disk needs over a minute
    w = start(kind, {"rig2-wf-1c eeg": "aux"}, **small)
    monkeypatch.setattr(type(w.engine), "LATE_S", 30.0)  # on a busy computer a stack ID comes late, and the recording would go on in the same file
    file = w.engine._follower_file(w.cfg)
    stackid.write_current(file, "S1-T40", "rig2-wf-1c eeg", [40])
    choose(w, "rig2-wf-1c eeg")
    quick(w, 8.9)  # files of 3 s: the third one gets its stack ID long before the end
    w.until(w.rec_btn.isEnabled)
    w.rec_btn.click()
    w.until(lambda: w.state_shown() == ("active", "Listener: waits until EEG starts"))
    time.sleep(0.3)
    stackid.write_current(file, "S1-T41", "rig2-wf-1c eeg", [41], 3 / 60)
    w.until(lambda: w.engine.state == "recording")
    stackid.write_current(file, "S1-T41", "rig2-wf-1c eeg", [41, 42], 3 / 60)  # and no third one: the ePhys has ended its recording
    w.until(lambda: w.engine.state == "idle", 40)
    names = sorted({p.name.split("_")[0] for p in (tmp_path / "raw").iterdir()})
    own, = set(names) - {"S1-T41", "S1-T42"}
    said = stackid.read_current(file)
    assert len(names) == 3 and said["stack_ids"][:2] == [41, 42]
    assert said["stack_ids"][2:] == ([int(own.removeprefix("S1-T"))] if kind == "widefield" else [])
    assert w.engine.job is None or w.engine.job["led"].minutes == 3 / 60


def test_one_limit_for_all_recordings_of_an_imaging_program(start):  # noqa: F811
    from pyris.gui.settings_page import SettingsPage
    w = start("widefield", {"rig2-wf-1c eeg": "imaging"})
    guest, = w.guests
    guest.cfg["storage"].update(limit_file=False, max_file_min=1.0)
    assert guest.engine.file_minutes == 5.0
    w.cfg["storage"]["limit_file"] = False
    assert guest.engine.file_minutes == 0
    page = guest.findChild(SettingsPage)
    page.nav.setCurrentRow([page.nav.item(i).text() for i in range(page.nav.count())].index("Storage"))
    assert page.fields["Storage"] == [] and "for all recordings of this program together" in page.note.text()
    page.apply()
    assert guest.engine.file_minutes == 0
