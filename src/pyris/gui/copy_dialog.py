"""Whose the copy of a profile is to be that this Windows account may not change (engine/rights.py)."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtWidgets

from ..engine import rights, users
from labstyle import SIZE, set_kind

from . import theme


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


def ask_whose(parent, root: Path, not_of: str, new_user) -> str:
    """Whose the copy of a profile is to be that may not be changed: a user, or an empty text. new_user(): makes one."""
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
    return made[0] if made else box.currentText()
