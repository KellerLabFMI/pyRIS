"""The pages of a window: what they are called on the screen, their order, and the list of them at its left side.

A page has a name in the code and in the settings, which stays the same (PAGES of each window), and a title on the screen (TITLES). The usual order is
the same on every computer of every setup (MODULES), and the user can put the pages into another one. Pages that cannot be opened here always stand below
the others."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from . import theme

# The modules of a setup in their usual order. A window has some of them, and its other pages after them
MODULES = ("Acquire", "Ephys", "Stim", "VR", "Behaviour", "Training", "Record", "Playback", "Recordings", "Channels", "Devices", "Settings")
LAST = "Quests"  # below all others that can be opened
AT_THE_BORDER = ("Channels", "Devices", "Settings")  # apart from the others, at the lower border of the window
TITLES = {"Acquire": "Imaging", "Ephys": "Electrophysiology", "Record": "Auxiliary recorder", "Stim": "Stimulation",
          "VR": "Sensory stimuli", "Playback": "Data viewer"}
SAME = {"Control": "VR", "Stimulus": "VR"}  # pages of the programs of the virtual reality that are this module


def page_title(page: str) -> str:
    return TITLES.get(module_of(page), page)


def module_of(page: str) -> str:
    return SAME.get(page, page)


def in_order(pages, locked=(), wanted=()) -> list[str]:
    """Those that can be opened, then the locked ones, then those AT_THE_BORDER; each as the user has put them (wanted), otherwise the modules in their order,
    then what else a window has, then Quests. A page that is not in wanted, such as a new one, comes after the page that it usually follows."""
    pages = list(pages)
    usual = sorted(pages, key=lambda p: MODULES.index(module_of(p)) if module_of(p) in MODULES else len(MODULES) + (len(pages) if p == LAST else pages.index(p)))
    out = [p for p in dict.fromkeys(wanted) if p in pages]
    for k, page in enumerate(usual):
        if page not in out:
            out.insert(out.index(usual[k - 1]) + 1 if k else 0, page)
    return sorted(out, key=lambda p: group(p, locked))


def group(page: str, locked) -> int:
    """The pages of a group stand together."""
    return 2 if page in AT_THE_BORDER else int(page in locked)


class _Entry(QtWidgets.QStyledItemDelegate):
    """A page that cannot be opened is fainter than the others."""

    def paint(self, painter, option, index):
        painter.save()
        if not index.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled:
            painter.setOpacity(0.55)
        super().paint(painter, option, index)
        painter.restore()


class _Soon(QtWidgets.QProxyStyle):
    """Help at the mouse without the usual wait of 0.7 s. Only for the page list, where it is the name of an icon: as the style of all widgets it would be asked
    from Python for each of them, and windows would open more slowly."""

    WAIT_MS = 150

    def styleHint(self, hint, option=None, widget=None, returned=None):
        return self.WAIT_MS if hint == QtWidgets.QStyle.StyleHint.SH_ToolTip_WakeUpDelay else super().styleHint(hint, option, widget, returned)


class _Pages(QtWidgets.QListWidget):
    """A right click is for the menu (detach.py); it does not open the page. An entry can be dragged to another place within its
    group. This is done here and not by Qt's drag and drop, which runs an event loop of its own while the mouse is down: the window goes on
    as usual."""

    moved = QtCore.Signal()  # an entry is at its new place and the mouse is up

    def __init__(self):
        super().__init__()
        self.setItemDelegate(_Entry(self))
        self._soon = _Soon("Fusion")
        self._soon.setParent(self)
        self.viewport().setStyle(self._soon)  # it is asked for the help at the mouse; the list itself draws the entries
        self._from = None  # (where the mouse went down, the entry there)
        self._dragged = False

    def mousePressEvent(self, ev):
        if ev.button() == QtCore.Qt.MouseButton.RightButton:
            return ev.accept()
        super().mousePressEvent(ev)
        at = ev.position().toPoint()
        self._from, self._dragged = ((at, self.itemAt(at)) if self.itemAt(at) else None), False

    def mouseMoveEvent(self, ev):
        if not ev.buttons() & QtCore.Qt.MouseButton.LeftButton:
            return super().mouseMoveEvent(ev)
        if self._from is None:
            return
        (start, item), y = self._from, ev.position().toPoint().y()
        if abs(y - start.y()) >= QtWidgets.QApplication.startDragDistance() and not self._dragged:
            self._dragged = True
            self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
        if self._dragged:
            over = min(self.beside(item), key=lambda x: abs(self.visualItemRect(x).center().y() - y))
            self.move(self.row(item), self.row(over))

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        self._from = None
        if self._dragged:
            self._dragged = False
            self.unsetCursor()
            self.moved.emit()

    def beside(self, item) -> list:
        """The entries that are shown and can change places with this one: those of its group."""
        def of(x):
            page = x.data(QtCore.Qt.ItemDataRole.UserRole)
            return page and group(page, () if x.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled else (page,))
        return [x for x in map(self.item, range(self.count())) if not x.isHidden() and of(x) == of(item)]

    def move(self, row: int, to: int) -> None:
        """The page that is open stays open."""
        if row != to:
            root = QtCore.QModelIndex()
            self.model().moveRow(root, row, root, to + (to > row))


class PageList(QtWidgets.QFrame):
    """The list of pages: icons only, or icons with names. The button on top switches between the two. The user can put the pages into
    another order, so the row of an entry is not the number of its page in PAGES: opened, item() and show_page() know which page is meant."""

    switched = QtCore.Signal(bool)  # names shown
    opened = QtCore.Signal(int)  # number in PAGES of the page that was chosen
    ordered = QtCore.Signal(list)  # the order that the user has chosen, empty: the usual one

    def __init__(self, pages, icons, names_shown: bool, order=(), titles=None):
        """titles: of pages that this window calls by another name."""
        super().__init__()
        set_kind(self, "panel")
        self.pages, self.titles = tuple(pages), titles or {}
        self.wanted = in_order(self.pages, wanted=order)  # of all pages, as if none was locked
        self.list = _Pages()
        self.list.setAccessibleName("Pages")
        set_kind(self.list, "sidelist")
        self.list.setIconSize(QtCore.QSize(20, 20))
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.icons, self.items = dict(zip(self.pages, icons)), {}
        self._hidden: dict[str, set[str]] = {}  # page: why it is not in the list
        self.locked: dict[str, str] = {}  # page: why it cannot be opened
        for page in self.wanted:
            item = self.items[page] = QtWidgets.QListWidgetItem(theme.page_icon(self.icons[page]), self.title(page))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, page)
            item.setData(QtCore.Qt.ItemDataRole.AccessibleTextRole, self.title(page))
            self.list.addItem(item)
        self.room = QtWidgets.QListWidgetItem()  # between the pages and those at the lower border: no page
        self.room.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
        self.list.addItem(self.room)
        self.list.installEventFilter(self)
        self.show_page(self.pages[0])
        self.list.currentItemChanged.connect(lambda now, _: now is not None and self.opened.emit(self.pages.index(self.page_of(now))))
        self.list.moved.connect(self._moved)
        self.button = QtWidgets.QPushButton()
        set_kind(self.button, "quiet")
        self.button.setIcon(theme.page_icon("sidebar"))
        self.button.setIconSize(QtCore.QSize(20, 20))
        self.button.setShortcut("Ctrl+B")
        self.button.clicked.connect(lambda: self._switch(not self.names_shown))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, SIZE["gap"], 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.list, 1)
        self.show_names(names_shown)
        self._arrange()

    def eventFilter(self, w, ev) -> bool:
        if w is self.list and ev.type() == QtCore.QEvent.Type.Resize:
            QtCore.QTimer.singleShot(0, self, self._push_down)
        return super().eventFilter(w, ev)

    def _push_down(self) -> None:
        """The room above the pages at the lower border: all that is left."""
        rest = sum(self.list.sizeHintForRow(k) for k in range(self.list.count()) if self.list.item(k) is not self.room and not self.list.item(k).isHidden())
        style = self.list.height() - self.list.viewport().height()
        size = QtCore.QSize(0, max(SIZE["gap"], self.list.height() - style - rest - 1))
        if self.room.sizeHint() != size:
            self.room.setSizeHint(size)

    def hide_page(self, page: str, hidden: bool, why: str) -> None:
        """For what this setup does not have, or not on this computer. why: whose reason it is; the page is shown when nobody has one any more."""
        reasons = self._hidden.setdefault(page, set())
        (reasons.add if hidden else reasons.discard)(why)
        if self.items[page].isHidden() != bool(reasons):
            self.items[page].setHidden(bool(reasons))
            self._push_down()

    def _switch(self, on):
        self.show_names(on)
        self.switched.emit(on)

    # ------------------------------------------------------------------ which page, and in which order
    def title(self, page: str) -> str:
        return self.titles.get(page) or page_title(page)

    def item(self, page: str) -> QtWidgets.QListWidgetItem:
        return self.items[page]

    def page_of(self, item) -> str:
        return item.data(QtCore.Qt.ItemDataRole.UserRole)

    def show_page(self, page: str) -> None:
        if page not in self.locked:
            self.list.setCurrentItem(self.items[page])

    def lock(self, page: str, why: str) -> None:
        """While there is a reason the page cannot be opened, and the mouse finds it on the entry. Empty: it can be opened."""
        if why == self.locked.get(page, ""):
            return
        item = self.items[page]
        if why:
            if page not in self.locked:
                item.setIcon(theme.locked_icon(self.icons[page]))
            self.locked[page] = why
            item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEnabled)
        else:
            del self.locked[page]
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsEnabled)
        self._describe(page)
        self._arrange()

    def _describe(self, page: str) -> None:
        item, title, why = self.items[page], self.title(page), self.locked.get(page)
        item.setText(title if self.names_shown else "")
        item.setToolTip(f"{title}. {why}" if why else "" if self.names_shown else title)
        item.setData(QtCore.Qt.ItemDataRole.AccessibleDescriptionRole, why or "")

    def order(self) -> list[str]:
        return [self.page_of(item) for k in range(self.list.count()) if (item := self.list.item(k)) is not self.room]

    def _arrange(self) -> None:
        """After a page was locked or can be opened again."""
        self.list.move(self.list.row(self.room), self.list.count() - 1)
        for to, page in enumerate(in_order(self.pages, self.locked, self.wanted)):
            self.list.move(self.list.row(self.items[page]), to)
        border = sum(p in AT_THE_BORDER for p in self.pages)
        self.list.move(self.list.row(self.room), self.list.count() - 1 - border)
        self._push_down()

    def _moved(self):
        """The pages that were moved change places among themselves: a locked one is where the user had it as soon as it can be opened again."""
        now = self.order()
        for g in range(3):
            some = [p for p in now if group(p, self.locked) == g]
            new = iter(some)
            self.wanted = [next(new) if p in some else p for p in self.wanted]
        self.ordered.emit([] if self.wanted == in_order(self.pages) else list(self.wanted))

    def move(self, page: str, by: int) -> None:
        """One place up (-1) or down (1), over entries that this setup does not show."""
        item = self.items[page]
        shown = self.list.beside(item)
        to = shown.index(item) + by
        if 0 <= to < len(shown):
            self.list.move(self.list.row(item), self.list.row(shown[to]))
            self._moved()

    def usual_order(self) -> None:
        self.wanted = in_order(self.pages)
        self._arrange()
        self.ordered.emit([])

    def add_to(self, menu, page: str) -> None:
        """What the menu of an entry has: the same as dragging, without the mouse button held down."""
        menu.addSeparator()
        menu.addAction("Move up", lambda: self.move(page, -1))
        menu.addAction("Move down", lambda: self.move(page, 1))
        menu.addAction("Usual order", self.usual_order).setEnabled(self.wanted != in_order(self.pages))

    def show_names(self, on: bool) -> None:
        self.names_shown = on
        for page in self.items:
            self._describe(page)
        self._push_down()
        self.setFixedWidth(186 if on else 68)
        self.button.setFixedWidth(68)  # in line with the icons below
        text = "Show icons only" if on else "Show the page names"
        self.button.setToolTip(f"{text} (Ctrl+B)")
        self.button.setAccessibleName(text)
