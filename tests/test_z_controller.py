"""Fine z on a controller of its own, and Thorlabs' DC servo controllers, against imitated ones: no real one was tried."""

import copy
import os
import struct
import time

import pytest
import serial

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_common_hardware import AWAY, Asi, Line, ZaberChain, cfg_of, settle  # noqa: E402
from test_twophoton_engine import make  # noqa: E402

from pyris import drivers  # noqa: E402
from pyris.drivers import catalogue, serial_stage  # noqa: E402
from pyris.engine import firstuse, newrig  # noqa: E402
from pyris.engine.twophoton import stagevalues  # noqa: E402


class Cube(Line):
    """A KDC101. It stays on the way until arrive()."""
    model, plugged, homed, enabled, past, at, to, stuck = b"KDC101", 9, True, True, 0, 100000, None, False

    def message(self, number, data):
        return struct.pack("<HHBB", number, len(data), 0x81, 0x50) + data

    def answer(self, data):
        number, = struct.unpack("<H", data[:2])
        if number == 0x0005:
            info = bytearray(84)
            info[4:4 + len(self.model)] = self.model
            info[76:78] = struct.pack("<H", self.plugged)
            return self.message(0x0006, bytes(info))
        if number == 0x0411:  # that a move is over can come by itself, before the answer
            return self.message(0x0464, bytes(14)) + self.message(0x0412, struct.pack("<Hi", 1, self.at))
        if number == 0x0429:
            return self.message(0x042A, struct.pack("<HI", 1, (0x10 if self.to is not None else 0) | self.homed << 10 | self.enabled << 31))
        if number == 0x043B:
            return self.message(0x043C, struct.pack("<Hi", 1, self.past))
        if number == 0x0453:
            assert data[4] == 0xD0 and len(data) == 12
            self.to = struct.unpack("<i", data[8:])[0]
        elif number == 0x0465:
            self.to = self.to if self.stuck else None
        elif number == 0x0443:
            self.to, self.at, self.homed = None, 0, True
        else:
            assert number == 0x0012
        return b""

    def arrive(self):
        self.at, self.to = self.to, None

    def orders(self, number):
        return [d for d in self.sent if d[:2] == struct.pack("<H", number)]


def ports(monkeypatch, **lines):
    """Several COM ports at once."""
    monkeypatch.setattr(serial, "Serial", lambda port, baud, **more: lines[port](port, baud, **more))


Z = {"motor": 1, "counts": 34.555, "min": 0, "max": 20000}


def one(**z):
    cfg = cfg_of("stage", "thorlabs-dc-servo", shared_line=False)
    for a, x in cfg["stage"]["axes"].items():
        x.update({**Z, **z} if a == "z_fine" else {"motor": None})
    return cfg


def two(first="zaber", second="thorlabs-dc-servo", **z):
    cfg = one(**z)
    cfg["hardware"]["stage"] = first
    cfg["stage"].update(z_device=second, z_com_port="COM10")
    for a, motor in (("x", 1), ("y", 2)):
        cfg["stage"]["axes"][a].update(motor=motor, counts=10, min=-5000, max=5000)
    return cfg


@pytest.fixture
def pair(monkeypatch):
    zaber, cube = ZaberChain(monkeypatch), Cube(monkeypatch)
    ports(monkeypatch, COM9=zaber, COM10=cube)
    return zaber, cube


# --- the controller alone --------------------------------------------
def test_kdc101(monkeypatch):
    c = Cube(monkeypatch)
    dev = drivers.connect(one(), "stage")[0]
    assert dev.axes == ("z_fine",) and "KDC101" in dev.label and c.baudrate == 115200
    assert dev.position() == {"z_fine": pytest.approx(100000 / 34.555)}
    dev.take()
    z = dev.position()["z_fine"]
    dev.move_to({"z_fine": z + 10})
    assert c.to == round((z + 10) * 34.555)
    c.at += 100
    dev.read()
    assert not dev.arrived and not dev.released
    dev.stop()
    assert c.orders(0x0465)[-1][2:4] == b"\x01\x01" and c.to is None  # its first motor, at once
    c.stuck, c.to = True, 5
    with pytest.raises(RuntimeError, match="still moves"):
        dev.stop()
    c.stuck = False
    dev.close()
    assert c.closed and not c.orders(0x0443), "it is never sent home"


