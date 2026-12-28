"""The EEG of people: floating point samples, markers in words, BrainVision files, and the amplifiers with an imitation of what each driver talks to."""

import copy
import csv
import json
import socket
import struct
import threading
import time
import types

import numpy as np
import pytest
from test_electrodes import until

from pyris.drivers import devices, scalp
from pyris.drivers.electrodes import brain_flow, brainvision_rda, lsl
from pyris.engine import newrig
from pyris.engine.combine import layout_of
from pyris.engine.ephys import brainvision, oefile
from pyris.engine.ephys.device import usual_channels
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, check, electrodes, of_person, sample_type
from pyris.engine.ephys.trace import Board

NAMES = ("Fp1", "Fp2", "C3", "C4", "P3", "P4", "O1", "O2")


def settings(inputs=("EEG1", "EEG3", "AUX2"), rate=250.0, **sections):
    cfg = copy.deepcopy(ELECTRODES)
    cfg["channels"] = [{"name": n, "input": n, "units": "V" if n.startswith("AUX") else "uV"} for n in inputs]
    cfg["electrodes"]["sample_rate_hz"] = rate
    cfg.update(started_by="here", file_ending="EEG")
    cfg["trigger"]["channel"] = ""
    for name, values in sections.items():
        cfg[name].update(values)
    return cfg


def read(board, n):
    got = [board.read()]
    while sum(map(len, got)) < n:
        got.append(board.read())
    return np.concatenate(got)


# ------------------------------------------------------------------ settings
def test_only_an_amplifier_for_people_has_floating_point_numbers():
    cfg = settings()
    check(cfg)
    assert of_person(cfg) and sample_type(cfg) == "float32" and electrodes(cfg) == ["EEG1", "EEG3"]
    assert not of_person(ELECTRODES) and sample_type(ELECTRODES) == "int16"


@pytest.mark.parametrize("change, words", [
    (lambda c: c["channels"].append({"name": "x", "input": "A1-1", "units": "uV"}), "EEG1, EEG2"),
    (lambda c: c["trigger"].update(channel="TTL1"), "no input TTL1"),
    (lambda c: c["channels"][2].update(units=""), "enter its units"),
    (lambda c: c["lsl"].update(unit="kV"), "uV, mV or V"),
    (lambda c: c["brainvision"].update(port=1.5), "whole number"),
])
def test_what_cannot_be_is_refused(change, words):
    cfg = settings()
    change(cfg)
    with pytest.raises(ValueError, match=words):
        check(cfg)


def test_a_new_setup_with_such_an_amplifier():
    cfg = newrig.empty("electrodes")
    newrig.choose(cfg, "electrodes", "openbci-cyton")
    assert [c["name"] for c in cfg["channels"]] == list(NAMES) and cfg["file_ending"] == "EEG" and cfg["started_by"] == "here"
    check(cfg)
    newrig.choose(cfg, "electrodes", "intan-rhx")
    assert not of_person(cfg) and cfg["file_ending"] == "LFP" and cfg["trigger"]["channel"] == "TTL1"
    for name, d in devices("electrodes").items():
        if d.driver in ("brain_flow", "lsl", "brainvision_rda"):
            cfg = newrig.empty("electrodes")
            newrig.choose(cfg, "electrodes", name)
            check(cfg)
            assert usual_channels(name)[0]["input"] == "EEG1" and not d.tried


# ------------------------------------------------------------------ a recording
@pytest.fixture
def recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = settings([f"EEG{k}" for k in range(1, 9)] + ["AUX2"], person={"reference": "A1", "ground": "Fpz"})
    for c, n in zip(cfg["channels"], NAMES):
        c["name"] = n
    cfg.update(_simulate=True, save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
               mouse_folder_local=str(tmp_path / "mice"))
    e = EphysEngine(cfg)
    try:
        until(lambda: not e.starting)
        assert not e.device_error and not e.about["can_measure"]
        e.listen()
        time.sleep(1.2)
        e.record()
        until(lambda: e.state == "recording")
        time.sleep(3.2)
        e.end_recording()
        until(lambda: e.recordings, 20)
        e.settle()
        yield e, tmp_path / "raw", tmp_path / "records"
    finally:
        e.shutdown()


