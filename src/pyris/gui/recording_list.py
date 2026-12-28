"""The list of recordings, the same in every window: Recordings page, data viewer and auxiliary recorder.

Newest first, the same columns in the same order, one format for times and lengths, the same status words. A window leaves out the
columns whose values it does not know. The line above the list says which recordings it shows.
"""

from __future__ import annotations

import datetime
import threading

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, StatusDot

from . import tables, theme

# key: (header, is it a number). The data viewer only knows when a file was written last, which is not when the recording started.
COLUMNS = {"name": ("Recording", False), "folder": ("Folder", False), "started": ("Started", True), "saved": ("Saved", True), "duration": ("Duration", True),
           "mouse": ("Subject ID", False), "channels": ("Channels", False), "frames": ("Frames", True), "status": ("Status", False)}
FOLDER_PX = 170  # at most, at first: the columns behind it shall be seen, too
STATUS = {"Saved": "ok", "No images": "idle", "Problem": "error", "Failed": "error", "Recording": "active"}


class Lister:
    """Looks for recordings in a thread of its own: folders on another computer that is slow to answer, or does not, hold no window."""

    def __init__(self, find):
        """find(...): gives the list. Nothing of Qt in it: the thread may be the last that lets go of what it holds."""
        self._find, self._thread, self._new = find, None, None

    def looking(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def look(self, *where) -> None:
        if not self.looking():
            self._thread = threading.Thread(target=self._run, args=where, name="list recordings", daemon=True)
            self._thread.start()

    def _run(self, *where) -> None:
        self._new = self._find(*where)

    def take(self) -> list[dict] | None:
        """Once for each time that they were listed."""
        new, self._new = self._new, None
        return new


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


class RecordingList(QtWidgets.QTableWidget):
    """columns: keys of COLUMNS, shown in the order there. choose: a click on a row selects it."""

    def __init__(self, columns, choose: bool = False):
        self.keys = [k for k in COLUMNS if k in columns]
        self.rows: list[dict] = []
        super().__init__()
        tables.set_up(self, [COLUMNS[k][0] for k in self.keys], [words for words, number in COLUMNS.values() if number], read_only=True)
        if not choose:
            self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)
        if "folder" in self.keys:
            self.horizontalHeader().setSectionResizeMode(self.col("folder"), QtWidgets.QHeaderView.ResizeMode.Interactive)
            self.setTextElideMode(QtCore.Qt.TextElideMode.ElideMiddle)

    def col(self, key: str) -> int:
        return self.keys.index(key)

    def text(self, row: int, key: str) -> str:
        return self.rows[row]["status"] if key == "status" else self.item(row, self.col(key)).text()

    def set_recordings(self, rows: list[dict]) -> None:
        """Newest first. Each: base, stack_id (None: nothing to copy) and what the columns show: started, saved, duration_s, mouse,
        channels, folder, frames and frames_planned, status; problems are the tooltip of the row."""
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
                item.setToolTip(tip or (item.text() if k == "folder" else ""))
                self.setItem(i, c, item)
            theme.copy_in_cell(self, i, 0, r["stack_id"], tables.SPACE)
        if "folder" in self.keys:
            c = self.col("folder")
            self.setColumnWidth(c, min(max(self.sizeHintForColumn(c), self.horizontalHeader().sectionSizeHint(c)), FOLDER_PX))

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
        self.which = theme.label(which)
        self.body.addWidget(self.which)
        self.body.addWidget(self.table, 1)
