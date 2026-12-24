"""What the windows of the programs have in common that follow the shutter signal of another one (auxrec/, eyetracker/).

They listen as soon as the devices are there. A recording starts and ends with the signal, never with a button.
"""

from __future__ import annotations

import shutil
import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from . import theme
from .base_window import BaseWindow


class FollowerWindow(BaseWindow):
    """A subclass builds its pages, self.log_view, and with _build_list and _folder_field the parts of this class. It gives
    _draw(busy) and _saved_now(), and adds what else is shown now and then to _show_slow()."""

    DRAWN_S = 0.1
    FOOTER: tuple = ()  # (words, name of the label that shows the value); one has to be f_disk
    NOT_CONNECTED = "Not connected"

    def __init__(self, engine):
        self._auto = True  # listen as soon as the devices are connected
        self._drawn = 0.0
        self._listed = 0
        super().__init__(engine)

    # ------------------------------------------------------------------ parts of the window
    def _build_toolbar(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.listen_btn = QtWidgets.QPushButton("Listen")
        set_kind(self.listen_btn, "primary")
        self.listen_btn.setIcon(icon("play", "on_accent"))
        self.listen_btn.setToolTip("Watch the shutter signal and record whenever it is high")
        self.listen_btn.clicked.connect(self._listen)
        self.stop_btn = QtWidgets.QPushButton("Stop listening")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.clicked.connect(self._stop)
        lay.addWidget(self.listen_btn)
        lay.addWidget(self.stop_btn)
        self.state_label = theme.label("")
        lay.addWidget(self.state_label, 1)
        return w

    def _build_list(self):
        g = theme.Panel("Recordings since the start")
        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Time", "File", "Length (s)", "Status"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c, width in ((0, 72), (2, 78), (3, 82)):
            self.table.setColumnWidth(c, width)
        g.body.addWidget(self.table)
        self.left.addWidget(g, 1)

    def _build_footer(self):
        f = QtWidgets.QFrame()
        set_kind(f, "bar")
        lay = QtWidgets.QHBoxLayout(f)
        lay.setSpacing(2 * SIZE["gap"])
        for words, name in self.FOOTER:
            value = theme.label("–", "numbers")
            setattr(self, name, value)
            lay.addWidget(theme.label(words))
            lay.addWidget(value)
        lay.addStretch(1)
        return f

    def _folder_field(self):
        self.folder_edit = theme.PathEdit(str(self.cfg["save_folder"]))
        self.folder_edit.editingFinished.connect(self._folder_changed)
        self.browse = QtWidgets.QPushButton("Choose")
        self.browse.setIcon(icon("folder-open"))
        self.browse.clicked.connect(self._choose_folder)
        line = QtWidgets.QHBoxLayout()
        line.setSpacing(SIZE["gap"])
        line.addWidget(self.folder_edit, 1)
        line.addWidget(self.browse)
        return theme.form_field("Save folder", line)

    # ------------------------------------------------------------------ what the user does
    def _params(self):
        """Every input writes its setting at once."""

    def _folder_changed(self):
        self.cfg["save_folder"] = self.folder_edit.text().strip()
        self._disk_t = 0.0

    def _choose_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Save folder", str(self.engine.folder()))
        if path:
            self.folder_edit.setText(path)
            self._folder_changed()

    def _listen(self):
        if not self.engine.ready:
            self._auto = True
            self.engine.connect()
            return
        try:
            self.engine.listen()
        except Exception as error:
            self._problem(error)

    def _stop(self):
        self._auto = False
        if self.engine.state == "recording":
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Stop listening",
                                        "A recording is running. End it now?", parent=self)
            box.setInformativeText("What was recorded so far is kept. The rest of this recording will be missing.")
            end = box.addButton("End recording", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            set_kind(end, "danger")
            go_on = box.addButton("Go on recording", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(go_on)
            box.setEscapeButton(go_on)
            box.exec()
            if box.clickedButton() is not end:
                return
        self.engine.stop()

    # ------------------------------------------------------------------ display
    def _tick(self):
        e, now = self.engine, time.monotonic()
        state = e.state
        if self._auto and not e.starting:
            self._auto = False
            if e.ready:
                self._listen()
        busy = state in ("live", "recording")
        self.listen_btn.setEnabled(state == "idle")
        self.listen_btn.setText("Listen" if e.ready or e.starting else "Connect")
        self.stop_btn.setEnabled(busy)
        for w in (self.folder_edit, self.browse):
            w.setEnabled(state != "recording")
        if self._new_log_entries():
            self.log_view.setPlainText("\n".join(f"{t}  {text}" for t, _, text in e.log))
            self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())
        self._show_list()
        words = {"starting": ("idle", "Connecting"), "live": ("idle", "Listening, not saving"),
                 "recording": ("active", "Recording")}
        self._show_state(*words.get(state, ("idle", "Not listening") if e.ready else ("error", self.NOT_CONNECTED)))
        last = e.recordings[-1] if e.recordings else None
        name, saved, seconds = self._saved_now() if state == "recording" else ("", "", 0)
        self.counter.setText(f"{name}   {saved}" if name else f"Last: {last['base']}, {last['seconds']:.1f} s" if last else "")
        self._show_clock(seconds)
        if now - self._drawn > self.DRAWN_S:
            self._drawn = now
            self._draw(busy)
        if now - self._disk_t > 2:
            self._disk_t = now
            self._show_slow()

    def _draw(self, busy: bool) -> None:
        """The newest data. busy: the program listens."""

    def _saved_now(self) -> tuple[str, str, float]:
        """(name, how much is saved in words, seconds) of the running recording."""
        raise NotImplementedError

    def _show_list(self):
        for r in self.engine.recordings[self._listed:]:
            self._listed += 1
            self.table.insertRow(0)
            status = theme.StatusDot(*(("error", "Problem") if r["problems"] else ("ok", "Saved")))
            for c, text in enumerate((r["started"], r["base"], f"{r['seconds']:.1f}")):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip("\n".join([text, *r["problems"]]))
                if c == 2:
                    item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(0, c, item)
            self.table.setCellWidget(0, 3, status)

    def _show_slow(self):
        folder = self.engine.folder()
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        try:
            self.f_disk.setText(f"{shutil.disk_usage(folder).free / 1e9:,.0f} GB")
        except OSError:
            self.f_disk.setText("–")
        self._show_profile()
