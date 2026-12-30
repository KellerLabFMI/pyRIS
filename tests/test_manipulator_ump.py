"""Sensapex uMp: the driver with an imitated library of the maker, which behaves as its source and its header say (umsdk 1.504)."""

import copy
import math
import time

import pytest

from pyris.drivers.manipulator import ump
from pyris.engine.ephys.settings import ELECTRODES, check
from pyris.engine.manipulator import Manipulator
from test_ephys_window import make as window  # noqa: F401
from test_manipulator import arrived, make, until  # noqa: F401

pytestmark = pytest.mark.usefixtures("first_checks_done")

AXES = {"x": {"unit": 1}, "y": {"unit": 2}, "z": {"unit": 3, "deeper": 1}, "approach": {"unit": 4, "deeper": 1}}
TIMEOUT, INVALID = -3, -4


class Library:
    """uMp-4 number 3 in the network. Its functions get what ctypes would hand over."""

    def __init__(self, axes=4):
        self.at = [5000.0, 6000.0, 7000.0, 8000.0][:axes]
        self.goal, self.since, self.orders, self.asked = None, time.monotonic(), [], []
        self.modes = {"soft_start": 0, "slow_speed": 0}
        self.miss, self.silent, self.rolls_on, self.error, self.closed, self.failed = [], False, 0.0, 0, False, False

    def _run(self):
        now = time.monotonic()
        by, self.since = now - self.since, now
        if self.goal:
            i, to, speed = self.goal
            left = to - self.at[i]
            self.at[i] = to if abs(left) <= speed * by else self.at[i] + math.copysign(speed * by, left)
            if self.at[i] == to:
                self.goal = None
        if self.rolls_on:
            self.at[3] += self.rolls_on * by

    def _answer(self, dev, value=0):
        self._run()
        self.error = TIMEOUT if self.silent or dev != 3 else 0
        return self.error or value

    def um_get_version(self):
        return b"v1.504"

    def um_open(self, address, timeout, group):
        self.network = (address, timeout, group)
        return 1

    def um_close(self, handle):
        self.closed = True

    def um_last_error(self, handle):
        return self.error

    def um_errorstr(self, code):
        return {TIMEOUT: b"Timeout", INVALID: b"Invalid argument"}[code]

    def um_get_device_list(self, handle, numbers, most):
        numbers[0], numbers[1] = 21, 3
        return 2

    def um_receive(self, handle, ms):
        self._run()
        return 0

    def um_get_positions(self, handle, dev, source, x, y, z, d, age):
        self.asked.append(source)
        if source != ump.KEPT and self._answer(dev):
            return self.error
        for i, out in enumerate((x, y, z, d)):
            if i < len(self.at):
                out._obj.value = self.at[i]
            elif source != ump.KEPT:
                out._obj.value = 0.0  # what the library gives for an axis that it does not know
        return len(self.at)

    def um_goto_position_ext(self, handle, dev, *args):
        if self._answer(dev):
            return self.error
        places, speeds, (together, acceleration) = args[:4], args[4:8], args[8:]
        self.orders.append((places, speeds, together, acceleration))
        (i, to), = [(i, p) for i, p in enumerate(places) if not math.isnan(p)]
        assert speeds[i] >= 1 and all(isinstance(v, float) for v in (*places, *speeds)) and [v for k, v in enumerate(speeds) if k != i] == [0.0] * 3
        self.goal = (i, to + (self.miss.pop(0) if self.miss else 0.0), speeds[i])
        return 0

    def um_stop(self, handle, dev):
        self.goal = None
        return self._answer(dev)

    def um_get_drive_status(self, handle, dev):
        return ump.FAILED if self.failed else int(self.goal is not None)

    def __getattr__(self, name):
        done, _, mode = name.removeprefix("um_").partition("_")
        mode = mode.removesuffix("_mode")

        def do(handle, dev, *value):
            if value:
                self.modes[mode] = value[0]
            return self._answer(dev, 0 if value else self.modes[mode])
        return do


@pytest.fixture
def lib(monkeypatch):
    one = Library()
    monkeypatch.setattr(ump, "library", lambda: one)
    return one


@pytest.fixture
def of(make, lib):  # noqa: F811
    def of(wait=True, **changes):
        cfg = copy.deepcopy(ELECTRODES)
        cfg["hardware"]["manipulator"] = "sensapex-ump-4"
        cfg["manipulator"].update({"device_number": 3, "axes": copy.deepcopy(AXES), **changes})
        check(cfg)
        told = []
        m = Manipulator(cfg, lambda text, level="INFO": told.append((level, text)))
        m.told = told
        made.append(m)
        if wait:
            m.wait_ready()
        return m
    made = []
    yield of
    for m in made:
        try:
            m.close()
        except RuntimeError:
            pass


