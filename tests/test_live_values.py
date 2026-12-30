"""The newest values of everything that is recorded, beside the traces of the auxiliary recorder: for triggers and scripts (engine/triggers/live.py, sources.py)."""

import copy
import socket
import threading
import time
import types

import numpy as np
import pytest
from test_vrcontrol import make, window  # noqa: F401  fixtures

from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.triggers import live
from pyris.engine.triggers.link import PORTS, Giver, Others, Taker
from pyris.engine.triggers.live import Beside, Hub, Series, Signal
from pyris.engine.triggers.settings import TRACE, complete
from pyris.engine.triggers.sources import Clock, Source, absent, of, place_of
from pyris.engine.triggers.watch import Watch


def until(condition, seconds=30.0, what=None):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, what() if what is not None else "it did not come"
        time.sleep(0.005)


def series(*names, title="Imaging", **about):
    s = Series(title, **about)
    s.describe(Signal(f"{title}: {n}", n, "counts") for n in names)
    return s


class Fake(types.SimpleNamespace):
    """In place of an engine."""


class Given(Source):
    """A source whose values come from the test."""
    title, kind = "Imaging", "imaging"

    def signals(self, e):
        return [Signal(n, f"Mean of {n}", "counts") for n in e.names]

    def new(self, e):
        rows, e.rows = e.rows, []
        return (rows, [time.perf_counter()] * len(rows)) if rows else None


@pytest.fixture
def fake(monkeypatch):
    """engine with names and rows; hub.offer takes it."""
    monkeypatch.setattr("pyris.engine.triggers.sources.of", lambda e: Given(e) if hasattr(e, "names") else None)
    return lambda *names: Fake(names=list(names), rows=[])


# ---------------------------------------------------------------------- one source
def test_a_series_keeps_the_newest_values_and_their_order():
    s = series("a", "b")
    assert s.at([time.perf_counter()], [0, 1]).shape == (1, 2) and np.isnan(s.at([time.perf_counter()], [0])).all() and s.late is None
    s.add([[1, 10], [2, 20], [3, 30]], now=100.0)
    s.add([[4, 40]], now=100.5)
    count, rows = s.since(1)
    assert count == 4 and rows[:, 0].tolist() == [2, 3, 4] and s.since(4)[1].shape == (0, 2) and s.since(-5)[1].shape == (4, 2)
    assert np.isnan(s.at([99.0], [1])[0, 0]) and s.at([100.0, 100.2, 100.5, 200.0], [1])[:, 0].tolist() == [30, 30, 40, 40]
    assert not s.describe(s.signals) and s.version == 1
    assert s.describe([Signal("Imaging: c", "c")]) and s.version == 2 and s.since(0) == (4, pytest.approx(np.zeros((0, 1)))) and np.isnan(s.at([200.0], [0])).all()
    s.add([[7]], now=201.0)
    assert s.since(0)[1].tolist() == [[7]]


def test_a_series_forgets_what_is_old(monkeypatch):
    monkeypatch.setattr(live, "MOST_ROWS", 10)
    s = series("a")
    s.add(np.arange(4)[:, None], now=1.0)
    s.add(np.arange(4, 30)[:, None], now=2.0)  # more than it keeps
    assert s.since(0) == (30, pytest.approx(np.arange(20, 30)[:, None])) and s.at([2.0], [0]) == 29


def test_how_late_a_value_is():
    s = series("a")
    s.add([[1], [2], [3]], [9.99, 9.98, 9.90], now=10.0)
    assert s.late == pytest.approx((0.02, 0.10))
    clock = Clock()  # of a source that only counts: the quickest is taken as not late
    assert clock([1.0], 101.0) == pytest.approx([101.0]) and clock([1.5, 2.0], 102.1) == pytest.approx([101.5, 102.0])
    assert clock([0.1], 110.0) == pytest.approx([110.0])  # it counts anew


