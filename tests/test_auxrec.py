"""The auxiliary recorder: which samples are saved, under which number, and that nothing is lost or written over."""

import copy
import datetime
import json
import threading
import time

import numpy as np
import pytest
from test_disk_gone import Disk
from test_notes import noted
from test_recorded import found_of

from pyris.engine import stackid
from pyris.engine.auxrec import lvdfile
from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.follower import Follower
from pyris.engine.auxrec.settings import AUXREC, check
from pyris.engine.auxrec.splitter import Splitter
from pyris.engine.vrcontrol import status


def read_lvd(path):
    raw = np.fromfile(path, ">f8")
    return raw[:4], raw[4:].reshape(-1, int(raw[1]))


def ach(path):
    text = path.read_bytes().decode("utf-8")
    assert text.startswith("[main]\r\n") and text.endswith("\r\n")
    return dict(line.split(" = ", 1) for line in text.split("\r\n")[1:-1])


# ------------------------------------------------------------------ which samples
def cut(level, pre, post, block, gap=20):
    """Recordings as {rise: samples}; every sample holds its own number in the second channel."""
    data = np.column_stack([5.0 * np.asarray(level), np.arange(len(level))])
    s, out, done = Splitter(0, 2.0, pre, post, gap), {}, []
    for i in range(0, len(data), block):
        for what, part, *d in s.feed(data[i:i + block]):
            if what == "start":
                out[part] = []
            elif what == "data":
                out[part].append(d[0][:, 1])
            elif what == "end":
                done.append(part)
    return [(p, np.concatenate(out[p])) for p in done], s


@pytest.mark.parametrize("block", [1, 7, 50, 1000])
@pytest.mark.parametrize("pre, post", [(100, 100), (30, 200), (0, 0), (100, 0)])
def test_every_sample_from_before_the_rise_until_after_the_fall(block, pre, post):
    level = np.zeros(1000, bool)
    level[300:600] = True
    (part, got), = cut(level, pre, post, block)[0]
    assert np.array_equal(got, np.arange(300 - pre, 600 + post))
    assert part.rise == 300 and part.fall == 600 and part.whole and not part.follows


@pytest.mark.parametrize("block", [1, 13, 500])
def test_a_short_gap_makes_two_complete_recordings_that_overlap(block):
    level = np.zeros(1000, bool)
    level[200:400] = level[410:600] = True
    (a, x), (b, y) = cut(level, 100, 100, block)[0]
    assert np.array_equal(x, np.arange(100, 500)) and np.array_equal(y, np.arange(310, 700))
    assert not a.follows and b.follows


@pytest.mark.parametrize("block", [1, 7, 13, 500])
@pytest.mark.parametrize("pre, post", [(0, 0), (3, 0), (0, 4), (6, 7)])
def test_nothing_is_missing_between_two_files_however_short_the_times_are(block, pre, post):
    level = np.zeros(1000, bool)
    level[200:400] = level[410:600] = level[700:800] = True
    (a, x), (b, y), (c, z) = cut(level, pre, post, block)[0]
    assert np.array_equal(x, np.arange(200 - pre, 400 + post)) and b.follows and not c.follows
    assert y[0] == min(410 - pre, 400 + post) and np.array_equal(y, np.arange(y[0], 600 + post))
    assert np.array_equal(z, np.arange(700 - pre, 800 + post))


@pytest.mark.parametrize("block", [1, 7, 50])
def test_a_recording_that_is_cut_while_the_signal_stays_high(block):
    data = np.column_stack([np.full(400, 5.0), np.arange(400)])
    data[:100, 0] = 0
    s, got = Splitter(0, 2.0, 0, 0, 20), {}
    for i in range(0, 400, block):
        if i == 200 // block * block:
            s.cut()
            at = i
        for what, part, *d in s.feed(data[i:i + block]):
            if what == "data":
                got.setdefault(part, []).append(d[0][:, 1])
    a, b = got
    assert np.array_equal(np.concatenate(got[a]), np.arange(100, at)) and np.array_equal(np.concatenate(got[b]), np.arange(at, 400))
    assert a.fall == b.rise == at and b.follows


def test_a_rise_soon_after_listening_started_and_a_signal_that_was_high_already():
    level = np.zeros(500, bool)
    level[40:200] = True
    (part, got), = cut(level, 100, 50, 30)[0]
    assert np.array_equal(got, np.arange(0, 250)) and part.whole
    level[:] = False
    level[:200] = True
    (part, got), = cut(level, 100, 50, 30)[0]
    assert np.array_equal(got, np.arange(0, 250)) and not part.whole


