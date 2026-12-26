"""A window does nothing for what has not changed, and builds late what is rarely opened."""

import numpy as np
import pyqtgraph as pg
import pytest
from pyqtgraph.functions import makeARGB
from PySide6 import QtGui, QtWidgets
from test_twophoton_lost_frames import window as twophoton_window  # noqa: F401

from pyris.gui import image_panel, theme
from pyris.gui.image_panel import ImagePanel, _Image


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_the_same_words_are_not_styled_again(app, monkeypatch):
    styled = []
    monkeypatch.setattr(theme, "set_kind", lambda w, kind: styled.append(kind))
    s = theme.Status("ok", "Connected")
    styled.clear()
    for _ in range(5):
        s.set("ok", "Connected")
    s.set("warning", "Slow")  # the dot changes, the words look the same
    s.set("warning", "Slow", busy=True)
    assert not styled or styled == [""], styled
    assert s.text() == "Slow" and s.busy()
    s.setText("a note")
    assert styled[-1] == "secondary" and s.text() == "a note" and not s.busy()
    monkeypatch.setitem(theme.COLOR, "error", "#123456")  # as with another theme
    s.set("error", "Lost")
    assert s._dot._dot.color == QtGui.QColor("#123456")
    monkeypatch.setitem(theme.COLOR, "error", "#654321")
    s.set("error", "Lost")
    assert s._dot._dot.color == QtGui.QColor("#654321")


def test_an_icon_is_drawn_when_it_changes(app, monkeypatch):
    drawn = []
    monkeypatch.setattr(theme, "icon", lambda name: drawn.append(name) or QtGui.QIcon())
    b = QtWidgets.QPushButton()
    for name in ("record", "record", "stop", "stop", "record"):
        theme.show_icon(b, name)
    assert drawn == ["record", "stop", "record"]


@pytest.mark.parametrize("levels", ((-300.2, 1500.5), (0.0, 32767.0), (-32768.0, 0.0)))
def test_images_below_zero_look_as_before(app, levels):
    pg.setConfigOptions(imageAxisOrder="row-major")
    frame = np.random.default_rng(0).normal(400, 900, (64, 96)).clip(-32768, 32767).astype(np.int16)
    kept, lut = frame.copy(), np.stack([np.arange(256)] * 3, 1).astype(np.uint8)
    item = _Image()
    item.setLookupTable(lut)
    item.setImage(frame, autoLevels=False, levels=levels)
    item.render()
    q = item.qimage.convertToFormat(QtGui.QImage.Format.Format_RGB32)
    seen = np.frombuffer(q.constBits(), np.uint8).reshape(q.height(), q.bytesPerLine())[:, :4 * q.width():4].astype(int)
    before = makeARGB(frame, lut=lut, levels=levels)[0][..., 0].astype(int)
    assert np.abs(seen - before).max() <= 1  # of 256 shades: rounded in another way
    assert item.image.dtype == np.int16 and np.array_equal(item.image, kept) and np.array_equal(frame, kept) and tuple(item.levels) == levels


def test_the_last_image_is_always_counted(app, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(image_panel.time, "perf_counter", lambda: now[0])
    p = ImagePanel("", (64, 64))
    counted, count = [], p.hist._count
    monkeypatch.setattr(p.hist, "_count", lambda: (counted.append(now[0]), count()))
    for k in range(30):
        now[0] += 0.03
        p.show_frame(np.full((64, 64), 100 + k, np.uint16), (0, 0, 64, 64), 1)
    assert 5 <= len(counted) <= 12
    end = now[0] + 5
    while p._step_contrast() and now[0] < end:  # the timer of the panel goes on
        now[0] += 0.05
    first, width, _n = p.hist._bins
    assert now[0] < end and p.hist._heights[(129 - int(first)) // width] == pytest.approx(1, abs=0.02)
    p.deleteLater()


def test_pages_of_the_two_photon_window_are_made_when_opened(twophoton_window):  # noqa: F811
    w = twophoton_window
    places = {"Optics": w.optics_place, "PSF": w.psf_place, "Settings": w.settings_place}
    assert not any(place.made for place in places.values())
    assert w._profile_optics()["microscopes"]  # a profile can be saved without the page
    w._tick()
    for name, place in places.items():
        w.show_page(name)
        QtWidgets.QApplication.processEvents()
        assert place.made, name
        w._trace_t = 0.0
        w._tick()
    assert w.psf.image.flip == w.panels[0].flip and w.psf.image.region == w.panels[0].region
    assert w._profile_optics() is w.optics.optics
