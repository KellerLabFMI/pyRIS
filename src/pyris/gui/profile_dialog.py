"""Choose a user profile: at every start, and from the profile button while the program runs."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from ..engine import optics as om
from ..engine import profiles
from .. import rigs as rigs_mod
from ..engine.config import load_config
from labstyle import SIZE, icon, set_kind

from . import theme

NO_PROFILE = "No profile (settings of this rig)"
SHOWN = 6  # differences listed before "and N more"


def ask_name(parent, title: str, cfg_path, text: str = "") -> str:
    """A valid name that is not taken yet, or an empty text when cancelled."""
    d = QtWidgets.QDialog(parent)
    d.setWindowTitle(title)
    lay = QtWidgets.QVBoxLayout(d)
    lay.setSpacing(SIZE["gap"])
    edit = QtWidgets.QLineEdit(text)
    edit.setPlaceholderText("e.g. your name")
    edit.setMinimumWidth(380)
    problem = theme.Status()
    lay.addWidget(theme.form_field("Profile name", edit))
    lay.addWidget(problem)
    row = QtWidgets.QHBoxLayout()
    row.addStretch(1)
    cancel, ok = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Save profile")
    set_kind(cancel, "quiet")
    set_kind(ok, "primary")
    ok.setDefault(True)
    row.addWidget(cancel)
    row.addWidget(ok)
    lay.addLayout(row)

    def check():
        name = edit.text().strip()
        error = profiles.check_name(name)
        if not error and profiles.exists(name, cfg_path):
            error = f"There is already a profile {name}."
        ok.setEnabled(not error)
        problem.set("error", error) if error and name else problem.clear()

    edit.textChanged.connect(check)
    cancel.clicked.connect(d.reject)
    ok.clicked.connect(d.accept)
    check()
    return edit.text().strip() if d.exec() == QtWidgets.QDialog.DialogCode.Accepted else ""


class ProfileDialog(QtWidgets.QDialog):
    """List of profiles. After accept(), chosen is the name, or "" for the rig's own settings.
    At the start of the program also the setup (rigs: those to offer) and whether its devices are simulated:
    cfg_path and simulate have the choice."""

    def __init__(self, cfg_path=None, current: str | None = None, parent=None, rigs=(), simulate: bool = False):
        super().__init__(parent)
        self.cfg_path = cfg_path
        self.open_now = current  # the profile in use ("": none); None at the start of the program
        self.chosen = ""
        starting = current is None
        self.rigs, self.simulate = {r.id: r for r in rigs}, simulate
        self.setWindowTitle("pyRIS: choose a setup and a profile" if rigs else "pyRIS: choose a profile")
        self.setMinimumSize(620, 480)
        gap = SIZE["gap"]
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(2 * gap, 2 * gap, 2 * gap, 2 * gap)
        lay.setSpacing(gap)
        if self.rigs:
            self.rig_box = QtWidgets.QComboBox()
            for r in self.rigs.values():
                self.rig_box.addItem(f"{r.id}: {r.title}", r.id)
            now = self.rig_box.findData(Path(cfg_path).parent.name) if cfg_path else 0
            self.rig_box.setCurrentIndex(max(0, now))
            self.sim_box = QtWidgets.QCheckBox("Simulated devices (no hardware is used)")
            self.sim_box.setChecked(simulate)
            self.new_rig_btn = QtWidgets.QPushButton("New setup")
            self.new_rig_btn.setToolTip("Put a setup together from the devices that pyRIS supports")
            self.new_rig_btn.clicked.connect(lambda: self._rig_window())
            self.change_rig_btn = QtWidgets.QPushButton("Change setup")
            self.change_rig_btn.clicked.connect(lambda: self._rig_window(self.rigs[self.rig_box.currentData()].path))
            lay.addLayout(theme.side_by_side((theme.form_field("Setup", self.rig_box), 1), (self.new_rig_btn, 0), (self.change_rig_btn, 0)))
            lay.addWidget(self.sim_box)
            self.private = theme.Status()  # the private settings of the setup are missing
            lay.addWidget(self.private)
            self.rig_box.currentIndexChanged.connect(self._rig_chosen)
            self.sim_box.clicked.connect(self._rig_chosen)
        lay.addWidget(QtWidgets.QLabel("Which settings do you want to use?"))
        lay.addWidget(theme.label("A profile holds all settings: imaging, channels, folders, colours, devices, optics "
                                  "and experimenter. Mouse ID, notes and stimulation plan are not part of it.",
                                  wrap=True))
        self.list = QtWidgets.QListWidget()
        set_kind(self.list, "sidelist")
        self.list.currentItemChanged.connect(self._show)
        self.list.itemDoubleClicked.connect(lambda _: self._open())
        lay.addWidget(self.list, 1)
        self.info = theme.Status()
        lay.addWidget(self.info)
        row = QtWidgets.QHBoxLayout()
        self.new_btn = QtWidgets.QPushButton("New profile")
        self.new_btn.setToolTip("A new profile that starts as a copy of the selected settings")
        self.new_btn.clicked.connect(self._new)
        self.delete_btn = QtWidgets.QPushButton("Delete")
        self.delete_btn.setIcon(icon("trash"))
        self.delete_btn.clicked.connect(self._delete)
        self.cancel_btn = QtWidgets.QPushButton("Quit" if starting else "Cancel")
        set_kind(self.cancel_btn, "quiet")
        self.cancel_btn.clicked.connect(self.reject)
        self.open_btn = QtWidgets.QPushButton("Open")
        set_kind(self.open_btn, "primary")
        self.open_btn.setDefault(True)
        self.open_btn.clicked.connect(self._open)
        row.addWidget(self.new_btn)
        row.addWidget(self.delete_btn)
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.open_btn)
        lay.addLayout(row)
        if self.rigs:
            self._rig_chosen()
        else:
            self._fill(profiles.last_used(cfg_path) if starting else current)

    def _rig_window(self, path=None):
        """Make a setup, or change one that was made here."""
        from .rig_dialog import RigDialog
        d = RigDialog(self, path)
        saved = d.exec() == QtWidgets.QDialog.DialogCode.Accepted
        name = d.name
        d.deleteLater()
        if not saved:
            return
        rig = self.rigs[name] = rigs_mod.rigs()[name]
        self.rig_box.blockSignals(True)
        i = self.rig_box.findData(name)
        if i < 0:
            self.rig_box.addItem("", name)
            i = self.rig_box.count() - 1
        self.rig_box.setItemText(i, f"{rig.id}: {rig.title}")
        self.rig_box.setCurrentIndex(i)
        self.rig_box.blockSignals(False)
        self._rig_chosen()

    def _rig_chosen(self, *_):
        rig = self.rigs[self.rig_box.currentData()]
        self.change_rig_btn.setEnabled(rig.made)
        self.change_rig_btn.setToolTip("Devices, lines and ports of this setup" if rig.made else
                                       f"This setup was written by hand: change rigs/{rig.id}/rig.yaml")
        if not rig.ready:
            self.sim_box.setChecked(True)
        self.sim_box.setEnabled(rig.ready)
        self.sim_box.setToolTip("" if rig.ready else "The wiring of this setup is not entered and checked yet: "
                                                     + ("Change setup" if rig.made else f"rigs/{rig.id}/TODO.md"))
        self.simulate = self.sim_box.isChecked()
        self.cfg_path = rig.path
        self.private.setVisible(bool(rig.missing))
        if rig.missing:
            self.private.set("warning" if self.simulate else "error", rig.missing)
        self._fill(profiles.last_used(rig.path))

    def _fill(self, select: str):
        self.list.clear()
        for name in ["", *([] if self._units() else profiles.names(self.cfg_path))]:
            item = QtWidgets.QListWidgetItem(name or NO_PROFILE)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, name)
            self.list.addItem(item)
            if name == select:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self.list.setFocus()

    def _units(self) -> list:
        """Names of the units, if the chosen setup consists of several."""
        return list(self.rigs[self.rig_box.currentData()].units) if self.rigs else []

    def _name(self) -> str:
        item = self.list.currentItem()
        return item.data(QtCore.Qt.ItemDataRole.UserRole) if item else ""

    def _show(self, *_):
        """What is known about the selected line; device settings that differ from the rig's are named."""
        name = self._name()
        self.delete_btn.setEnabled(bool(name) and name != self.open_now)
        self.open_btn.setEnabled(True)
        rig = self.rigs[self.rig_box.currentData()] if self.rigs else None
        self.new_btn.setEnabled(rig is None or rig.available)
        if rig is not None and not rig.available:
            self.info.set("warning", rigs_mod.why_not(rig))
            self.open_btn.setEnabled(False)
            return
        if rig is not None and rig.missing and not self.simulate:
            self.info.clear()
            self.open_btn.setEnabled(False)
            return
        if self._units():
            self.new_btn.setEnabled(False)
            self.info.set("idle", f"Setups {', '.join(self._units())} open in one window, each with the profile it had "
                                  "last. Profiles are made and changed on the page of each setup.")
            return
        if not name:
            text = "Settings from the rig file and the last use without a profile."
            if self.list.count() == 1:
                text += " There are no profiles yet: New profile makes one from these."
            self.info.set("idle", text)
            return
        try:
            saved = profiles.read(name, self.cfg_path).get("saved")
            diff = profiles.device_differences(name, self.cfg_path)
        except Exception as error:  # damaged or edited by hand
            self.info.set("error", str(error))
            self.open_btn.setEnabled(False)
            return
        if not diff:
            self.info.set("ok", f"Saved {saved}. Device settings are the same as this rig's.")
            return
        lines = [f"{key}: {mine} (rig: {rig})" for key, rig, mine in diff[:SHOWN]]
        if len(diff) > SHOWN:
            lines.append(f"and {len(diff) - SHOWN} more")
        self.info.set("warning", f"Saved {saved}. Device settings that differ from this rig's:\n" + "\n".join(lines))

    def _new(self):
        source = self._name()
        name = ask_name(self, "New profile", self.cfg_path)
        if not name:
            return
        try:
            cfg = profiles.load(source, self.cfg_path) if source else load_config(self.cfg_path)
            profiles.save(name, cfg, om.load_optics(cfg) if "cameras" in cfg or "detectors" in cfg else None)
        except Exception as error:
            self.info.set("error", f"Could not make the profile: {error}")
            return
        self._fill(name)

    def _delete(self):
        name = self._name()
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "Delete profile",
                                    f"Delete the profile {name}?", parent=self)
        box.setInformativeText("Recordings are not touched. The file is moved to the folder profiles/deleted of this setup.")
        go = box.addButton("Delete profile", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        set_kind(go, "danger")
        keep = box.addButton("Keep", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        if box.clickedButton() is not go:
            return
        try:
            profiles.delete(name, self.cfg_path)
        except OSError as error:
            self.info.set("error", f"Could not delete it: {error}")
            return
        self._fill("")

    def _open(self):
        if self.open_btn.isEnabled():
            self.chosen = self._name()
            self.accept()