@pytest.fixture
def m(of):
    m = of()
    m.take()
    m.set_surface()
    return m


def test_it_goes_to_a_depth_in_pieces_at_the_speed_that_is_asked_for(m, lib):
    assert m.label == "Sensapex uMp 3" and lib.network == (b"169.254.255.255", 200, 0) and lib.modes == {"soft_start": 0, "slow_speed": 0}
    start = time.monotonic()
    m.go_to_depth(50, 50)
    arrived(m)
    assert m.depth == pytest.approx(50) and 0.9 < time.monotonic() - start < 2.5
    assert [o[0][3] for o in lib.orders] == [8012.5, 8025, 8037.5, 8050]  # a quarter of a second each: shorter ones miss their place
    assert all(o[1:] == ((0.0, 0.0, 0.0, 50.0), ump.TOGETHER, 0) and all(math.isnan(v) for v in o[0][:3]) for o in lib.orders)


def test_never_slower_than_what_can_crash_it(m, lib):
    start = time.monotonic()
    m.s["speed_um_s"] = 0.8  # a step
    m.step_in(1)
    arrived(m)
    m.go_to_depth(3, 2.5)
    arrived(m)
    assert m.depth == pytest.approx(3) and time.monotonic() - start > 1.5
    assert {o[1][3] for o in lib.orders} == {1.0, 3.0}


def test_what_it_misses_is_ordered_again(m, lib):
    lib.miss = [0.8, -0.7]
    m.step_in(5)
    arrived(m)
    assert m.depth == pytest.approx(5) and [o[0][3] for o in lib.orders] == [8005.0] * 3 and m.taken


def test_an_axis_that_stays_where_it_is(m, lib):
    lib.miss = [-5.0] * 9
    m.step_in(5)
    until(lambda: not m.taken)
    assert len(lib.orders) == Manipulator.ORDERS and lib.at[3] == 8000
    assert m.ended == "Approach was sent 5.0 µm, but its position does not change. If nothing is in its way, move this axis a little with the wheel, then take control again."
    lib.failed = True
    lib.miss = [-5.0] * 9
    m.take()
    m.step("x", 5)
    until(lambda: not m.taken)
    assert m.ended.startswith("x was sent 5.0 µm, but its position does not change. The manipulator could not go there.")


def test_a_step_is_longer_than_what_counts_as_arrived(of, lib):
    m = of(arrived_um=1.0)
    m.take()
    with pytest.raises(RuntimeError, match="more than 1 µm"):
        m.step("x", 1)
    m.step("x", 2)
    arrived(m)
    assert m.at["x"] == 5002


def test_stop_is_confirmed_when_it_stands_still(m, lib):
    m.go_to_depth(300, 50)
    until(lambda: m.depth > 5)
    m.stop()
    at = lib.at[3]
    time.sleep(0.1)
    lib._run()
    assert lib.at[3] == at and m.ended == "Stopped." and not m.busy
    lib.rolls_on = 300.0
    with pytest.raises(RuntimeError, match="it still moves"):
        m.stop()


def test_longer_pieces_are_smoother_and_stop_all_the_same(of, lib):
    m = of(piece_s=2.0)
    m.take()
    m.set_surface()
    m.go_to_depth(400, 50)
    until(lambda: m.depth > 5)
    assert lib.goal[1] == 8100
    m.stop()
    lib._run()
    assert lib.at[3] < 8080
    with pytest.raises(ValueError, match="at most 5 s"):
        of(piece_s=6)


def test_the_wheel_during_a_way_ends_it(m, lib):
    m.go_to_depth(300, 30)
    until(lambda: m.depth > 3)
    lib.at[0] += 10
    until(lambda: not m.taken)
    assert "x moved without an order" in m.ended and lib.goal is None


def test_beyond_its_travel_is_refused(of, lib):
    lib.at[1], lib.at[3] = 5.0, 19990.0
    m = of()
    m.take()
    with pytest.raises(RuntimeError, match="y goes from 0 to 20,000 µm. -5 µm is outside"):
        m.step("y", -10)
    with pytest.raises(RuntimeError, match="Approach goes from 0 to 20,000"):
        m.move_in(20, 10)
    assert not lib.orders


def test_no_answer_ends_the_way(m, lib):
    m.go_to_depth(300, 50)
    until(lambda: m.depth > 5)
    lib.silent = True
    until(lambda: not m.taken)
    assert m.ended == "Approach was on its way and gives no position any more (the manipulator did not answer)." and "was not confirmed" in m._stop_error
    assert "did not answer). It is left to the hand control" in m.told[-1][1]


