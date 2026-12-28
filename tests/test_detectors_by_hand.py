"""Detectors that a person switches and sets: pyRIS records them, sets nothing, and says what it cannot know."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import details, make  # noqa: E402

from pyris import drivers  # noqa: E402
from pyris.engine.twophoton.binfile import BinReader, read_ini  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    c = make(tmp_path)
    c["hardware"]["detector"] = "detectors-by-hand"
    c["detectors"][0]["by_hand"] = "7 kV, 300 V"
    c["zseries"]["gain_on"] = True  # from a setup with others
    c["acquisition"]["duration_s"] = 0.5
    return c


def test_the_driver_never_claims_to_have_done_something(cfg):
    dev = drivers.connect({**cfg, "_simulate": False}, "detector")[0]
    assert dev.driver == "by_hand" and dev.status() == {"gain": [], "on": []}
    for wrong in (lambda: dev.set_gain(0, 0), lambda: dev.set_on(0, True), lambda: dev.set_on(0, False)):
        with pytest.raises(RuntimeError, match="by hand"):
            wrong()
    dev.dark(), dev.all_off(), dev.close()  # at the end, and by the guard


def test_a_recording_with_them(cfg):
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        assert e.pmts_by_hand and e.light_state()["pmts"] == [None, None] and not e.light_in_use
        assert e.cfg["zseries"]["gain_on"] is False
        assert not e.links["detector"].error
        e.set_laser_shutter(True), e.set_power(20)
        e.start_recording()
        r = e.wait_idle(40)
        assert r["problems"] == []
        m = details(e)
        b = BinReader(m["files"]["ch525"])
        assert b.total and b.frame(b.total - 1).max() > 100
        ini = read_ini(m["files"]["ch525"].replace(".bin", ".ini"))
        assert "7 kV, 300 V" in ini["pyris.scan.pmt_by_hand"] and "not entered" in ini["pyris.scan.pmt_by_hand"]
        e.cfg["zseries"]["gain_on"] = True
        e.cfg["zseries"].update(start_um=0, stop_um=10, step_um=5)
        e.cfg["acquisition"]["type"] = "z"
        with pytest.raises(RuntimeError, match="set by hand"):
            e.start_recording()
    finally:
        c = e.shutdown()
    assert any("switch them off by hand" in i.text for i in c.items)


def test_an_output_by_hand_warns_of_detectors_that_nobody_sees(cfg):
    """The other rule, that nothing is tried while a PMT is on, cannot be kept here."""
    cfg["scanner"]["shutter_line"] = "port0/line0"
    cfg["detectors"][0].update(on_line="port0/line1", gain_line="ao3")  # from a setup with others
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        outputs = e.outputs()
        assert outputs and all("switch them off at their supply first" in o["risk"] for o in outputs)
        assert not [o for o in outputs if o["key"].startswith("detectors.")]
    finally:
        e.shutdown()


def test_the_window_offers_nothing_that_it_cannot_do(cfg):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.settings import sections
    from pyris.gui.twophoton.window import PAGES, TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(cfg)
    w = None
    try:
        w = TwoPhotonWindow(e)
        w.show()
        end = time.monotonic() + 20
        while e.state != "idle":
            assert time.monotonic() < end
            app.processEvents()
        for page in PAGES:
            w.show_page(page if isinstance(page, str) else page[0])
            app.processEvents()
        w.show_page("Acquire")
        app.processEvents()
        words = [x.text() for x in w.findChildren(QtWidgets.QAbstractButton) if x.isVisible()]
        assert "PMT gain follows depth" not in words and not any("PMT" in t and (" on" in t or " off" in t) for t in words)
        assert any("set by hand" in x.text() for x in w.findChildren(QtWidgets.QLabel))
        assert w.sample_power.there.text().endswith("detectors switched off")
        paths = [f.path for s in sections(e.cfg) for f in s[3]]
        assert ("detectors", 0, "by_hand") in paths and not {("detectors", 0, "gain_line"), ("detector", "max_percent")} & set(paths)
    finally:
        if w is not None:
            w.close()
        e.shutdown()
