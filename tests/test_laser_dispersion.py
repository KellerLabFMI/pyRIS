"""Dispersion compensation of the two-photon laser in the window: only when it is switched on in Settings. The lasers themselves: test_common_hardware.py."""

import pytest
from test_twophoton_engine import make, until

from pyris.engine.twophoton.engine import TwoPhotonEngine


def window(tmp_path, **laser):
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path)
    cfg["imaging_laser"].update(laser)
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    w = TwoPhotonWindow(e)
    until(e, lambda: e.links["imaging_laser"].state)
    w.laser.update_state()
    return e, w


def test_without_the_setting_nothing_is_shown_or_asked(tmp_path):
    e, w = window(tmp_path)
    try:
        assert w.laser.dispersion is None and "dispersion" not in e.links["imaging_laser"].state
    finally:
        assert w.close()


def test_the_panel_sets_it_and_gives_it_back_to_the_curve(tmp_path):
    e, w = window(tmp_path, dispersion=True)

    def now():
        return e.links["imaging_laser"].state["dispersion"]
    try:
        panel, first = w.laser, now()
        assert first["curve"] == 1 and panel.by_curve.isChecked() and panel.dispersion.value() == first["value"]
        assert panel.dispersion.suffix() == " fs²" and panel.dispersion.maximum() == first["hi"]
        panel.dispersion.setValue(first["value"] + 500)
        panel.dispersion.editingFinished.emit()
        until(e, lambda: now()["value"] == first["value"] + 500 and now()["curve"] is None)
        panel.update_state()
        assert not panel.by_curve.isChecked()
        panel.by_curve.click()
        until(e, lambda: now() == first)
        panel.update_state()
        assert panel.by_curve.isChecked() and panel.dispersion.value() == first["value"]
        e.state = "recording"
        try:
            panel.update_state()
            assert not panel.dispersion.isEnabled() and not panel.by_curve.isEnabled()
            with pytest.raises(RuntimeError, match="during a recording"):
                e.set_dispersion(1000)
        finally:
            e.state = "idle"
    finally:
        assert w.close()
