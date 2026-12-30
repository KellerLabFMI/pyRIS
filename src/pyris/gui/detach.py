"""Parts of the window in windows of their own: an image, a plot or a panel, by a right click on it.

A part is every Panel and every ImagePanel of the pages, what mark() names, and every page as a whole. The widget itself moves, so all that works
on it goes on working; a note with a button to put it back keeps its place. cfg["display"]["windows"] says which parts are out and
where, and where the main window is; cfg["display"]["borders"] which borders between them were dragged (borders.py). It is kept with the other settings, so
every user profile has its own. A main window without a saved place opens maximised (fill). One that has no profile: OwnPlace.

What is made later (another setup on the view VR controller, a 3D window) is told with restore(), add() or join(), and leave() before it goes.
"""

from __future__ import annotations

import weakref
from types import SimpleNamespace

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import isValid

from labstyle import SIZE, Panel, set_kind

from ..engine import users
from . import theme
from .borders import SIDE, Borders
from .image_panel import ImagePanel
from .page_list import page_title
from .pages import Wheel
from .plots import use_axis
from .snapping import SnapDrag

use_axis()
Qt = QtCore.Qt
MAX = 16777215  # QWIDGETSIZE_MAX: no limit
SLACK = 3  # px by which a window may stand beside where it was put without having been moved


def mark(widget, name: str, stretch: bool = True):
    """Make a part of a widget that is neither a Panel nor an ImagePanel. stretch: it may grow in its own window."""
    widget.part_name, widget.part_kind, widget.part_stretch = name, name, stretch
    return widget


def seen(page) -> bool:
    """Is a page, or any part of it in its own window, on the screen?"""
    return page.isVisible() or getattr(page, "parts_out", 0) > 0


def join(page, name: str, window) -> None:
    """A window that a page opens beside the main one, such as Spine3D: its parts belong to the program that has the page."""
    by = getattr(page, "part_by", None)
    if by is not None and by() is not None:
        by().add(name, window)


def is_part(w) -> bool:
    return isinstance(w, (Panel, ImagePanel)) and getattr(w, "detachable", True) or bool(getattr(w, "part_name", ""))


def part_name(w) -> str:
    """What the part is called on the screen."""
    if getattr(w, "part_name", ""):
        return w.part_name
    if isinstance(w, ImagePanel):
        return w.title.text() or w.channel or "Image"
    return w.findChild(QtWidgets.QLabel).text().split(" (")[0]  # the first one is the title


def monitor_name(s: QtGui.QScreen) -> str:
    """The same at every start, also when the monitors are placed in another way. Empty over remote desktop: there Windows only
    gives a number, and that may be another one at each connection."""
    return " ".join(x for x in (s.manufacturer(), s.model(), s.serialNumber()) if x)


def place_of(w) -> dict:
    """Where a window is, how it is shown, and on which monitor: its name and where its upper left corner is."""
    full, large, screen = w.isFullScreen(), w.isMaximized(), w.screen()
    g = w.geometry()
    if full or large:  # it opens in the same way on the monitor that has its normal place
        g = on_screen(w.normalGeometry(), [screen.availableGeometry()])
    corner = screen.geometry().topLeft()
    return {"x": g.x(), "y": g.y(), "width": g.width(), "height": g.height(),
            "shown": "full screen" if full else "maximised" if large else "normal",
            "monitor": {"name": monitor_name(screen), "x": corner.x(), "y": corner.y()}}


def on_screen(g: QtCore.QRect, screens: list) -> QtCore.QRect:
    """The same place if its upper edge can be grabbed there, otherwise one on the nearest screen (another monitor)."""
    top = QtCore.QRect(g.x(), g.y() - 20, g.width(), 40)
    for s in screens:
        part = s.intersected(top)
        if part.width() >= min(100, g.width()) and part.height() >= 20:
            return g
    return fit(g, screens) if screens else g


def fit(g: QtCore.QRect, screens: list) -> QtCore.QRect:
    """Wholly onto the nearest screen, smaller if it must be."""
    c = g.center()
    s = min(screens, key=lambda r: (r.center().x() - c.x()) ** 2 + (r.center().y() - c.y()) ** 2)
    size = g.size().boundedTo(QtCore.QSize(s.width(), s.height() - 40))
    x = min(max(g.x(), s.left()), s.right() + 1 - size.width())
    y = min(max(g.y(), s.top() + 40), s.bottom() + 1 - size.height())
    return QtCore.QRect(QtCore.QPoint(x, y), size)