# ------------------------------------------------------------------ which number
class Leader:
    def __init__(self, *ids, name=None):
        self.told = None
        if ids:
            self.write(name or f"S1-T{ids[0]}", *ids)

    def write(self, name, *ids, **about):
        self.told = {"recording": name, "stack_ids": list(ids), **about}


def follow(leader, before=True):
    f = Follower(lambda: leader.told)
    f.AGAIN_S = 0.01
    if before:
        assert f.look_before()
    return f


def number(look, wait=0.05):
    look.done.wait(wait)
    look.fell.set()
    assert look.done.wait(2)
    return look.number


def test_the_nth_rise_gets_the_nth_number_also_when_the_next_one_is_there_early():
    leader = Leader(7)
    f = follow(leader)
    leader.write("A", 10, 11)
    assert number(f.rise(False)) == 10
    assert number(f.rise(True)) == 11
    leader.write("A", 10, 11, 12)
    leader.write("B", 20)  # after a stop: 12 stays unused
    assert number(f.rise(False)) == 20


def test_an_old_number_is_never_used_again():
    leader = Leader(7)
    f = follow(leader)
    look = f.rise(False)
    assert number(look) is None and "new stack ID" in look.why  # the leader could not write
    leader.write("A", 10, 11)
    assert number(f.rise(False)) == 10
    assert number(f.rise(False)) is None  # 11 is the next file of A, but this is not A any more
    leader.write("B", 20)
    assert number(f.rise(False)) == 20


@pytest.mark.parametrize("early", [False, True])
def test_a_later_file_of_a_recording_that_was_joined_late_has_a_number(early):
    """early: the number of the second file was there already when listening started."""
    leader = Leader()
    leader.write("S1-T10", 10, *([11] if early else []), file_min=5.0)
    f = follow(leader)
    look = f.rise(False, whole=False)
    assert number(look) is None and look.why == "listening started in the middle of this recording, probably S1-T10" + " or S1-T11" * early
    leader.write("S1-T10", 10, 11, file_min=5.0)
    second = f.rise(True)
    assert number(second) == (None if early else 11) and (early or (second.index, second.first) == (1, 10))
    leader.write("S1-T10", 10, 11, 12, file_min=5.0)
    third = f.rise(True)
    assert number(third) == 12 and (third.index, third.first) == (2, 10)
    leader.write("S1-T10", 10, 11, 12, 13, file_min=5.0)
    assert number(f.rise(True)) == 13
    leader.write("S1-T20", 20, file_min=5.0)
    assert number(f.rise(False)) == 20


def test_a_leader_that_does_not_say_how_long_its_files_are_gives_no_number_to_a_late_one():
    leader = Leader(10)
    f = follow(leader)
    assert number(f.rise(False, whole=False)) is None
    leader.write("S1-T10", 10, 11)  # may be the one after the next
    assert number(f.rise(True)) is None
    leader.write("S1-T20", 20)
    assert number(f.rise(False)) == 20


def test_a_number_that_is_looked_for_late_is_not_taken_for_the_new_one():
    leader = Leader()
    leader.write("S1-T10", 10, file_min=5.0)
    f = follow(leader)
    assert number(f.rise(False, whole=False)) is None
    look = f.rise(True)
    look.began -= 10  # the file server was away
    time.sleep(0.03)
    leader.write("S1-T10", 10, 11, 12, file_min=5.0)
    assert number(look) is None


def test_a_new_name_while_the_recording_runs_that_was_joined_late():
    leader = Leader(10)
    f = follow(leader)
    look = f.rise(False, whole=False)
    leader.write("S1-T20", 20, 21, file_min=5.0)  # it could not write before
    assert number(look) is None and number(f.rise(True)) is None
    leader.write("S1-T30", 30, file_min=5.0)
    assert number(f.rise(True)) == 30  # another recording, within a second


def test_a_number_that_comes_late_is_found_while_the_signal_is_high():
    leader = Leader()
    f = follow(leader)
    look = f.rise(False)
    time.sleep(0.05)
    leader.write("A", 10)
    assert number(look, 2) == 10


def test_a_missed_number_does_not_shift_the_later_ones():
    leader = Leader()
    f = follow(leader)
    assert number(f.rise(False)) is None
    leader.write("A", 10, 11, 12)
    assert number(f.rise(True)) == 11


