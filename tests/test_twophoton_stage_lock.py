"""Moving the stage with pyRIS is locked at first, because the control box can move it too: one lock for all that moves it."""

import pytest
import yaml
from test_twophoton_engine import make, until

from pyris.engine.twophoton.devices import LOCKED, locked
from pyris.engine.twophoton.engine import TwoPhotonEngine


@pytest.fixture
def locked_engine(tmp_path):
    cfg = make(tmp_path)
    cfg["stage"]["shared_line"] = True  # as in the rig files
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    until(e, lambda: e.position())
    yield e
    e.shutdown()


@pytest.mark.parametrize("value, is_locked", [(None, True), (True, True), ("", True), (0, True), (False, False)])
def test_only_false_opens_the_lock(value, is_locked):
    assert locked({"stage": {"shared_line": value}}) is is_locked


def test_nothing_moves_the_locked_stage(locked_engine):
    e = locked_engine
    assert e.stage_locked and e.stage_released == LOCKED
    at = e.position()
    e.keep_z()
    for refused in (lambda: e.go({"x": 5.0}), lambda: e.step_stage("x", 10), lambda: e.go_to({"x": 5.0}), lambda: e.go_shown("z_fine", 5.0), e.go_to_z, e.finder.calibrate, e.need_stage_control):
        with pytest.raises(RuntimeError, match="physical controller"):
            refused()
    for past in (lambda d: d.take(), lambda d: d.move_to({"x": 5.0})):  # the device itself refuses too
        with pytest.raises(RuntimeError, match="physical controller"):
            e.links["stage"].do(past, quiet=True).result(timeout=5)
    e.set_origin()  # only noted
    e.zero_z()
    until(e, lambda: e.relative_z == 0)
    assert e.position() == at and not any(m[1] == "ERROR" for m in e.log)
    # somebody moves it by hand: that is no alarm
    e.links["stage"].do(lambda d: d._move({"x": 300.0})).result(timeout=5)
    until(e, lambda: e.position()["x"] == 300.0)
    assert e.stage_released == LOCKED