def new_places(places: list, monitors: list) -> list:
    """Where saved windows go now. monitors: (name, whole area, area without the task bar) of those that are there.
    On its own monitor a window keeps its place, wherever that monitor is now. The windows of a monitor that is missing, or that
    has no name, stay where they are if a monitor is there; otherwise all of them move onto the nearest one together."""
    free, out, others = [free for *_, free in monitors], [], {}
    for i, place in enumerate(places):
        g = QtCore.QRect(*(place[k] for k in ("x", "y", "width", "height")))
        old = place.get("monitor") or {"name": "", "x": 0, "y": 0}
        corner = QtCore.QPoint(old["x"], old["y"])
        moves = [area.topLeft() - corner for name, area, _ in monitors if name and name == old["name"]]
        if moves:
            g.translate(min(moves, key=lambda p: p.manhattanLength()))  # of several with the same name the closest
        else:
            others.setdefault(tuple(old.values()), []).append(i)
        out.append(g)
    for group in others.values():
        if free and any(on_screen(out[i], free) != out[i] for i in group):
            whole = QtCore.QRect(out[group[0]])
            for i in group:
                whole = whole.united(out[i])
            by = fit(whole, free).topLeft() - whole.topLeft()
            for i in group:
                out[i].translate(by)
    return [on_screen(g, free) for g in out]


def put_window(w, g: QtCore.QRect, shown: str) -> None:
    """Before it is shown."""
    w.setGeometry(g)
    state = {"full screen": Qt.WindowState.WindowFullScreen, "maximised": Qt.WindowState.WindowMaximized}.get(shown)
    if state is not None:
        w.setWindowState(state)


def read_place(x) -> dict | None:
    """One saved place, None if a hand edit has spoiled it. Without a monitor: the place alone."""
    try:
        place = {"part": str(x["part"]), **{k: int(x[k]) for k in ("x", "y", "width", "height")}, "shown": str(x.get("shown", "normal"))}
        if x.get("monitor"):
            m = x["monitor"]
            place["monitor"] = {"name": str(m["name"]), "x": int(m["x"]), "y": int(m["y"])}
        return place
    except (TypeError, KeyError, ValueError):
        return None


def places_now(saved: list) -> list:
    return new_places(saved, [(monitor_name(s), s.geometry(), s.availableGeometry()) for s in QtGui.QGuiApplication.screens()])


def fill(w) -> dict:
    """Maximised, before it is shown: the window has no saved place. Returns the monitor, as in place_of. Made smaller, it is in the middle."""
    area = w.screen().availableGeometry()
    g = QtCore.QRect(QtCore.QPoint(0, 0), w.size())
    g.moveCenter(area.center())
    put_window(w, fit(g, [area]), "maximised")
    return place_of(w)["monitor"]


class _Kept:
    """The saved place of a window counts until the user moves it, also where another screen gave it another place."""

    def __init__(self, window, saved=None, at=None):
        """at: where the saved one goes now."""
        self.window, self.saved, self.at = window, None, at
        if saved:
            put_window(window, at, saved["shown"])
            self.saved = {k: v for k, v in saved.items() if k != "part"}

    def place(self) -> dict:
        now = place_of(self.window)
        if self.saved:
            put = dict(x=self.at.x(), y=self.at.y(), width=self.at.width(), height=self.at.height())
            least = self.window.minimumSizeHint()  # it may need more than it had with other contents
            grown = {"width": least.width(), "height": least.height()}
            if now["shown"] == self.saved["shown"] and all(
                    v - SLACK <= now[k] <= max(v, grown.get(k, v)) + SLACK for k, v in put.items()):
                return dict(self.saved)
            self.saved = None
        return now


class OwnPlace:
    """Of a window that belongs to no profile: kept for each user on this computer when it closes."""

    def __init__(self, window, name: str, user: str, root):
        """name: of the window in the file. root: the folder of the users."""
        self.window, self.name, self.user, self.root = window, name, user, root
        self._kept = None
        self.display = {k: v for k, v in (self._last().get("display") or {}).items() if k in ("windows", "borders")}  # for a Detacher

    def _last(self) -> dict:
        last = (users.last(self.root)["windows"].get(self.user) or {}).get(self.name)
        return last if isinstance(last, dict) else {}

    def open(self) -> None:
        """Before it is shown."""
        saved = read_place({"part": "main", **self._last()})
        if saved is None:
            fill(self.window)
        self._kept = _Kept(self.window, saved, places_now([saved])[0] if saved else None)

    def keep(self) -> None:
        if self._kept is None:  # not opened by the program
            return
        data = users.last(self.root)
        data["windows"].setdefault(self.user, {})[self.name] = self._kept.place() | ({"display": self.display} if any(self.display.values()) else {})
        users.remember(self.root, data)


