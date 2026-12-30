"""What the windows of the programs have in common that wait for the start signal of a recording: auxiliary recorder, behaviour camera, electrophysiology.
Each is a window of its own, or a page of the window around it (host)."""

from __future__ import annotations

from PySide6 import QtWidgets

from ..engine.files import SPACE, FolderWatch
from . import lab_lock, theme
from .base_window import BaseWindow
from .detach import seen
from .ephys.starter import ask_to_end
from .recording_list import RecordingsPanel


class ListeningWindow(BaseWindow):
    at_the_end = "The rest of this recording will be missing."  # what Stop means for a recording that runs
    host_state = None  # in the top bar of the window that this one is a page of
    _auto = False  # listen as soon as the devices are connected
    _listed = 0  # recordings in the table

    @property
    def words(self) -> tuple[str, str]:
        """How the window around calls this one: in its top bar, before a problem."""
        raise NotImplementedError

    @property
    def first_page(self) -> QtWidgets.QWidget:
        """The one that shows the problems."""
        return self.record_page

    @property
    def connecting(self) -> bool:
        """It will listen in a moment. A recording that starts now would begin without it."""
        return self._auto or self.engine.starting

    def _show_state(self, kind: str, words: str) -> None:
        super()._show_state(kind, words)
        if self.host_state is not None:
            self.host_state.set_status(kind, f"{self.words[0]}: {words[0].lower()}{words[1:]}")

    def _problem(self, message):
        """Also where the user is, if that is another page of the window around this one."""
        super()._problem(message)
        if self.host is not None and not seen(self.first_page):
            self.host._problem(f"{self.words[1]}: {message}")

    # ------------------------------------------------------------------ save folder
    def _add_folder(self, layout, text: str, room_in=None) -> None:
        """room_in: the layout for how much room there is, if it is another one."""
        self.folder_edit = theme.PathEdit(text)
        self.folder_edit.editingFinished.connect(self._folder_changed)
        layout.addWidget(theme.form_field("Save folder", theme.folder_row(self.folder_edit, self._choose_folder)))
        lab_lock.folder(self.cfg, self.folder_edit)
        self.folder_watch, self.folder_free = FolderWatch(), theme.Status(short=True)
        (layout if room_in is None else room_in).addWidget(self.folder_free)

    def _folder_changed(self):
        folder = self.folder_edit.text().strip()
        if folder == self.cfg["save_folder"] or self.folder_edit.isReadOnly():
            return
        self.cfg["save_folder"] = folder
        self._disk_t = 0.0
        if self.engine.listening:
            self._flash("The new save folder counts from the next Listen on.")

    def _choose_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Save folder", str(self.engine.folder()))
        if path:
            self.folder_edit.setText(path)
            self._folder_changed()

    def _show_room(self, entered: bool) -> None:
        """entered: there is a save folder."""
        folder = self.engine.folder()
        free = SPACE.of(folder)[1]
        self.f_disk.setText("–" if free is None else f"{free / 1e9:,.0f} GB")
        if entered:
            self.folder_free.set(*self.folder_watch.state(folder, float(self.cfg["min_free_disk_gb"])))
        else:
            self.folder_free.set("error", "Enter a save folder.")

    # ------------------------------------------------------------------ recordings
    def _recordings_panel(self) -> RecordingsPanel:
        g = RecordingsPanel(("name", "started", "duration", "status"), "Made since the program started, newest first", kind="Recordings since the start")
        self.table = g.table
        return g

    def _show_list(self):
        done = self.engine.recordings
        if len(done) != self._listed:
            self._listed = len(done)
            self.table.set_recordings([{**r, "duration_s": r["seconds"]} for r in reversed(done)])

    def _stop(self):
        self._auto = False
        if self.engine.state == "recording" and not ask_to_end(self, "A recording is running.", self.at_the_end):
            return
        try:
            self.engine.stop()
        except Exception as error:
            self._problem(error)