# ---------------------------------------------------------------------- beside the samples
def test_values_lie_over_the_next_block_in_their_order_and_none_is_missed(fake):
    hub, e, other = Hub(), fake("a", "b"), fake("c")
    hub.offer(e)
    hub.offer(other)
    names = [c["name"] for c in hub.channels()]
    assert names == ["Imaging: a", "Imaging: b", "Imaging 2: c"]  # no two have the same name
    b = Beside(["Imaging 2: c", "Imaging: a"], hub)
    first, second = hub.own()
    assert np.isnan(b.rows(3)).all()
    first.add([[1, 0], [2, 0], [3, 0]])
    assert b.rows(6)[:, 1].tolist() == [1, 1, 2, 2, 3, 3] and np.isnan(b.rows(2)[:, 0]).all()
    assert b.rows(4)[:, 1].tolist() == [3] * 4  # it stays until the next one
    first.add([[k, 0] for k in range(10)])
    second.add([[50]])
    v = b.rows(5)
    assert v[-1].tolist() == [50, 9] and v[:, 1].tolist() == [1, 3, 5, 7, 9]  # more values than samples: the last one of each sample counts
    e.names = ["b", "a"]  # the user has changed the ROIs: the same name, another column
    until(lambda: hub.look() or first.version == 2)
    first.add([[5, 6]])
    assert b.rows(1).tolist() == [[50, 6]]
    hub.withdraw(e)
    assert b.rows(1).tolist() == [[50, 6]] and hub.of("Imaging: a") is None


def test_a_level_of_another_source_starts_something(fake, monkeypatch):
    hub, e, found = Hub(), fake("ROI 1"), []
    monkeypatch.setattr(live, "hub", hub)
    hub.offer(e)
    t = complete({"starts": TRACE, "channel": "Imaging: ROI 1", "level_v": 100.0, "goes": "above", "stays_ms": 0.0})
    monkeypatch.setattr("pyris.engine.triggers.watch.Beside", lambda names: Beside(names, hub))
    w = Watch(t, {}, ["a", "b"], 1000.0, threading.RLock(), lambda i, s: found.append(i), live=[c["name"] for c in hub.channels()])
    block = np.full((10, 2), 1e6)  # what the recorder reads does not count here
    s = hub.own()[0]
    w.feed(block, 0, 0)
    assert not found  # not known yet: nothing begins
    s.add([[150]])
    w.feed(block, 10, 0)  # above from the start on: it has not gone above
    s.add([[50]])
    w.feed(block, 20, 0)
    s.add([[50], [150]])
    w.feed(block, 30, 0)
    w.feed(block, 40, 0)
    assert found == [35]


# ---------------------------------------------------------------------- who asks
def test_the_engines_are_left_alone_unless_somebody_wants_it(fake, monkeypatch):
    monkeypatch.setattr(live, "WANTED_S", 0.2)
    hub, e = Hub(), fake("a")
    hub.offer(e)
    hub.offer(Fake())  # nothing for others
    e.rows = [[1]]
    hub.channels()
    time.sleep(0.1)
    assert e.rows and hub._thread is None and len(hub.own()) == 1
    hub.want()
    until(lambda: hub.own()[0].count == 1)
    assert hub.wanted
    until(lambda: hub._thread is None)
    e.rows = [[2]]
    time.sleep(0.1)
    assert e.rows and not hub.wanted
    hub.want(far=True)  # another computer: that does not ask further computers
    until(lambda: hub.own()[0].count == 2)
    assert not hub.wanted


def test_an_engine_that_has_an_error_does_not_end_the_others(fake):
    hub, bad, good = Hub(), fake("a"), fake("b")
    hub.offer(bad)
    hub.offer(good)
    hub.channels()
    bad.rows, good.rows = [["no number"]], [[1]]
    hub.want()
    until(lambda: hub.own()[1].count == 1)
    good.rows = [[2]]
    until(lambda: hub.own()[1].count == 2)
    assert hub.own()[0].count == 0 and "Error" in hub._own[0].problem


# ---------------------------------------------------------------------- over the network
def linked(giving, taking, port, name="127.0.0.1"):
    said = []
    return Others(f"{name}:{port}", 1, lambda: None, lambda *b: None, lambda words, level="INFO": said.append((level, words)), taking), said