def test_an_axis_that_it_does_not_have_is_no_position_of_0(of, lib):
    del lib.at[3:]  # a uMp-3
    with pytest.raises(RuntimeError, match=r"manipulator 3 has no axis D \(Approach\)"):
        of()
    m = of(axes={"y": {"unit": 2}, "z": {"unit": 3, "deeper": 1}, "approach": {"unit": 1, "deeper": -1}})  # X brings it in there
    m.take()
    assert m.at == {"y": 6000, "z": 7000, "approach": 5000}
    lib.at[:] = [0.0, 0.0, 0.0]  # nothing is known any more
    until(lambda: not m.taken)
    assert "gave no position. It is left to the hand control" in m.told[-1][1]


@pytest.mark.parametrize("changes, words", [
    ({"device_number": None}, "number of the manipulator is not entered"), ({"device_number": 5}, "manipulator 5 does not answer. There is 3$"),
    ({"device_number": 21}, "is that of a stage"), ({"axes": {}}, "no axis is entered"), ({"axes": {"x": {"unit": 5}}}, "1 for X, 2 for Y")])
def test_what_is_not_there_is_an_error(of, lib, changes, words):
    with pytest.raises(RuntimeError, match=words):
        of(**changes)
    assert not lib.orders


def test_its_modes_are_only_set_when_somebody_has_chosen_them(of, lib):
    of(soft_start=True, own_slow_speed=False, max_acceleration_um_s2=1000, group=2, address="169.254.1.255")
    assert lib.modes == {"soft_start": 1, "slow_speed": 0} and lib.network == (b"169.254.1.255", 200, 2)
    lib.um_set_soft_start_mode = lambda *a: 0  # it says yes and does not do it
    with pytest.raises(RuntimeError, match="Soft start could not be switched off"):
        of(soft_start=False)


def test_the_highest_acceleration_goes_with_every_order(of, lib):
    m = of(max_acceleration_um_s2=1000)
    m.take()
    m.step("x", 5)
    arrived(m)
    assert lib.orders[0][3] == 1000


def test_without_the_package_it_says_what_to_install(monkeypatch):
    monkeypatch.setattr(ump.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(RuntimeError, match="uv sync --extra manipulator-sensapex"):
        ump.library()


def test_the_settings(of):
    for changes, words in (({"device_number": 0}, "whole number from 1 on"), ({"device_number": 2.5}, "whole number"), ({"group": -1}, "from 0 on"),
                           ({"arrived_um": 3}, "smaller than manipulator.unexpected_um"), ({"travel_um": 0}, "travel_um has to be a number above 0")):
        with pytest.raises(ValueError, match=words):
            of(**changes)


def test_simulated_it_keeps_to_the_speed_and_to_its_travel():
    cfg = copy.deepcopy(ELECTRODES)
    cfg["hardware"]["manipulator"], cfg["_simulate"] = "simulated", True
    cfg["manipulator"].update(device_number=3, travel_um=20000, piece_s=1.0)
    m = Manipulator(cfg)
    try:
        m.wait_ready()
        m.take()
        with pytest.raises(RuntimeError, match="y goes from 0 to 20,000"):
            m.s["steps_um"].append(400)
            m.step("y", -400)
        start = time.monotonic()
        m.move_in(20, 20)
        assert m._device.period_s == 1.0
        arrived(m)
        assert time.monotonic() - start > 0.9 and m.at["approach"] == pytest.approx(820)
    finally:
        m.close()


def test_the_page_settings_shows_what_belongs_to_it(window):  # noqa: F811
    from pyris.gui.settings_page import SettingsPage
    w = window(ELECTRODES, started_by="here", hardware={"electrodes": "simulated", "lines": "none", "manipulator": "sensapex-ump-4"})
    page = w.findChild(SettingsPage)
    fields = {f.path[1:]: f for f in page.fields["Micromanipulator"] if f.path[0] == "manipulator"}
    assert ("com_port",) not in fields and [fields["axes", "approach", "unit"].widget.itemText(n) for n in range(5)] == ["Not used", "X", "Y", "Z", "D"]
    assert fields["piece_s",].widget.placeholderText() == "0.25" and ("travel_um",) not in fields  # its file says that
    page.nav.setCurrentRow([page.nav.item(i).text() for i in range(page.nav.count())].index("Micromanipulator"))
    fields["device_number",].widget.setCurrentIndex(3)
    fields["piece_s",].widget.setText("1.5")
    page.apply()
    new = w.cfg["_pending"]["manipulator"]
    assert (new["device_number"], new["piece_s"], new["arrived_um"], new["soft_start"], new["max_acceleration_um_s2"]) == (3, 1.5, None, None, 0)