def test_window_locks_and_unlocks(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path)
    cfg["stage"]["shared_line"] = True
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    until(e, lambda: e.position())
    w = TwoPhotonWindow(e)
    try:
        w.resize(1920, 1080)
        w.show()
        e.save_location("A")
        w.locations.fill(select=0)
        w.show_page("PSF")
        for p in (w.stage, w.psf.stage, w.locations, w.acq, w.tour, w.psf):
            p.update_state()
        w.show_page("Acquire")
        app.processEvents()
        for p in (w.stage, w.psf.stage):
            assert not p.fold.caret.isChecked() and p.fold.content.isHidden() and p.fold.toolTip() == LOCKED
            assert all(not b.isEnabled() and b.toolTip() == LOCKED for b in (*p.buttons, p.step, p.turn, p.back, p.typed, p.place, p.go))
            assert p.stop.isHidden() and p.control.isHidden() and p.zero.isEnabled() and p.origin.isEnabled()
        assert all(not b.isEnabled() and b.toolTip() == LOCKED for b in (
            w.locations.go, w.locations.go_z, *w.acq.go_btns.values(), w.tour.go, w.psf.measure))
        w.stage.fold.caret.click()  # it can be looked at
        assert w.stage.fold.content.isVisible() and not w.stage.buttons[0].isEnabled()
        w.stage.fold.caret.click()

        # in the settings: not without a yes
        s = w.settings
        s.nav.setCurrentRow([x[0] for x in s.sections].index("Stage"))
        tick, asked = s.fields["Stage"][0].widget, []

        def answer(role):
            def exec_(box):
                asked.append(box.text() + box.informativeText())
                next(b for b in box.buttons() if box.buttonRole(b) == role).click()
            monkeypatch.setattr(QtWidgets.QMessageBox, "exec", exec_)
        file = tmp_path / "rig2-2p" / "settings.yaml"
        answer(QtWidgets.QMessageBox.ButtonRole.RejectRole)
        assert not tick.isChecked()
        tick.setChecked(True)
        s.apply()
        assert len(asked) == 1 and "both send at the same time is not known" in asked[0] and not tick.isChecked() and not file.exists() and "_pending" not in e.cfg
        answer(QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        tick.setChecked(True)
        s.apply()
        assert yaml.safe_load(file.read_text(encoding="utf-8"))["stage"]["shared_line"] is False
        assert e.stage_locked and "Restart" in s.msg.text()  # only from the next start
        s.fields["Stage"][4].widget.setValue(2.0)
        s.apply()  # another setting: not asked again
        assert len(asked) == 2
        s.restore_defaults()
        assert not tick.isChecked()
        s.apply()
        assert len(asked) == 2 and yaml.safe_load(file.read_text(encoding="utf-8"))["stage"]["shared_line"] is not False
    finally:
        w.close()


def test_locking_holds_at_once(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    try:
        e.wait_ready()
        until(e, lambda: e.links["stage"].driver._ways)
        e.links["stage"].driver.speed = 100.0
        e.step_stage("x", 500)
        until(e, lambda: e.position()["x"] > 5)
        e.lock_stage()
        until(e, lambda: e.stage_released == LOCKED)
        assert e.position()["x"] < 200
        with pytest.raises(RuntimeError, match="physical controller"):
            e.step_stage("x", 1)
    finally:
        e.shutdown()


class Port:
    """An MCM5000 on a serial line. strays: answers that come instead, as if meant for the display of the control box."""
    def __init__(self, *_a, **_k):
        self.at, self.sent, self.strays = {"1": 2560, "3": -2560}, [], []

    def reset_input_buffer(self): ...

    def write(self, data):
        self.sent.append(data.decode())

    def read_until(self, _end):
        if self.sent[-1][2:4] != "?8":
            return b"/0ok\r"
        at = self.at.get(self.sent[-1][1])  # None: there is no such motor
        return self.strays.pop(0) if self.strays else b"" if at is None else f"/0{at}R\r".encode()

    def close(self): ...


def mcm5000(tmp_path, monkeypatch, **stage):
    import serial

    from pyris import drivers
    monkeypatch.setattr(serial, "Serial", Port)
    cfg = make(tmp_path)
    cfg["stage"].update({"shared_line": True, "com_port": "COM9", "read_while_locked": False, **stage})
    for a, x in cfg["stage"]["axes"].items():
        x.update({"x": {"motor": 1, "counts": 25.6}, "z_fine": {"motor": 3, "counts": 25.6, "invert": True}}.get(a, {"motor": None}), steps=None, min=None, max=None)
    return drivers.named(cfg, "stage")(cfg)


def test_a_real_locked_stage_is_opened_only_to_show_its_position(tmp_path, monkeypatch):
    (tmp_path / "shut").mkdir()
    d = mcm5000(tmp_path / "shut", monkeypatch)
    with pytest.raises(RuntimeError, match="read_while_locked"):
        d.open()
    assert d.port is None
    d = mcm5000(tmp_path, monkeypatch, read_while_locked=True)
    d.open()
    port = d.port
    assert d.read() == {"x": 100.0, "z_fine": 100.0} and "position only" in d.label
    for refused in (lambda: d.move_to({"x": 5.0}), lambda: d._move({"x": 5.0}), d.take):
        with pytest.raises(RuntimeError, match="physical controller"):
            refused()
    d.stop()
    d.release("somebody asks for it")
    d.close()
    assert port.sent and all(s[2:] == "?8R\r" for s in port.sent)  # only questions, whatever was asked for


def test_an_answer_for_another_motor_is_not_shown(tmp_path, monkeypatch):
    d = mcm5000(tmp_path, monkeypatch, read_while_locked=True)
    d.open()
    d.port.strays = [b"/0-99999R\r"]
    assert d.read()["x"] == 100.0
    d.port.at["1"] = 25600  # really moved, by the control box
    assert d.read()["x"] == 1000.0
    d.close()


def test_at_a_limit_the_last_position_stays(tmp_path, monkeypatch):
    d = mcm5000(tmp_path, monkeypatch, read_while_locked=True)
    d.open()
    assert d.at_end == ()
    d.port.strays = [b"/0ULR\r"]  # the first motor stands at its upper limit and tells no number
    assert d.read() == {"x": 100.0, "z_fine": 100.0} and d.at_end == ("x",)
    assert d.read() == {"x": 100.0, "z_fine": 100.0} and d.at_end == ()
    d.port.strays = [b"/0?\r"]  # anything else is an error
    with pytest.raises(RuntimeError, match="position of x"):
        d.read()
    d.close()
    d.port = Port()
    d.read_only = False  # a stage that pyRIS moves never gets an old number for a new one
    d.port.strays = [b"/0ULR\r"]
    with pytest.raises(RuntimeError, match="position of x"):
        d.position()


def test_an_axis_that_starts_at_its_limit_has_no_number_yet(tmp_path, monkeypatch):
    d = mcm5000(tmp_path, monkeypatch, read_while_locked=True)
    monkeypatch.setattr(Port, "read_until", lambda self, _end: b"/0LLR\r" if self.sent[-1][1] == "1" else b"/0-2560R\r")
    d.open()
    assert d.read() == {"z_fine": 100.0} and d.at_end == ("x",) and d.axes == ("x", "z_fine")
    d.close()


def test_a_motor_that_is_not_there_does_not_hide_the_others(tmp_path, monkeypatch):
    d = mcm5000(tmp_path, monkeypatch, read_while_locked=True)
    d.cfg["stage"]["axes"]["rotation"].update(motor=4, counts=873)
    d.open()
    assert d.read() == {"x": 100.0, "z_fine": 100.0} and d.axes == ("x", "z_fine") and "no answer from rotation" in d.label
    d.close()
    monkeypatch.setattr(Port, "read_until", lambda *_: b"")  # it is off, or this is another port
    with pytest.raises(RuntimeError, match="does not answer at COM9"):
        d.open()
    assert d.port is None


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
def test_our_rigs_show_the_position_and_move_nothing(rig, monkeypatch):
    """With their own settings, as if they were ready."""
    import serial

    from pyris import drivers, rigs
    from pyris.engine import config
    ports = []

    class Rig(Port):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.at = {"1": 14516, "2": 4943, "3": 3550, "4": 873}  # as Iris shows it: 7258.0, 2471.5, 355.0
            ports.append(self)
    monkeypatch.setattr(serial, "Serial", Rig)
    cfg = config.load_config(config.shipped(rigs.RIG_FOLDER / rig / "rig.yaml"))
    assert locked(cfg)
    d = drivers.named(cfg, "stage")(cfg)
    d.open()
    assert d.read() == {"x": 7258.0, "y": 2471.5, "z_fine": -355.0, "rotation": 1.0}
    with pytest.raises(RuntimeError, match="physical controller"):
        d.take()
    d.stop()
    d.close()
    assert ports[0].sent and {s[2:] for s in ports[0].sent} == {"?8R\r"}


def test_the_setting_is_there_only_for_a_stage_that_can_do_it(tmp_path):
    from pyris.gui.twophoton.settings import sections

    cfg = make(tmp_path)

    def there(stage):
        cfg["hardware"]["stage"] = stage
        return any(getattr(f, "path", "") == ("stage", "read_while_locked") for section in sections(cfg) for part in section for f in part if part)
    assert there("mcm5000") and not there("mcm3000")


def test_a_stage_that_pyris_moves_needs_its_steps(tmp_path, monkeypatch):
    d = mcm5000(tmp_path, monkeypatch, read_while_locked=True)  # to show the position, the counts are enough
    d.cfg["stage"]["shared_line"] = False
    with pytest.raises(RuntimeError, match="steps"):
        d.open()


def test_the_line_rests_after_an_answer():
    import time

    from pyris.engine.twophoton.link import Link
    times = []

    class Driver:
        label = ""

        def close(self): ...

    def read(_d):
        begin = time.monotonic()
        time.sleep(0.05)
        times.append((begin, time.monotonic()))
        return {}
    link = Link("slow", Driver, read, 0.01, rest_s=0.05)
    time.sleep(0.7)
    link.close()
    assert len(times) > 3 and all(b[0] - a[1] >= 0.045 for a, b in zip(times[1:], times[2:]))


def test_the_panel_follows_the_box_and_only_asks(tmp_path, monkeypatch):
    """The driver of the MCM5000 in the whole window, with the settings of rig2-2p; all other devices are simulated. Whatever is pressed, only questions are sent."""
    import serial
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    port = Port()
    port.at = {"1": 14516, "2": 4943, "3": 3550, "4": 0}
    monkeypatch.setattr(serial, "Serial", lambda *_a, **_k: port)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path)
    cfg.pop("_simulate")
    cfg["stage"]["shared_line"] = True
    cfg["hardware"] = {k: v if k in ("stage", "opto_from") else False if v is False else "simulated" for k, v in cfg["hardware"].items()}
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    until(e, lambda: e.position())
    w = TwoPhotonWindow(e)
    try:
        w.show()
        w.stage.fold.caret.setChecked(True)
        seen = w.stage.values

        def shows(**text):
            app.processEvents()
            w._tick()
            return all(seen[a].text() == t for a, t in text.items())
        until(e, lambda: shows(x="7,258.0 µm", y="2,471.5 µm", z_fine="-355.0 µm", z_coarse="–", z="–", rotation="0.0°"))
        port.at.update({"1": 14600, "3": 3000})  # moved with the control box
        until(e, lambda: shows(x="7,300.0 µm", z_fine="-300.0 µm"))
        e.start_live()
        until(e, lambda: e.state == "live")
        port.at["3"] = 2990
        until(e, lambda: shows(z_fine="-299.0 µm"))
        w.stage.update_state()
        for b in (*w.stage.buttons, w.stage.go, w.stage.stop):
            b.setEnabled(True)
            b.click()  # as if the panel had forgotten the lock
        for f in (e.stop_stage, e.leave_stage, e.take_stage, lambda: e.links["stage"].do(lambda d: d._move({"x": 0.0}))):
            f()
        e.stop()
        until(e, lambda: e.state == "idle")
        assert e.links["stage"].connected and e.stage_released == LOCKED
    finally:
        w.close()
        e.shutdown()
    assert len(port.sent) > 20 and {s[2:] for s in port.sent} == {"?8R\r"}