def test_the_values_of_another_computer(fake):
    there, here, e = Hub(), Hub(), fake("ROI 1", "ROI 2")
    there.offer(e)
    giver = Giver(0, place="Main", hub=there)
    others, said = linked(there, here, giver.port)
    until(lambda: here.channels())
    assert here.channels()[0] == {"name": "Imaging: ROI 1", "description": "Mean of ROI 1", "unit": "counts", "group": "Imaging", "place": "Main"}
    assert others.state()[0] == "ok" and "Main (127.0.0.1)" in others.state()[1] and others.recorder is None
    s = here.series()[0]
    e.rows = [[1, 2]]
    time.sleep(0.3)
    assert s.count == 0 and e.rows  # nobody wants it here, so nothing is read there
    b = Beside(["Imaging: ROI 2"], here)

    def comes(value):
        until(lambda: b.rows(1)[0, 0] == value)
    comes(2)
    e.rows = [[3, 4]]
    comes(4)
    assert 0 <= s.late[0] < 1
    assert not there.wanted and there._busy  # it is asked for others: that must not make it ask further computers
    e.names = ["ROI 2"]
    until(lambda: [c["name"] for c in here.channels()] == ["Imaging: ROI 2"])
    e.rows = [[9]]
    comes(9)
    giver.close()
    until(lambda: not s.there)
    others.close()
    assert not here.series()


def test_two_programs_of_a_computer_and_its_own(fake):
    a, b, here = Hub(), Hub(), Hub()
    x, y = fake("x"), fake("y")  # a hub does not keep an engine alive
    a.offer(x)
    b.offer(y)
    first = Giver(0, hub=a, place="Aux")
    own = Giver(0, hub=here)
    second = Giver(0, hub=b, place="Aux")
    said = []
    others = Others(f"127.0.0.1:{first.port};127.0.0.1:{own.port}; 127.0.0.1:{second.port}", 1, lambda: None, lambda *k: None,
                    lambda words, level="INFO": said.append((level, words)), here)
    until(lambda: len(here.channels()) == 2 and others.takers[1].own)
    assert sorted(c["name"] for c in here.channels()) == ["Imaging on Aux: y", "Imaging: x"] or sorted(c["name"] for c in here.channels()) == [
        "Imaging on Aux: x", "Imaging: y"]
    assert "No other program" in others.state()[1]
    others.close()
    for g in (first, own, second):
        g.close()


def free_ports():
    """The first of PORTS free ports in a row. Below those that the system gives out itself: Windows gives them one after the other, so the next ones are often taken."""
    for port in range(21000, 30000, PORTS):
        held = []
        try:
            for k in range(PORTS):
                held.append(socket.create_server(("", port + k)))
            return port
        except OSError:
            continue
        finally:
            for s in held:
                s.close()
    raise AssertionError("no free ports")


def test_a_port_is_free_again_after_closing():
    first = Giver(free_ports(), hub=Hub())
    first.close()
    until(lambda: "traces for others" not in [t.name for t in threading.enumerate()])
    second = Giver(first.port, hub=Hub())
    assert second.port == first.port
    third = Giver(first.port, hub=Hub())  # another program of the same computer
    assert first.port < third.port < first.port + PORTS
    second.close()
    third.close()


def test_a_name_is_tried_with_all_ports_and_told_once():
    port = 47311
    said = []
    others = Others("127.0.0.1", port, lambda: None, lambda *k: None, lambda words, level="INFO": said.append((level, words)), Hub())
    until(lambda: said)
    assert len(others.takers) == PORTS and len(said) == 1 and said[0][0] == "WARN" and others.state()[0] == "warning"
    others.close()