def test_the_files_of_a_recording(recorded):
    e, raw, records = recorded
    (r,) = e.recordings
    assert r["status"] == "Saved", r["problems"]
    dat = raw / f"{r['base']}_EEG.dat"
    got = oefile.read(dat.with_suffix(""))
    assert got["data"].dtype == np.float32 and got["data"].shape[1] == 9 and len(got["data"]) == len(got["times"]) > 3 * 250
    assert np.any(got["data"] % 1), "whole numbers only: they were rounded on the way"
    about = json.loads(dat.with_suffix(".oebin").read_text(encoding="utf-8"))
    assert about["sample_format"] == "float32" and about["reference_electrode"] == "A1" and about["ground_electrode"] == "Fpz"
    source, layout = Board(dat.with_suffix(".oebin")), layout_of(dat, ".dat")
    assert source.samples == layout.rows == len(got["data"]) and layout.dtype == source.dtype
    np.testing.assert_array_equal(source.data(), got["data"])
    assert source.channels[0] == ("Fp1", "uV")

    # the markers where the stimulus was: the light sensor changes with every one of them
    head, marks = (dat.with_suffix(e_).read_text(encoding="utf-8") for e_ in (".vhdr", ".vmrk"))
    assert f"DataFile={dat.name}" in head and f"DataFile={dat.name}" in marks and "Ch1=Fp1,A1,1,µV" in head and "SamplingInterval=4000" in head and "IEEE_FLOAT_32" in head
    rows = [line.split("=", 1)[1].split(",") for line in marks.splitlines() if line.startswith("Mk")]
    stimuli = [(int(r[2]) - 1, r[1]) for r in rows if r[0] == "Stimulus"]
    light = got["data"][:, 8]
    assert len(stimuli) >= 3 and {t for _, t in stimuli} == {"S  1", "S  2"}
    assert all(at == 0 or light[at] != light[at - 1] for at, _ in stimuli)
    start = next(int(r[2]) - 1 for r in rows if r[1] == brainvision.START)
    assert start == about["start_trigger"]["high_at_sample"]
    events = next(records.rglob("*_EEG_events.csv"))
    with open(events, encoding="utf-8", newline="") as f:
        assert [(int(r["sample"]), r["name"], r["unit"]) for r in csv.DictReader(f) if r["kind"] == "marker"] == [(at, t, "Stimulus") for at, t in stimuli]


def test_commas_in_a_marker_stay_one_text(tmp_path):
    w = oefile.StreamWriter(tmp_path / "a", "EEG", 250.0, [{"name": "Cz", "units": "uV", "per_bit": 1.0, "input": "EEG1"}], 0, "s", "EEG", dtype=np.float32)
    w.write(np.zeros((10, 1), np.float32))
    with pytest.raises(ValueError, match="int16"):
        w.write(np.zeros((10, 1), np.int16))
    w.close()
    events = tmp_path / "events.csv"
    events.write_text('sample,time_s,kind,name,value,unit\n3,0,marker,"left, right",0,Task\n99,0,marker,late,0,Task\n')
    brainvision.write(tmp_path / "a_EEG.dat", events, 10)
    marks = (tmp_path / "a_EEG.vmrk").read_text(encoding="utf-8")
    assert r"Mk2=Task,left\1 right,4,1,0" in marks and "late" not in marks
    assert oefile.repair(tmp_path / "a_EEG.dat") == 10


# ------------------------------------------------------------------ BrainVision Recorder
class Recorder:
    """Sends what Recorder sends: 100 samples in a block, the first channel counts the samples."""

    def __init__(self, names=("Fp1", "Cz", "Ö1"), rate=1000.0):
        self.names, self.rate, self.skip, self.stopped, self.over = names, rate, set(), False, False
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.over:
            try:
                c, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._send, args=(c,), daemon=True).start()

    def _send(self, c):
        def message(kind, data):
            c.sendall(bytes.fromhex("8E45584396C9864CAF4A98BBF6C91450") + struct.pack("<II", 24 + len(data), kind) + data)
        n = len(self.names)
        try:
            with c:
                message(1, struct.pack("<Id", n, 1e6 / self.rate) + struct.pack(f"<{n}d", *[0.5] * n) + b"".join(x.encode("cp1252") + b"\0" for x in self.names))
                begin, block = time.perf_counter(), 0
                while not self.over:
                    if self.stopped:
                        message(3, b"")
                        return
                    if block * 100 / self.rate > time.perf_counter() - begin:
                        time.sleep(0.002)
                        continue
                    if block not in self.skip:
                        i = np.arange(block * 100, block * 100 + 100)
                        samples = np.stack([i * 2, i % 7, -i], axis=1)[:, :n].astype("<f4").tobytes()
                        marks = b"".join(struct.pack("<IIIi", 16 + len(t), 40, 1, -1) + t for t in ([b"Stimulus\0S  1\0", b"Response\0R128\0"] if block % 5 == 0 else []))
                        message(4, struct.pack("<III", block, 100, 2 * (block % 5 == 0)) + samples + marks)
                    block += 1
        except OSError:
            pass

    def close(self):
        self.over = True
        self.server.close()


