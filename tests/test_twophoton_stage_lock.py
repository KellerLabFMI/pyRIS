"""Moving the stage with pyRIS is locked at first, because the control box shares its serial line: one lock for all that moves it."""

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
    for refused in (lambda: e.go({"x": 5.0}), lambda: e.step_stage("x", 10), lambda: e.go_to({"x": 5.0}), e.go_to_z, e.finder.calibrate, e.need_stage_control):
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
            assert all(not b.isEnabled() and b.toolTip() == LOCKED for b in (*p.buttons, p.step, p.turn, p.back))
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
        assert len(asked) == 1 and "RS232" in asked[0] and not tick.isChecked() and not file.exists() and "_pending" not in e.cfg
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
        return self.strays.pop(0) if self.strays else f"/0{self.at[self.sent[-1][1]]}R\r".encode()

    def close(self): ...


def mcm5000(tmp_path, monkeypatch, **stage):
    import serial

    from pyris import drivers
    monkeypatch.setattr(serial, "Serial", Port)
    cfg = make(tmp_path)
    cfg["stage"].update(shared_line=True, com_port="COM9", **stage)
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
    d.port.strays = [b"/0ULR\r"]  # the first motor stands at its upper limit and tells no number
    assert d.read() == {"x": 100.0, "z_fine": 100.0}
    d.port.strays = [b"/0?\r"]  # anything else is an error
    with pytest.raises(RuntimeError, match="position of x"):
        d.read()
    d.close()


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
