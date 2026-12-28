"""The exchange with Bonsai (drivers/exchange/bonsai.py): OSC, who may connect, traces and triggers from it, and the file beside the recording. Bonsai is imitated by a socket."""

import copy
import csv
import math
import socket
import struct
import time

import pytest
from test_behaviour_events import ready
from test_stim import until

from pyris import rigs
from pyris.drivers.exchange import bonsai as driver
from pyris.engine.auxrec import sidefile
from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.outside import address
from pyris.engine.config import REPO_ROOT, load_config, shipped
from pyris.engine.triggers import osc
from pyris.engine.triggers.live import Hub, hub
from pyris.engine.triggers.outside import EVENT_HIGH, MOST_NAMES, Inlet


# ------------------------------------------------------------------ the messages
def test_a_message_as_in_the_specification():
    """The two examples of the OSC 1.0 specification, byte by byte."""
    assert osc.message("/oscillator/4/frequency", 440.0) == b"/oscillator/4/frequency\0,f\0\0\x43\xdc\0\0"
    raw = bytes.fromhex("2f666f6f000000002c69697366660000000003e8ffffffff68656c6c6f0000003f9df3b640b5b22d")
    (where, values), = osc.read(raw)
    assert where == "/foo" and values[:3] == [1000, -1, "hello"] and values[3:] == pytest.approx([1.234, 5.678])


def test_all_types_and_bundles():
    one = osc.message("/a", 1, 2**40, "x", 0.5)
    assert osc.read(one) == [("/a", [1, 2**40, "x", 0.5])]
    raw = b"/b\0\0,TFNdb[i]t\0\0" + struct.pack(">d", 2.5) + struct.pack(">i", 3) + b"abc\0" + struct.pack(">i", 7) + struct.pack(">II", 10, 2**31)
    assert osc.read(raw) == [("/b", [True, False, None, 2.5, "616263", 7, 10.5])]
    two = osc.message("/c")
    bundle = b"#bundle\0" + bytes(8) + osc.framed(one) + osc.framed(two)
    assert osc.read(bundle) == [("/a", [1, 2**40, "x", 0.5]), ("/c", [])]


@pytest.mark.parametrize("raw", [b"", b"abc", b"/a", b"x\0\0\0,i\0\0", b"/a\0\0,i\0\0\0\0", b"/a\0\0,b\0\0\xff\xff\xff\xff", b"/a\0\0,q\0\0", b"/a\0\0i\0\0\0",
                                 b"#bundle\0" + bytes(8) + b"\xff\xff\xff\xf0", b"#bundle\0" + bytes(8) + b"\0\0\0\x08/a"])
def test_damaged_messages_are_refused(raw):
    with pytest.raises(ValueError):
        osc.read(raw)


def test_bundles_in_bundles_have_an_end():
    raw = osc.message("/a")
    for _ in range(50):
        raw = b"#bundle\0" + bytes(8) + osc.framed(raw)
    with pytest.raises(ValueError, match="too many"):
        osc.read(raw)


def test_names_become_addresses():
    assert address("Lick") == "/pyris/value/Recorder/Lick" and address("Imaging: ROI 1 GCaMP") == "/pyris/value/Imaging/ROI_1_GCaMP"
    assert osc.part("a/b*[µ]") == "a_b____" and osc.part("") == "_"


# ------------------------------------------------------------------ traces
def test_values_and_events_become_traces():
    h, said = Hub(), []
    i = Inlet("Bonsai", "exchange", h, lambda words, level: said.append(words))
    i.there(False)
    i.expect("lick", "", event=True)
    assert [c["name"] for c in h.channels()] == ["Bonsai: lick"]  # can be chosen before Bonsai is open
    i.there(True)
    i.value("x", 1.5)
    i.event("lick")
    assert i.series.newest()[2].tolist() == [EVENT_HIGH, 1.5]
    until(lambda: i.series.newest()[2][0] == 0, step=i.tick)
    i.there(False)
    assert all(math.isnan(v) for v in i.series.newest()[2])  # without a connection nothing can start something
    i.there(True)
    assert i.series.newest()[2][0] == 0 and math.isnan(i.series.newest()[2][1])
    for k in range(MOST_NAMES + 5):
        i.value(f"n{k}", 0.0)
    assert len(i.series.signals) == MOST_NAMES and len(said) == 1