def test_started_in_the_middle_of_a_recording():
    leader = Leader(10, 11, name="A")
    f = follow(leader)
    assert number(f.rise(False, whole=False)) is None
    leader.write("A", 10, 11, 12)
    assert number(f.rise(True)) is None  # 11 or 12?
    leader.write("B", 20, 21)
    assert number(f.rise(True)) == 20  # started at once after A
    assert number(f.rise(True)) == 21


def test_file_not_readable_when_listening_started():
    leader = Leader(7)
    f = follow(leader, before=False)
    look = f.rise(False)
    assert number(look) is None and "before" in look.why
    leader.write("A", 10)
    assert number(f.rise(False)) == 10


def test_a_file_server_that_does_not_answer_does_not_hold_the_recording():
    gone = threading.Event()
    f = Follower(lambda: gone.wait(20))
    f.READ_S = 0.1
    look = f.rise(False)
    look.fell.set()
    assert look.done.wait(2) and look.number is None and "did not answer" in look.why
    gone.set()


def test_the_follower_reads_what_the_leader_writes(tmp_path):
    file = tmp_path / "leader" / "now.json"
    with pytest.raises(RuntimeError, match="cannot be reached"):
        stackid.read_current(file)
    file.parent.mkdir()
    assert stackid.read_current(file) is None
    stackid.write_current(file, "S1-T5", "rig", [5, 6])
    told = stackid.read_current(file)
    assert told["stack_ids"] == [5, 6] and told["recording"] == "S1-T5"
    file.write_text("290668\r\n")  # as the LabVIEW programs do
    assert stackid.read_current(file) == {"stack_ids": [290668], "recording": "290668"}
    file.write_text('{"stack_ids": [5')
    with pytest.raises(RuntimeError, match="understood"):
        stackid.read_current(file)


# ------------------------------------------------------------------ the whole engine
def config(tmp_path, **simulation):
    cfg = copy.deepcopy(AUXREC)
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0)
    cfg["simulation"].update({"first_s": 2.0, "high_s": 3.0, "period_s": 6.0, "speed": 20.0, **simulation})
    return cfg


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


@pytest.fixture
def run(tmp_path, monkeypatch):
    """The board is read in a thread, so that a test can reach it. In a process of its own: test_recorder_alone.py."""
    monkeypatch.setattr(AuxRecEngine, "PROCESS", False)
    made = []

    def make(cfg=None, listen=True):
        e = AuxRecEngine(cfg or config(tmp_path))
        made.append(e)
        e.wait_ready()
        if listen:
            e.listen()
        return e
    yield make
    for e in made:
        e.shutdown()


def test_recordings_are_the_samples_of_the_board_in_the_lab_format(run, tmp_path):
    e = run(config(tmp_path, speed=5.0))  # slower: on a busy computer the next number was there before the last one was read
    until(lambda: len(e.recordings) >= 2)
    e.stop()
    until(lambda: e.state == "idle")
    for k, r in enumerate(e.recordings[:2]):
        assert r["base"] == f"S1-T{k + 1}" and r["stack_id"] == k + 1 and not r["problems"]
        head, data = read_lvd(tmp_path / "data" / f"S1-T{k + 1}.lvd")
        assert head[0] == 1000 and head[1] == 2 and head[3] == 10
        assert time.strptime(str(int(head[2])), "%Y%m%d%H%M%S")
        rise = 2000 + 6000 * k
        assert np.array_equal(data, e.device.signal(rise - 1000, 5000))  # 1 s before, 3 s high, 1 s after
        source, = found_of(f"S1-T{k + 1}", tmp_path / "data").sources
        assert noted(e, f"S1-T{k + 1}", tmp_path / "data")["seconds"] == 5
        assert source.known and source.span == (-1, 4) and np.array_equal(source.data(), data)
        a = ach(tmp_path / "data" / f"S1-T{k + 1}.ach")
        assert a["auxrec.channel0"] == '"shutter"' and a["auxrec.channel1.physical_channel"] == '"Dev1/ai1"'
        assert a["auxrec.scanrate"] == '"1000"' and a["auxrec.dynamicRange"] == '"10"'
        assert a["auxrec.expid"] == f'"{k + 1}"' and a["pyris.samples_before_trigger"] == '"1000"'
    until(lambda: not list((tmp_path / "data").glob("aux_*")))  # if the stop came late, a third one gets its number now


