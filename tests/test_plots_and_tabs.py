"""What all plots and all tabs have in common: numbers that are not written over each other, tabs that are not cut."""

import pyqtgraph as pg
import pytest
from PySide6 import QtGui, QtWidgets

from labstyle import apply_plot_style, apply_style
from pyris.gui import detach, theme  # noqa: F401 - detach gives all plots their axis
from pyris.gui.pages import Views
from pyris.gui.plots import Axis, placed


@pytest.fixture
def app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    return app


def test_labels_are_moved_inside_and_none_is_over_another():
    assert placed([(-6, 6), (20, 32), (44, 56)], 0, 50) == [6, 0, -6]
    assert placed([(-6, 6), (2, 14), (20, 32)], 0, 50) == [6, None, 0]
    assert placed([(40, 52), (30, 42), (20, 32), (10, 22), (0, 12)], 0, 52) == [0, None, 0, None, 0]  # the ends, and the one in the middle
    assert placed([(0, 12), (12, 24)], 0, 24) == [0, 0]  # side by side is not over each other


@pytest.mark.parametrize("height", (24, 40, 90))
def test_numbers_of_low_plots_stay_beside_their_own_plot(app, height):
    w = pg.GraphicsLayoutWidget()
    plots = [w.addPlot(row=k, col=0) for k in range(3)]
    for p in plots:
        p.hideAxis("bottom")
        p.setFixedHeight(height)
        p.getAxis("left").setWidth(56)
        p.setYRange(-75, 18, padding=0)
        p.getAxis("left").setTicks([[(-73.31, "-73.31"), (16.88, "16.88"), (10, "10")]])
    w.resize(400, 400)
    w.show()
    app.processEvents()
    picture = QtGui.QImage(10, 10, QtGui.QImage.Format.Format_ARGB32)
    for p in plots:
        axis, painter = p.getAxis("left"), QtGui.QPainter(picture)
        texts = [r for r, *_ in axis.generateDrawSpecs(painter)[2]]
        painter.end()
        assert isinstance(axis, Axis) and texts
        assert all(r.top() >= -0.01 and r.bottom() <= height + 0.01 for r in texts)
        assert all(a.bottom() <= b.top() or b.bottom() <= a.top() for k, a in enumerate(texts) for b in texts[:k])
        assert height < 60 or len(texts) == 2  # 10 would be over 16.88
    w.close()


def test_a_tab_is_as_wide_when_it_is_chosen(app):
    tabs = theme.Tabs("Signals", "Stimulation", "Log", "Settings")
    place = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(place)
    row.addWidget(tabs)
    row.addStretch(1)
    place.show()
    bold = tabs.font()
    bold.setWeight(QtGui.QFont.Weight.DemiBold)
    widths = set()
    for k in range(tabs.count()):
        tabs.setCurrentIndex(k)
        app.processEvents()
        widths.add(tuple(tabs.tabRect(i).width() for i in range(tabs.count())))
        assert tabs.width() >= tabs.sizeHint().width()
        assert tabs.tabRect(k).width() >= QtGui.QFontMetrics(bold).horizontalAdvance(tabs.tabText(k)) + 24
    assert len(widths) == 1
    place.close()


def test_views_need_what_the_open_one_needs(app):
    views, low, high = Views(), QtWidgets.QWidget(), QtWidgets.QWidget()
    low.setMinimumHeight(50)
    high.setMinimumHeight(700)
    views.addWidget(low)
    views.addWidget(high)
    assert views.minimumSizeHint().height() == 50
    views.setCurrentWidget(high)
    assert views.minimumSizeHint().height() == 700