def test_only_one_of_two_givers_of_a_program_has_the_values(fake):
    hub, e, here = Hub(), fake("a"), Hub()
    hub.offer(e)
    first, second = Giver(0, hub=hub), Giver(0, hub=hub)
    takers = [Taker("127.0.0.1", g.port, lambda: None, lambda *b: None, hub=here) for g in (first, second)]
    until(lambda: here.channels() and all(t.connected for t in takers))
    here.want()

    def comes():
        e.rows = e.rows or [[1]]
        return here.series()[0].count >= 5
    until(comes)
    assert len(here.series()) == 1
    for x in (*takers, first, second):
        x.close()


def test_values_past_the_window():
    import multiprocessing as mp

    from pyris.engine.triggers.quick import ROOM, Quick
    q = Quick(mp.get_context("spawn"))
    q.offer(1)
    assert q.take() == []  # nobody wanted it
    q.offer(2)
    got = []
    until(lambda: got.extend(q.take()) or got)
    assert got == [(2,)]
    for k in range(ROOM + 50):  # nobody takes them for a while: it never waits, and there is an end
        q.offer(k)
    got.clear()
    until(lambda: got.extend(q.take()) or len(got) == ROOM)
    assert got[-1] == (ROOM - 1,)
    q.offer(7)
    time.sleep(0.1)
    q._until.value = 0.0  # for longer than WANTED_S
    assert q.take() == []


# ---------------------------------------------------------------------- the engines
@pytest.fixture
def shown(capsys):
    """engine -> its Series, asked until all values are there and it has said how late they are."""
    hubs = []

    def look(e, enough=20, seconds=20.0, ready=lambda s: True, poll=lambda: None, kind=""):
        """kind: that of the engine, where its settings do not come from a file."""
        if kind:
            e.cfg["rig"] = {**(e.cfg.get("rig") or {}), "engine": kind}
        hub = Hub()
        hubs.append((hub, e))
        hub.offer(e)
        s = hub.own()[0]

        def there():
            poll()
            hub.want()
            return s.count >= enough and s.late is not None and ready(s)
        until(there, seconds, lambda: f"{s.signals} {s.count} {hub._own[0].problem}")
        assert not hub._own[0].problem and all(x.name.startswith(f"{s.title}: ") and x.what for x in s.signals) and len({x.name for x in s.signals}) == len(s.signals)
        middle, most = s.late
        with capsys.disabled():
            print(f"\n{s.title} ({type(e).__name__}): {1000 * middle:.1f} ms late, at most {1000 * most:.1f}")
        assert -0.001 < middle < 1
        return s
    yield look
    for hub, e in hubs:
        hub.withdraw(e)


def names(s):
    return [x.name.split(": ", 1)[1] for x in s.signals]


def folders(cfg, tmp_path):
    cfg.update(_path=str(tmp_path / "rig.yaml"), min_free_disk_gb=0)
    for key in ("save_folder", "records_folder", "lost_frames_folder", "test_stack_id_folder"):
        if key in cfg:
            cfg[key] = str(tmp_path / key)
    return cfg


def test_the_images_of_a_widefield_setup(tmp_path, shown):
    from pyris.engine.engine import Engine
    cfg = folders(load_config(str(tmp_path / "none.yaml")), tmp_path)
    cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
    cfg["simulation"]["prerendered"] = True
    e = Engine(cfg)
    try:
        e.wait_ready()
        e.start_live()
        s = shown(e, poll=e.poll, ready=lambda s: np.isfinite(s.at([time.perf_counter()], range(len(s.signals)))).all())
        assert names(s) == [c["suffix"] for c in e.channels] and (s.at([time.perf_counter()], range(len(s.signals))) > 0).all()
    finally:
        e.shutdown()


def test_every_frame_of_the_fibers(tmp_path, shown):
    from pyris.engine.fiber.engine import FiberEngine
    from pyris.engine.fiber.simulation import CENTRES
    from pyris.engine.fiber.traces import Roi
    cfg = folders(load_config(REPO_ROOT / "rigs" / "rig8-fiber" / "rig.yaml"), tmp_path)
    cfg["_simulate"] = True
    cfg["fiber"].update(sets_folder=str(tmp_path / "sets"), protocols_folder=str(tmp_path / "protocols"))
    e = FiberEngine(cfg)
    try:
        e.wait_ready()
        e.set_fibers([Roi(f"f{i}", *CENTRES[i], 20, number=i + 1) for i in (0, 2)])
        e.start_live()
        s = shown(e)  # without the window: nobody polls
        assert names(s) == ["f0", "f2"]
    finally:
        e.shutdown()