@pytest.mark.parametrize("rate, text", [(1e8 / 30001, None), (1e8 / 49998, None), (2000.1, "2000.1"), (np.float64(1000), "1000"), (10000, "10000")])
def test_both_files_say_exactly_the_same_rate(tmp_path, rate, text):
    """A board divides its clock by a whole number, so the rate it really uses is often not a round number."""
    cfg = {"analog_in": {"device": "Dev1", "range_v": 10}, "channels": [{"name": "shutter", "input": "ai0"}]}
    lvdfile.LvdWriter(tmp_path / "a.lvd", rate, 1, datetime.datetime(2027, 1, 1), 10).close()
    lvdfile.write_ach(tmp_path / "a.ach", cfg, rate, 1, "pc", {})
    said = ach(tmp_path / "a.ach")["auxrec.scanrate"].strip('"')
    assert float(said) == read_lvd(tmp_path / "a.lvd")[0][0] == rate
    assert text in (None, said)  # round numbers as they always were


def test_times_before_and_after_can_be_changed_while_listening(run):
    e = run()
    e.cfg["recorder"].update(pre_s=0.5, post_s=0.2)
    until(lambda: e.recordings)
    assert e.recordings[0]["seconds"] == pytest.approx(3.7)


def test_without_a_number_the_data_are_kept_under_a_temporary_name(run, tmp_path):
    e = run(listen=False)
    e.device.leader = lambda: None
    e.listen()
    until(lambda: e.recordings)
    r = e.recordings[0]
    assert r["base"].startswith("aux_") and r["stack_id"] is None and "no stack ID" in r["problems"][0]
    assert read_lvd(tmp_path / "data" / f"{r['base']}.lvd")[1].shape == (5000, 2)
    assert "no stack ID" in ach(tmp_path / "data" / f"{r['base']}.ach")["pyris.problems"]
    until(lambda: any(level == "ERROR" and r["base"] in text for _, level, text in e.log))  # it is told after it is in the list


def test_files_that_are_there_are_never_written_over(run, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "S1-T1.lvd").write_bytes(b"old")
    e = run()
    until(lambda: e.recordings)
    assert (tmp_path / "data" / "S1-T1.lvd").read_bytes() == b"old"
    assert e.recordings[0]["base"].startswith("aux_") and "not touched" in e.recordings[0]["problems"][0]


def test_stop_during_a_recording_keeps_what_there_is(run, tmp_path):
    e = run(config(tmp_path, high_s=40.0, period_s=60.0))  # long: on a busy computer a short one has ended before the stop
    until(lambda: e.saved_s > 1.5)
    e.stop()
    until(lambda: e.recordings and e.state == "idle")
    r = e.recordings[0]
    assert r["base"] == "S1-T1" and "before the signal went low" in r["problems"][0]
    data = read_lvd(tmp_path / "data" / "S1-T1.lvd")[1]
    assert np.array_equal(data, e.device.signal(1000, len(data))) and len(data) >= 1500
    e.listen()  # and it can go on
    until(lambda: len(e.recordings) == 2)


def test_an_error_of_the_board_is_told_and_what_was_read_is_kept(run, tmp_path):
    e = run(listen=False)
    read = e.device.read

    def broken():
        if e.device.pos >= 3000:
            raise RuntimeError("samples were overwritten")
        return read()
    e.device.read, e.WAITS_S = broken, (0.0,) * 3
    e.listen()
    until(lambda: any("does not come back" in text for _, level, text in e.log if level == "ERROR"))
    until(lambda: len(e.recordings) == 4)  # it was tried three times more
    assert not e.listening
    assert len(read_lvd(tmp_path / "data" / "S1-T1.lvd")[1]) == 2000
    assert "samples were overwritten" in e.recordings[0]["problems"][0]
    assert any("Not listening any more" in text for _, level, text in e.log if level == "ERROR")


def test_after_a_fault_of_the_board_the_next_recording_is_there(run):
    """Its cable was loose for a moment."""
    e, faults = run(listen=False), [3000]
    read, opened, open_board, start = e.device.read, [], e.device.open, e.device.start

    def broken():
        if faults and e.device.pos >= faults[0]:
            faults.pop()
            raise RuntimeError("the device was removed")
        return read()

    def refuse():
        if not faults and not opened:
            raise OSError("no such device")
        start()
    e.device.read, e.device.start, e.WAITS_S = broken, refuse, (0.0,) * 3
    e.device.open = lambda: (opened.append(1), open_board())
    e.listen()
    until(lambda: len(e.recordings) >= 2)
    assert "the device was removed" in e.recordings[0]["problems"][0] and not e.recordings[1]["problems"] and opened == [1]
    assert any("Listening again" in text for _, level, text in e.log if level == "WARN")


