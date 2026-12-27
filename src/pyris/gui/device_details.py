"""Details and limits of a device while a setup is put together: on hover in the lists, in lines below the choice, and all of it in a window that opens at a button.
What is said comes from drivers/details.py."""

from __future__ import annotations

import html

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..drivers import catalogue, details, devices
from . import theme
from .detach import on_screen

MOST = 3  # limits below a choice; the rest is in the window
TRIED = "Used with pyRIS before."
UNTRIED = "Untested: pyRIS has not been used with a real one yet."


def _tried(device_id: str) -> str:
    d = devices()[device_id]
    return "" if not d.driver else TRIED if d.tried else UNTRIED


def _list(rows) -> str:
    return "".join(f"<br>• {html.escape(r)}" for r in rows)


def hover(device_id: str) -> str:
    """For an entry of a list. As rich text long lines wrap."""
    about = details.of(device_id)
    if about is None:
        return ""
    facts = "".join(f"<br>{html.escape(k)}: {html.escape(v)}" for k, v in about.facts)
    parts = [f"<b>{html.escape(about.title)}</b><br>{html.escape(about.what)}", facts and f"<b>Details</b>{facts}", about.limits and f"<b>Limits</b>{_list(about.limits)}"]
    return "<qt>" + "<br><br>".join(p for p in parts if p) + "</qt>"


def board_hover(about) -> str:
    """For a board or a port of this computer: what details.of_board or Windows says about it."""
    if about is None:
        return ""
    if isinstance(about, str):
        return f"<qt>{html.escape(about)}</qt>"
    _, _, facts = details.of_board(about, "", [], {})
    return "<qt>" + "<br>".join(f"{html.escape(k)}: {html.escape(v)}" for k, v in facts) + "</qt>"


def hover_in(box: QtWidgets.QComboBox) -> None:
    """Details of every device in this list, while the mouse is on it."""
    for i in range(box.count()):
        if isinstance(device := box.itemData(i), str) and (words := hover(device)):
            box.setItemData(i, words, QtCore.Qt.ItemDataRole.ToolTipRole)


class DeviceLines(QtWidgets.QWidget):
    """Below a choice: what the device is for, its first limits, and a button for the rest. cfg: a function that gives the settings of the setup."""

    def __init__(self, cfg):
        super().__init__()
        self._cfg, self.device, self.window_ = cfg, "", None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.what = theme.label("", wrap=True)
        self.needs = theme.StatusList()
        self.limits = theme.StatusList()
        self.button = QtWidgets.QPushButton("Details and limits")
        self.button.setIcon(theme.icon("info"))
        self.button.setToolTip("All that is known of this device: its values, its limits, and what it needs before it is plugged in")
        set_kind(self.button, "quiet")
        self.button.clicked.connect(self.open)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button)
        row.addStretch(1)
        lay.addWidget(self.what)
        lay.addWidget(self.needs)
        lay.addWidget(self.limits)
        lay.addLayout(row)
        self.show_needs([])
        self.show_device("")

    def show_device(self, device_id: str | None) -> None:
        about = details.of(device_id or "", self._cfg())
        self.device = device_id if about else ""
        self.setVisible(about is not None)
        if about is None:
            return
        self.what.setText(f"{about.what} {_tried(device_id)}".strip())
        self.limits.set_rows([("idle", words) for words in about.limits[:MOST]])
        self.limits.setVisible(bool(about.limits))
        more = len(about.limits) - MOST
        self.button.setText(f"Details and {more} more {'limit' if more == 1 else 'limits'}" if more > 0 else "Details and NI boards" if about.boards else "Details")

    def again(self) -> None:
        """Another choice changed what is needed of this one."""
        self.show_device(self.device)

    def show_needs(self, missing: list) -> None:
        """drivers.needs.Missing of this device: they stay here until they are met."""
        self.needs.set_rows([("warning", words) for words in dict.fromkeys(f"NI {m.board} does not fit. {m.words}" if m.board else f"Needs: {m.words}" for m in missing)])
        self.needs.setVisible(bool(missing))

    def open(self) -> None:
        self.window_ = DetailsWindow(self.device, self._cfg(), self)
        self.window_.open_below(self.button)