# ------------------------------------------------------------------ the connection
class Program:
    """In place of Bonsai."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.got = []

    def send(self, address, *values):
        self.sock.sendall(osc.framed(osc.message(address, *values)))

    def _get(self, n):
        out = b""
        while len(out) < n:
            piece = self.sock.recv(n - len(out))
            if not piece:
                raise ConnectionError
            out += piece
        return out

    def next(self):
        self.got += osc.read(self._get(osc.SIZE.unpack(self._get(4))[0]))
        return self.got[-1]

    def wait(self, address):
        while True:
            if (m := self.next())[0] == address:
                return m[1]

    def close(self):
        self.sock.close()


@pytest.fixture
def open_driver():
    made = []

    def make(**settings):
        got, said = [], []
        d = driver.Bonsai({"bonsai": {"from": "localhost", "port": 0, **settings}}, said=lambda words, level="INFO": said.append(words), came=got.append)
        made.append(d)
        d.open()
        d.start()
        d.got, d.told = got, said
        return d
    yield make
    for d in made:
        d.close()


def test_what_comes_is_sorted_and_nothing_else_happens(open_driver):
    d = open_driver()
    p = Program(d.port)
    p.send("/bonsai/value/x", "text", 2.5)
    p.send("/bonsai/event/lick", 7)
    p.send("/bonsai/note", "hello, mouse")
    p.send("/pyris/recording/start")
    p.sock.sendall(osc.framed(b"nonsense"))
    p.send("/bonsai/value/y", "no number")
    p.send("/bonsai/value/z", float("inf"))
    until(lambda: len(d.got) == 6)
    assert [(c.kind, c.name) for c in d.got] == [("value", "x"), ("event", "lick"), ("note", ""), ("other", ""), ("other", "y"), ("value", "z")]
    assert d.got[0].value == 2.5 and math.isnan(d.got[5].value) and d.got[2].cells == ("from", "/bonsai/note", "hello, mouse")
    assert len(d.told) == 4  # connected, and once for each thing that is odd
    p.close()
    until(lambda: not d.connected)


def test_only_named_computers_may_connect(open_driver, monkeypatch):
    d = open_driver()
    assert d._socket.getsockname()[0] == "127.0.0.1"  # no other computer even gets an answer
    monkeypatch.setitem(d.cfg["bonsai"], "from", "192.0.2.1")
    p = Program(d.port)
    with pytest.raises((ConnectionError, OSError)):
        p.next()
    until(lambda: d.told)  # the connection is closed first
    assert not d.connected and "refused" in d.told[-1] and not d.got


def test_what_is_no_osc_ends_the_connection(open_driver):
    d = open_driver()
    p = Program(d.port)
    p.sock.sendall(b"GET / HTTP/1.1\r\n\r\n")
    until(lambda: any("not OSC" in t for t in d.told) and not d.connected)
    assert not d.got


def test_a_program_that_reads_nothing_holds_nobody_up(open_driver):
    d = open_driver()
    p = Program(d.port)
    until(lambda: d.connected)
    longest = 0.0
    for k in range(60_000):
        t = time.perf_counter()
        d.show("/pyris/value/a", float(k), 0.0)
        d.tell("/pyris/trigger/" + "x" * 200, 1.0)
        longest = max(longest, time.perf_counter() - t)
    assert longest < 1.0 and d.state()[0] == "warning"
    c, = d._clients
    assert len(c._values) <= 1 and len(c._told) <= driver.MOST_WAITING
    p.close()


def test_a_flood_has_to_wait(open_driver, monkeypatch):
    monkeypatch.setattr(driver, "MOST_PER_S", 100)
    d = open_driver()
    p = Program(d.port)
    t = time.perf_counter()
    for _ in range(250):
        p.send("/bonsai/value/x", 1.0)
    until(lambda: len(d.got) == 250)
    assert time.perf_counter() - t > 1.5  # nothing is lost, it comes later


# ------------------------------------------------------------------ the file
class Part:
    def __init__(self, first, rise):
        self.first, self.rise = first, rise


def test_the_file_has_the_time_before_and_the_name_of_the_recording(tmp_path):
    s, part, quiet = sidefile.SideFile("_x.csv", ("what",)), Part(500, 1000), Part(0, 0)
    s.listen(1000.0)
    s.lay(400, ("too early",))
    s.lay(600, ("before",))
    s.begin(part, tmp_path / "aux_1", 1000.0)
    s.lay(1500, ("in it",))
    s.end(part)
    s.lay(1600, ("after",))
    assert s.complete(part, tmp_path / "S1-T7") == []
    assert (tmp_path / "S1-T7_x.csv").read_text().splitlines() == ["time_s,what", "-0.4000,before", "0.5000,in it"]
    s.listen(1000.0)
    s.begin(quiet, tmp_path / "aux_2", 1000.0)
    s.end(quiet)
    assert s.complete(quiet, tmp_path / "S1-T8") == [] and len(list(tmp_path.iterdir())) == 1  # nothing came: no file


def test_a_gap_is_a_problem_of_the_recording(tmp_path):
    s, before, during = sidefile.SideFile("_x.csv", ("what",)), Part(0, 0), Part(10, 10)
    s.listen(1000.0)
    s.begin(before, tmp_path / "aux_1", 1000.0)
    s.end(before)
    s.begin(during, tmp_path / "aux_2", 1000.0)
    s.gap()
    s.end(during)
    assert s.complete(before, tmp_path / "S1-T1") == [] and "rows are missing" in s.complete(during, tmp_path / "S1-T2")[0]


def test_a_file_that_is_there_is_not_touched_and_a_disk_that_fails_is_told(tmp_path):
    (tmp_path / "S1-T7_x.csv").write_text("old")
    s = sidefile.SideFile("_x.csv", ("what",))
    s.listen(1000.0)
    for name, folder in (("aux_1", tmp_path), ("aux_2", tmp_path / "gone")):
        part = Part(0, 0)
        s.begin(part, folder / name, 1000.0)
        s.lay(1, ("a",))
        s.end(part)
        problem, = s.complete(part, folder / "S1-T7")
        assert ("not touched" if folder == tmp_path else "could not be written") in problem
    assert (tmp_path / "S1-T7_x.csv").read_text() == "old" and "a" in (tmp_path / "aux_1_x.csv").read_text()


# ------------------------------------------------------------------ with the recorder
@pytest.fixture
def aux(tmp_path):
    """The recorder with simulated devices, and with what a new setup can have beside it."""
    engines = []

    def make(first_s=1.0, high_s=1.0, bonsai=(), harp=(), micro=(), **hardware):
        cfg = load_config(str(REPO_ROOT / "rigs" / "rig4-2p-aux" / "rig.yaml"))
        cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"), save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0)
        cfg["hardware"].update(hardware)
        cfg["bonsai"].update(bonsai)
        cfg["harp"].update(harp)
        cfg["microcontroller"].update(micro)
        cfg["simulation"].update(first_s=first_s, high_s=high_s, period_s=100.0)
        cfg["recorder"].update(pre_s=0.1, post_s=0.1)
        e = AuxRecEngine(cfg)
        engines.append(e)
        e.wait_ready()
        e.listen()
        until(lambda: e.listening and e.stim.high is False)
        return e
    yield make
    for e in engines:
        e.shutdown()


def test_an_event_of_bonsai_gives_a_puff_and_all_is_saved(aux, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    e = aux(first_s=6.0, high_s=4.0, exchange="bonsai", bonsai={"port": port, "sends": "Running", "events": "go"})
    until(lambda: e.outside.exchange is not None)
    v = ready(e, channel="Bonsai: go")
    v.arm("puff")
    p = Program(port)
    p.send("/bonsai/event/go")  # no recording runs: nothing is given
    assert len(p.wait("/pyris/recording/start")) == 1
    time.sleep(0.5)
    p.send("/bonsai/value/x", 1.5)
    p.send("/bonsai/event/go")
    p.send("/bonsai/note", "seen")
    after, = p.wait("/pyris/trigger/Air_puff")
    stop, = p.wait("/pyris/recording/stop")
    assert 0.4 < after < stop and stop == pytest.approx(4.0, abs=0.5)
    told = dict(p.got)
    number, name = told["/pyris/recording/name"]
    assert len(told["/pyris/value/Recorder/Running"]) == 2 and 0 <= told["/pyris/value/Recorder/Running"][1] < 1
    until(lambda: e.recordings, 40)
    assert e.recordings[0]["status"] == "Saved" and (e.recordings[0]["stack_id"], e.recordings[0]["base"]) == (number, name)
    rows = list(csv.DictReader(next((tmp_path / "data").rglob(f"{name}_bonsai.csv")).open(encoding="utf-8")))
    came = {r["address"]: r for r in rows}
    assert came["/bonsai/value/x"]["values"] == "1.5" and came["/bonsai/note"]["values"] == "seen" and came["/bonsai/note"]["way"] == "from"
    assert 0.3 < float(came["/bonsai/event/go"]["time_s"]) <= float(came["/pyris/trigger/Air_puff"]["time_s"]) + 0.05
    given = list(csv.DictReader(next((tmp_path / "data").rglob("*_events.csv")).open(encoding="utf-8")))
    assert len(given) == 1 and not list((tmp_path / "data").rglob("aux_*"))
    p.close()


def test_a_port_that_is_taken_does_not_keep_the_recorder_from_working(aux):
    with socket.create_server(("127.0.0.1", 0)) as s:
        e = aux(exchange="bonsai", bonsai={"port": s.getsockname()[1]})
        until(lambda: any("cannot be used" in text for _, _, text in e.log))
        assert e.outside.exchange is None and e.state in ("live", "recording")


def test_the_simulated_ones_give_traces(aux):
    e = aux(exchange="simulated", behaviour_board="simulated", harp={"encoder": "position"})
    until(lambda: {"Bonsai: simulated", "Harp Behavior board: Port 0", "Harp Behavior board: Encoder"} <= {c["name"] for c in e.stim.traces()})
    until(lambda: (got := hub.at([time.perf_counter()], ["Harp Behavior board: Encoder"])[0, 0]) == got)


def test_the_harp_board_gives_camera_triggers_in_a_recording(aux, tmp_path):
    e = aux(first_s=2.0, high_s=1.0, behaviour_board="simulated", harp={"camera0": "recording", "camera0_hz": 100})
    until(lambda: e.recordings, 40)
    rows = list(csv.DictReader(next((tmp_path / "data").rglob("*_harp.csv")).open(encoding="utf-8")))
    times = [float(r["time_s"]) for r in rows if r["input"] == "Camera 0"]
    assert 30 < len(times) < 160 and -0.05 < times[0] < 0.6 and times[-1] - times[0] == pytest.approx((len(times) - 1) / 100, abs=0.05)
    assert [int(r["value"]) for r in rows if r["input"] == "Camera 0"] == list(range(1, len(times) + 1))


def test_the_simulated_microcontroller_has_its_own_names_and_file(aux, tmp_path):
    e = aux(first_s=2.0, high_s=1.0, behaviour_board="microcontroller-inputs", micro={"inputs": "Lick = 7", "camera0": "recording", "camera0_hz": 100.0})
    until(lambda: {"Microcontroller: Lick", "Microcontroller: Camera 0"} <= {c["name"] for c in e.stim.traces()})
    until(lambda: e.recordings, 40)
    rows = list(csv.DictReader(next((tmp_path / "data").rglob("*_inputs.csv")).open(encoding="utf-8")))
    assert list(rows[0]) == ["time_s", "board_s", "input", "value"] and "Camera 0" in {r["input"] for r in rows} and not list((tmp_path / "data").rglob("*_harp.csv"))


# ------------------------------------------------------------------ only for setups that ask for it
@pytest.mark.parametrize("name", sorted(rigs.rigs()))
def test_no_setup_of_the_lab_has_them(name):
    rig = rigs.rigs()[name]
    for path in rig.units.values() or [rig.path]:
        cfg = load_config(path)
        assert {cfg["hardware"].get(k, "none") for k in ("exchange", "behaviour_board")} == {"none"}
        assert not str(cfg["hardware"].get("valves", "")).startswith("harp") and "harp" not in shipped(path).read_text(encoding="utf-8").lower()
        assert not {str(cfg["hardware"].get(k, "")).split("-")[0] for k in ("valves", "analog_in")} & {"microcontroller", "labjack", "mcc", "ced", "bpod"}


def test_the_settings_of_both_only_where_they_are(tmp_path):
    from PySide6 import QtWidgets

    from pyris.engine.auxrec.settings import AUXREC
    from pyris.gui.auxrec.window import BONSAI, HARP, HARP_OUT, MICRO, OTHER, AuxRecWindow, sections
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = copy.deepcopy(AUXREC)
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
    assert not {BONSAI, HARP, HARP_OUT, MICRO, OTHER} & {s[0] for s in sections(cfg)}  # a setup without them does not even show their settings
    cfg["hardware"].update(exchange="simulated", behaviour_board="simulated")
    assert HARP_OUT not in {s[0] for s in sections(cfg)} and HARP_OUT in {s[0] for s in sections({**cfg, "hardware": {**cfg["hardware"], "valves": "harp-behavior-outputs"}})}

    def names(**hardware):
        return {s[0] for s in sections({**cfg, "hardware": {**cfg["hardware"], "behaviour_board": "none", **hardware}})} & {HARP, HARP_OUT, MICRO, OTHER}
    assert names(behaviour_board="microcontroller-inputs") == names(valves="microcontroller-outputs") == {MICRO}
    assert names(valves="bpod-outputs") == names(analog_in="labjack-inputs") == names(analog_in="ced-inputs") == names(valves="mcc") == {OTHER} and names(valves="ni") == set()
    w = AuxRecWindow(AuxRecEngine(cfg))
    try:
        w.show()
        until(lambda: w.engine.outside.board is not None and w.engine.outside.exchange is not None, step=app.processEvents)
        for name, word in ((BONSAI, "Simulated Bonsai"), (HARP, "Simulated Harp")):
            tip = w.outside_tips[name]
            tip.look()
            assert word in tip.text()
        two = {**cfg["harp"], "camera0": "always", "copy_ir1": "DO0"}
        with pytest.raises(ValueError, match="DO0 has two uses"):
            w._check({**cfg, "harp": two})
        with pytest.raises(ValueError, match="more than the 30 mA"):
            w._check({**cfg, "hardware": {**cfg["hardware"], "valves": "harp-behavior-outputs"}, "harp": {**cfg["harp"], "led0_ma": 50}})
        with pytest.raises(ValueError, match="enter the pin"):
            w._check({**cfg, "hardware": {**cfg["hardware"], "valves": "microcontroller-outputs"}, "microcontroller": {**cfg["microcontroller"], "patterns": "5: fast"}})
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()
        app.processEvents()
