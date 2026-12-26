"""On/off button of the resonant scanner in Settings, Scanner."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets  # noqa: E402
from test_twophoton_engine import make  # noqa: E402

from pyris.drivers.scanner.ni_resonant import NiResonant  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.twophoton.scan import GALVOS  # noqa: E402
from pyris.gui.twophoton.resonance_part import ResonancePart  # noqa: E402


def until(e, what, s=15):
    end = time.monotonic() + s
    while not what():
        assert time.monotonic() < end
        e.poll()
        time.sleep(0.02)


def told(e):
    """What the acquisition process said last, not what the engine expects."""
    e.resonance_told = None
    handle = e._handle

    def listen(kind, data):
        if kind == "resonance":
            e.resonance_told = data
        handle(kind, data)
    e._handle = listen


def test_button_warms_the_scanner_up_and_turns_it_off(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(make(tmp_path))
    problems = []
    try:
        e.wait_ready()
        told(e)
        part = ResonancePart(e, problems.append)
        assert part.button.isEnabled() and not part.button.isChecked() and part.button.text() == "Resonant scanner off"
        part.button.click()
        until(e, lambda: e.resonance_told is True)
        part.update_state()
        assert part.button.isChecked() and part.state.text() == "For less than a minute"
        since = e.resonance_since = e.resonance_since - 185
        e.start_live()
        until(e, lambda: e.state == "live" and e.progress.get("frames"))
        part.update_state()
        assert not part.button.isEnabled() and part.state.text() == "For 3 min"
        with pytest.raises(RuntimeError, match="while images are taken"):
            e.set_resonance(False)
        e.stop()
        until(e, lambda: e.state == "idle")
        assert e.resonance_since == since  # a scan neither turns it off nor counts anew
        e.set_flicker("flicker")
        with pytest.raises(RuntimeError, match="clock of the monitor"):
            e.set_resonance(False)
        e.set_flicker("off")
        part.update_state()
        part.button.click()
        until(e, lambda: e.resonance_told is False)
        part.update_state()
        assert not part.button.isChecked() and part.button.text() == "Resonant scanner off" and not problems
        e.start_live()  # turns it on by itself
        until(e, lambda: e.resonance_told is True)
        assert e.resonance_since is not None
    finally:
        e.shutdown()
    app.processEvents()


def test_not_with_two_galvos(tmp_path):
    cfg = make(tmp_path)
    cfg["scan"].update(mirrors=GALVOS, mirror_types=[GALVOS], pixel_us=2.0, turn_us=100.0)
    cfg["digitizer"]["input_rate_mhz"] = 2.0
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        with pytest.raises(ValueError, match="no resonant"):
            e.set_resonance(True)
    finally:
        e.shutdown()


def test_after_an_error_of_the_board_it_counts_as_on(tmp_path, monkeypatch):
    s = NiResonant(make(tmp_path))
    s.s["resonant_start_ms"] = 0
    monkeypatch.setattr(NiResonant, "_volts", lambda self, names, values: None)
    s.resonance(True)
    assert s.swings
    s.resonance(False)
    assert not s.swings
    s.resonance(True)

    def fails(self, names, values):
        raise RuntimeError("no board")
    monkeypatch.setattr(NiResonant, "_volts", fails)
    with pytest.raises(RuntimeError):
        s.resonance(False)
    assert s.swings


def test_button_is_on_the_settings_page_and_follows_the_scanner(tmp_path):
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    w = TwoPhotonWindow(e)
    try:
        w.show()
        w._tick()  # the page is not made yet
        w.pages.setCurrentWidget(w.settings_place)
        w.settings.nav.setCurrentRow(next(i for i in range(w.settings.nav.count()) if w.settings.nav.item(i).text() == "Scanner"))
        app.processEvents()
        assert w.resonance.isVisible()
        e.set_resonance(True)
        w._trace_t = 0
        w._tick()
        assert w.resonance.button.isChecked() and w.resonance.button.lit and w.resonance.button.text() == "Resonant scanner on"
    finally:
        w.timer.stop()
        e.shutdown()
        w.deleteLater()
