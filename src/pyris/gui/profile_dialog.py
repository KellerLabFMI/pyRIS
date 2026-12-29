"""Who works, and on which setup: at every start, and from the profile button while the program runs.

First the user, then the setup with the profiles that this user has on it. The user brings the theme along; everything else is of
the user on that setup (engine/profiles.py)."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from .. import rigs as rigs_mod
from ..engine import optics as om
from ..engine import accounts, aliases, checksums, journal, lab_shared, machines, profiles, rights, updated, users
from labstyle import SIZE, icon, set_kind

from . import theme
from .pin_dialog import ask_pin, pin_field
from .report_window import RequestButton

NO_USER = "No user (settings of the setup)"
MACHINES = "Main has the microscope and starts the recordings. Aux is the computer beside it that records along"
SHOWN = 6  # differences listed before "and N more"
ROLE = QtCore.Qt.ItemDataRole.UserRole


def _buttons(d: QtWidgets.QDialog, words: str):
    row = QtWidgets.QHBoxLayout()
    row.addStretch(1)
    cancel, ok = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton(words)
    cancel.setToolTip("Goes back without a change")
    ok.setToolTip("Saves what is entered here")
    set_kind(cancel, "quiet")
    set_kind(ok, "primary")
    ok.setDefault(True)
    row.addWidget(cancel)
    row.addWidget(ok)
    cancel.clicked.connect(d.reject)
    ok.clicked.connect(d.accept)
    return row, ok


def _name_field(edit, problem, ok, wrong):
    """ok only with a usable name. wrong(name): why it cannot be used, or an empty text."""
    def check():
        name = edit.text().strip()
        error = wrong(name)
        ok.setEnabled(not error)
        problem.set("error", error) if error and name else problem.clear()
    edit.textChanged.connect(check)
    check()


def may_run(name: str, items) -> bool:
    """Whether what a profile from another computer would run here may be used. items: (what it is, value). For profiles.ask."""
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "Profile from another computer",
                                f"{profiles.title(name)} would run something that was not entered on this computer.", parent=QtWidgets.QApplication.activeWindow())
    box.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    short = [f"{what}: {value if len(value) <= 100 and len(value.splitlines()) == 1 else f'{len(value.splitlines())} lines, see Details'}" for what, value in items]
    more = [f"and {len(short) - SHOWN} more, see Details"] if len(short) > SHOWN else []
    box.setInformativeText("\n".join([*short[:SHOWN], *more, "", "Use it only if you know who made it. It is asked once on each computer, and again after a change."]))
    box.setDetailedText("\n\n".join(f"{what}:\n{value}" for what, value in items))
    use = box.addButton("Use it here", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
    leave = box.addButton("Do not open", QtWidgets.QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(leave)
    box.setEscapeButton(leave)
    box.exec()
    return box.clickedButton() is use


def ask_name(parent, title: str, cfg_path, user: str) -> str:
    """The full name of a new profile of this user, or an empty text when cancelled."""
    d = QtWidgets.QDialog(parent)
    d.setWindowTitle(title)
    lay = QtWidgets.QVBoxLayout(d)
    lay.setSpacing(SIZE["gap"])
    edit = QtWidgets.QLineEdit()
    edit.setPlaceholderText("what it is for, e.g. opto")
    edit.setToolTip("A profile keeps the settings of one user on one setup. Several help if you do different experiments")
    edit.setMinimumWidth(380)
    problem = theme.Status()
    lay.addWidget(theme.form_field(f"Another profile of {user} on this setup", edit))
    lay.addWidget(problem)
    row, ok = _buttons(d, "Save profile")
    lay.addLayout(row)
    _name_field(edit, problem, ok, lambda name: profiles.check_name(name) or (
        f"{user} already has a profile {name} here." if profiles.exists(f"{user}/{name}", cfg_path) else ""))
    return profiles.full_name(user, edit.text().strip()) if d.exec() == QtWidgets.QDialog.DialogCode.Accepted else ""


def ask_alias(parent, setup, machine) -> bool:
    """Another name for this machine of the setup. False when cancelled."""
    d = QtWidgets.QDialog(parent)
    d.setWindowTitle("Name of the machine")
    lay = QtWidgets.QVBoxLayout(d)
    lay.setSpacing(SIZE["gap"])
    edit = QtWidgets.QLineEdit(machine.alias)
    edit.setPlaceholderText(machine.role)
    edit.setToolTip("Stands in the start window in place of its usual name")
    edit.setMinimumWidth(380)
    problem = theme.Status()
    lay.addWidget(theme.form_field(f"{machine.role} of {setup.title} is called", edit))
    lay.addWidget(problem)
    lay.addWidget(theme.label(f"Leave it empty for {machine.role}. The name is kept on this computer and is for all its users.", wrap=True))
    row, ok = _buttons(d, "Save name")
    lay.addLayout(row)
    _name_field(edit, problem, ok, lambda name: aliases.wrong(setup, machine, name))
    if d.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return False
    aliases.give(setup, machine, edit.text().strip())
    return True


SUMS = {"blake3": "fastest, recommended", "sha256": "slower, but Windows can check it without pyRIS",
        "both": "slowest, two independent checks"}


class NewUser(QtWidgets.QDialog):
    """Name, theme and kind of checksum of a new user. The program shows the chosen theme at once, if preview is on."""

    def __init__(self, parent, cfg_path, preview: bool = True):
        super().__init__(parent)
        self.root, self.preview, self.before = users.folder(cfg_path), preview, theme.wearing()
        self.theme, self.own = theme.DEFAULT, {}  # own: the themes made here, as users.save takes them
        self.setWindowTitle("New user")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        self.edit, rule = QtWidgets.QLineEdit(), users.new_name()
        self.edit.setToolTip("The name under which your profiles are kept, on every setup")
        self.edit.setPlaceholderText(f"e.g. {rule.example or 'your name'}")
        self.edit.setMinimumWidth(460)
        problem = theme.Status()
        lay.addWidget(theme.form_field(rule.called, self.edit))
        lay.addWidget(problem)
        lay.addWidget(theme.label("Theme, the same on every setup. It can be changed later with the profile button.", wrap=True))
        self.choices, self.sums = {}, {}
        self.theme_group, sums = QtWidgets.QButtonGroup(self), QtWidgets.QButtonGroup(self)
        self.theme_rows = QtWidgets.QVBoxLayout()
        lay.addLayout(self.theme_rows)
        for name in theme.THEMES:
            self._offer(name)
        self.make_btn = QtWidgets.QPushButton("Make your own theme…")
        self.make_btn.setToolTip("Change the colours of the chosen theme and keep them under a name of your own")
        self.make_btn.clicked.connect(self._make_theme)
        lay.addLayout(theme.side_by_side((self.make_btn, 0), (QtWidgets.QWidget(), 1)))
        lay.addWidget(theme.label("Checksums show whether a recorded file is still what it was.", wrap=True))
        for kind, words in SUMS.items():
            b = self.sums[kind] = QtWidgets.QRadioButton(f"{checksums.CHOICES[kind]}: {words}")
            b.setToolTip("pyRIS writes this checksum for each of your recordings. It can be changed later")
            sums.addButton(b)
            lay.addWidget(b)
        self.sums[checksums.USUAL].setChecked(True)
        self.pin = pin_field("Others can still open your profiles and record with them, but not change them. It can be made or changed later")
        self.pin.setPlaceholderText("4 to 12 digits, or empty")
        if rights.pins():
            lay.addWidget(theme.form_field("PIN, if only you are to change your profiles", self.pin))
            pin_problem = theme.Status()
            lay.addWidget(pin_problem)
            self.pin.textChanged.connect(lambda pin: pin_problem.set("warning", rights.wrong(pin)) if pin and rights.wrong(pin) else pin_problem.clear())
        row, self.ok = _buttons(self, "Create user")
        lay.addLayout(row)
        _name_field(self.edit, problem, self.ok, lambda name: rule.wrong(name) or (
            f"There is already a user {name}." if users.exists(name, self.root) else ""))
        self.choices[self.theme].setChecked(True)
        self.edit.setFocus()

    def _among(self) -> dict:
        return {**theme.THEMES, **theme.own(self.own)}

    def _offer(self, name: str) -> None:
        among = self._among()
        b = QtWidgets.QRadioButton(f"{theme.title(name, among)}: {among[name]['about']}")
        b.setIcon(theme.theme_icon(name, among))
        b.setToolTip("Shows these colours at once, to try them")
        b.setIconSize(QtCore.QSize(64, 40))
        b.toggled.connect(lambda on: on and self._choose(name))
        self.choices[name] = b
        self.theme_group.addButton(b)
        self.theme_rows.addWidget(b)

    def _make_theme(self) -> None:
        from .own_theme import edit_theme
        made = edit_theme(self, self.own, begin=self.theme)
        if made:
            name, self.own = made
            self._offer(name)
            self.choices[name].setChecked(True)

    def _choose(self, name: str) -> None:
        self.theme = name
        if self.preview:
            theme.wear(QtWidgets.QApplication.instance(), name, self._among())

    def accept(self) -> None:
        if not self.pin.text() or not rights.wrong(self.pin.text()):  # else the reason stands below the field
            super().accept()

    def ask(self) -> str:
        """The name of the user, who exists then, or an empty text."""
        if self.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            kind = next(k for k, b in self.sums.items() if b.isChecked())
            users.save(self.edit.text().strip(), self.theme, self.root, kind, pin=self.pin.text() or None, themes=self.own)
            return self.edit.text().strip()
        if self.preview:
            theme.wear(QtWidgets.QApplication.instance(), *self.before)
        return ""


class ProfileDialog(QtWidgets.QDialog):
    """After accept(), chosen is the full name of the profile, or "" for the rig's own settings.
    At the start of the program also the setup (rigs: those to offer) and whether its devices are simulated:
    cfg_path and simulate have the choice. training: Train models was pressed instead, for the user in chosen and without a setup; viewing: Data viewer, the same way.
    While the program runs (current: the open profile) it begins with the second step."""

    def __init__(self, cfg_path=None, current: str | None = None, parent=None, rigs=(), simulate: bool = False,
                 on_rig=lambda rig: None):
        super().__init__(parent)
        self.cfg_path, self.on_rig = cfg_path, on_rig  # on_rig is told which setup is selected
        self.open_now = current  # the profile in use ("": none); None at the start of the program
        self.chosen = ""
        self.training = self.viewing = False
        self.starting = current is None
        self.rigs, self.simulate = {r.id: r for r in rigs}, simulate
        self.setWindowTitle("pyRIS: choose user and setup" if self.starting else "pyRIS: choose a profile")
        self.setMinimumSize(660, 520)
        gap = SIZE["gap"]
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(2 * gap, 2 * gap, 2 * gap, 2 * gap)
        self.steps = QtWidgets.QStackedWidget()
        lay.addWidget(self.steps)
        self.steps.addWidget(self._build_user_step())
        self.steps.addWidget(self._build_setup_step())
        self.user = profiles.last_user(cfg_path) if self.starting else profiles.split(current)[0]
        self._fill_users(self.user)
        if self.rigs:
            self._rig_chosen()
        else:
            self._fill(self._usual() if self.starting else current)
        self._go(0 if self.starting else 1)
        self._rounds = users.rounds()
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._look_at_nas)
        self._timer.start(500)

    # ------------------------------------------------------------------ first step: the user
    def _build_user_step(self):
        w, lay = self._page()
        self.request_btn = RequestButton()
        self.zip_btn = QtWidgets.QPushButton("Export or import")
        self.zip_btn.setToolTip("All data of a user as one zip file: to keep it, to share it, or to bring it to another computer")
        menu = QtWidgets.QMenu(self.zip_btn)
        menu.setToolTipsVisible(True)
        self.export_action = menu.addAction("Export the chosen user…", self._export)
        self.export_action.setToolTip("Writes the theme and all profiles of the chosen user into one zip file")
        menu.addAction("Import a user…", self._import).setToolTip("Reads such a zip file. Before anything is written, pyRIS shows what it would change")
        self.zip_btn.setMenu(menu)
        lay.addLayout(theme.side_by_side((QtWidgets.QLabel("Who are you?"), 1), (self.zip_btn, 0), (self.request_btn, 0)))  # the lower row is full
        lay.addWidget(theme.label("Your theme is the same on every setup. All other settings are yours on each setup.", wrap=True))
        self.user_list = QtWidgets.QListWidget()
        set_kind(self.user_list, "sidelist")
        self.user_list.setToolTip("Choose yourself, then press Next. If you are not in the list, press New user")
        self.user_list.currentItemChanged.connect(self._show_user)
        self.user_list.itemDoubleClicked.connect(lambda _: self._next())
        lay.addWidget(self.user_list, 1)
        self.user_info = theme.Status()
        lay.addWidget(self.user_info)
        self.nas = theme.Status()
        lay.addWidget(self.nas)
        self.lab = theme.Status()  # the lab's private settings
        self.lab_btn = QtWidgets.QPushButton("Choose lab-config")
        self.lab_btn.setToolTip("The folder with the private settings of your lab, for example on the file server. It can also be made there")
        self.lab_btn.clicked.connect(self._choose_lab_config)
        if self.starting:
            lay.addLayout(theme.side_by_side((self.lab, 1), (self.lab_btn, 0)))
            kind, words = updated.state()  # of pyRIS.bat
            if words:
                self.update_info = theme.Status()
                self.update_info.set(kind, words)
                lay.addWidget(self.update_info)
        row = QtWidgets.QHBoxLayout()
        self.new_user_btn = QtWidgets.QPushButton("New user")
        self.new_user_btn.setToolTip("Makes a user with a theme. Each user has profiles of their own")
        self.new_user_btn.clicked.connect(self._new_user)
        self.delete_user_btn = QtWidgets.QPushButton("Delete")
        self.delete_user_btn.setToolTip("Deletes the chosen user with all profiles. Recordings stay. pyRIS asks first")
        self.delete_user_btn.setIcon(icon("trash"))
        self.delete_user_btn.clicked.connect(self._delete_user)
        self.train_btn = QtWidgets.QPushButton("Train models")
        self.train_btn.setToolTip("Quests, and the training of the networks that learn from the answers. No setup is needed")
        self.train_btn.clicked.connect(self._train)
        self.view_btn = QtWidgets.QPushButton("Data viewer")
        self.view_btn.setIcon(theme.own_icon("film-strip"))
        self.view_btn.setToolTip("Look at the recordings in any folder. No setup is needed")
        self.view_btn.clicked.connect(self._view)
        self.clean_btn = QtWidgets.QPushButton("Clean up")
        self.clean_btn.setToolTip("How much is in the pyRIS folder, and delete what nobody needs. Recordings and profiles stay")
        self.clean_btn.clicked.connect(self._clean_up)
        self.next_btn = QtWidgets.QPushButton("Next")
        self.next_btn.setToolTip("Goes on with the chosen user to the setups")
        set_kind(self.next_btn, "primary")
        self.next_btn.clicked.connect(self._next)
        row.addWidget(self.new_user_btn)
        row.addWidget(self.delete_user_btn)
        row.addStretch(1)
        if self.starting:
            row.addWidget(self.clean_btn)
            row.addWidget(self.view_btn)
            row.addWidget(self.train_btn)
        row.addWidget(self._cancel_button())
        row.addWidget(self.next_btn)
        lay.addLayout(row)
        return w

    def _page(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        return w, lay

    def _cancel_button(self):
        b = QtWidgets.QPushButton("Quit" if self.starting else "Cancel")
        b.setToolTip("Closes pyRIS" if self.starting else "Closes this window. User and profile stay as they are")
        set_kind(b, "quiet")
        b.clicked.connect(self.reject)
        return b

    @property
    def root(self) -> Path:
        return users.folder(self.cfg_path)

    def _fill_users(self, select: str) -> None:
        self.user_list.clear()
        for name in ["", *users.names(self.root)]:
            self._add(self.user_list, name or NO_USER, name, name == select)
        if self.user_list.currentItem() is None:
            self.user_list.setCurrentRow(0)
        self._show_nas()

    @staticmethod
    def _add(where, words: str, value: str, select: bool) -> None:
        item = QtWidgets.QListWidgetItem(words)
        item.setData(ROLE, value)
        where.addItem(item)
        if select:
            where.setCurrentItem(item)

    @staticmethod
    def _value(where) -> str:
        item = where.currentItem()
        return item.data(ROLE) if item else ""

    def _show_user(self, *_):
        name = self._value(self.user_list)
        self.export_action.setEnabled(bool(name))
        self.delete_user_btn.setEnabled(bool(name) and name != profiles.split(self.open_now or "")[0])
        if not name:
            text = "Settings from the rig file and the last use without a user, in the default theme."
            if self.user_list.count() == 1:
                text += " There are no users yet: New user makes one."
            self.user_info.set("idle", text)
            return
        here = sorted({p.parent.name for p in users.files_of(self.root / name)} - {"viewer"}, key=str.lower)
        why = rights.why_not(name, self.root)
        self.delete_user_btn.setEnabled(self.delete_user_btn.isEnabled() and not rights.refused(name, self.root))
        self.user_info.set("idle", f"Theme {theme.title(*theme.of_user(name, self.root))}. "
                           + (f"Profiles on {', '.join(here)}." if here else "No profile on any setup yet.") + (f" {why}" if why else ""))

    def _show_nas(self) -> None:
        self.nas.setVisible(self.root == users.LOCAL)
        self.nas.set(*users.state())
        self.lab.set(*lab_shared.state())

    def _look_at_nas(self) -> None:
        """The NAS may answer only now and have newer files."""
        if self.starting and lab_shared.look():
            self._lab_is_new()
        if self._rounds != users.rounds():
            self._rounds = users.rounds()
            if self.steps.currentIndex() == 0:
                self._fill_users(self._value(self.user_list))

    def _new_user(self) -> None:
        d = NewUser(self, self.cfg_path, preview=self.starting)
        try:
            name = d.ask()
        except OSError as error:
            self.user_info.set("error", f"Could not make the user: {error}")
            return
        finally:
            d.deleteLater()
        if name:
            self._fill_users(name)
            self._next()

    def _export(self) -> None:
        from .zip_dialog import save_zip
        try:
            if done := save_zip(self, self._value(self.user_list), self.root):
                self.user_info.set("ok", done)
        except (OSError, ValueError) as error:
            self.user_info.set("error", f"Could not save it: {error}")

    def _import(self) -> None:
        from .zip_dialog import open_zip
        try:
            name = open_zip(self, self.root, rigs_mod.rigs(), profiles.split(self.open_now or "")[0])
        except (OSError, ValueError) as error:
            self.user_info.set("error", f"Could not read it: {error}")
            return
        if name:
            self._fill_users(name)

    def _next(self) -> None:
        if not ask_pin(self, self._value(self.user_list), self.root, may_go_on=True):
            return
        self.user = self._value(self.user_list)
        if self.starting:
            theme.wear(QtWidgets.QApplication.instance(), *theme.of_user(self.user, self.root))
        self._fill(self._usual())
        self._go(1)

    def _train(self) -> None:
        self.chosen, self.training = self._value(self.user_list), True
        self.accept()

    def _view(self) -> None:
        if not ask_pin(self, self._value(self.user_list), self.root, may_go_on=True):  # what is chosen there is kept for the user
            return
        self.chosen, self.viewing = self._value(self.user_list), True
        self.accept()

    def _back(self) -> None:
        self._fill_users(self.user)
        self._go(0)

    def _go(self, step: int) -> None:
        self.steps.setCurrentIndex(step)
        (self.open_btn if step else self.next_btn).setDefault(True)
        (self.list if step else self.user_list).setFocus()

    # ------------------------------------------------------------------ second step: the setup and the profile on it
    def _build_setup_step(self):
        w, lay = self._page()
        self.heading = QtWidgets.QLabel()
        lay.addWidget(self.heading)
        if self.rigs:
            self.room_box, self.setup_box, self.machine_box = (QtWidgets.QComboBox() for _ in range(3))
            self.room_box.setToolTip("The room in which the setup stands")
            self.setup_box.setToolTip("The microscope or other setup in this room that you want to use")
            self._fill_rooms(Path(self.cfg_path).parent.name if self.cfg_path else "")
            self.sim_box = QtWidgets.QCheckBox("Simulated devices (no hardware is used)")
            self.sim_box.setChecked(self.simulate)
            self.new_rig_btn = QtWidgets.QPushButton("New setup")
            self.new_rig_btn.setToolTip("Put a setup together from the devices that pyRIS supports")
            self.new_rig_btn.clicked.connect(lambda: self._rig_window())
            self.change_rig_btn = QtWidgets.QPushButton("Change setup")
            self.change_rig_btn.clicked.connect(lambda: self._rig_window(self.rig.path))
            self.name_btn = QtWidgets.QPushButton("Name machine")
            self.name_btn.setToolTip("Give this machine a name of your own, instead of Main or Aux")
            self.name_btn.clicked.connect(self._name_machine)
            lay.addLayout(theme.side_by_side((theme.form_field("Room", self.room_box), 1), (theme.form_field("Setup", self.setup_box), 2),
                                             (theme.form_field("This machine", self.machine_box), 1)))
            self.modules = theme.label("", wrap=True)
            lay.addWidget(self.modules)
            self.share_btn = QtWidgets.QPushButton("Share setups")
            self.share_btn.setToolTip("Setups as a zip file for a lab with the same hardware, without private details, setups from such a lab, or the chosen setup as one of your own")
            menu = QtWidgets.QMenu(self.share_btn)
            menu.addAction("Share setups with another lab…", self._share_setups)
            menu.addAction("Import setups from another lab…", self._import_setups)
            menu.addAction("Use this setup for your lab…", self._take_over)
            self.share_btn.setMenu(menu)
            lay.addLayout(theme.side_by_side((self.new_rig_btn, 0), (self.change_rig_btn, 0), (self.name_btn, 0), (self.share_btn, 0), (QtWidgets.QWidget(), 1)))
            lay.addWidget(self.sim_box)
            self.private = theme.Status()  # the private settings of the setup are missing
            lay.addWidget(self.private)
            self.room_box.currentIndexChanged.connect(self._room_chosen)
            self.setup_box.currentIndexChanged.connect(self._setup_chosen)
            self.machine_box.currentIndexChanged.connect(self._rig_chosen)
            self.sim_box.clicked.connect(self._rig_chosen)
        lay.addWidget(theme.label("A profile holds all settings on this setup: imaging, channels, folders, colours, devices and optics. "
                                  "Subject ID, notes and stimulation plan are not part of it.", wrap=True))
        self.list = QtWidgets.QListWidget()
        set_kind(self.list, "sidelist")
        self.list.setToolTip("Your profiles on this setup. Choose one and press Open. The first time there is only one, and Open makes it")
        self.list.currentItemChanged.connect(self._show)
        self.list.itemDoubleClicked.connect(lambda _: self._open())
        lay.addWidget(self.list, 1)
        self.info = theme.Status()
        lay.addWidget(self.info)
        self.guard = theme.Status()  # the profiles of this user may not be changed now
        lay.addWidget(self.guard)
        row = QtWidgets.QHBoxLayout()
        self.back_btn = QtWidgets.QPushButton("Back")
        self.back_btn.setToolTip("Choose another user")
        self.back_btn.clicked.connect(self._back)
        self.new_btn = QtWidgets.QPushButton("New profile")
        self.new_btn.setToolTip("Another profile of this user on this setup. It starts as a copy of the selected one.")
        self.new_btn.clicked.connect(self._new)
        self.delete_btn = QtWidgets.QPushButton("Delete")
        self.delete_btn.setToolTip("Deletes the chosen profile. Recordings stay. pyRIS asks first")
        self.delete_btn.setIcon(icon("trash"))
        self.delete_btn.clicked.connect(self._delete)
        self.open_btn = QtWidgets.QPushButton("Open")
        self.open_btn.setToolTip("Starts the chosen setup with the chosen profile")
        set_kind(self.open_btn, "primary")
        self.open_btn.clicked.connect(self._open)
        row.addWidget(self.back_btn)
        row.addWidget(self.new_btn)
        row.addWidget(self.delete_btn)
        row.addStretch(1)
        row.addWidget(self._cancel_button())
        row.addWidget(self.open_btn)
        lay.addLayout(row)
        return w

    # the rooms, the setups in the chosen room, the machines of the chosen setup
    @property
    def rig(self):
        """The Rig that the chosen machine opens; None if there are no setups to choose."""
        return self.rigs[self.machine_box.currentData()] if self.rigs else None

    def _fill_rooms(self, select: str) -> None:
        """select: the setup (its folder in rigs/) to begin with."""
        everything, self._rooms, placed = rigs_mod.setups(), {}, set()
        for s in everything.values():
            here = [(m.words, m.opens) for m in s.machines if m.opens in self.rigs]
            if here:
                self._rooms.setdefault(s.room, {})[s.id] = (s.title, here)
                placed.update(opens for _, opens in here)
        for r in self.rigs.values():  # programs of their own, and setups from before there were rooms
            if r.id not in placed and (r.made or not self._in_a_room(r, everything)):
                self._rooms.setdefault("", {})[r.id] = (r.title or r.id, [("Main", r.id)])
        order = list(machines.rooms())
        rooms = sorted(self._rooms, key=lambda room: (not room, order.index(room) if room in order else len(order), room))
        self._refill(self.room_box, [(machines.room_title(room) or "Other", room) for room in rooms])
        self.choose(select)

    def _in_a_room(self, rig, everything: dict) -> bool:
        """Is it a page of a machine that is offered here, as the electrophysiology of rig 4?"""
        inside = {name for r in self.rigs.values() if machines.find(everything, r.id) for name in r.linked}
        return rig.id in inside

    def _refill(self, box, entries) -> None:
        box.blockSignals(True)
        box.clear()
        for words, value in entries:
            box.addItem(words, value)
            if box is self.machine_box:
                box.setItemData(box.count() - 1, self._computer_of(value), QtCore.Qt.ItemDataRole.ToolTipRole)
        box.blockSignals(False)

    def _computer_of(self, opens: str) -> str:
        """What the name of a machine stands for: its role, and the Windows name of the computer."""
        found = machines.find(rigs_mod.setups(), opens)
        names = " or ".join(c.upper() for c in self.rigs[opens].computers)
        return f"{found[1].role if found else 'Main'}: " + (f"computer {names}" if names else "the name of its computer is not in the lab's private settings yet")

    def _name_machine(self) -> None:
        found = machines.find(rigs_mod.setups(), self.rig.id)
        try:
            if not ask_alias(self, *found):
                return
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Name of the machine", f"It could not be saved: {error}")
            return
        self._fill_rooms(self.rig.id)

    def choose(self, rig: str) -> None:
        """Select the machine that opens this one; one that is not offered: the first."""
        at = next(((room, s) for room, found in self._rooms.items() for s, (_, here) in found.items() if rig in [opens for _, opens in here]), None)
        for box, value in ((self.room_box, at and at[0]), (self.setup_box, at and at[1]), (self.machine_box, rig)):
            if box is self.setup_box:
                self._refill(box, [(title, s) for s, (title, _) in self._rooms[self.room_box.currentData()].items()])
            elif box is self.machine_box:
                self._refill(box, self._rooms[self.room_box.currentData()][self.setup_box.currentData()][1])
            box.blockSignals(True)
            box.setCurrentIndex(max(0, box.findData(value)) if at else 0)
            box.blockSignals(False)
        if self.steps.count() > 1:  # else the window is still being made
            self._rig_chosen()

    def _room_chosen(self, *_) -> None:
        self.choose(next(iter(self._rooms[self.room_box.currentData()].values()))[1][0][1])

    def _setup_chosen(self, *_) -> None:
        self.choose(self._rooms[self.room_box.currentData()][self.setup_box.currentData()][1][0][1])

    def _say_modules(self, rig) -> None:
        found = machines.find(rigs_mod.setups(), rig.id)
        words = ", ".join(machines.DEVICES[m][1] for m in found[1].modules) if found else ""
        self.modules.setText(f"{rig.id}: {words or rig.title}")

    def _rig_window(self, path=None):
        """Make a setup, or change one that was made here."""
        from .rig_dialog import RigDialog
        d = RigDialog(self, path)
        saved = d.exec() == QtWidgets.QDialog.DialogCode.Accepted
        name = d.name
        d.deleteLater()
        if not saved:
            return
        self.lab.set(*lab_shared.state())  # an admin may have to sign what was entered
        self.rigs[name] = rigs_mod.rigs()[name]
        self._fill_rooms(name)

    def _share_setups(self) -> None:
        from .share_dialog import share
        try:
            if file := share(self, self.rig.id):
                self.info.set("ok", f"Saved: {file}")
        except (OSError, ValueError) as error:
            self.info.set("error", f"Could not share it: {error}")

    def _import_setups(self) -> None:
        from .share_dialog import bring
        self._bring_setups(lambda: bring(self))

    def _take_over(self) -> None:
        from .share_dialog import take_over
        self._bring_setups(lambda: take_over(self, self.rig.id))

    def _bring_setups(self, ask) -> None:
        try:
            names = ask()
        except (OSError, ValueError) as error:
            self.info.set("error", f"Could not read it: {error}")
            return
        if names:
            self.lab.set(*lab_shared.state())  # an admin may have to sign a new lab.yaml
            known = rigs_mod.rigs()
            self.rigs.update({name: known[name] for name in names})
            self._fill_rooms(names[0])

    def _choose_lab_config(self) -> None:
        from .lab_config_dialog import LabConfigDialog
        d = LabConfigDialog(self)
        changed = d.exec() == QtWidgets.QDialog.DialogCode.Accepted
        d.deleteLater()
        if changed:
            users.again(journal.write)
            self._lab_is_new()

    def _clean_up(self) -> None:
        from .clean_up import CleanUpDialog
        d = CleanUpDialog(self)
        d.exec()
        d.deleteLater()

    def _lab_is_new(self) -> None:
        """Other private settings: which setups may use their hardware, and where the users are."""
        try:
            known = rigs_mod.rigs()
        except ValueError as error:  # a damaged file is named
            return self.lab.set("error", str(error))
        self.rigs = {name: known.get(name, rig) for name, rig in self.rigs.items()}
        self._fill_users(self._value(self.user_list))
        if self.rigs:
            self._fill_rooms(self.rig.path.parent.name)

    def _rig_chosen(self, *_):
        rig = self.rig
        self.on_rig(rig)
        self._say_modules(rig)
        self.machine_box.setToolTip(f"{self._computer_of(rig.id)}\n{MACHINES}")
        self.name_btn.setEnabled(machines.find(rigs_mod.setups(), rig.id) is not None)
        self.change_rig_btn.setEnabled(not rig.units)
        self.change_rig_btn.setText("Change setup" if rig.made else "Add equipment")
        self.change_rig_btn.setToolTip("Devices, lines and ports of this setup, and new equipment" if rig.made else
                                       f"Several setups in one: change {rig.folder}/rig.yaml" if rig.units else
                                       f"Another device in this setup, such as a patch clamp or a second microscope. {rig.folder}/rig.yaml, written by hand, "
                                       "stays as it is")
        if not rig.ready:
            self.sim_box.setChecked(True)
        self.sim_box.setEnabled(rig.ready)
        self.sim_box.setToolTip("On: to try pyRIS out, no real device is touched and the images are made up. Off: the devices of the setup are used" if rig.ready else "The wiring of this setup is not entered and checked yet: "
                                                     + ("Change setup" if rig.made else f"{rig.folder}/TODO.md"))
        self.simulate = self.sim_box.isChecked()
        self.cfg_path = rig.path
        unused = "" if rig.missing else rigs_mod.not_used(rig)
        self.private.setVisible(bool(rig.missing or unused))
        if rig.missing:
            self.private.set("warning" if self.simulate else "error", rig.missing)
        elif unused:
            self.private.set("warning", unused)
        elif not self.simulate and (elsewhere := accounts.open_elsewhere(rig.id)):
            self.private.setVisible(True)
            self.private.set("warning", elsewhere)
        self._fill(self._usual())

    def _usual(self) -> str:
        return "" if self._units() else profiles.last_of(self.user, self.cfg_path)

    def _fill(self, select: str):
        self.heading.setText(f"{self.user or 'No user'}: which setup?" if self.rigs else f"{self.user or 'No user'}: which profile?")
        self.list.clear()
        have = [] if self._units() or not self.user else profiles.of_user(self.user, self.cfg_path)
        for name in have:
            self._add(self.list, profiles.split(name)[1], name, name == select)
        if not have:
            self._add(self.list, "Settings of the setup" if not self.user else "The profile of each setup" if self._units() else
                      "New on this setup", self.user, True)
        if self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self.list.setFocus()

    def _units(self) -> dict:
        """The units, if the chosen setup consists of several."""
        return self.rig.programs if self.rigs else {}

    def _is_new(self) -> bool:
        """The user has no profile on this setup yet."""
        return bool(self.user) and not self._units() and not profiles.of_user(self.user, self.cfg_path)

    def _show(self, *_):
        """What is known about the selected line; device settings that differ from the rig's are named."""
        name = self._value(self.list)
        new, why = self._is_new(), rights.why_not(self.user, self.root)
        self.guard.setVisible(bool(why))
        self.guard.set("idle", f"{why} You can open them and record. What you change is kept until pyRIS is closed.")
        self.delete_btn.setEnabled(bool(name) and not why and not new and not self._units() and name != self.open_now)
        self.open_btn.setEnabled(True)
        rig = self.rig
        self.new_btn.setEnabled(bool(name) and not why and not new and (rig is None or rig.available))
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
            whose = "your profile there; where you have none yet, one is made from the settings of the setup" if self.user \
                else "its own settings"
            rig = self.rig
            names = ", ".join(rigs_mod.program_words(n, rigs_mod.read(p).about) for n, p in rig.programs.items()) if rig.beside else f"Setups {', '.join(self._units())}"
            self.info.set("idle", f"{names} open in one window, each with {whose}. "
                                  "Profiles are changed on the page of each setup.")
            return
        if not name:
            self.info.set("idle", "Settings from the rig file and the last use without a user.")
            return
        if new and why:
            self.info.set("warning", f"{self.user} has no profile on this setup, and one cannot be made now. Press Back and choose your own user.")
            self.open_btn.setEnabled(False)
            return
        if new:
            self.info.set("idle", f"{self.user} has not used this setup yet. Open makes a profile that starts with the settings of the "
                                  "setup. Only the theme is brought along.")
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
        source = self._value(self.list)
        name = ask_name(self, "New profile", self.cfg_path, self.user)
        if not name:
            return
        try:
            cfg = profiles.load(source, self.cfg_path)
            profiles.save(name, cfg, om.load_optics(cfg) if "cameras" in cfg or "detectors" in cfg else None)
        except Exception as error:
            self.info.set("error", f"Could not make the profile: {error}")
            return
        self._fill(name)

    def _sure(self, what: str, detail: str) -> bool:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "Delete", f"Delete {what}?", parent=self)
        box.setInformativeText(detail + " Recordings are not touched. The files are moved to .deleted in the folder of the user.")
        go = box.addButton("Delete", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        set_kind(go, "danger")
        keep = box.addButton("Keep", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        return box.clickedButton() is go

    def _delete_user(self):
        name = self._value(self.user_list)
        if not ask_pin(self, name, self.root):
            return
        if not self._sure(f"the user {name}", "All profiles of this user go, on every setup."):
            return
        try:
            users.delete_user(name, self.root)
        except OSError as error:
            self.user_info.set("error", f"Could not delete it: {error}")
            return
        self._fill_users("")

    def _delete(self):
        name = self._value(self.list)
        if not self._sure(f"the profile {profiles.title(name)}", "Only this profile on this setup goes."):
            return
        try:
            profiles.delete(name, self.cfg_path)
        except OSError as error:
            self.info.set("error", f"Could not delete it: {error}")
            return
        self._fill("")

    def _open(self):
        if not self.open_btn.isEnabled():
            return
        name = self._value(self.list)
        if self._is_new():
            try:
                name = profiles.create(self.user, self.cfg_path)
            except Exception as error:
                self.info.set("error", f"Could not make the profile: {error}")
                return
        elif name and not self._units():
            try:
                profiles.load(name, self.cfg_path)
            except profiles.Unseen as error:
                self.info.set("warning", str(error))
                return
            except (OSError, ValueError) as error:
                self.info.set("error", str(error))
                return
        self.chosen = name
        self.accept()