def test_the_rois_of_a_two_photon_setup(tmp_path, shown):
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from test_twophoton_engine import light
    from test_twophoton_engine import make as settings
    e = TwoPhotonEngine(settings(tmp_path))
    try:
        e.wait_ready()
        light(e)
        e.start_live()
        s = shown(e)  # without the window: nobody polls
        assert names(s) == [f"Whole image {c}" for c in e.channels]
        assert (s.since(0)[1] > 0).any()
    finally:
        e.shutdown()


def test_electrophysiology_every_ms_with_its_detectors(tmp_path, shown):
    from pyris.engine.ephys.engine import EphysEngine
    from pyris.engine.ephys.settings import EPHYS
    cfg = folders(copy.deepcopy(EPHYS), tmp_path)
    cfg["recorder"].update(late_ms=1e9)
    e = EphysEngine(cfg)
    try:
        e.wait_ready()
        e.listen()
        s = shown(e, 1000, kind="ephys")
        assert names(s)[:len(cfg["channels"])] == [c["name"] for c in cfg["channels"]] and s.count >= 1000
        at = s.count, time.perf_counter()
        time.sleep(1)
        until(lambda: s.count > at[0])
        assert (s.count - at[0]) / (time.perf_counter() - at[1]) == pytest.approx(1000, rel=0.3)  # none twice, none missed
    finally:
        e.shutdown()


def test_an_image_can_be_closed_while_it_is_read():
    """Reading shared memory that is closed ends the whole program, a recording too."""
    from pyris.engine.workers import Preview
    now, over, got = [None], threading.Event(), []

    def read():
        while not over.is_set():
            if (p := now[0]) is not None and (new := p.mean()) is not None:
                got.append(new[1])
    t = threading.Thread(target=read)
    t.start()
    try:
        for k in range(100):
            now[0] = p = Preview(None, 2048 * 2048, create=True)
            p.put(np.full((2048, 2048), 7, np.uint16), k, k)
            until(lambda: len(got) > k)
            p.close(unlink=True)
            assert p.mean() is None
    finally:
        over.set()
        t.join()
    assert set(got) == {7.0}


def test_the_memory_of_the_electrophysiology_is_not_closed_while_it_is_read(tmp_path):
    from pyris.engine.ephys.engine import EphysEngine
    from pyris.engine.ephys.settings import EPHYS
    from pyris.engine.triggers.sources import Ephys
    e = EphysEngine(folders(copy.deepcopy(EPHYS), tmp_path))
    try:
        e.wait_ready()
        source = Ephys(e)
        e.listen()
        until(lambda: e._newest(1)[0] > 0)
        with e.reading:
            t = threading.Thread(target=e._drop_memory)
            t.start()
            t.join(0.2)
            assert t.is_alive() and len(e._ring)
        t.join(10)
        assert not t.is_alive() and not len(e._ring) and source.new(e) is None
    finally:
        e.shutdown()


def test_the_tracking_of_the_behaviour_camera(tmp_path, shown):
    from pyris.engine.behaviour.engine import BehaviourEngine
    from test_behaviour import settings
    cfg = folders(settings(), tmp_path)
    cfg["training"]["labels_folder"] = str(tmp_path / "labels")
    e = BehaviourEngine(cfg)
    try:
        e.wait_ready()
        until(lambda: e.tracking_status != "loading")
        e.listen()
        s = shown(e, kind="behaviour")
        assert {n.rsplit(" ", 1)[1] for n in names(s)} >= {"x", "y", "likelihood"}
    finally:
        e.shutdown()