class PartWindow(QtWidgets.QWidget):
    """One part, under a line that says what the program is doing: this window may cover the main one."""

    def __init__(self, detacher, part):
        super().__init__(detacher.around(part), Qt.WindowType.Window)  # stays above the main window, and is minimised with it
        self.detacher, self.part = detacher, part
        self.ending = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QtWidgets.QFrame()
        set_kind(bar, "bar")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(SIZE["gap"], 4, SIZE["gap"], 4)
        row.setSpacing(SIZE["gap"])
        self.dot = theme.StateDot("idle", "")
        self.problem = theme.Status(short=True)
        self.problem.hide()
        self.full = theme.icon_button("full-screen", "Full screen. F11", lambda: self.set_full(not self.isFullScreen()))
        self.back = theme.icon_button("put-back", "Put back into the main window. Closing this window does the same", self.close)
        row.addWidget(self.dot)
        row.addWidget(self.problem, 1)
        row.addStretch(0)
        row.addWidget(self.full)
        row.addWidget(self.back)
        lay.addWidget(bar)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setContentsMargins(SIZE["gap"], SIZE["gap"], SIZE["gap"], SIZE["gap"])
        lay.addLayout(self.body, 1)
        self.bar = bar
        for key, do in (("F11", lambda: self.set_full(not self.isFullScreen())), ("Esc", lambda: self.set_full(False))):
            QtGui.QShortcut(QtGui.QKeySequence(key), self, do)
        self._drag = SnapDrag and SnapDrag(lambda: int(self.winId()), lambda: detacher.handles(self), self.devicePixelRatioF)

    def showEvent(self, ev):
        super().showEvent(ev)
        Wheel.watch(self)

    def set_full(self, on):
        if on != self.isFullScreen():
            self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QtCore.QEvent.Type.WindowStateChange:
            name, words = ("leave-full-screen", "Leave full screen. F11 or Esc") if self.isFullScreen() else ("full-screen", "Full screen. F11")
            self.full.setIcon(theme.own_icon(name))
            self.full.setToolTip(words)
            self.full.setAccessibleName(words.split(".")[0])

    def nativeEvent(self, kind, message):
        if self._drag and self._drag.message(int(message)):
            return True, 1
        return super().nativeEvent(kind, message)

    def contextMenuEvent(self, ev):
        self.detacher.context_menu(self, ev)

    def closeEvent(self, ev):
        ev.accept()
        if not self.ending:
            self.detacher.put_back(self.part)


class _Place(QtWidgets.QFrame):
    """What is left where a part was."""

    stands_for_part = True  # see borders.py

    def __init__(self, detacher, part, narrow: bool):
        super().__init__()
        set_kind(self, "panel")
        lay = QtWidgets.QVBoxLayout(self) if narrow else QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        lay.setSpacing(SIZE["gap"])
        words = f"{part_name(part)}: in its own window"
        told = theme.label(words, wrap=True) if narrow else theme.ElidedLabel(words)
        lay.addWidget(told, 0 if narrow else 1)
        show = QtWidgets.QPushButton("Show")
        back = theme.icon_button("put-back", "Put back into the main window", lambda: detacher.put_back(part))
        show.setToolTip("Bring its window to the front")
        show.clicked.connect(lambda: detacher.to_front(part))
        if narrow:
            lay.addLayout(theme.side_by_side((show, 1), (back, 0)))
        else:
            lay.addWidget(show)
            lay.addWidget(back)
        fixed, wide = QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred
        if narrow:  # one of several side by side: the others get the space
            lay.addStretch(1)
            told.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, told.sizePolicy().verticalPolicy())
            self.setMinimumWidth(150)
            self.setSizePolicy(wide, wide)
        else:
            self.setMinimumWidth(1)
            self.setSizePolicy(wide, fixed)


def _limits(w) -> list[int]:
    return [w.minimumWidth(), w.minimumHeight(), w.maximumWidth(), w.maximumHeight()]


class FewPages:
    """What a Detacher asks of its window, for one that belongs to no setup and has no list of pages."""

    PAGES: tuple = ()
    nav = None
    page_list = SimpleNamespace(locked=())

    def state_shown(self) -> tuple[str, str]:
        return "idle", self.windowTitle()

    def problem_text(self) -> str:
        return ""

    def page_opened(self, i: int) -> None:
        """As in BaseWindow."""

    def contextMenuEvent(self, ev) -> None:
        self.detach.context_menu(self, ev) if self.isWindow() else ev.ignore()  # as a page of another window: that one gets it