@pytest.mark.parametrize("change, words", [({"model": b"BSC201"}, "not a KDC101"), ({"plugged": 6}, "PRM1-Z8")])
def test_another_thing_at_the_port(monkeypatch, change, words):
    c = Cube(monkeypatch)
    vars(c).update(change)
    with pytest.raises(RuntimeError, match=words):
        drivers.connect(one(), "stage")
    assert c.closed


@pytest.mark.parametrize("change, words", [({"homed": False}, "has not been homed"), ({"enabled": False}, "motor is off")])
def test_what_it_needs_before_it_is_moved(monkeypatch, change, words):
    c = Cube(monkeypatch)
    vars(c).update(change)
    dev = drivers.connect(one(), "stage")[0]
    with pytest.raises(RuntimeError, match=words):
        dev.take()
    with pytest.raises(RuntimeError, match="control box has the stage"):
        dev.move_to({"z_fine": 2900})
    assert not c.orders(0x0453) and not c.orders(0x0443)


def test_the_way_past_the_target_has_to_be_free(monkeypatch):
    c = Cube(monkeypatch)
    c.past = -round(50 * 34.555)
    dev = drivers.connect(one(max=2950), "stage")[0]
    dev.take()
    assert dev._beyond("z_fine") == pytest.approx(50, abs=0.1)
    with pytest.raises(ValueError, match="past each target"):
        dev.check({"z_fine": 2920})
    dev.check({"z_fine": 2890})


# --- the rotation mount has the same messages ------------------------
@pytest.mark.parametrize("model, plugged, per_deg", [(b"K10CR1", 0, 409600 / 3), (b"KDC101", 6, 1919.6418578623391)])
def test_rotation_mount(monkeypatch, model, plugged, per_deg):
    c = Cube(monkeypatch)
    c.model, c.plugged, c.homed = model, plugged, False
    power = drivers.connect(cfg_of("power", "thorlabs-rotation-mount", zero_deg=10.0), "power")[0]
    assert c.orders(0x0443) and c.to == round(10 * per_deg)
    assert not power.arrived()
    c.arrive()
    assert power.arrived()
    power.first_use = None
    power.set_percent(100.0)
    assert c.to == round(55 * per_deg)
    power.set_percent(0.0)  # it stops first, slowing down
    assert c.orders(0x0465)[-1][3] == 2 and c.to == round(10 * per_deg)


def test_a_kdc101_with_a_linear_stage_is_no_rotation_mount(monkeypatch):
    c = Cube(monkeypatch)
    with pytest.raises(RuntimeError, match="does not say that it runs a rotation mount"):
        drivers.connect(cfg_of("power", "thorlabs-rotation-mount", zero_deg=10.0), "power")
    assert c.closed and not c.orders(0x0443)


# --- two controllers -------------------------------------------------
def test_two_controllers_are_one_stage(pair):
    zaber, cube = pair
    dev, _, name = drivers.connect(two(), "stage")
    assert name == "zaber" and dev.axes == ("x", "y", "z_fine") and "COM9" in dev.label and "COM10" in dev.label
    dev.take()
    at = dev.position()
    assert at == {"x": 100, "y": 200, "z_fine": pytest.approx(100000 / 34.555)}
    dev.move_to({"x": 105.0, "z_fine": at["z_fine"] + 5})
    assert zaber.at[1, 1] == 1050 and cube.to == round((at["z_fine"] + 5) * 34.555)
    dev.read()
    cube.arrive()
    settle(dev)
    assert dev.arrived and not dev.released
    zaber.sent.clear(), cube.sent.clear()
    dev.move_to({"y": 201.0})
    assert not cube.orders(0x0453), "z gets no order that it does not need"
    dev.close()
    assert zaber.closed and cube.closed


