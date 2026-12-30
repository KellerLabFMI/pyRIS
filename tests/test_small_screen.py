"""Every window fits on a screen of 1536 x 864 pixels, as Windows gives them at 125 % on a 1080p screen, and at full size no page scrolls."""

import time

import pytest
from PySide6 import QtCore, QtWidgets

from pyris import rigs
from pyris.engine.config import load_config, shipped
from pyris.engine.ephys.engine import EphysEngine
from pyris.gui.later import Later
from pyris.gui.pages import Room, Wheel
from pyris.gui.system import System, SystemSettings

LARGE, SMALL = (1920, 1010), (1536, 793)  # a maximised window, less title and task bar


@pytest.fixture
def app():
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    return app


def settle(app, n=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.002)


def turn(window, over, x=3):
    """One click of the mouse wheel towards the user, with the mouse over a widget, as the system tells it to the window. At its left border Qt
    gives it to a field itself and not to the text inside, which only passes on what comes from a real mouse."""
    from PySide6 import QtCore, QtGui, QtWidgets
    at = QtCore.QPointF(over.mapTo(window, QtCore.QPoint(x, over.height() // 2)))
    QtWidgets.QApplication.sendEvent(window.windowHandle(), QtGui.QWheelEvent(
        at, window.mapToGlobal(at), QtCore.QPoint(), QtCore.QPoint(0, -120), QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False))


def click(window, on):
    from PySide6 import QtCore, QtTest
    QtTest.QTest.mouseClick(window.windowHandle(), QtCore.Qt.MouseButton.LeftButton, pos=on.mapTo(window, QtCore.QPoint(50, on.height() // 2)))
    assert on.hasFocus()


@pytest.fixture
def two_pages(app):
    """A window of 400 x 400 pixels with a page that is higher and has fields, and one that is low."""
    from PySide6 import QtWidgets
    window, pages, high = QtWidgets.QWidget(), QtWidgets.QStackedWidget(), QtWidgets.QWidget()
    rows = QtWidgets.QVBoxLayout(high)
    window.words, window.box, window.choice, window.last = QtWidgets.QLabel("Words"), QtWidgets.QSpinBox(), QtWidgets.QComboBox(), QtWidgets.QSpinBox()
    for box in (window.box, window.last):
        box.setRange(0, 100)
        box.setValue(50)
    window.choice.addItems("abc")
    window.words.setFixedHeight(300)  # so that the fields stay in view for some turns of the wheel
    for w in (window.words, window.box, window.choice):
        rows.addWidget(w)
    rows.addSpacing(800)
    rows.addWidget(window.last)
    pages.addWidget(high)
    pages.addWidget(QtWidgets.QLabel("Low"))
    window.pages, window.room = pages, Room(pages)
    around = QtWidgets.QVBoxLayout(window)
    around.setContentsMargins(0, 0, 0, 0)
    around.addWidget(window.room)
    window.resize(400, 400)
    window.show()
    window.activateWindow()
    settle(app)
    yield window
    window.deleteLater()


def test_only_the_open_page_is_scrolled(app, two_pages):
    w, bar = two_pages, two_pages.room.verticalScrollBar()
    assert (w.width(), w.height()) == (400, 400) and bar.maximum() > 400
    w.pages.setCurrentIndex(1)
    settle(app)
    assert bar.maximum() == 0 and w.pages.height() == 400
    w.pages.setCurrentIndex(0)
    w.resize(400, 1400)
    settle(app)
    assert bar.maximum() == 0 and w.pages.height() == 1400
    w.words.setFixedHeight(800)  # the open page needs more than before
    settle(app)
    assert bar.maximum() > 300


def test_the_wheel_scrolls_and_leaves_the_fields_as_they_are(app, two_pages, monkeypatch):
    w, bar = two_pages, two_pages.room.verticalScrollBar()
    monkeypatch.setattr(Wheel, "PAUSE_S", 1e6)  # however slow this computer is
    seen = [bar.value()]
    for field, x in ((w.box, 3), (w.box, 50), (w.choice, 3)):
        turn(w, field, x)
        seen.append(bar.value())
    assert seen == sorted(set(seen)) and w.box.value() == 50 and w.choice.currentIndex() == 0
    at = bar.value()
    click(w, w.box)
    turn(w, w.box)
    assert bar.value() > at and w.box.value() == 50  # it only came under the mouse while the page was scrolled
    at = bar.value()
    monkeypatch.setattr(Wheel, "PAUSE_S", 0)
    turn(w, w.box)
    assert w.box.value() == 49 and bar.value() == at  # a while later
    monkeypatch.setattr(Wheel, "PAUSE_S", 1e6)
    turn(w, w.box)
    assert w.box.value() == 48 and bar.value() == at  # and it goes on
    turn(w, w.choice)
    assert w.choice.currentIndex() == 0 and bar.value() > at
    bar.setValue(bar.maximum())
    turn(w, w.last)
    assert w.last.value() == 50 and bar.value() == bar.maximum()  # also at the end, where nothing moves any more


def test_the_wheel_changes_fields_where_nothing_can_be_scrolled(app, two_pages):
    w = two_pages
    w.resize(400, 1400)
    settle(app)
    turn(w, w.box)
    turn(w, w.choice)
    assert w.box.value() == 49 and w.choice.currentIndex() == 1


def test_a_window_in_the_memory_of_an_item_of_a_layout_can_be_shown(app):
    """Python keeps the item of a widget that Qt has moved out of a layout. If Qt puts a new window into the same memory, windowHandle() is that item."""
    import shiboken6
    from PySide6 import QtGui, QtWidgets
    w = QtWidgets.QWidget()
    w.create()
    handle = w.windowHandle()
    address = shiboken6.getCppPointer(handle)[0]
    shiboken6.invalidate(handle)
    del handle
    old = shiboken6.wrapInstance(address, QtWidgets.QWidgetItem)
    assert w.windowHandle() is old
    Wheel.watch(w)
    assert isinstance(w.windowHandle(), QtGui.QWindow) and w.findChild(Wheel)
    w.deleteLater()


class Flashes(QtCore.QObject):
    """Parts of a window that are shown before they are in it: for a moment each is a small window of its own on the screen."""

    def __init__(self):
        super().__init__()
        self.seen = []

    def eventFilter(self, shown, event):
        if event.type() == QtCore.QEvent.Type.Show and isinstance(shown, QtWidgets.QWidget) and \
                shown.windowType() == QtCore.Qt.WindowType.Window and shown.parentWidget() is None and not isinstance(shown, QtWidgets.QMainWindow):
            self.seen.append(f"{type(shown).__name__} {getattr(shown, 'text', str)()}")
        return False


@pytest.fixture
def setup(request, app, tmp_path, monkeypatch, copied_ephys_setups):
    """The window of a setup, with simulated devices."""
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    rig = rigs.rigs()[request.param]
    cfg, path = load_config(rig.path), tmp_path / "rig.yaml"
    path.write_text(shipped(rig.path).read_text(encoding="utf-8"), encoding="utf-8")
    cfg.update(_simulate=True, _path=str(path), min_free_disk_gb=0)
    for key in ("save_folder", "records_folder", "lost_frames_folder", "test_stack_id_folder", "optics_file"):
        if key in cfg:
            cfg[key] = str(tmp_path / key)
    if isinstance(cfg.get("calibration"), dict):
        cfg["calibration"]["file"] = str(tmp_path / "calibration.yaml")
    flashes = Flashes()
    app.installEventFilter(flashes)
    w = rigs.load_class(rig.engine, window=True)(rigs.load_class(rig.engine)(cfg))
    w.flashes = flashes.seen
    w.resize(*LARGE)
    w.show()
    end = time.monotonic() + 30
    while w.engine.state == "starting" or not all(g.engine.listening for g in w.guests):
        assert time.monotonic() < end, "took too long"
        settle(app, 1)
    settle(app)
    yield w
    app.removeEventFilter(flashes)
    w._may_close = True
    w.close()
    settle(app)


def opened(w):
    """The open page, also one that was built just now."""
    page = w.pages.currentWidget()
    return page.page if isinstance(page, Later) else page


def places(w):
    """Opens every page that can be opened, each with its own pages (ephys) or sections (Settings). Gives its name and the places that scroll."""
    for name in w.PAGES:
        if name in w.page_list.locked:
            continue
        w.show_page(name)
        page = opened(w)
        system = page if isinstance(page, System) else getattr(page, "system_shown", None)
        if system is not None:
            for view, _tip in system.names:
                system.show_view(view)
                sections = system.settings if view == "Settings" and isinstance(system.settings, SystemSettings) else None
                for k in range(sections.nav.count()) if sections else ():
                    if not sections.nav.item(k).isHidden():
                        sections.nav.setCurrentRow(k)
                        yield f"{name}, {view}, {sections.section}", [w.pages, sections.stack]
                if not sections:
                    yield f"{name}, {view}", [w.pages]
            system.show_view(system.names[0][0])
            continue
        inner = [g for g in w.guests if page.isAncestorOf(g.pages)]
        for g in inner:
            for sub in g.PAGES:
                g.show_page(sub)
                yield f"{name}, {sub}", [w.pages, g.pages]
        for k in range(page.nav.count()) if name == "Settings" else ():
            page.nav.setCurrentRow(k)
            yield f"{name}, {page.nav.item(k).text()}", [w.pages, page.stack]
        if not inner and name != "Settings":
            yield name, [w.pages]


def room_of(pages):
    w = pages
    while not isinstance(w, Room):
        w = w.parentWidget()
    return w


def cut_texts(page) -> list:
    """Texts that have no room for all their lines."""
    from PySide6 import QtWidgets
    return [x.text() for x in page.findChildren(QtWidgets.QLabel) if x.isVisible() and x.wordWrap() and x.heightForWidth(x.width()) > x.height() + 1]


def faults(page, bars, buttons) -> list:
    """What is wrong with the open page just now. bars: those that must have nothing to scroll. buttons: those that must be in view."""
    return [f"scrolls by {b.maximum()} px" for b in bars if b.maximum()] + [f"cut off: {text}" for text in cut_texts(page)] + \
        [f"not in view: {b.text()}" for b in buttons if b.visibleRegion().boundingRect() != b.rect()]


@pytest.mark.parametrize("setup", ["rig1-wf-2c", "rig4-2p-aux", "rig4-2p"], indirect=True)
def test_the_window_of_a_setup_fits(app, setup):
    w, seen = setup, []
    first = next(p for p in w.PAGES if p not in w.page_list.locked)
    for size in (LARGE, SMALL):
        w.resize(*size)
        for name, stacks in places(w):
            page, rooms = opened(w), [room_of(s) for s in stacks]
            bars = [r.horizontalScrollBar() for r in rooms]
            if size == LARGE or name in (first, f"{first}, Viewer", "Playback", "Playback, Viewer"):  # also in a small window nothing scrolls where one watches a recording
                bars += [r.verticalScrollBar() for r in rooms]
            buttons = [page.apply_btn, page.cancel_btn] if name.startswith("Settings") else []
            settle(app, 6)
            # a widget that needs more room tells it to the one around it, and this one to the next only with the next round of events: a text that
            # gets another line just now is cut off until the outermost one has answered
            end = time.monotonic() + 10
            while (wrong := faults(page, bars, buttons)) and time.monotonic() < end:
                settle(app, 1)
            assert not wrong, (name, size)
            assert (w.width(), w.height()) == size, name
            seen.append(name)
    assert len(seen) > 16, seen
    assert not w.flashes
    w.detach.find()
    panel = next(p for p in w.detach.keys.values() if p.isVisible())
    w.detach.take_out(panel)
    assert w.detach.out[panel][0].findChild(Wheel) and w.findChild(Wheel)