def test_what_the_vr_controller_gives_out(tmp_path, shown):
    from pyris.engine.vrcontrol.engine import VRControlEngine
    from pyris.engine.vrcontrol.settings import VRCONTROL
    cfg = copy.deepcopy(VRCONTROL)
    cfg["vr_controller_file"], cfg["ball"]["calibration_file"] = str(tmp_path / "vr.json"), str(tmp_path / "ball.yaml")
    e = VRControlEngine(cfg)
    try:
        e.wait_ready()
        e.start()
        s = shown(e, 100, kind="vrcontrol")
        assert names(s) == ["running", "visual flow", "rotation", "perturbation"]
    finally:
        e.shutdown()


def test_what_the_virtual_reality_shows():
    from pyris.engine.vr.display import NUMBERS
    e = Fake(cfg={"rig": {"engine": "vr"}}, now=dict.fromkeys(NUMBERS, 0.0))
    e.numbers = lambda: dict(e.now)
    s = of(e)
    s.look()
    assert s.take() is None  # nothing was written yet
    e.now.update(at=time.perf_counter(), on=1.0, condition=3.0, units=12.5)
    rows, at = s.take()
    now = dict(zip(names(s.series), rows[0]))
    assert (now["stimulus on"], now["condition"], now["position"]) == (1, 3, 12.5) and s.take() is None and at == [e.now["at"]]


def test_both_lights_of_the_photometry(tmp_path, shown):
    from pyris.engine.photometry.engine import PhotometryEngine
    from test_photometry import config
    e = PhotometryEngine(config(tmp_path, speed=1.0))
    try:
        e.wait_ready()
        e.listen()
        e.lights_on()
        s = shown(e, kind="photometry")
        assert names(s) == [light["name"] for light in e.lights.entries()]
    finally:
        e.shutdown()


# ---------------------------------------------------------------------- the programs
def test_a_window_gives_its_values_if_that_is_wanted(window):  # noqa: F811
    from pyris.gui.triggers.share import State
    w, _, until = window(traces={"give": True, "port": 0}, rig={"engine": "vrcontrol"})
    w.show_page("Settings")
    said = w.settings.findChildren(State)
    said[0].look()
    assert len(said) == 1 and said[0].text() == "No computer has asked for the data yet."
    here = Hub()
    others, _ = linked(None, here, w.giver.port)
    until(lambda: len(here.channels()) == 4)
    said[0].look()
    assert said[0].text() == "Another computer takes the data."
    here.want()
    w.engine.start()
    until(lambda: here.want() or here.series()[0].count > 10)
    assert [c["name"] for c in here.channels()][0] == "VR controller: running" and here.series()[0].there
    w.engine.stop()
    w._may_close = True
    w.close()
    until(lambda: not live.hub.own() and not live.hub.givers and not here.series()[0].there)
    others.close()


def test_a_window_gives_nothing_unless_it_is_switched_on(window):  # noqa: F811
    w, _, _ = window(rig={"engine": "vrcontrol"})
    assert w.giver is None and not live.hub.givers and w.link_state() == ("idle", "No other computer gets the data of this program.")
    assert [s.title for s in live.hub.own()] == ["VR controller"]


# ---------------------------------------------------------------------- which there are
def test_which_sources_a_setup_has():
    cfg = load_config(REPO_ROOT / "rigs" / "rig2-wf-1c-aux" / "rig.yaml")
    assert place_of(cfg) == "Aux"
    all_of_them = absent(cfg, ())
    assert ("Imaging", "Main") in all_of_them and "Imaging" not in [t for t, _ in absent(cfg, {"imaging"})]
    assert absent({}, ()) == [] and place_of({}) == ""


def test_an_engine_without_values_for_others():
    assert of(types.SimpleNamespace(cfg={})) is None
    assert of(types.SimpleNamespace(cfg={"rig": {"engine": "auxrec"}})) is None


def test_the_units_of_a_setup_have_their_letters():
    cfg = load_config(REPO_ROOT / "rigs" / "rig1-wf-1c-4x" / "B" / "rig.yaml")
    e = Fake(cfg=cfg, previews=[])
    assert of(e).series.title == "Imaging B"
