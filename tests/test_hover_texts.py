"""Everything that can be clicked or changed in the Data viewer and its 3D windows says on hover, in one or two lines, what it does."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest
import tifffile
from PySide6 import QtWidgets

from labstyle import apply_style
from pyris.engine import helpers
from pyris.engine.viewer import Viewer
from pyris.gui import theme
from pyris.gui.viewer_window import ViewerWindow
from test_playback import _wait

MOST = 200  # letters: two lines
CONTROLS = (QtWidgets.QAbstractButton, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox, QtWidgets.QSlider, QtWidgets.QLineEdit)


def hover(w) -> str:
    """As Qt does it: a part without a text of its own shows that of what it is in."""
    while w is not None and not w.toolTip():
        w = None if w.isWindow() else w.parentWidget()
    return "" if w is None else w.toolTip()


def controls(top):
    for w in top.findChildren(QtWidgets.QWidget):
        inside_qt = type(w) in (QtWidgets.QAbstractButton, QtWidgets.QToolButton) and not w.isVisibleTo(w.parentWidget())  # corners of tables and the like
        if isinstance(w, CONTROLS) and w.window() is top and not inside_qt:
            yield w


def wrong(top) -> list:
    found = []
    for w in controls(top):
        words = w.text() if hasattr(w, "text") else w.accessibleName()
        text = hover(w) or getattr(w, "help", "")  # an empty list of choices shows it with the first one
        if not text and not isinstance(w, theme.CopyIds) or len(text) > MOST:  # those say which stack ID, as soon as there is one
            found.append((type(w).__name__, words, len(text), text))
    return found


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "recording", lambda: False)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    rng = np.random.default_rng(1)
    images = rng.poisson(20, (12, 48, 48)).astype(np.uint16)
    images[:, 20:23] += 300
    tifffile.imwrite(tmp_path / "z.tif", images, imagej=True, resolution=(4.0, 4.0), metadata={"axes": "ZYX", "unit": "um", "spacing": 1.0})
    w = ViewerWindow("Anna", Viewer("Anna", tmp_path / "kept"))
    w.show()
    w.playback.open(str(tmp_path / "z.tif"))
    _wait(lambda: app.processEvents() or w.playback.hologram_btn.isVisible() and w.playback.stack_btn.isVisible(), 30)
    yield w.playback
    w.playback.close_all()
    assert w.close()


def test_every_control_says_what_it_does(page):
    assert wrong(page.window()) == []
    page._show_hologram()
    page._show_stack()
    for w in (page.hologram_window, page.stack_window):
        assert len(list(controls(w))) > 20 and wrong(w) == []
        assert "Only for viewing" in w.short_z.toolTip() and "data really have a larger spread in z" in w.short_z.toolTip()
