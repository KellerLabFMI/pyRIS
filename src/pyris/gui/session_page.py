"""Recordings page: the recordings made today and, if it is switched on in Settings, Display, a form with the experimenter and the
experiment, saved with every recording. The mouse is chosen on the Acquire page; it is never kept for the next start."""

from __future__ import annotations

import re

from PySide6 import QtCore, QtWidgets

from ..engine.files import recordings_today, stack_id_of
from labstyle import StatusDot, icon

from . import theme

STATUS = {"Done": "ok", "Incomplete": "error", "Failed": "error", "Recording": "active"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-\.]*$")
DETAILS = ("experimenter", "project", "experiment", "state", "notes")


def details_on(cfg: dict) -> bool:
    return bool(cfg["display"].get("session_details", False))


class MouseField(QtWidgets.QWidget):
    """The mouse of the next recordings: engine.session["mouse_id"]. Empty at every start, so that no recording gets the last animal."""

    changed = QtCore.Signal()

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.id = QtWidgets.QLineEdit()
        self.id.setPlaceholderText("e.g. AB_261224_001")
        self.id.setAccessibleName("Mouse ID")
        self.id.setToolTip("Saved with every recording that is started from now on. Empty at every start of the program.")
        self.error = QtWidgets.QLabel("Letters, digits, - _ . only")
        self.error.hide()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(theme.form_field("Mouse ID", self.id, self.error))
        self.id.textChanged.connect(self._typed)

    def _typed(self, text):
        text = text.strip()
        wrong = bool(text) and not ID_RE.match(text)
        self.error.setVisible(wrong)
        theme.set_error(self.id, wrong)
        self.engine.session["mouse_id"] = "" if wrong else text
        self.changed.emit()


