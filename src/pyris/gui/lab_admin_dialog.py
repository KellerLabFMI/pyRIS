"""The window for the admins of a lab-config (engine/lab_admin.py): sign what has changed, add and remove admins, and have this computer use only what is signed."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import helpers, lab_admin, lab_shared, lab_signing, lab_trust
from . import theme

ONE_ADMIN = "There is only one admin. If that key or its password is lost, every computer has to be set up again, so add a second one."
LIMIT = ("This protects lab-config. Whoever can change the files of pyRIS itself, or is an administrator of this computer, can still get around it.")


ENFORCE = ("What no user may change goes under enforce in lab.yaml, or in the file of a setup. Good for: the first stack ID, the save folder, limits of lasers, mirrors, piezo "
           "and stage. Not for: calibrations.")


def _password(tip: str) -> QtWidgets.QLineEdit:
    edit = QtWidgets.QLineEdit()
    edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
    edit.setToolTip(tip)
    return edit


def _button(words: str, tip: str, do, kind: str = "") -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton(words)
    b.setToolTip(tip)
    b.setAutoDefault(False)
    if kind:
        set_kind(b, kind)
    b.clicked.connect(do)
    return b


def _line(tip: str, copy_tip: str):
    """A text to be copied: (its field, its row)."""
    edit = QtWidgets.QLineEdit()
    edit.setReadOnly(True)
    edit.setToolTip(tip)
    button = theme.icon_button("copy", copy_tip, lambda: QtWidgets.QApplication.clipboard().setText(edit.text()))
    row = QtWidgets.QWidget()
    lay = theme.side_by_side((edit, 1), (button, 0))
    lay.setContentsMargins(0, 0, 0, 0)
    row.setLayout(lay)
    return edit, row


class LabAdminDialog(QtWidgets.QDialog):
    def __init__(self, parent, folder: Path):
        super().__init__(parent)
        self.folder = folder
        self.seen: lab_admin.Look | None = None
        self.admins: tuple = ()  # as they will be after signing
        self._ask, self._then, self._new = None, None, None
        self.setWindowTitle("Admins of lab-config")
        self.setMinimumSize(760, 560)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("Optional. Everybody can read lab-config, and computers that check signatures use only what an admin has signed.", wrap=True))
        self.state = theme.Status()
        lay.addWidget(self.state)
        self.tabs, self.stack = theme.Tabs("Sign", "Admins", "This computer"), QtWidgets.QStackedWidget()
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)
        lay.addWidget(self.tabs)
        for build in (self._build_sign, self._build_admins, self._build_computer):
            page = QtWidgets.QWidget()
            inside = QtWidgets.QVBoxLayout(page)
            inside.setContentsMargins(0, 0, 0, 0)
            inside.setSpacing(SIZE["gap"])
            build(inside)
            self.stack.addWidget(page)
        lay.addWidget(self.stack, 1)
        self.msg = theme.Status()
        lay.addWidget(self.msg)
        row = QtWidgets.QHBoxLayout()
        self.again_btn = _button("Look again", "Reads lab-config anew, after a change", self.look)
        row.addWidget(self.again_btn)
        row.addStretch(1)
        row.addWidget(_button("Close", "Back to the choice of lab-config", self.reject, "quiet"))
        lay.addLayout(row)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._answer)
        self.look()

    # ------------------------------------------------------------------ the three views
    def _build_sign(self, lay) -> None:
        self.names = QtWidgets.QListWidget()
        self.names.setAccessibleName("Files that have changed")
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setAccessibleName("What has changed in the file")
        self.names.currentItemChanged.connect(lambda item, _: self.text.setPlainText(self.seen.changes.get(item.text(), "") if item and self.seen else ""))
        lay.addWidget(theme.label("Changed since the last signature. Look at every file: with your signature it counts on all computers.", wrap=True))
        hint = theme.info_sign(f"{ENFORCE}\nMore in docs/setups-and-devices.md, What to enforce")
        lay.addLayout(theme.side_by_side((theme.label("Users can change most values of lab-config in Settings. Lock the important ones with enforce."), 1), (hint, 0)))
        both = QtWidgets.QHBoxLayout()
        both.addWidget(self.names, 1)
        both.addWidget(self.text, 2)
        lay.addLayout(both, 1)
        self.password = _password("The password of your key. pyRIS does not keep it")
        self.password.textChanged.connect(self._buttons)
        self.password.returnPressed.connect(lambda: self.sign_btn.isEnabled() and self._sign())
        self.sign_btn = _button("Sign", "Signs lab-config as it is shown here, with the list of admins", self._sign, "primary")
        lay.addLayout(theme.side_by_side((theme.form_field("Password of your key", self.password), 1), (self.sign_btn, 0)))

    def _build_admins(self, lay) -> None:
        self.key_state = theme.Status()
        lay.addWidget(self.key_state)
        self.make = QtWidgets.QWidget()
        form = QtWidgets.QVBoxLayout(self.make)
        form.setContentsMargins(0, 0, 0, 0)
        self.name = QtWidgets.QLineEdit()
        self.name.setToolTip("Under this name the others see who signed")
        self.first = _password("At least 10 letters. If it is forgotten nobody can get it back, and another admin has to add you with a new key")
        self.second = _password("The same once more")
        self.make_btn = _button("Make my key", "Makes a key for you on this computer, encrypted with this password", self._make)
        form.addLayout(theme.side_by_side((theme.form_field("Your name", self.name), 1), (theme.form_field("Password", self.first), 1),
                                          (theme.form_field("Password again", self.second), 1), (self.make_btn, 0)))
        lay.addWidget(self.make)
        self.my_line, line = _line("Not secret. An admin adds you with this line", "Copy the line")
        self.mine = theme.form_field("Your line, for an admin who adds you", line)
        lay.addWidget(self.mine)
        lay.addWidget(theme.label("Admins"))
        self.list = QtWidgets.QListWidget()
        self.list.setAccessibleName("Admins")
        self.list.currentItemChanged.connect(self._buttons)
        lay.addWidget(self.list, 1)
        self.other = QtWidgets.QLineEdit()
        self.other.setPlaceholderText("ssh-ed25519 … Name")
        self.other.setToolTip("The line that the new admin sees here on their own computer. Get it from them in person or in a way you trust")
        self.other.textChanged.connect(self._buttons)
        self.add_btn = _button("Add", "Puts this person on the list. It counts once you have signed", self._add)
        self.remove_btn = _button("Remove", "Takes the chosen admin off the list. It counts once you have signed", self._remove)
        lay.addLayout(theme.side_by_side((theme.form_field("Line of a new admin", self.other), 1), (self.add_btn, 0), (self.remove_btn, 0)))
        self.few = theme.Status()
        lay.addWidget(self.few)
        self.anew_btn = _button("Start a new list", "Only if nobody has a key of the present list any more. Each computer then has to be set up again", self._anew)
        lay.addWidget(self.anew_btn, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

    def _build_computer(self, lay) -> None:
        self.here = theme.Status()
        lay.addWidget(self.here)
        self.print = theme.label(wrap=True, whole=True)
        lay.addWidget(self.print)
        row = QtWidgets.QHBoxLayout()
        self.on_btn = _button("Use only what is signed", "Asks for the administrator password of this computer, because the list of admins is kept where only an administrator can change it",
                              self._switch_on)
        self.off_btn = _button("Switch off", "Then lab-config counts on this computer whoever changed it. Asks for the administrator password", self._switch_off)
        row.addWidget(self.on_btn)
        row.addWidget(self.off_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.command, line = _line("For an administrator of this computer. Then press Look again", "Copy the command")
        self.by_hand = theme.form_field("Or an administrator runs this line in a command prompt opened as administrator (on Linux in a terminal)", line)
        self.by_hand.hide()
        lay.addWidget(self.by_hand)
        self.server = theme.Status()
        lay.addWidget(theme.label("File server"))
        lay.addWidget(self.server)
        lay.addWidget(theme.label(LIMIT, wrap=True, whole=True))
        lay.addStretch(1)

    # ------------------------------------------------------------------ work in a thread: a server or a person takes time
    def _do(self, words: str, do, then) -> None:
        if self._ask is not None:
            return
        self.msg.set("busy", words)
        self._ask, self._then = lab_shared._Ask(do), then
        self.timer.start(50)
        self._buttons()

    def _answer(self) -> None:
        if self._ask is None or not self._ask.done.is_set():
            return
        self.timer.stop()
        ask, then, self._ask, self._then = self._ask, self._then, None, None
        self.msg.clear()
        try:
            then(ask.result(0))
        except lab_trust.Declined as error:
            self.msg.set("warning", f"{error} Nothing was changed.")
            self.by_hand.show()
        except (OSError, ValueError) as error:
            self.msg.set("error", str(error))
        self._buttons()

    def look(self) -> None:
        def read():
            return lab_admin.look(self.folder), lab_admin.rights_there(self.folder)
        self.seen = None
        self._do("Reading lab-config", read, self._show)

    # ------------------------------------------------------------------ what is shown
    def _show(self, answer) -> None:
        if self._new is not None:
            if lab_trust.installed(self._new.read_bytes()):  # an administrator has run the line
                self._use_now()
                self._switched(None)
        self.seen, server = answer
        self.admins = self.seen.admins
        before = self.seen.before
        if not self.seen.problem:
            self.state.set("ok", f"Signed by {before.by}, {before.when}.\n{self.folder}")
        elif before is None:
            self.state.set("idle", f"Not signed yet: as long as no computer checks it, that is all right.\n{self.folder}")
        else:
            self.state.set("warning", f"Not signed as it is. {self.seen.problem} The last signature is by {before.by}, {before.when}.\n{self.folder}")
        self.names.clear()
        self.names.addItems(list(self.seen.changes))
        self.names.setCurrentRow(0)
        self.server.set(*server)
        self._show_admins()
        self._show_here()

    def _me(self):
        try:
            return lab_signing.my_admin()
        except (OSError, ValueError) as error:
            self.msg.set("error", str(error))
            return None

    def _show_admins(self) -> None:
        me = self._me()
        among = me is not None and me.key in [a.key for a in self.admins]
        self.make.setVisible(me is None)
        self.mine.setVisible(me is not None and not among)
        if me is None:
            self.key_state.set("idle", "There is no key of an admin on this computer. Whoever wants to sign makes one.")
        else:
            self.my_line.setText(me.line)
            first = not self.admins
            self.key_state.set("ok" if among else "idle", f"Your key: {me.name}. " + (
                "Keep a copy of its file in a safe place. " if among else "Nobody has signed yet: with the first signature you are the admin. " if first else
                "You are not an admin yet: send your line to one of them. ") + str(lab_signing.key_file()))
        self.list.clear()
        for a in self.admins:
            self.list.addItem(a.name + (" (you)" if me and a.key == me.key else ""))
        was = self.seen.admins if self.seen else ()
        if self.admins != was:
            self.few.set("warning", "The list has changed. It counts once you have signed on the page Sign."
                         + (" Also take away the write rights of whoever you removed, and press Renew on each computer." if set(was) - set(self.admins) else ""))
        elif len(self.admins) == 1:
            self.few.set("warning", ONE_ADMIN)
        else:
            self.few.clear()
        self.anew_btn.setVisible(bool(was) and me is not None and not among)

    def _show_here(self) -> None:
        try:
            trust = lab_trust.read()
        except lab_trust.Damaged as error:
            self.on_btn.setText("Use only what is signed")
            self.off_btn.show()
            self.print.setText("")
            return self.here.set("error", f"The list of admins on this computer cannot be read, so nothing is checked: {error}")
        self.off_btn.setVisible(trust is not None)
        self.on_btn.setText("Renew" if trust else "Use only what is signed")
        if trust is None:
            self.here.set("idle", "Off: this computer uses lab-config whoever changed it.")
            return self.print.setText("")
        if trust.folder:
            self.here.set("ok", "On: this computer uses only what an admin has signed. If something else is there, it goes on with the last signed version.\n"
                                f"Only this folder counts: {trust.folder}")
        else:
            self.here.set("warning", "On, but the folder of lab-config is not fixed yet: press Renew.")
        self.print.setText(f"Admins: {', '.join(a.name for a in lab_signing.list_of(trust.admin_list))}. Fingerprint: {lab_signing.fingerprint(trust.admin_list)}. "
                           "Later changes of the list by an admin are followed. After one was removed, or to change the folder, press Renew.")

    def _buttons(self, *_) -> None:
        free, me = self._ask is None and self.seen is not None, self._me()
        may = me is not None and (not self.seen or not self.seen.admins or me.key in [a.key for a in self.seen.admins])
        news = self.seen is not None and (bool(self.seen.problem) or self.admins != self.seen.admins)
        self.sign_btn.setEnabled(free and may and news and bool(self.password.text()))
        self.sign_btn.setToolTip("Signs lab-config as it is shown here, with the list of admins" if may and news else "Everything is signed" if may else
                                 "Only an admin can sign: see the page Admins")
        self.make_btn.setEnabled(free)
        self.add_btn.setEnabled(free and may and bool(self.other.text().strip()) and bool(self.seen.admins))
        self.remove_btn.setEnabled(free and may and self.list.currentRow() >= 0 and len(self.admins) > 1)
        self.anew_btn.setEnabled(free)
        for b in (self.on_btn, self.off_btn, self.again_btn):
            b.setEnabled(self._ask is None)

    # ------------------------------------------------------------------ what is done
    def _make(self) -> None:
        name, password = self.name.text().strip(), self.first.text()
        if problem := lab_signing.wrong_name(name) or lab_signing.wrong_password(password) or ("" if password == self.second.text() else "The two passwords differ."):
            return self.msg.set("error", problem)

        def made(_):
            self.first.clear()
            self.second.clear()
            self._show_admins()
        self._do("Making the key", lambda: lab_signing.make_key(name, password), made)

    def _add(self) -> None:
        try:
            new = lab_signing.admin_of(self.other.text())
        except ValueError as error:
            return self.msg.set("error", str(error))
        if any(new.key == a.key or new.name.lower() == a.name.lower() for a in self.admins):
            return self.msg.set("error", f"{new.name} is on the list already, with this name or this key.")
        self.msg.clear()
        self.admins = (*self.admins, new)
        self.other.clear()
        self._show_admins()
        self._buttons()

    def _remove(self) -> None:
        gone, me = self.admins[self.list.currentRow()], self._me()
        if me and gone.key == me.key:
            return self.msg.set("error", "You cannot take yourself out: another admin has to do it.")
        self.msg.clear()
        self.admins = tuple(a for a in self.admins if a != gone)
        self._show_admins()
        self._buttons()

    def _sign(self, anew: bool = False) -> None:
        seen, password, admins = self.seen, self.password.text(), None if anew else self.admins or None
        self.password.clear()

        def sign():
            lab_admin.sign(seen, password, admins, anew)
            if lab_shared.checked():
                self._use_now()  # this computer takes it over at once
        self._do("Signing", sign, lambda _: self.look())

    def _anew(self) -> None:
        if not self.password.text():
            self.tabs.setCurrentIndex(0)
            return self.msg.set("warning", "Look at the files, enter the password of your key here, then press Start a new list again.")
        if self._sure("Start a new list of admins?", "You will be its only admin. Computers that check signatures go on with their last signed version until their "
                      "administrator presses Renew. If one of the present admins still has their key, let them add you instead.", "Start a new list"):
            self._sign(anew=True)

    def _sure(self, title: str, words: str, yes: str) -> bool:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, title, words, parent=self)
        ok = box.addButton(yes, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel))
        box.exec()
        return box.clickedButton() is ok

    def _switch_on(self) -> None:
        def found(seen):
            was = lab_shared.fixed()
            words = ((f"Folder until now: {was}\nNew folder: {seen.folder}\n" if was and was != str(seen.folder) else f"Folder: {seen.folder}\n") +
                     f"Admins: {', '.join(a.name for a in seen.admins)}\nFingerprint: {lab_signing.fingerprint(seen.before.admin_list)}\n\nCompare the fingerprint with that on "
                     "the computer of an admin, or on one that is set up already. From now on this computer uses lab-config only from this folder. "
                     "Then enter the administrator password of this computer.")
            if self._sure("Trust these admins?", words, "Trust them"):
                self._new = lab_trust.prepare(seen.before, seen.files, seen.folder)
                self._install(self._new)
        self._do("Reading lab-config", lambda: lab_admin.to_trust(self.folder), found)

    def _switch_off(self) -> None:
        if self._sure("Switch off?", "Then this computer uses lab-config whoever changed it.", "Switch off"):
            self._install(None)

    def _install(self, new: Path | None) -> None:
        self.command.setText(lab_trust.by_hand(new))

        def install():
            lab_trust.install(new)
            self._use_now()
        self._do("Waiting for the administrator password", install, self._switched)

    @staticmethod
    def _use_now() -> None:
        """Otherwise at the next start of pyRIS."""
        if not helpers.recording():
            lab_shared.start(lab_shared.PRESSED_S)

    def _switched(self, _) -> None:
        if self._new is not None:
            self._new.unlink(missing_ok=True)
            self._new = None
        self.by_hand.hide()
        self._show_here()

    def done(self, result: int) -> None:
        self.timer.stop()  # what a server or an administrator still does is not waited for
        if self._new is not None and self._ask is None:  # nobody will run the line any more
            self._new.unlink(missing_ok=True)
        super().done(result)