def test_what_fails_when_listening_begins_does_not_leave_the_board_running(run):
    e, stopped = run(listen=False), []
    outside, stop = e.outside.listen, e.device.stop
    e.device.stop = lambda: (stopped.append(1), stop())

    def broken(rate):
        raise OSError("no such port")
    e.outside.listen = broken
    with pytest.raises(OSError, match="no such port"):
        e.listen()
    assert stopped and not e.listening
    e.outside.listen = outside
    e.listen()
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"]


def test_stop_ends_the_tries_to_listen_again(run):
    e = run(listen=False)
    e.device.read = lambda: 1 / 0
    e.WAITS_S = (0.5,) * 3
    e.listen()
    until(lambda: not e.listening)
    e.stop()
    time.sleep(0.8)
    assert not e.listening and sum("Listening." in text for *_, text in e.log) == 1


def test_a_disk_that_fails_for_a_moment_costs_nothing(run, tmp_path, monkeypatch):
    """At the head of the file, in the middle of samples, and when the file gets its name."""
    from pyris.engine import growing
    from pyris.engine.auxrec import core as module
    disk = Disk(monkeypatch, growing.GrowingFile)
    disk.at, disk.also = 1, 30
    replace, names = module.savefile.replace, []

    def gone(new, file):
        names.append(file)
        if len(names) < 3:
            raise PermissionError("The network name is no longer available")
        replace(new, file)
    monkeypatch.setattr(module.savefile, "replace", gone)
    e = run()
    until(lambda: e.recordings)
    assert disk.failed == 6 and len(names) >= 3 and not e.recordings[0]["problems"] and e.recordings[0]["base"] == "S1-T1"
    head, data = read_lvd(tmp_path / "data" / "S1-T1.lvd")
    assert head[0] == 1000 and np.array_equal(data, e.device.signal(1000, 5000))


def test_what_is_beside_the_recording_does_not_end_it(run):
    e = run(listen=False)
    e._show = e.outside.feed = lambda *a: 1 / 0
    e.listen()
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"] and e.listening
    assert sum("ZeroDivisionError" in text for *_, text in e.log) == 2  # each is told once


def test_a_full_disk_is_told_and_counted(run, monkeypatch):
    from pyris.engine.auxrec import lvdfile as module
    write, left = module.LvdWriter.write, [20]

    def full(self, block):
        left[0] -= 1
        if left[0] < 0:
            raise OSError("No space left on device")
        write(self, block)
    monkeypatch.setattr(module.LvdWriter, "write", full)
    monkeypatch.setattr(AuxRecEngine, "QUEUE_BYTES", 0)
    monkeypatch.setattr(AuxRecEngine, "QUEUE_S", 0)
    e = run()
    until(lambda: e.recordings)
    problems = "; ".join(e.recordings[0]["problems"])
    saved = round(e.recordings[0]["seconds"] * 1000)
    assert "No space left" in problems and f"{5000 - saved} samples were not saved" in problems


def test_many_channels_at_10_khz_without_a_loss(run, tmp_path):
    cfg = config(tmp_path, speed=2.0, first_s=1.5, high_s=2.0)
    cfg["analog_in"]["sample_rate_hz"] = 10000.0
    cfg["channels"] = [cfg["channels"][0]] + [{"name": f"c{i}", "input": f"ai{i}", "key": "analog"} for i in range(1, 20)]
    e = run(cfg)
    until(lambda: e.recordings)
    assert np.array_equal(read_lvd(tmp_path / "data" / "S1-T1.lvd")[1], e.device.signal(5000, 40000))


def test_real_leader_file(tmp_path, run):
    """Not simulated for the engine, but with the simulated board: the number comes from the file."""
    e = run(listen=False)
    file = tmp_path / "now.json"
    stackid.write_current(file, "S1-T350000", "rig", [350000])
    e.simulated, e.leader_file = False, file
    e.listen()
    until(lambda: e.follower.known)
    stackid.write_current(file, "S1-T350001", "rig", [350001])
    until(lambda: len(e.recordings) >= 2)
    assert [r["stack_id"] for r in e.recordings[:2]] == [350001, None]
    assert json.loads(file.read_text())["stack_ids"] == [350001]