class SessionPage(QtWidgets.QWidget):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.cfg = engine.cfg
        info = self.cfg.setdefault("session_info", {})
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # ---- new session form
        p = self.form = theme.Panel("Session")
        p.setFixedWidth(520)
        v = theme.body_layout(p)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self.experimenter = QtWidgets.QComboBox()
        self.experimenter.setEditable(True)
        self.experimenter.lineEdit().setPlaceholderText("Select or type…")
        for name in info.get("experimenters", []) or []:
            self.experimenter.addItem(name)
        self.project = QtWidgets.QLineEdit()
        self.project.setPlaceholderText("e.g. p-000 Example")
        self.experiment = QtWidgets.QComboBox()
        self.experiment.setEditable(True)
        for name in ("Spontaneous activity", "Opto mapping", "Sensory stimulation", "Behaviour"):
            self.experiment.addItem(name)
        grid.addWidget(theme.form_field("Experimenter", self.experimenter), 0, 0, 1, 2)
        grid.addWidget(theme.form_field("Project", self.project), 1, 0)
        grid.addWidget(theme.form_field("Experiment", self.experiment), 1, 1)
        state_row = QtWidgets.QHBoxLayout()
        self.awake = QtWidgets.QRadioButton("Awake")
        self.anesth = QtWidgets.QRadioButton("Anesthetized")
        state_row.addWidget(self.awake)
        state_row.addWidget(self.anesth)
        state_row.addStretch(1)
        grid.addWidget(theme.form_field("State", state_row), 2, 0, 1, 2)
        self.notes = QtWidgets.QTextEdit()
        self.notes.setAcceptRichText(False)
        self.notes.setFixedHeight(90)
        grid.addWidget(theme.form_field("Notes", self.notes), 3, 0, 1, 2)
        v.addLayout(grid)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.reset_btn = QtWidgets.QPushButton("Reset")
        self.reset_btn.setProperty("kind", "quiet")
        self.reset_btn.setToolTip("Clear the form")
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_btn.setProperty("kind", "quiet")
        self.cancel_btn.setToolTip("Back to the saved session")
        self.save_btn = QtWidgets.QPushButton("Save session")
        for b in (self.reset_btn, self.cancel_btn, self.save_btn):
            row.addWidget(b)
        v.addLayout(row)
        self.current = theme.Status()
        v.addWidget(self.current)
        v.addStretch(1)
        lay.addWidget(p, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        p.setMaximumHeight(560)

        # ---- recordings today
        p2 = theme.Panel("Recordings today")
        v2 = theme.body_layout(p2)
        self.table = QtWidgets.QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["#", "Recording", "Mouse", "Channels", "Started", "Duration",
                                              "Frames", "Status"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c, w in ((0, 44), (2, 110), (3, 150), (4, 90), (5, 90), (6, 120), (7, 130)):
            self.table.setColumnWidth(c, w)
        v2.addWidget(self.table)
        lay.addWidget(p2, 1)

        self.save_btn.setIcon(icon("floppy-disk"))
        self.save_btn.clicked.connect(self.save)
        self.cancel_btn.clicked.connect(self.load)
        self.reset_btn.clicked.connect(self.reset)
        self.project.textChanged.connect(self._dirty)
        for w in (self.experimenter, self.experiment):
            w.currentTextChanged.connect(self._dirty)
        self.notes.textChanged.connect(self._dirty)
        self.awake.toggled.connect(self._dirty)
        self._today: list[dict] = []  # from the files
        self._extra = []  # failed starts, shown with the saved recordings
        self.load()
        self.refresh()

    # ------------------------------------------------------------------ form
    def _form(self) -> dict:
        return {"experimenter": self.experimenter.currentText().strip(),
                "project": self.project.text().strip(), "experiment": self.experiment.currentText().strip(),
                "state": "awake" if self.awake.isChecked() else "anesthetized",
                "notes": self.notes.toPlainText().strip()}

    def _saved(self) -> dict:
        info = self.cfg.get("session_info", {})
        return {k: info.get(k, "") for k in DETAILS}

    def use(self):
        """What is saved with the recordings from now on. With the form hidden: the user profile as experimenter, nothing else of the form."""
        details = self._saved() if details_on(self.cfg) else {"experimenter": self.cfg.get("_profile", "")}
        self.engine.session = {"mouse_id": self.engine.session.get("mouse_id", ""), **details}

    def load(self):
        info = self._saved()
        widgets = (self.project, self.experimenter, self.experiment, self.notes, self.awake)
        for w in widgets:
            w.blockSignals(True)
        self.project.setText(info["project"])
        self.experimenter.setCurrentText(info["experimenter"])
        self.experiment.setCurrentText(info["experiment"])
        self.notes.setPlainText(info["notes"])
        (self.anesth if info.get("state") == "anesthetized" else self.awake).setChecked(True)
        for w in widgets:
            w.blockSignals(False)
        self.show_details()

    def show_details(self):
        """The form is there or not (Settings, Display). What was entered stays in the settings."""
        self.form.setVisible(details_on(self.cfg))
        self.use()
        self._dirty()

    def reset(self):
        self.project.clear()
        self.experiment.setCurrentText("")
        self.notes.clear()
        self.awake.setChecked(True)

    def _dirty(self, *_):
        changed = self._form() != self._saved()
        self.save_btn.setEnabled(changed)
        self.cancel_btn.setEnabled(changed)
        self.reset_btn.setEnabled(any(self._form()[k] for k in ("project", "notes")))
        s = self.engine.session
        if not self.cfg["storage"].get("save_details"):
            self.current.set("warning", "Not saved with recordings: the file for it (_acq.json) is off. Switch it on in Settings, Storage.")
        elif s.get("mouse_id"):
            parts = [s["mouse_id"]] + [s[k] for k in ("experimenter", "project", "experiment") if s.get(k)] + [s.get("state") or "awake"]
            self.current.set("ok", "Recordings are saved with: " + " · ".join(parts)
                             + ("  (unsaved changes)" if changed else ""))
        else:
            self.current.set("warning", "No mouse ID on the Acquire page: recordings will have no animal ID.")

    def save(self):
        info = self._form()
        stored = self.cfg.setdefault("session_info", {})
        stored.update(info)
        names = list(stored.get("experimenters") or [])
        if info["experimenter"] and info["experimenter"] not in names:
            names.append(info["experimenter"])
            self.experimenter.addItem(info["experimenter"])
        stored["experimenters"] = names
        self.use()
        self._dirty()
        try:
            self.engine.save_settings()
        except Exception as error:
            self.current.set("warning", f"Used for the recordings from now on, but not kept for the next start: {error}")

    # ------------------------------------------------------------------ table
    def add_failed(self, error: str):
        import time
        self._extra.append({"base": "(not started)", "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "duration_s": 0, "channels": [], "frames": 0, "frames_planned": 0,
                            "mouse": self.engine.session.get("mouse_id", ""), "status": "Failed",
                            "problems": [error]})
        self.refresh()

    def refresh(self, running: dict | None = None):
        self._dirty()  # it may be another mouse
        if self.engine.state != "recording":  # while recording no folder is searched
            self._today = recordings_today(self.cfg)
        rows = {r["base"]: r for r in self._today}
        for r in self.engine.recordings:
            rows[r["base"]] = r
        items = sorted(rows.values(), key=lambda r: r.get("started", "")) + self._extra
        if running:
            items.append(running)
        self.table.setRowCount(len(items))
        for i, r in enumerate(items):
            dur = int(round(float(r.get("duration_s") or 0)))
            vals = [str(i + 1), r["base"], r.get("mouse", ""), ", ".join(r.get("channels", [])),
                    (r.get("started") or "")[-8:], f"{dur // 60:02d}:{dur % 60:02d}",
                    f"{int(r.get('frames', 0)):,} / {int(r.get('frames_planned', 0)):,}"]
            for c, val in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(val)
                if c in (0, 4, 5, 6):
                    it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                if r.get("problems"):
                    it.setToolTip("\n".join(r["problems"]))
                self.table.setItem(i, c, it)
            theme.copy_in_cell(self.table, i, 1, stack_id_of(r["base"]))
            lab = StatusDot(STATUS.get(r["status"], "idle"), r["status"])
            lab.setContentsMargins(8, 0, 0, 0)
            if r.get("problems"):
                lab.setToolTip("\n".join(r["problems"]))
            self.table.setCellWidget(i, 7, lab)
        self.table.scrollToBottom()
