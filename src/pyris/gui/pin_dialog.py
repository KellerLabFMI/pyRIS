"""The PIN of a user (engine/rights.py): asked for once, when the user is chosen, and made or changed with the profile button. And whose a copy is to be."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtWidgets

from ..engine import rights, users
from labstyle import SIZE, set_kind

from . import theme

FORGOTTEN = "Forgotten? Whoever looks after the setup can take it away: docs/window.md."


def pin_field(tip: str) -> QtWidgets.QLineEdit:
    edit = QtWidgets.QLineEdit()
    edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
    edit.setMaxLength(12)
    edit.setToolTip(tip)
    return edit


def _window(parent, title: str):
    d = QtWidgets.QDialog(parent)
    d.setWindowTitle(title)
    lay = QtWidgets.QVBoxLayout(d)
    lay.setSpacing(SIZE["gap"])
    d.setMinimumWidth(460)
    return d, lay


def _button(row, words: str, tip: str, do, kind: str = "") -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton(words)
    b.setToolTip(tip)
    if kind:
        set_kind(b, kind)
    b.clicked.connect(do)
    row.addWidget(b)
    return b


class AskPin(QtWidgets.QDialog):
    """entered: the right PIN was given. without: the user is opened all the same, and nothing can be saved."""

    def __init__(self, parent, user: str, root: Path, may_go_on: bool):
        super().__init__(parent)
        self.user, self.root, self.entered, self.without = user, root, False, False
        self.setWindowTitle(f"PIN of {user}")
        self.setMinimumWidth(460)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        self.edit = pin_field("Asked once. It holds until another user is opened or pyRIS is closed")
        lay.addWidget(theme.form_field(f"PIN of {user}", self.edit))
        self.problem = theme.Status()
        lay.addWidget(self.problem)
        lay.addWidget(theme.label(("Without it you can open these profiles and record, but not change them. " if may_go_on else "") + FORGOTTEN, wrap=True, whole=True))
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        _button(row, "Cancel", "Goes back without a change", self.reject, "quiet")
        if may_go_on:
            self.without_btn = _button(row, "Open without PIN", "Settings that you change are then kept only until pyRIS is closed", self._go_on)
        self.ok = _button(row, "OK", "Checks the PIN", self._check, "primary")
        self.ok.setDefault(True)
        lay.addLayout(row)
        self.edit.textChanged.connect(lambda _: self.problem.clear())

    def _check(self) -> None:
        self.entered = rights.enter(self.user, self.root, self.edit.text())
        if self.entered:
            return self.accept()
        self.edit.clear()
        self.problem.set("error", "This is not the PIN.")

    def _go_on(self) -> None:
        self.without = True
        self.accept()


def ask_pin(parent, user: str, root: Path, may_go_on: bool = False) -> bool:
    """True: go on. Asks nothing if there is no PIN, or if it was entered before."""
    if not rights.asks(user, root):
        return True
    d = AskPin(parent, user, root, may_go_on)
    d.exec()
    d.deleteLater()
    return d.entered or d.without


def make_pin(parent, user: str, root: Path) -> str:
    """A new PIN, another one, or none any more. What was done, in words, or an empty text. OSError if it cannot be saved."""
    if not ask_pin(parent, user, root):
        return ""
    had = bool(rights.pin_of(user, root))
    d, lay = _window(parent, f"PIN of {user}")
    lay.addWidget(theme.label("Others can still open your profiles and record with them, but not save over, rename or delete them. It prevents mistakes and is no "
                              "password: do not use a PIN that you have elsewhere.", wrap=True, whole=True))
    first, second = pin_field("4 to 12 digits"), pin_field("The same once more")
    problem = theme.Status()
    lay.addWidget(theme.form_field("New PIN, 4 to 12 digits", first))
    lay.addWidget(theme.form_field("The same again", second))
    lay.addWidget(problem)
    row = QtWidgets.QHBoxLayout()
    done = []

    def finish(pin: str) -> None:
        done.append(pin)
        d.accept()
    if had:
        _button(row, "No PIN any more", "Everybody can then change these profiles", lambda: finish(""))
    row.addStretch(1)
    _button(row, "Cancel", "Goes back without a change", d.reject, "quiet")
    ok = _button(row, "Save PIN", "Holds on every setup", lambda: finish(first.text()), "primary")
    ok.setDefault(True)
    lay.addLayout(row)

    def check() -> None:
        error = rights.wrong(first.text()) or ("The two are not the same." if first.text() != second.text() else "")
        ok.setEnabled(not error)
        problem.set("error", error) if error and second.text() else problem.clear()
    for edit in (first, second):
        edit.textChanged.connect(check)
    check()
    d.exec()
    d.deleteLater()
    if not done:
        return ""
    users.save(user, None, root, pin=done[0])
    return "The PIN is set." if done[0] else "There is no PIN any more."


def ask_whose(parent, root: Path, not_of: str, new_user) -> str:
    """Whose the copy of a profile is to be that may not be changed: a user, whose PIN was entered, or an empty text. new_user(): makes one."""
    others = [n for n in users.names(root) if n != not_of and not rights.refused(n, root)]
    if not others:
        return new_user()
    d, lay = _window(parent, "Save a copy")
    box = QtWidgets.QComboBox()
    box.addItems(others)
    box.setToolTip("The copy is a profile of this user")
    lay.addWidget(theme.form_field(f"The profiles of {not_of} stay as they are. Save the present settings for", box))
    row = QtWidgets.QHBoxLayout()
    made = []

    def new() -> None:
        if name := new_user():
            made.append(name)
            d.accept()
    _button(row, "New user", "Makes a user with a theme, who gets the copy", new)
    row.addStretch(1)
    _button(row, "Cancel", "Goes back without a change", d.reject, "quiet")
    _button(row, "Next", "Goes on to save the copy", d.accept, "primary").setDefault(True)
    lay.addLayout(row)
    accepted = d.exec() == QtWidgets.QDialog.DialogCode.Accepted
    d.deleteLater()
    if not accepted:
        return ""
    user = made[0] if made else box.currentText()
    return user if ask_pin(parent, user, root) else ""