def test_settings_that_cannot_work_are_refused():
    for change, words in ((lambda c: c["trigger"].update(channel="none"), "not one of the channels"),
                          (lambda c: c["recorder"].update(pre_s=-1), "before the signal"),
                          (lambda c: c["channels"].append(dict(c["channels"][0])), "same name"),
                          (lambda c: c["channels"][1].update(input="AI0"), "same input"),
                          (lambda c: c["channels"][1].update(description='a "b"'), "quotation"),
                          (lambda c: c.update(channels=[]), "no channel"),
                          (lambda c: c["trigger"].update(threshold_v=11), "threshold")):
        cfg = copy.deepcopy(AUXREC)
        check(cfg)
        change(cfg)
        with pytest.raises(ValueError, match=words):
            check(cfg)


def test_ni_driver_asks_for_every_channel_and_never_for_overwriting(monkeypatch):
    from unittest import mock

    from nidaqmx.constants import AcquisitionType, OverwriteMode, TerminalConfiguration

    from pyris import drivers
    task = mock.MagicMock()
    task.timing.samp_clk_rate = 1000.5
    monkeypatch.setattr("nidaqmx.Task", lambda *a: task)
    cfg = copy.deepcopy(AUXREC)
    d = drivers.load("analog_in", "ni")(cfg)
    with mock.patch("nidaqmx.stream_readers.AnalogMultiChannelReader") as reader:
        def fill(data, n, timeout):
            data[:] = np.arange(data.size).reshape(data.shape)
            return n
        reader.return_value.read_many_sample.side_effect = fill
        d.start()
        got = d.read()
    calls = task.ai_channels.add_ai_voltage_chan.call_args_list
    assert [c.args[0] for c in calls] == ["Dev1/ai0", "Dev1/ai1"]
    assert calls[0].kwargs == {"min_val": -10.0, "max_val": 10.0, "terminal_config": TerminalConfiguration.RSE}
    assert task.timing.cfg_samp_clk_timing.call_args.kwargs["sample_mode"] == AcquisitionType.CONTINUOUS
    assert task.in_stream.over_write == OverwriteMode.DO_NOT_OVERWRITE_UNREAD_SAMPLES
    assert d.rate == 1000.5 and got.shape == (50, 2) and list(got[0]) == [0, 50]
    d.stop()
    task.close.assert_called_once()


def test_settings_of_the_vr_controller_are_in_the_ach_file(run, tmp_path):
    cfg, file = config(tmp_path, high_s=20.0, period_s=26.0), tmp_path / "vr_simulated.json"  # 1 s: time for the change also on a busy computer
    cfg["vr_controller_file"] = str(tmp_path / "vr.json")
    gain, stop = ["2.0"], threading.Event()

    def controller():
        while not stop.wait(0.005):
            status.write(file, True, {"VR_controller.speedamplification": gain[0], "mfb.PSduration": "1.0"})
    writer = threading.Thread(target=controller)
    writer.start()
    try:
        e = run(cfg)
        until(lambda: e.recordings)
        until(lambda: e.state == "recording" and not isinstance(next(iter(e._files.values())).vr, str)
              and next(iter(e._files.values())).vr)
        gain[0] = "3.0"
        until(lambda: len(e.recordings) >= 2)
    finally:
        stop.set()
        writer.join()
    first, second = (ach(tmp_path / "data" / f"S1-T{n}.ach") for n in (1, 2))
    assert first["VR_controller.speedamplification"] == '"2.0"' and first["mfb.PSduration"] == '"1.0"'
    assert not any("at_start" in name for name in first)
    assert second["VR_controller.speedamplification"] == '"3.0"'
    assert second["pyris.at_start.VR_controller.speedamplification"] == '"2.0"'
    assert not any(r["problems"] for r in e.recordings[:2])  # told in the log, but not as an error
    assert any("changed during the recording" in text for _, _, text in e.log)


