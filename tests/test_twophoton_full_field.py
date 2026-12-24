"""rig2-2p and rig4-2p always image the full field (scan.regions: false): no region can be chosen, and an old one has no effect."""

import pytest

from pyris import rigs
from pyris.engine.config import load_config
from pyris.engine.playback import Region
from pyris.engine.twophoton.scan import make_plan
from test_twophoton_engine import details, light, make

ROI = [200, 100, 128, 80]


@pytest.mark.parametrize("file", ["rig2-2p/rig.yaml", "rig4-2p/rig.yaml", "rig4-2p/no-stage.yaml"])
def test_the_setups_ignore_a_region(file):
    cfg = load_config(rigs.RIG_FOLDER / file)
    cfg["acquisition"]["roi"] = list(ROI)  # as an old user profile may have it
    assert make_plan(cfg).is_full
    cfg["scan"]["regions"] = True
    assert make_plan(cfg).roi == tuple(ROI)


def test_window_without_region_records_the_full_field(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path)
    cfg["scan"]["regions"] = False
    cfg["display"]["windows"] = [{"part": "Acquire, Region 1", "x": 0, "y": 0, "width": 200, "height": 200, "shown": "normal",
                                  "monitor": {"name": "", "x": 0, "y": 0}}]  # it was in a window of its own
    e = TwoPhotonEngine(cfg)
    w = TwoPhotonWindow(e)
    try:
        w.show()
        e.wait_ready()
        w._tick()
        app.processEvents()
        w.detach.find()
        assert w.thumb is None and w.draw_btn is None and w.full_btn is None
        assert not any("Region" in key for key in w.detach.keys) and not w.detach.out
        assert not {"Region", "Full frame", "Use it"} & {b.text() for b in w.findChildren(QtWidgets.QPushButton)}
        assert w._scan.is_full and w.panels[0].region == w._scan.shown
        w._update_flip()
        w.overlay_btn.click()
        w.rois.set_regions([Region("Cell", "circle", 300, 200, radius=10)])  # ROIs for the traces are still there
        assert e.save_location("a").roi is None
        light(e)
        e.start_recording()
        assert e.wait_idle(30)["problems"] == []
        assert tuple(details(e)["scan"]["roi"]) == (0, 0, 750, 400)
    finally:
        w.close()
        app.processEvents()
