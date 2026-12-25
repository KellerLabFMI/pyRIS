"""The pages of a window: what they are called on the screen, and the list of them at its left side, which the user can put into another order.

A page has a name in the code and in the settings, which stays the same (PAGES of each window), and a title on the screen (TITLES)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from . import theme

TITLES = {"Acquire": "Imaging", "ePhys": "Electrophysiology", "Record": "Auxiliary recorder", "Behaviour": "Behaviour camera", "Stim": "Stimulation",
          "VR": "VR controller", "Playback": "Data viewer"}


def page_title(page: str) -> str:
    return TITLES.get(page, page)


def in_order(pages, wanted) -> list[str]:
    """The pages as the user has put them. One that is not in that list, such as a new one, comes after the page that it usually follows."""
    pages, out = list(pages), [p for p in dict.fromkeys(wanted) if p in pages]
    for k, page in enumerate(pages):
        if page not in out:
            out.insert(out.index(pages[k - 1]) + 1 if k else 0, page)
    return out


class _Entry(QtWidgets.QStyledItemDelegate):
    """A page that cannot be opened is fainter than the others."""

    def paint(self, painter, option, index):
        painter.save()
        if not index.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled:
            painter.setOpacity(0.55)
        super().paint(painter, option, index)
        painter.restore()


class _Pages(QtWidgets.QListWidget):
    """A right click is for the menu (detach.py); it does not open the page. An entry can be dragged to another place. This is done here and
    not by Qt's drag and drop, which runs an event loop of its own while the mouse is down: the window goes on as usual."""

    moved = QtCore.Signal()  # an entry is at its new place and the mouse is up

    def __init__(self):
        super().__init__()
        self.setItemDelegate(_Entry(self))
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
            shown = [self.item(k) for k in range(self.count()) if not self.item(k).isHidden()]
            over = min(shown, key=lambda x: abs(self.visualItemRect(x).center().y() - y))
            self.move(self.row(item), self.row(over))

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        self._from = None
        if self._dragged:
            self._dragged = False
            self.unsetCursor()
            self.moved.emit()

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

    def __init__(self, pages, icons, names_shown: bool, order=()):
        super().__init__()
        set_kind(self, "panel")
        self.pages = tuple(pages)
        self.list = _Pages()
        self.list.setAccessibleName("Pages")
        set_kind(self.list, "sidelist")
        self.list.setIconSize(QtCore.QSize(20, 20))
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.icons, self.items = dict(zip(self.pages, icons)), {}
        self.locked: dict[str, str] = {}  # page: why it cannot be opened
        for page in in_order(self.pages, order):
            item = self.items[page] = QtWidgets.QListWidgetItem(theme.page_icon(self.icons[page]), page_title(page))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, page)
            item.setData(QtCore.Qt.ItemDataRole.AccessibleTextRole, page_title(page))
            self.list.addItem(item)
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

    def _switch(self, on):
        self.show_names(on)
        self.switched.emit(on)

    # ------------------------------------------------------------------ which page, and in which order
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

    def _describe(self, page: str) -> None:
        item, title, why = self.items[page], page_title(page), self.locked.get(page)
        item.setText(title if self.names_shown else "")
        item.setToolTip(f"{title}. {why}" if why else "" if self.names_shown else title)
        item.setData(QtCore.Qt.ItemDataRole.AccessibleDescriptionRole, why or "")

    def order(self) -> list[str]:
        return [self.page_of(self.list.item(k)) for k in range(self.list.count())]

    def _moved(self):
        order = self.order()
        self.ordered.emit([] if order == list(self.pages) else order)

    def move(self, page: str, by: int) -> None:
        """One place up (-1) or down (1), over entries that this setup does not show."""
        order = self.order()
        k = to = order.index(page)
        while 0 <= to + by < len(order):
            to += by
            if not self.items[order[to]].isHidden():
                self.list.move(k, to)
                return self._moved()

    def usual_order(self) -> None:
        for k, page in enumerate(self.pages):
            self.list.move(self.order().index(page), k)
        self._moved()

    def add_to(self, menu, page: str) -> None:
        """What the menu of an entry has: the same as dragging, without the mouse button held down."""
        menu.addSeparator()
        menu.addAction("Move up", lambda: self.move(page, -1))
        menu.addAction("Move down", lambda: self.move(page, 1))
        menu.addAction("Usual order", self.usual_order).setEnabled(self.order() != list(self.pages))

    def show_names(self, on: bool) -> None:
        self.names_shown = on
        for page in self.items:
            self._describe(page)
        self.setFixedWidth(186 if on else 68)
        self.button.setFixedWidth(68)  # in line with the icons below
        text = "Show icons only" if on else "Show the page names"
        self.button.setToolTip(f"{text} (Ctrl+B)")
        self.button.setAccessibleName(text)