def test_settings_of_a_vr_controller_that_has_crashed_are_left_out_with_a_warning(run, tmp_path):
    cfg, file = config(tmp_path), tmp_path / "vr_simulated.json"
    cfg["vr_controller_file"] = str(tmp_path / "vr.json")
    status.write(file, True, {"mfb.PSduration": "1.0"})
    old = json.loads(file.read_text())
    file.write_text(json.dumps({**old, "written": "2026-01-01T00:00:00+01:00"}))
    e = run(cfg)
    until(lambda: e.recordings)
    assert "mfb.PSduration" not in ach(tmp_path / "data" / "S1-T1.ach") and not e.recordings[0]["problems"]
    assert any(level == "WARN" and "may be missing" in text for _, level, text in e.log)


def four(cfg):
    cfg["channels"] += [{"name": n, "input": i, "key": "analog"} for n, i in (("a", "ai2"), ("b", "ai3"))]
    return cfg


def test_only_the_channels_to_save_are_in_the_files(run, tmp_path):
    cfg = four(config(tmp_path))
    cfg["channels"][0]["save"] = cfg["channels"][2]["save"] = False  # the trigger is saved all the same
    cfg["channels"][1]["show"] = False
    e = run(cfg)
    until(lambda: e.recordings)
    head, data = read_lvd(tmp_path / "data" / "S1-T1.lvd")
    assert head[1] == 3 and np.array_equal(data, e.device.signal(1000, 5000)[:, [0, 1, 3]])
    a = ach(tmp_path / "data" / "S1-T1.ach")
    assert [a[f"auxrec.channel{n}"] for n in range(3)] == ['"shutter"', '"Running"', '"b"'] and "auxrec.channel3" not in a
    assert a["auxrec.channel2.physical_channel"] == '"Dev1/ai3"' and a["pyris.channels_not_saved"] == '"a"'


def test_other_channels_without_a_restart(run, tmp_path):
    e = run(config(tmp_path, period_s=26.0))  # 1.15 s between two recordings: time for the change also on a busy computer
    until(lambda: e.recordings)
    assert "pyris.channels_not_saved" not in ach(tmp_path / "data" / "S1-T1.ach")
    more = four({"channels": copy.deepcopy(e.cfg["channels"])})["channels"]

    def changed():
        """A slow computer may come so late that the next recording runs already, and then it is refused."""
        try:
            e.use_channels(more, dict(e.cfg["trigger"]))
        except RuntimeError as error:
            assert "Not during a recording" in str(error)
            return False
        return True
    until(changed)
    assert e.listening
    until(lambda: any(len(r["problems"]) or read_lvd(tmp_path / "data" / f"{r['base']}.lvd")[1].shape[1] == 4 for r in list(e.recordings)))
    shapes = [read_lvd(tmp_path / "data" / f"{r['base']}.lvd")[1].shape for r in list(e.recordings)]
    assert [r["problems"] for r in e.recordings] == [[] for _ in shapes] and shapes == sorted(shapes) and shapes[0] == (5000, 2) and shapes[-1] == (5000, 4)
    assert e.latest(1)[1].shape[1] == 4


def test_a_recording_that_begins_while_the_channels_are_changed_is_not_cut_off(run, tmp_path):
    """The change has looked already, and then the start signal comes."""
    e = run(config(tmp_path, period_s=26.0))
    until(lambda: e.recordings)
    before, rest = copy.deepcopy(e.cfg["channels"]), e.board.rest

    def late():
        until(lambda: e._recording)
        return rest()
    e.board.rest = late
    with pytest.raises(RuntimeError, match="Not during a recording"):
        e.use_channels(four({"channels": copy.deepcopy(before)})["channels"], dict(e.cfg["trigger"]))
    assert e.listening and e.cfg["channels"] == before
    until(lambda: len(e.recordings) > 1)
    assert [r["problems"] for r in e.recordings] == [[], []]


def test_between_two_recordings_it_stops_without_a_fault(run, tmp_path):
    e = run(config(tmp_path, period_s=26.0))
    until(lambda: e.recordings)
    until(lambda: e.board.rest())
    until(lambda: not e.listening)
    assert e._reason == "" and not e._recording
    e.listen()
    assert e.listening


def test_a_file_that_is_not_complete_yet_keeps_the_channels_it_was_made_with(run, tmp_path):
    e = run()
    wait, complete = threading.Event(), e._complete
    e._complete = lambda f: (wait.wait(10), complete(f))
    until(lambda: e.state == "recording")
    until(lambda: e.state == "live")
    e.use_channels(four({"channels": copy.deepcopy(e.cfg["channels"])})["channels"][2:] + [e.cfg["channels"][0]], dict(e.cfg["trigger"]))
    wait.set()
    until(lambda: e.recordings)
    a = ach(tmp_path / "data" / "S1-T1.ach")
    assert a["auxrec.channel0"] == '"shutter"' and a["auxrec.channel1"] == '"Running"' and "auxrec.channel2" not in a