@pytest.fixture
def recorder():
    r = Recorder()
    yield r
    r.close()


def rda(recorder, inputs=("EEG1", "EEG3")):
    b = brainvision_rda.BrainVisionRda(settings(inputs, brainvision={"port": recorder.port}))
    b.open()
    return b


def test_brainvision_recorder(recorder):
    b = rda(recorder)
    try:
        assert b.rate == 1000 and [c["name"] for c in b.about()["channels"]] == ["Fp1", "Cz", "Ö1"]
        b.start()
        x = read(b, 1200)
        assert x.dtype == np.float32
        np.testing.assert_array_equal(x[:, 0], np.arange(len(x)))  # the resolution is 0.5
        np.testing.assert_array_equal(x[:, 1], -np.arange(len(x)) / 2)
        assert b.markers()[:4] == [(40, "Stimulus", "S  1"), (40, "Response", "R128"), (540, "Stimulus", "S  1"), (540, "Response", "R128")] and not b.markers()
        recorder.stopped = True
        with pytest.raises(RuntimeError, match="stopped in BrainVision"):
            read(b, 10_000)
    finally:
        b.close()


def test_a_lost_block_is_filled(recorder):
    recorder.skip = {3}
    b = rda(recorder)
    try:
        b.start()
        x = read(b, 700)
        assert b.lost == 100 and (x[300:400, 0] == 299).all()
        np.testing.assert_array_equal(x[400:, 0], np.arange(400, len(x)))
        assert (540, "Stimulus", "S  1") in b.markers()
    finally:
        b.close()


def test_an_electrode_that_there_is_not_is_told_when_listening_begins(recorder):
    b = rda(recorder, ("EEG9",))
    try:
        assert len(b.about()["channels"]) == 3
        with pytest.raises(RuntimeError, match="no EEG9.*Usual channels"):
            b.start()
    finally:
        b.close()


def test_what_is_not_recorder():
    with socket.create_server(("127.0.0.1", 0)) as s:
        threading.Thread(target=lambda: s.accept()[0].sendall(b"x" * 100), daemon=True).start()
        with pytest.raises(RuntimeError, match="not from BrainVision Recorder"):
            brainvision_rda.BrainVisionRda(settings(brainvision={"port": s.getsockname()[1]})).open()
    with pytest.raises(RuntimeError, match="does not answer"):
        brainvision_rda.BrainVisionRda(settings(brainvision={"port": 1})).open()


# ------------------------------------------------------------------ BrainFlow
class Shim:
    """BoardShim of a Cyton: numbers from 0 to 255, one row for each value."""
    lose, made = range(0), []
    BOARD = {"eeg_channels": [1, 2, 3], "eeg_names": "Fp1,Fp2,C3", "emg_channels": [1, 2, 3], "accel_channels": [4, 5], "package_num_channel": 0, "timestamp_channel": 6, "marker_channel": 7,
             "battery_channel": 8, "sampling_rate": 250}

    def __init__(self, number, wish):
        self.wish, self.said, self.at, self.t0 = wish, [], 0, None
        Shim.made.append(self)

    get_board_descr = staticmethod(lambda number: dict(Shim.BOARD))
    disable_board_logger = staticmethod(lambda: None)

    def prepare_session(self):
        self.said.append("open")

    def config_board(self, text):
        self.said.append(text)

    def start_stream(self, n):
        self.at, self.t0 = 0, time.perf_counter()

    def _new(self):
        return [k for k in range(self.at, int((time.perf_counter() - self.t0) * 250)) if k not in self.lose]

    def get_board_data_count(self):
        return len(self._new())

    def get_board_data(self, n):
        k = np.array(self._new()[:n])
        self.at = int(k[-1]) + 1
        out = np.zeros((9, len(k)))
        out[0], out[1], out[3], out[5] = k % 256, k, -k + 0.25, k % 5
        return out

    def stop_stream(self):
        self.said.append("stop")

    def release_session(self):
        self.said.append("release")


