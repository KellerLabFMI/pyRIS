"""The list of recordings, the same in every window: Recordings page, Playback and auxiliary recorder.

Newest first, the same columns in the same order, one format for times and lengths, the same status words. A window leaves out the
columns whose values it does not know. The line above the list says which recordings it shows.
"""

from __future__ import annotations

import datetime

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, StatusDot

from . import theme

# key: (header, is it a number). Playback only knows when a file was written last, which is not when the recording started.
COLUMNS = {"name": ("Recording", False), "started": ("Started", True), "saved": ("Saved", True), "duration": ("Duration", True),
           "mouse": ("Mouse ID", False), "channels": ("Channels", False), "frames": ("Frames", True), "status": ("Status", False)}
STATUS = {"Saved": "ok", "Problem": "error", "Failed": "error", "Recording": "active"}


def time_words(t: str | float) -> str:
    """"YYYY-MM-DD HH:MM:SS" or seconds since 1970. Without the date if it was today."""
    if not t:
        return ""
    d = datetime.datetime.fromisoformat(t) if isinstance(t, str) else datetime.datetime.fromtimestamp(t)
    return d.strftime("%H:%M:%S" if d.date() == datetime.date.today() else "%Y-%m-%d %H:%M")


def length_words(seconds: float) -> str:
    tenths = round(float(seconds or 0) * 10)
    minutes, rest = divmod(tenths, 600)
    text = f"{minutes % 60:02d}:{rest // 10:02d}.{rest % 10}"
    return f"{minutes // 60}:{text}" if minutes >= 60 else text


class _Roomy(QtWidgets.QStyledItemDelegate):
    """Space at both sides of the text: it stands under its header, and a number does not touch the text of the next column."""

    SPACE = 5  # with the margin that Qt leaves (3), that of the headers (8)

    def sizeHint(self, option, index):
        return super().sizeHint(option, index) + QtCore.QSize(2 * self.SPACE, 0)

    def paint(self, painter, option, index):
        whole = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(whole, index)
        whole.text = ""
        whole.widget.style().drawControl(QtWidgets.QStyle.ControlElement.CE_ItemViewItem, whole, painter, whole.widget)
        text = QtWidgets.QStyleOptionViewItem(option)
        text.rect = option.rect.adjusted(self.SPACE, 0, -self.SPACE, 0)
        super().paint(painter, text, index)


class RecordingList(QtWidgets.QTableWidget):
    """columns: keys of COLUMNS, shown in the order there. choose: a click on a row selects it."""

    def __init__(self, columns, choose: bool = False):
        self.keys = [k for k in COLUMNS if k in columns]
        self.rows: list[dict] = []
        super().__init__(0, len(self.keys))
        for c, k in enumerate(self.keys):
            words, number = COLUMNS[k]
            head = QtWidgets.QTableWidgetItem(words)
            head.setTextAlignment(self._side(number))
            self.setHorizontalHeaderItem(c, head)
        self.setItemDelegate(_Roomy(self))
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        mode = QtWidgets.QAbstractItemView.SelectionMode
        self.setSelectionMode(mode.SingleSelection if choose else mode.NoSelection)
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)

    @staticmethod
    def _side(number: bool):
        side = QtCore.Qt.AlignmentFlag.AlignRight if number else QtCore.Qt.AlignmentFlag.AlignLeft
        return side | QtCore.Qt.AlignmentFlag.AlignVCenter

    def col(self, key: str) -> int:
        return self.keys.index(key)

    def text(self, row: int, key: str) -> str:
        return self.rows[row]["status"] if key == "status" else self.item(row, self.col(key)).text()

    def set_recordings(self, rows: list[dict]) -> None:
        """Newest first. Each: base, stack_id (None: nothing to copy) and what the columns show: started, saved, duration_s, mouse,
        channels, frames and frames_planned, status; problems are the tooltip of the row."""
        self.rows = rows
        self.setRowCount(len(rows))
        for i, r in enumerate(rows):
            tip = "\n".join(r.get("problems") or ())
            for c, k in enumerate(self.keys):
                if k == "status":
                    dot = StatusDot(STATUS.get(r["status"], "idle"), r["status"])
                    dot.setContentsMargins(SIZE["gap"], 0, 0, 0)
                    dot.setToolTip(tip)
                    self.setCellWidget(i, c, dot)
                    continue
                item = QtWidgets.QTableWidgetItem(self._words(r, k))
                item.setTextAlignment(self._side(COLUMNS[k][1]))
                item.setToolTip(tip)
                self.setItem(i, c, item)
            theme.copy_in_cell(self, i, 0, r["stack_id"], _Roomy.SPACE)

    @staticmethod
    def _words(r: dict, key: str) -> str:
        if key == "name":
            return r["base"]
        if key in ("started", "saved"):
            return time_words(r.get(key))
        if key == "duration":
            return length_words(r.get("duration_s"))
        if key == "channels":
            return ", ".join(r.get("channels") or ())
        if key == "frames":
            return f"{int(r.get('frames') or 0):,} / {int(r.get('frames_planned') or 0):,}"
        return r.get(key) or ""


class RecordingsPanel(theme.Panel):
    """Panel with the list, and above it which recordings are in it.
    kind: the name under which user profiles keep the place of its own window; it must not change."""

    def __init__(self, columns, which: str, kind: str, choose: bool = False):
        super().__init__("Recordings")
        self.part_kind = kind
        self.table = RecordingList(columns, choose)
        self.body.addWidget(theme.label(which))
        self.body.addWidget(self.table, 1)