def test_z_is_stopped_first_and_both_always(pair):
    zaber, cube = pair
    dev = drivers.connect(two(), "stage")[0]
    order = []
    for c, who in ((zaber, "xy"), (cube, "z")):
        def answer(data, c=c, who=who, was=c.answer):
            if b"stop" in data or data[:2] == b"\x65\x04":
                order.append(who)
            return was(data)
        c.answer = answer
    dev.take()
    dev.stop()
    assert order == ["z", "xy", "xy"]
    order.clear()
    cube.answer = lambda data: b""  # the cable of z is out
    with pytest.raises(RuntimeError, match="no whole answer"):
        dev.stop()
    assert order == ["xy", "xy"]


@pytest.mark.parametrize("which", [0, 1])
def test_a_move_without_an_order_of_either_stops_both(pair, which):
    zaber, cube = pair
    dev = drivers.connect(two(), "stage")[0]
    dev.take()
    settle(dev)
    if which:
        cube.at += 3000  # 87 µm
    else:
        zaber.at[1, 1] += 1000
    dev.read()
    assert ("z fine" if which else "(x)") in dev.released
    assert cube.orders(0x0465) and [s for s in zaber.sent if b"stop" in s]
    with pytest.raises(RuntimeError, match="control box has the stage"):
        dev.move_to({"x": 100.0})


def test_what_one_needs_before_it_is_moved_holds_for_both(pair):
    pair[1].homed = False
    dev = drivers.connect(two(), "stage")[0]
    with pytest.raises(RuntimeError, match="has not been homed"):
        dev.take()
    with pytest.raises(RuntimeError, match="control box has the stage"):
        dev.move_to({"x": 101.0})


def test_one_that_gives_up_by_itself(pair):
    dev = drivers.connect(two(), "stage")[0]
    dev.take()
    dev.parts[0].released = "The controller did not tell the end of a move."
    dev.read()
    assert "did not tell the end" in dev.released


def test_the_first_one_is_closed_if_the_second_one_does_not_open(pair):
    zaber, cube = pair
    cube.model = b"BSC201"
    with pytest.raises(RuntimeError, match="controller of fine z: .*BSC201"):
        drivers.connect(two(), "stage")
    assert zaber.closed and cube.closed


def test_what_does_not_fit(pair):
    cfg = two()
    cfg["stage"]["z_com_port"] = "COM9"
    with pytest.raises(RuntimeError, match="another COM port"):
        drivers.connect(cfg, "stage")
    assert any("same COM9" in p for p in catalogue.problems(cfg))
    with pytest.raises(ValueError, match="no device or driver"):
        drivers.connect(two(second="nothing"), "stage")
    with pytest.raises(RuntimeError, match="Leave stage.z_device empty"):
        drivers.connect(two(second="focus-lens"), "stage")
    assert not pair[0].sent


def test_asi_beside_it_keeps_its_own_checks(monkeypatch):
    asi, cube = Asi(monkeypatch), Cube(monkeypatch)
    asi.set["B"] = 0.02  # mm that it goes past a target
    ports(monkeypatch, COM9=asi, COM10=cube)
    cfg = two(first="asi-tiger")
    for a in ("x", "y"):
        cfg["stage"]["axes"][a].update(AWAY[a])
    dev = drivers.connect(cfg, "stage")[0]
    dev.take()
    assert dev._beyond("x") > 0 and dev._beyond("z_fine") == 0
    cfg["stage"]["axes"]["x"].update(min=500)
    dev.close()
    with pytest.raises(RuntimeError, match="zero of the controller"):  # of the ASI, whose zero can be set by hand
        drivers.connect(cfg, "stage")[0].take()


# --- first use --------------------------------------------------------
def test_each_has_its_checklist_and_the_strictest_holds(pair, tmp_path, monkeypatch):
    monkeypatch.setattr(firstuse, "FOLDER", tmp_path)
    cfg = two()
    assert drivers.untested(cfg)["stage"] == "Zaber stage, Thorlabs KDC101 or TDC001"
    mine = [t for t in firstuse.trials(cfg) if t.kind == "stage"]
    assert [t.name for t in mine] == ["Zaber stage", "Thorlabs KDC101 or TDC001 for fine z"]
    assert mine[0].path != mine[1].path and all(t.print for t in mine) and not firstuse.changed(cfg, mine[1])
    assert "z fine" not in firstuse.limits(mine[0].cfg, "stage")[0] and "z fine 0 to 20,000" in firstuse.limits(mine[1].cfg, "stage")[0]
    dev = drivers.connect(cfg, "stage")[0]
    assert dev.first_use.most("um") == 10
    dev.take()
    with pytest.raises(ValueError, match="Zaber stage"):
        dev.move_to({"x": 150.0})
    for c in mine[0].checks:
        mine[0].set(c, firstuse.WORKS)
    with pytest.raises(ValueError, match="KDC101"):
        dev.move_to({"x": 150.0})
    for t in dev.first_use.trials[1:]:
        for c in t.checks:
            t.set(c, firstuse.WORKS)
    assert dev.first_use.most("um") is None
    dev.move_to({"x": 150.0})


