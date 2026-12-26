"""The pages of a window: what they are called on the screen, their order, and the list of them at its left side.

A page has a name in the code and in the settings, which stays the same (PAGES of each window), and a title on the screen (TITLES). The order is the
same on every computer of every setup (MODULES). Pages that cannot be opened here stand below the others."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from . import theme

# The modules of a setup, always in this order. A window has some of them, and its other pages after them
MODULES = ("Acquire", "ePhys", "Stim", "VR", "Behaviour", "Training", "Record", "Playback", "Recordings", "Backup", "Channels", "Devices", "Settings")
TITLES = {"Acquire": "Imaging", "ePhys": "Electrophysiology", "Record": "Auxiliary recorder", "Stim": "Stimulation",
          "VR": "VR controller", "Playback": "Data viewer"}


def page_title(page: str) -> str:
    return TITLES.get(page, page)


def in_order(pages, locked=()) -> list[str]:
    """Those that can be opened, then the locked ones; in both the modules in their order, then what else a window has, in the order of its PAGES."""
    pages = list(pages)
    return sorted(pages, key=lambda p: (p in locked, MODULES.index(p) if p in MODULES else len(MODULES) + pages.index(p)))


class _Entry(QtWidgets.QStyledItemDelegate):
    """A page that cannot be opened is fainter than the others."""

    def paint(self, painter, option, index):
        painter.save()
        if not index.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled:
            painter.setOpacity(0.55)
        super().paint(painter, option, index)
        painter.restore()


class _Pages(QtWidgets.QListWidget):
    """A right click is for the menu (detach.py); it does not open the page."""

    def __init__(self):
        super().__init__()
        self.setItemDelegate(_Entry(self))

    def mousePressEvent(self, ev):
        if ev.button() == QtCore.Qt.MouseButton.RightButton:
            return ev.accept()
        super().mousePressEvent(ev)


class PageList(QtWidgets.QFrame):
    """The list of pages: icons only, or icons with names. The button on top switches between the two. The row of an entry is not the number of
    its page in PAGES (in_order): opened, item() and show_page() know which page is meant."""

    switched = QtCore.Signal(bool)  # names shown
    opened = QtCore.Signal(int)  # number in PAGES of the page that was chosen

    def __init__(self, pages, icons, names_shown: bool):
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
        for page in in_order(self.pages):
            item = self.items[page] = QtWidgets.QListWidgetItem(theme.page_icon(self.icons[page]), page_title(page))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, page)
            item.setData(QtCore.Qt.ItemDataRole.AccessibleTextRole, page_title(page))
            self.list.addItem(item)
        self.show_page(self.pages[0])
        self.list.currentItemChanged.connect(lambda now, _: now is not None and self.opened.emit(self.pages.index(self.page_of(now))))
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
        self._arrange()

    def _describe(self, page: str) -> None:
        item, title, why = self.items[page], page_title(page), self.locked.get(page)
        item.setText(title if self.names_shown else "")
        item.setToolTip(f"{title}. {why}" if why else "" if self.names_shown else title)
        item.setData(QtCore.Qt.ItemDataRole.AccessibleDescriptionRole, why or "")

    def order(self) -> list[str]:
        return [self.page_of(self.list.item(k)) for k in range(self.list.count())]

    def _arrange(self) -> None:
        """After a page was locked or can be opened again. The page that is open stays open: an entry is moved, not made anew."""
        root = QtCore.QModelIndex()
        for to, page in enumerate(in_order(self.pages, self.locked)):
            if (row := self.list.row(self.items[page])) != to:  # always from further down
                self.list.model().moveRow(root, row, root, to)

    def show_names(self, on: bool) -> None:
        self.names_shown = on
        for page in self.items:
            self._describe(page)
        self.setFixedWidth(186 if on else 68)
        self.button.setFixedWidth(68)  # in line with the icons below
        text = "Show icons only" if on else "Show the page names"
        self.button.setToolTip(f"{text} (Ctrl+B)")
        self.button.setAccessibleName(text)