@pytest.fixture
def flow(monkeypatch):
    import enum
    Shim.made, Shim.lose = [], range(0)
    module = types.SimpleNamespace(BoardShim=Shim, BrainFlowInputParams=types.SimpleNamespace, BrainFlowError=type("BrainFlowError", (Exception,), {}),
                                   BoardIds=enum.Enum("BoardIds", {"CYTON_BOARD": 0, "MUSE_2_BOARD": 38, "NO_BOARD": -100}))
    monkeypatch.setattr(brain_flow.BrainFlow, "_library", lambda self: module)
    return module


@pytest.mark.parametrize("lose", [range(0), range(40, 45), range(30, 330)])
def test_brainflow_numbers_every_sample(flow, lose):
    Shim.lose = lose
    b = brain_flow.BrainFlow(settings(brainflow={"board": "CYTON_BOARD", "serial_port": "COM7", "commands": "/2"}))
    b.open()
    try:
        assert "250 Hz" in b.label and [c["input"] for c in b.about()["channels"]] == ["EEG1", "EEG2", "EEG3", "AUX1", "AUX2", "AUX3"]
        b.start()
        x = read(b, 400)
        assert Shim.made[0].wish.serial_port == "COM7" and Shim.made[0].said == ["open", "/2"]
        assert b.lost == len(lose) and x.dtype == np.float32
        kept = [k for k in range(len(x)) if k not in lose]
        np.testing.assert_array_equal(x[kept, 0], kept)
        assert (x[list(lose), 0] == (lose[0] - 1 if lose else 0)).all()
        np.testing.assert_array_equal(x[kept, 1], -np.array(kept) + 0.25)
    finally:
        b.close()
    assert Shim.made[0].said[-2:] == ["stop", "release"]


def test_brainflow_without_a_name_or_with_a_wrong_rate(flow, monkeypatch):
    with pytest.raises(RuntimeError, match="which amplifier"):
        brain_flow.BrainFlow(settings()).open()
    with pytest.raises(RuntimeError, match="does not know the amplifier X"):
        brain_flow.BrainFlow(settings(brainflow={"board": "X"})).open()
    monkeypatch.setattr(scalp, "RATE_AFTER_S", 0.5)
    b = brain_flow.BrainFlow(settings(brainflow={"board": "MUSE_2_BOARD", "rate_hz": 200}))
    b.open()
    try:
        b.start()
        with pytest.raises(RuntimeError, match="not 200"):
            read(b, 1000)
    finally:
        b.close()


# ------------------------------------------------------------------ Lab Streaming Layer
class Node:
    def __init__(self, channels, k=0):
        self.channels, self.k = channels, k

    def child(self, name):
        return self

    def next_sibling(self, name):
        return Node(self.channels, self.k + 1)

    def child_value(self, key):
        return self.channels[self.k].get(key, "") if self.k < len(self.channels) else ""


class Info:
    def __init__(self, name, type_, rate, channels, source="s1"):
        self.about = name, type_, rate, channels, source

    name, type, nominal_srate, source_id = (lambda self, k=k: self.about[k] for k in (0, 1, 2, 4))
    channel_count = lambda self: len(self.about[3])
    channel_format = lambda self: "float"
    hostname = lambda self: "there"
    desc = lambda self: Node(self.about[3])


