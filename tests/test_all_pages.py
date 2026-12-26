"""Every program shows all modules of a setup, whatever it does itself: those of another machine locked, the others filled."""

import pytest

from pyris import rigs
from pyris.gui.page_list import MODULES, module_of


@pytest.fixture
def opened(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.engine import viewer
    monkeypatch.setattr(viewer, "KEPT", tmp_path / "kept")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = []

    def open_it(name):
        from pyris.engine.config import load_config
        rig = rigs.rigs()[name]
        cfg = load_config(rig.path)
        cfg["_simulate"] = True
        cfg["save_folder"] = str(tmp_path)
        w = rigs.load_class(rig.engine, window=True)(rigs.load_class(rig.engine)(cfg))
        made.append(w)
        w.show()
        app.processEvents()
        return w
    yield open_it
    for w in made:
        w._may_close = True
        w.ended = True
        w.engine.shutdown()
        w.close()
        w.deleteLater()


@pytest.mark.parametrize("name", ["rig2-2p-aux", "rig1-wf-2c-aux", "behaviour-camera"])
def test_a_listener_has_all_modules(opened, name):
    from PySide6 import QtWidgets
    w = opened(name)
    shown = [module_of(p) for p in w.page_list.order()]
    assert {m for m in MODULES if m != "Backup"} <= set(shown)
    always = {"Playback", "Recordings", "Channels", "Devices", "Settings"}
    assert not always & set(w.page_list.locked) and "Acquire" in w.page_list.locked and "Log" not in shown
    assert [p in w.page_list.locked for p in w.page_list.order()] == sorted(p in w.page_list.locked for p in w.page_list.order())  # locked ones below
    for page in always:
        w.show_page(page)
        QtWidgets.QApplication.processEvents()
        assert w.PAGES[w.pages.currentIndex()] == page and w.pages.currentWidget().isVisible(), page
    if name != "behaviour-camera":  # that one belongs to no room yet
        assert "It is on Main of" in w.page_list.locked["Acquire"]


def test_the_lines_of_an_imaging_setup_and_the_test_of_its_outputs_are_on_channels(opened):
    w = opened("rig1-wf-2c")
    w.show_page("Channels")
    page = w.pages.currentWidget()
    assert page.table.rowCount() > 3 and page.tests is w.devices.tests and page.isAncestorOf(page.tests)
    assert "Training" in w.page_list.locked  # on Listener 1