class _Window(QtWidgets.QFrame):
    """Closes at a click beside it, or with Esc."""

    def __init__(self, name: str, parent=None):
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        theme.set_kind(self, "bar")
        gap = SIZE["gap"]
        self.setAccessibleName(name)
        outside = QtWidgets.QVBoxLayout(self)
        outside.setContentsMargins(gap, gap, gap, gap)
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inside = QtWidgets.QWidget()
        self.lay = QtWidgets.QVBoxLayout(self.inside)
        self.lay.setContentsMargins(0, 0, gap, 0)
        self.lay.setSpacing(gap)
        area.setWidget(self.inside)
        outside.addWidget(area)

    @staticmethod
    def _label(text: str, kind: str = "secondary") -> QtWidgets.QLabel:
        label = theme.label(text, kind, wrap=True, whole=True)
        label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft)
        return label

    def _text(self, text: str, kind: str = "secondary") -> QtWidgets.QLabel:
        label = self._label(text, kind)
        self.lay.addWidget(label)
        return label

    def _head(self, words: str) -> None:
        self._text(f"<b>{words}</b>", "")

    def _grid(self, stretch) -> QtWidgets.QGridLayout:
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(2 * SIZE["gap"])
        grid.setVerticalSpacing(4)
        for c, s in enumerate(stretch):
            grid.setColumnStretch(c, s)
        self.lay.addLayout(grid)
        return grid

    def open_below(self, button: QtWidgets.QWidget) -> None:
        screen = button.screen().availableGeometry()
        width = min(620, screen.width())
        self.ensurePolished()
        inner = width - 4 * SIZE["gap"] - 20
        height = min(self.lay.totalHeightForWidth(inner) + 4 * SIZE["gap"], screen.height() * 2 // 3)
        at = QtCore.QRect(button.mapToGlobal(QtCore.QPoint(0, button.height())), QtCore.QSize(width, height))
        if at.bottom() > screen.bottom():
            at.moveBottom(screen.bottom())
        self.setGeometry(on_screen(at, [screen]))
        self.show()


class DetailsWindow(_Window):
    """Everything about one device."""

    def __init__(self, device_id: str, cfg: dict, parent=None):
        about = details.of(device_id, cfg)
        super().__init__(f"Details of {about.title}", parent)
        self._text(f"<b>{html.escape(about.title)}</b>", "")
        self._text(html.escape(f"{about.what} {_tried(device_id)}".strip()))
        if about.facts:
            self._head("Details")
            grid = self._grid((2, 5))
            for r, (name, value) in enumerate(about.facts):
                grid.addWidget(self._label(html.escape(name)), r, 0)
                grid.addWidget(self._label(html.escape(value), ""), r, 1)
        if about.limits:
            self._head("Limits")
            self._text(_list(about.limits).removeprefix("<br>"), "")
        if about.before:
            self._head("Before it is plugged in")
            self._text(html.escape(about.before), "")
        if about.boards:
            self._head("NI boards for this task")
            grid = self._grid((2, 5))
            same: dict = {}
            for board, verdict in about.boards:
                same.setdefault((not verdict.cannot, verdict.cannot or verdict.know), []).append(board.model)
            for r, ((fits, why), models) in enumerate(sorted(same.items(), key=lambda row: (not row[0][0], len(row[0][1])))):
                grid.addWidget(theme.StatusDot("ok" if fits else "warning", "Fits" if fits else "Does not fit"), r, 0, QtCore.Qt.AlignmentFlag.AlignTop)
                grid.addWidget(self._label(f"{', '.join(models)}{'.' if why else ''} {html.escape(' '.join(why))}", ""), r, 1)
        if about.source:
            link = self._text(f"<a href='{html.escape(about.source, quote=True)}'>Source of these values</a>")
            link.setOpenExternalLinks(True)
            link.setToolTip(about.source)
        self.lay.addStretch(1)


class NeedsWindow(_Window):
    """What the devices need that is not chosen or set yet. fixed(fix): a button of it was pressed, see engine.device.Need."""

    fixed = QtCore.Signal(tuple)

    def __init__(self, missing: list, parent=None):
        super().__init__("Needed for this device", parent)
        for title, board in dict.fromkeys((m.title, m.board) for m in missing):
            self._head(html.escape(f"{title}: NI {board} does not fit" if board else f"{title} needs"))
            for m in {m.words: m for m in missing if (m.title, m.board) == (title, board)}.values():
                self._text(html.escape(m.words), "")
                if m.where:
                    self._text(html.escape(f"Choose it under {catalogue.kind_name(m.where)}."))
                if m.fix:
                    button = QtWidgets.QPushButton(m.fix[2])
                    button.setToolTip("Changes this in the new setup, and closes this window")
                    button.clicked.connect(lambda _=False, fix=m.fix: self._fix(fix))
                    row = QtWidgets.QHBoxLayout()
                    row.addWidget(button)
                    row.addStretch(1)
                    self.lay.addLayout(row)
        self._text("You can go on, but the device does not work, or not fully, until this is solved.")
        self.lay.addStretch(1)

    def _fix(self, fix) -> None:
        self.close()
        self.fixed.emit(fix)


class BoardLines(QtWidgets.QWidget):
    """For the devices of one kind: what the boards that are entered for them cannot do, as soon as this computer was looked at."""

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.rows = theme.StatusList()
        lay.addWidget(self.rows)
        self.hide()

    def look(self, cfg: dict, about: dict) -> None:
        """about: that of found.here()."""
        known = {name.lower(): (name, board) for name, board in about.items()}
        rows = []
        for entered, uses in (details.boards_of(cfg, self.kind) if about else {}).items():
            name, board = known.get(entered.lower(), (entered, None))
            cannot, know, facts = details.of_board(board, name, uses, cfg)
            if facts:
                rows.append(("idle", f"{name}: " + ". ".join(f"{k}: {v}" if k != "Model" else v for k, v in facts) + "."))
            rows += [("warning", f"{name} does not fit. {words}" if facts else words) for words in cannot] + [("idle", words) for words in know]
        self.rows.set_rows(rows)
        self.setVisible(bool(rows))