class Lsl:
    """pylsl. Its clock is not that of the computer: 1000 s apart."""
    IRREGULAR_RATE, cf_string, cf_double64, cf_int32 = 0.0, "string", "double", "int"
    proc_clocksync, proc_dejitter, proc_monotonize = 1, 2, 4
    LostError = type("LostError", (RuntimeError,), {})

    def __init__(self, *streams):
        self.streams, self.gone, self.gap = streams, False, 0
        outer = self

        class StreamInlet:
            def __init__(self, info, **how):
                self.of, self.at, self.how = info, None, how

            def info(self, timeout):
                return self.of

            def open_stream(self, timeout):
                self.t0, self.at = outer.local_clock(), 0

            def flush(self):
                self.at = int((outer.local_clock() - self.t0) * (self.of.nominal_srate() or 1))

            def close_stream(self):
                pass

            def pull_chunk(self, timeout, max_samples):
                if outer.gone:
                    raise outer.LostError()
                rate = self.of.nominal_srate()
                if not rate:  # a marker every 0.2 s
                    k = np.arange(self.at, int((outer.local_clock() - self.t0) / 0.2))
                    self.at += len(k)
                    return [[f"go {i}"] for i in k], [self.t0 + 0.2 * i for i in k]
                k = np.arange(self.at, min(self.at + max_samples, int((outer.local_clock() - self.t0) * rate)))
                self.at += len(k)
                if not len(k):
                    time.sleep(0.002)
                if outer.gap and self.at > 300:
                    self.t0, outer.gap = self.t0 + outer.gap, 0
                    return self.pull_chunk(timeout, max_samples)
                return np.stack([k, k * 2, k % 3], axis=1).tolist() if len(k) else [], list(self.t0 + k / rate)
        self.StreamInlet = StreamInlet

    def local_clock(self):
        return time.perf_counter() - 1000

    def resolve_byprop(self, key, value, least, timeout):
        return [s for s in self.streams if getattr(s, key)() == value]

    def resolve_streams(self, timeout):
        return list(self.streams)


AMPLIFIER = Info("Amp", "EEG", 500.0, [{"label": "trig", "type": "TRIG", "unit": "V"}, {"label": "Cz", "type": "EEG", "unit": "millivolts"}, {"label": "Oz", "type": "EEG", "unit": "microvolts"}])
TASK = Info("Task", "Markers", 0.0, [{}])


def streams(monkeypatch, *found):
    module = Lsl(*found)
    for place in (scalp, lsl):
        monkeypatch.setattr(place, "library", lambda: module)
    return module


def test_a_stream_with_its_markers(monkeypatch):
    module = streams(monkeypatch, AMPLIFIER, TASK)
    b = lsl.Lsl(settings(("EEG1", "EEG2", "AUX1"), person={"markers": "Task"}))
    b.open()
    try:
        assert [(c["name"], c["input"], c["units"]) for c in b.about()["channels"]] == [("Cz", "EEG1", "uV"), ("Oz", "EEG2", "uV"), ("trig", "AUX1", "V")]
        b.start()
        x, marks = [], []
        while sum(map(len, x)) < 400:
            x.append(b.read())
            marks += b.markers()
        x = np.concatenate(x)
        np.testing.assert_array_equal(np.diff(x[:, 2]), 1)
        np.testing.assert_array_equal(x[:, 0], 2000 * x[:, 2])  # millivolts
        steps = np.diff([at for at, _, _ in marks])
        assert len(marks) >= 2 and np.abs(steps - 100).max() <= 1 and marks[0][1] == "Task" and marks[0][2].startswith("go ")
        module.gone = True
        with pytest.raises(RuntimeError, match="has ended"):
            b.read()
    finally:
        module.gone = False
        b.close()


def test_a_gap_in_the_times_of_a_stream_is_filled(monkeypatch):
    module = streams(monkeypatch, AMPLIFIER)
    module.gap = 0.8
    b = lsl.Lsl(settings(("EEG1",)))
    b.open()
    try:
        b.start()
        read(b, 900)
        assert abs(b.lost - 400) <= 1
    finally:
        b.close()


def test_which_stream(monkeypatch):
    streams(monkeypatch, AMPLIFIER, Info("Amp", "EEG", 500.0, [{}], "s2"))
    with pytest.raises(RuntimeError, match="several streams"):
        lsl.Lsl(settings()).open()
    b = lsl.Lsl(settings(lsl={"stream": "Amp", "source_id": "s2"}))
    b.open()
    assert any("µV is taken" in w for w in b.about()["headstages"])
    b.close()
    streams(monkeypatch, TASK)
    with pytest.raises(RuntimeError, match="no stream of type EEG"):
        lsl.Lsl(settings()).open()
    with pytest.raises(RuntimeError, match="no sampling rate"):
        lsl.Lsl(settings(lsl={"stream": "Task"})).open()


def test_markers_that_are_not_there(monkeypatch):
    streams(monkeypatch, AMPLIFIER)
    with pytest.raises(RuntimeError, match="no marker stream called Task"):
        lsl.Lsl(settings(person={"markers": "Task"})).open()