class Detacher(QtCore.QObject):
    """The parts of one window with a list of pages. Its first pages are those in PAGES, in this order in window.pages; add() gives more."""

    changed = QtCore.Signal()  # a part went out or came back
    everywhere = weakref.WeakSet()  # all of them: windows of one can snap to those of another
    hosts = weakref.WeakSet()  # widgets whose parts belong to a Detacher of their own, also where they are in a page of another one

    def __init__(self, window, display: dict | None = None):
        """display: where it is kept, if the window has no settings of its own."""
        super().__init__(window)
        self.window, self._display = window, display
        self.everywhere.add(self)
        self.added = {}  # name: widget, see add
        self.out = {}  # part: (its window, its place, (size limits before, as given here), _Kept)
        self.keys = {}  # key in the settings: part
        self.borders = {}  # key in the settings: Borders
        self._main = None  # _Kept of the main window
        self._filled = None  # the monitor that it fills, if it was opened without a saved place
        self._at = {}  # part: where its saved window goes now
        self._waiting = []  # saved ones that are not there (yet)
        self._ready = False
        self.page_parts = []  # the pages themselves, in the order of PAGES
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._show_state)

    @property
    def display(self) -> dict:
        return self.window.cfg["display"] if self._display is None else self._display

    # ------------------------------------------------------------------ the parts
    def add(self, name: str, widget) -> None:
        """Something with parts that is none of the pages: a window beside this one, or a page that several setups have together."""
        self.added[name] = widget
        widget.part_by, widget.part_added = weakref.ref(self), True
        self.hosts.add(widget)
        widget.installEventFilter(self)
        if self._ready:
            self.restore()

    def _roots(self) -> list:
        """(name, widget) of all pages, and of what was added."""
        self.added = {name: w for name, w in self.added.items() if isValid(w)}
        pages = self.page_parts or [self.window.pages.widget(i) for i in range(len(self.window.PAGES))]
        return [*zip(self.window.PAGES, pages), *self.added.items()]

    def _hosts_in(self, page) -> list:
        """isAncestorOf() does not see windows that belong to a widget of the page."""
        found = []
        for h in [h for h in self.hosts if isValid(h)]:
            w = h.parentWidget()
            while w is not None and w is not page:
                w = w.parentWidget()
            if w is page:
                found.append(h)
        return found

    def around(self, part):
        """The window that its own window belongs to."""
        host = part.part_page
        return host if host in self.added.values() and host.isWindow() else self.window

    def _forget(self) -> None:
        """What was deleted meanwhile."""
        for part in [p for p in self.out if not isValid(p)]:
            win = self.out.pop(part)[0]
            if isValid(win):
                self._end(win)
        self.keys = {key: w for key, w in self.keys.items() if isValid(w)}

    @staticmethod
    def _scope(w, page) -> str:
        """Of several setups on one page: which one."""
        words = []
        while w is not None and w is not page:
            if getattr(w, "part_scope", ""):
                words.insert(0, w.part_scope)
            w = w.parentWidget()
        return " ".join(words)

    def find(self) -> None:
        """All parts of the pages, also new ones: each gets a name that is the same at every start."""
        self._forget()
        if not self.page_parts:
            self.page_parts = [page for _name, page in self._roots()[:len(self.window.PAGES)]]
            for page, name in zip(self.page_parts, self.window.PAGES):
                mark(page, getattr(self.window, "TITLES", {}).get(name) or page_title(name))
                page.part_key, page.part_page, page.part_by = f"{name}, page", page, weakref.ref(self)
                self.keys[page.part_key] = page
                page.installEventFilter(self)
        for name, page in self._roots():
            for w in page.findChildren(QtWidgets.QPlainTextEdit):
                self._hook_text(w)
            hosts = self._hosts_in(page)
            for w in page.findChildren(QtWidgets.QWidget):
                if is_part(w) and not hasattr(w, "part_key") and not any(h.isAncestorOf(w) for h in hosts):
                    kind = "Image" if isinstance(w, ImagePanel) else getattr(w, "part_kind", "") or part_name(w)
                    kind = f"{self._scope(w, page)} {kind}".strip()
                    n = 1
                    while f"{name}, {kind} {n}" in self.keys:
                        n += 1
                    w.part_key, w.part_page, w.part_by = f"{name}, {kind} {n}", page, weakref.ref(self)
                    self.keys[w.part_key] = w
                    w.installEventFilter(self)
        for part in sorted(self.keys.values(), key=lambda w: not isinstance(w, ImagePanel)):
            own = [part.glw] if isinstance(part, ImagePanel) else []  # may be in another place, see put_image
            for view in own + part.findChildren(pg.GraphicsView) + ([part] if isinstance(part, pg.GraphicsView) else []):
                self._hook(view, part)

    def _hook(self, view, part):
        """pyqtgraph takes the right clicks on its images and plots: into its menu, or shown where it has none.

        The menus of pyqtgraph belong to no window. What they call must hold the window only weakly: otherwise the menu keeps the window
        and the window keeps the menu, for ever (Python cannot see what a signal of PySide6 holds).
        """
        if hasattr(view, "part_of"):
            return
        view.part_of = part if view is getattr(part, "glw", None) else None  # None: what it is in when it is clicked
        seen_in = weakref.ref(view)
        for box in [x for x in view.scene().items() if isinstance(x, pg.ViewBox) and x.menu is not None]:
            action = QtGui.QAction("Detach", box.menu)
            action.triggered.connect(lambda _=False: Detacher._switch(seen_in()))
            box.menu.insertAction(box.menu.actions()[0], action)
            box.menu.insertSeparator(box.menu.actions()[1])
            box.menu.aboutToShow.connect(lambda a=weakref.ref(action): a().setText(Detacher._switch_words(seen_in())))
        view.scene().sigMouseClicked.connect(lambda ev: Detacher._clicked(seen_in(), ev))

    def _hook_text(self, edit):
        """A log has a menu of its own, to copy: it gets one entry more."""
        if not hasattr(edit, "part_menu"):
            edit.part_menu = True
            edit.viewport().installEventFilter(self)

    def _text_menu(self, edit, at) -> bool:
        part = self._part_at(edit)
        if part is None:
            return False
        menu = edit.createStandardContextMenu()
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        first, by = menu.actions()[0], part.part_by()
        while part is not None:
            action = QtGui.QAction(by._words(part), menu)
            action.triggered.connect(lambda _=False, p=part: by.switch(p))
            menu.insertAction(first, action)
            part = None if part in by.out else self._part_at(part.parentWidget())
        menu.insertSeparator(first)
        menu.popup(at)
        return True

    @staticmethod
    def _of(view):
        return view.part_of or Detacher._part_at(view)

    @staticmethod
    def _switch(view):
        part = Detacher._of(view)
        part.part_by().switch(part)

    @staticmethod
    def _switch_words(view) -> str:
        part = Detacher._of(view)
        return part.part_by()._words(part)

    @staticmethod
    def _clicked(view, ev):
        if ev.button() == Qt.MouseButton.RightButton and not ev.isAccepted():
            part = Detacher._of(view)
            part.part_by()._menu(part, ev.screenPos().toPoint())

    @staticmethod
    def _part_at(w):
        while w is not None and not hasattr(w, "part_key"):
            w = w.parentWidget()
        return w

    def context_menu(self, window, ev):
        """A right click that no widget in the window has used."""
        w = window.childAt(ev.pos())
        view = w
        while view is not None and not isinstance(view, pg.GraphicsView):
            view = view.parentWidget()
        known = view is not None and hasattr(view, "part_of")
        self.find()  # a page may have made something since
        pages = self.window.nav
        if None not in (w, pages) and (w is pages or pages.isAncestorOf(w)):
            item, here = pages.itemAt(pages.viewport().mapFromGlobal(ev.globalPos())), self.window.page_list
            if item is None:
                return ev.ignore()
            page = here.page_of(item)
            if page in here.locked:
                return self._menu(None, ev.globalPos(), lambda menu: (self.window.add_to_locked(menu, page), here.add_to(menu, page)))
            return self._menu(self.page_parts[here.pages.index(page)], ev.globalPos(), lambda menu: here.add_to(menu, page))
        part = self._part_at(w)
        if known or part is None and not self.out:  # see _hook
            return ev.ignore()
        (part.part_by() if part is not None else self)._menu(part, ev.globalPos())

    def _words(self, part) -> str:
        name = f"page {part_name(part)}" if part in self.page_parts else part_name(part)
        return f"Put {name} back" if part in self.out else f"Detach {name}"

    def _menu(self, part, at, more=None):
        menu = QtWidgets.QMenu(self.window)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        while part is not None:  # an image, then the panel that it is in, then the page
            menu.addAction(self._words(part), lambda p=part: self.switch(p))
            part = None if part in self.out else self._part_at(part.parentWidget())
        if self.out:
            menu.addSeparator()
            menu.addAction("Put all windows back", self.all_back)
        if more:
            more(menu)
        menu.popup(at)

    # ------------------------------------------------------------------ out and back
    def switch(self, part):
        self.put_back(part) if part in self.out else self.take_out(part)

    def take_out(self, part, saved: dict | None = None):
        if part in self.out:
            return
        is_page = part in self.page_parts
        if hasattr(part, "make"):  # a page that was not opened yet
            part.make()
        limits = _limits(part)
        parent = part.parentWidget()
        stack = parent if isinstance(parent, QtWidgets.QStackedWidget) else None
        scroll = parent.parentWidget() if parent is not None and isinstance(parent.parentWidget(), QtWidgets.QScrollArea) else None
        hidden = part.isHidden() and stack is None  # a page is hidden while another one is open
        there = part if stack is None else parent
        old, corner = there.size(), there.mapToGlobal(QtCore.QPoint(0, 0))
        lay = parent.layout()
        in_row = parent.orientation() == SIDE if isinstance(parent, QtWidgets.QSplitter) else (
            isinstance(self._row_of(lay, part), (QtWidgets.QHBoxLayout, QtWidgets.QGridLayout)))
        place = _Place(self, part, in_row)
        if stack is not None:
            place = self._page_place(place)
            self._swap(stack, part, place)
        elif scroll is not None and scroll.widget() is part:  # all that it shows
            place = self._page_place(place)
            scroll.takeWidget()
            scroll.setWidget(place)
        elif isinstance(parent, QtWidgets.QSplitter):
            parent.replaceWidget(parent.indexOf(part), place)
        elif lay is None or lay.replaceWidget(part, place) is None:
            place.deleteLater()
            return  # nothing would keep its place
        win = PartWindow(self, part)
        if getattr(part, "part_stretch", True):
            part.setMinimumSize(min(limits[0], 200), min(limits[1], 80))
            part.setMaximumSize(MAX, MAX)
        if isinstance(part, ImagePanel) or getattr(part, "part_name", ""):
            stretch = getattr(part, "part_stretch", True)
            win.body.addWidget(part, 1, Qt.AlignmentFlag(0) if stretch else Qt.AlignmentFlag.AlignCenter)
        else:  # a high panel must not make a window higher than the screen
            around = QtWidgets.QScrollArea()
            around.setWidgetResizable(True)
            around.setWidget(part)
            win.body.addWidget(around, 1)
        self.out[part] = [win, place, (limits, _limits(part)), None, stack]
        if not is_page:
            part.part_page.parts_out = getattr(part.part_page, "parts_out", 0) + 1
        if saved is None:
            extra = 2 * SIZE["gap"]
            win.ensurePolished()
            for x in win.bar.findChildren(QtWidgets.QWidget):  # the style decides how high they are
                x.ensurePolished()
            size = old.expandedTo(part.minimumSizeHint()) + QtCore.QSize(extra + 4, extra + 4 + win.bar.sizeHint().height())
            g = QtCore.QRect(corner + QtCore.QPoint(30, 30), size.expandedTo(QtCore.QSize(420, 160)))
            win.setGeometry(on_screen(g, [s.availableGeometry() for s in QtGui.QGuiApplication.screens()]))
        elif saved["shown"] != "maximised":  # with this Windows would show it in its normal size
            win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.out[part][3] = _Kept(win, saved, self._at[saved["part"]] if saved else None)
        part.setVisible(not hidden)
        self._show_state()
        win.setVisible(not hidden)
        if is_page:
            self.window.page_opened(self.page_parts.index(part))
        elif stack is None:
            place.setVisible(not hidden)
        if isinstance(parent, Borders):
            parent.arrange()
        self.timer.start(250)
        if not part.part_page.isVisible() and hasattr(part.part_page, "seen_outside"):
            part.part_page.seen_outside()
        self.changed.emit()

    @staticmethod
    def _row_of(lay, w):
        """The layout, of those in a widget, that holds w itself."""
        if lay is None or lay.indexOf(w) >= 0:
            return lay
        inner = (Detacher._row_of(lay.itemAt(i).layout(), w) for i in range(lay.count()) if lay.itemAt(i).layout())
        return next((x for x in inner if x is not None), None)

    @staticmethod
    def _page_place(note):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(note)
        lay.addStretch(1)
        return page

    @staticmethod
    def _swap(stack, old, new):
        """The number of the page stays, and no other page is shown in between: that would start what it does."""
        at, current = stack.indexOf(old), stack.currentWidget() is old
        stack.insertWidget(at, new)
        if current:
            stack.setCurrentWidget(new)
        stack.removeWidget(old)

    def put_back(self, part):
        if part not in self.out:
            return
        win, place, (before, given), _kept, stack = self.out.pop(part)
        is_page = part in self.page_parts
        if not is_page:
            part.part_page.parts_out -= 1
        hidden = part.isHidden()
        scroll = win.findChild(QtWidgets.QScrollArea, options=Qt.FindChildOption.FindDirectChildrenOnly)
        if scroll is not None and scroll.widget() is part:
            scroll.takeWidget()
        parent = place.parentWidget()
        around = parent.parentWidget() if parent is not None else None
        if stack is not None:
            self._swap(stack, place, part)
        elif isinstance(around, QtWidgets.QScrollArea) and around.widget() is place:
            around.takeWidget()
            around.setWidget(part)
        elif isinstance(parent, QtWidgets.QSplitter):
            parent.replaceWidget(parent.indexOf(place), part)
        else:
            parent.layout().replaceWidget(place, part)
        now = [b if x == g else x for x, b, g in zip(_limits(part), before, given)]  # what the page changed meanwhile stays
        part.setMinimumSize(*now[:2])
        part.setMaximumSize(*now[2:])
        if stack is None:
            part.setVisible(not hidden)
        place.hide()
        place.deleteLater()
        if isinstance(parent, Borders):
            parent.arrange()
        self._end(win)
        if not self.out:
            self.timer.stop()
        self.changed.emit()

    @staticmethod
    def _end(win):
        win.ending = True
        win.hide()
        win.deleteLater()

    def all_back(self):
        for part in reversed(list(self.out)):
            self.put_back(part)

    def _home(self, w):
        """Where a widget stands, or stood before it went out, and all around it."""
        while w is not None:
            yield w
            w = self.out[w][1] if w in self.out else w.parentWidget()

    def leave(self, widget) -> None:
        """It is about to be closed or deleted: its parts go back into it. They come out again at the same place with the next restore()
        that finds them."""
        if self._ready:
            self._store_borders()
        for part in list(self.out):
            if part in self.out and widget in self._home(part):
                saved = {"part": part.part_key, **self.out[part][3].place()}
                self._waiting.append(saved)
                self._at[part.part_key] = places_now([saved])[0]
        for part in reversed(list(self.out)):
            if widget in self._home(part):
                self.put_back(part)
        if widget not in self.added.values():  # it is not used again: until Qt has deleted it, nothing may take a part out of it
            self.keys = {key: w for key, w in self.keys.items() if not (isValid(w) and widget.isAncestorOf(w))}

    def to_front(self, part):
        win = self.out[part][0]
        if win.isMinimized():
            win.showNormal()
        win.raise_()
        win.activateWindow()

    def page_chosen(self, i):
        """In the list of pages: one that is in its own window comes to the front."""
        if self.page_parts and self.page_parts[i] in self.out:
            self.to_front(self.page_parts[i])

    def is_out(self, part) -> bool:
        return part in self.out

    def eventFilter(self, part, ev):
        """A part that the program hides (a channel that is not shown) takes its window along. And what comes from add() and _hook_text()."""
        T = QtCore.QEvent.Type
        if ev.type() == T.ContextMenu:
            edit = part.parentWidget()
            if isinstance(edit, QtWidgets.QPlainTextEdit) and part is edit.viewport():
                return self._text_menu(edit, ev.globalPos())
            if part in self.added.values():
                self.context_menu(part, ev)
                return ev.isAccepted()
            return False
        if getattr(part, "part_added", False) and part.isWindow() and not ev.spontaneous():
            if ev.type() == T.Hide:
                self.leave(part)
            elif ev.type() == T.Show:
                QtCore.QTimer.singleShot(0, self, self.restore)
            return False
        if ev.type() in (T.Show, T.Hide, T.ShowToParent, T.HideToParent) and part in self.out:
            win, place, *_, stack = self.out[part]
            for w in () if win.ending or stack is not None else (win, place):
                if w.isHidden() != part.isHidden():
                    w.setVisible(not part.isHidden())
        return False

    def handles(self, but) -> list[int]:
        """Of the windows to which the window `but` can snap, also of the other setups in the same main window."""
        main = self.window.window()
        mine = [d for d in self.everywhere if isValid(d) and d.window.window() is main]
        parts = [v[0] for d in mine for v in d.out.values()] + [w for d in mine for w in d.added.values() if isValid(w) and w.isWindow()]
        wins = [w for w in (main, *parts) if w is not but and w.isVisible()]
        return [int(w.winId()) for w in wins if not (w.isMinimized() or w.isMaximized() or w.isFullScreen())]

    def _show_state(self):
        kind, words = self.window.state_shown()
        problem = self.window.problem_text()
        title = self.window.windowTitle()
        for part, (win, *_rest) in self.out.items():
            if win.isVisible() or not win.windowTitle():
                name = f"{part_name(part)} - {title}"
                if name != win.windowTitle():
                    win.setWindowTitle(name)
                win.dot.set_status(kind, words)
                win.problem.setVisible(bool(problem))
                if problem and problem != win.problem.text():
                    win.problem.set("error", problem)

    # ------------------------------------------------------------------ settings
    def _saved(self) -> list:
        """What the settings say, without what a hand edit has spoiled."""
        return [p for x in self.display.get("windows") or [] if (p := read_place(x))]

    def place_main(self):
        """Before the main window is shown."""
        self._plan()
        self.place_borders()
        for x in self._saved():
            if x["part"] == "main":
                self._main = _Kept(self.window, x, self._at["main"])

    def open_main(self):
        """The program is about to show the main window: maximised, unless the profile has a place for it."""
        if self._main is None:
            self._filled = fill(self.window)
            self._main = _Kept(self.window)

    def place_borders(self):
        """Of the pages as they are now; a page may be made only when it is opened."""
        self.borders = {key: b for key, b in self.borders.items() if isValid(b)}
        saved = {str(x.get("border")): x.get("sizes") for x in self.display.get("borders") or [] if isinstance(x, dict)}
        known = set(self.borders.values())
        for name, page in self._roots():
            hosts = self._hosts_in(page)
            for b in page.findChildren(Borders) + [page] * isinstance(page, Borders):
                if b in known or any(h.isAncestorOf(b) for h in hosts):
                    continue
                called = f"{self._scope(b, page)} {b.border_name}".strip()
                key, n = f"{name}, {called}", 1
                while key in self.borders:
                    n += 1
                    key = f"{name}, {called} {n}"
                self.borders[key] = b
                if isinstance(saved.get(key), list):  # not spoiled by a hand edit
                    b.set_moved(saved[key])

    def _store_borders(self):
        self.place_borders()
        old = [x for x in self.display.get("borders") or []
               if isinstance(x, dict) and isinstance(x.get("sizes"), list) and x.get("border") not in self.borders]
        now = [{"border": key, "sizes": b.moved()} for key, b in self.borders.items() if b.moved()]
        self.display["borders"] = sorted(old + now, key=lambda x: str(x.get("border")))

    def _plan(self):
        saved = self._saved()
        self._at = dict(zip((x["part"] for x in saved), places_now(saved)))

    def restore(self):
        """Once the main window is on the screen, and again when a page has new parts."""
        self.find()
        self.place_borders()
        if not self._ready:
            self._ready = True
            self._plan()
            self._waiting = [x for x in self._saved() if x["part"] != "main"]
            for page, name in zip(self.page_parts, self.window.PAGES):
                if hasattr(page, "make") and any(x["part"].startswith(f"{name}, ") for x in self._waiting):
                    page.make()  # it is made when it is opened, but one of its parts is open now
            self.find()
        waiting, self._waiting = self._waiting, []
        for x in waiting:
            part = self.keys.get(x["part"])
            host = part and part.part_page
            closed = host in self.added.values() and host.isWindow() and host.isHidden()
            if part is None or closed or part in self.page_parts and self.window.PAGES[self.page_parts.index(part)] in self.window.page_list.locked:
                self._waiting.append(x)
            elif part not in self.out:
                self.take_out(part, x)

    def store(self):
        """Where everything is now, into the settings."""
        if not self._ready:
            return
        self._store_borders()
        out = [{"part": p.part_key, **v[3].place()} for p, v in self.out.items()]
        out += self._waiting
        out.sort(key=lambda x: x["part"])
        if (out or self._main) and self.window.isWindow():  # of several setups in one window none has it for itself
            self._main = self._main or _Kept(self.window)
            place = self._main.place()
            if out or (place["shown"], place.get("monitor")) != ("maximised", self._filled):  # as it opened: no change of the profile
                out.insert(0, {"part": "main", **place})
        self.display["windows"] = out

    def end(self):
        """The main window closes."""
        self.timer.stop()
        self._ready = False
        for win, *_rest in self.out.values():
            win.ending = True
            win.hide()