def test_two_of_the_same_kind_have_two_checklists():
    paths = {t.path for t in firstuse.trials(two(second="zaber")) if t.kind == "stage"}
    assert len(paths) == 2


# --- what is entered --------------------------------------------------
def test_every_stage_on_a_port_can_have_fine_z_alone():
    def of_this_kind(name):
        return issubclass(drivers.load("stage", name), serial_stage.SerialStage)
    assert {n for n in drivers.drivers("stage") if n != "simulated" and of_this_kind(n)} == set(serial_stage.Z_ALONE)


def test_the_window_for_a_new_setup_asks_for_it():
    cfg = one()
    paths = {p.path: p for p in catalogue.places(cfg, "stage")}
    assert ("stage", "z_com_port") not in paths and not paths["stage", "z_device"].needed
    newrig.enter(cfg, paths["stage", "z_device"], "zaber")
    paths = {p.path: p for p in catalogue.places(cfg, "stage")}
    assert paths["stage", "z_com_port"].needed and "Stage: COM port of the controller of fine z" in catalogue.missing(cfg)
    newrig.enter(cfg, paths["stage", "z_device"], "")
    assert len(drivers.each_stage(cfg)) == 1


def test_counts_of_both_controllers(pair):
    """In Settings, Stage: motor, counts and travel, found by moving by hand."""
    from types import SimpleNamespace
    cfg = two()
    v = stagevalues.StageValues(SimpleNamespace(cfg=cfg, links={"stage": SimpleNamespace(connected=False, driver=None)}))
    v.course = stagevalues.Course("z_fine", "counts")
    assert v._counts() == {1: (100000, None)}
    dev = drivers.connect(cfg, "stage")[0]
    assert dev.of_axis("z_fine").counts() == {1: (100000, None)}
    assert dev.of_axis("x") is dev.parts[0]


def test_the_lab_rigs_and_simulated_stages_have_one(tmp_path):
    cfg = make(tmp_path)
    cfg["stage"].update(z_device="zaber", z_com_port="COM10")
    assert len(drivers.each_stage(cfg)) == 1  # simulated
    dev = drivers.connect(cfg, "stage")[0]
    assert dev.simulated and dev.of_axis("z_fine") is dev
    from pyris.engine.config import load_config
    for name in ("rig2-2p", "rig4-2p"):
        rig = load_config(drivers.REPO_ROOT / "rigs" / name / "rig.yaml", session=False)
        rig["_simulate"] = False
        assert not catalogue.choices_of(rig, "stage", "stage.z_device") and len(drivers.each_stage(rig)) == 1


def test_a_whole_engine_with_two_controllers(pair, tmp_path):
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    zaber, cube = pair
    cfg, real = make(tmp_path), two()
    cfg["_simulate"] = False
    for k in drivers.kinds(cfg):
        cfg["hardware"][k] = "simulated"
    cfg["hardware"]["stage"] = "zaber"
    cfg["stage"] = copy.deepcopy(real["stage"])
    e = TwoPhotonEngine(cfg)
    try:
        end = time.monotonic() + 10
        while not e.links["stage"].connected and time.monotonic() < end:
            time.sleep(0.02)
        assert e.links["stage"].connected, e.links["stage"].error
        while "z_fine" not in e.position() and time.monotonic() < end:
            time.sleep(0.02)
        assert e.position()["x"] == 100 and e.position()["z_fine"] == pytest.approx(100000 / 34.555, abs=0.01)
    finally:
        e.shutdown()
    assert zaber.closed and cube.closed