def test_channels_that_the_board_refuses_leave_everything_as_it_was(run):
    e = run()
    before, start = copy.deepcopy(e.cfg["channels"]), e.device.start

    def refuse():
        if len(e.device.cfg["channels"]) > 2:
            raise OSError("There is no input ai99.")
        start()
    e.device.start = refuse
    with pytest.raises(RuntimeError, match="no input ai99.*as before"):
        e.use_channels(four({"channels": copy.deepcopy(before)})["channels"], dict(e.cfg["trigger"]))
    assert e.cfg["channels"] == before and e.listening
    with pytest.raises(ValueError, match="same input"):
        e.use_channels([before[0], {**before[1], "input": "ai0"}], dict(e.cfg["trigger"]))
    until(lambda: e.recordings)
    assert e.recordings[0]["problems"] == []


def test_the_board_is_asked_for_the_new_channels(run):
    """A driver has a copy of the settings: with the old channels it would go on giving their samples."""
    e = run(listen=False)
    e.use_channels(four({"channels": copy.deepcopy(e.cfg["channels"])})["channels"], {**e.cfg["trigger"], "channel": "a"})
    assert [c["input"] for c in e.device.cfg["channels"]] == ["ai0", "ai1", "ai2", "ai3"] and not e.listening
    assert e.device.cfg["trigger"]["channel"] == "a"


def test_inputs_depend_on_the_board_and_its_wiring():
    from pyris.engine.auxrec.device import input_problem
    differential = [f"ai{k}" for k in range(32) if k % 16 < 8]
    assert not input_problem("ai17", differential, "NI board", "DIFF")
    assert input_problem("ai8", differential, "NI board", "DIFF") == \
        "NI board has no input ai8 with differential wiring. It has ai0 to ai7, ai16 to ai23."
    assert not input_problem("ai40") and input_problem("ai05") and input_problem("ao1")  # without a board: only the form


def test_a_pulse_of_one_sample_is_shown_at_a_high_rate():
    import threading
    import types

    from pyris.engine.auxrec import engine as m
    e = types.SimpleNamespace(_lock=threading.RLock(), _bin=100, _shown_rate=2000.0, _rest=np.zeros((0, 2)), _ring=np.full((120000, 2), np.nan), _at=0, cfg={"channels": [1, 2]})
    v = np.zeros((100000, 2))
    v[43210, 1], v[70001, 1] = 5.0, -3.0
    for i in range(0, len(v), 777):  # blocks that do not fit the bins
        m.AuxRecEngine._show(e, v[i:i + 777])
    t, shown = m.AuxRecEngine.latest(e, 10)
    assert len(t) == 2000 and t[-1] == 0 and shown[:, 0].max() == 0
    assert t[shown[:, 1] == 5.0] == pytest.approx(0.4321 - 1, abs=0.002) and t[shown[:, 1] == -3.0] == pytest.approx(0.70001 - 1, abs=0.002)


def test_a_recording_of_the_2d_tunnel_gets_a_vrd_file(run, tmp_path):
    cfg, file = config(tmp_path), tmp_path / "shown_simulated.json"
    cfg["vr_stimulus_file"] = str(tmp_path / "shown.json")
    now = time.time()
    file.write_text(json.dumps({"written": now, "shows": [{"kind": "tunnel_2d", "since": now - 9, "until": now + 999, "length": 24, "units_per_volt": -0.2,
                                                         "right_deg_per_volt": 0.1, "target_interval_s": 26, "events": []}]}))
    e = run(cfg)
    until(lambda: e.recordings)
    assert "Current_Length = 24" in (tmp_path / "data" / "S1-T1.vrd").read_text() and not e.recordings[0]["problems"]


def test_a_vrd_file_that_cannot_be_written_is_told(run, tmp_path):
    cfg = config(tmp_path)
    cfg["vr_stimulus_file"] = str(tmp_path / "shown.json")
    (tmp_path / "shown_simulated.json").write_text("not json")
    e = run(cfg)
    until(lambda: e.recordings)
    assert any(".vrd" in p for p in e.recordings[0]["problems"]) and (tmp_path / "data" / "S1-T1.lvd").exists()
