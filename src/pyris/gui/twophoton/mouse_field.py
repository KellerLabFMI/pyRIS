"""The subject ID in Saved locations: the places and reference images of the mouse come from its folder and are saved there.

What waits for the file server (engine/mousefolder.py) runs in a thread; update_state, called by the window, sees when it is done.
"""

from __future__ import annotations

import threading
import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import theme

LOOK_AGAIN_S = 60  # for changes that another setup made


class OwnerDialog(QtWidgets.QDialog):
    """Whose mouse is it? For one that has no folder yet, or a folder of several users."""

    def __init__(self, found, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Subject {found.mouse}")
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(*[SIZE["padding"]] * 4)
        v.setSpacing(SIZE["gap"])
        several = len(found.owners) > 1
        names = found.owners or found.candidates
        if several:
            words = f"{len(names)} users have a folder of {found.mouse}. Whose is it now?"
        else:
            words = f"{found.mouse} has no folder yet. "
            if len(names) == 1:
                words += f"It will be made for {names[0]}, the only user with these initials. If the ID is a typing error, press Cancel."
            elif names:
                words += f"{len(names)} users have these initials. Whose subject is it? The folder remembers it."
            elif found.usual:
                words += (f"No user has the initials {found.mouse[:2]} (first and fifth letter of the user name). Check the ID, or enter the "
                          "user name of a new user.")
            else:
                words += "The ID is not like AB_261224_001, so it does not say whose subject it is. Enter the user name."
        v.addWidget(theme.label(words, "", wrap=True, whole=True))
        self.user = QtWidgets.QComboBox()
        self.user.setToolTip("Whose subject it is. Its places, ROIs and reference images are kept in the folder of this user")
        self.user.setEditable(not several)
        self.user.setMinimumWidth(320)
        self.user.setAccessibleName("User")
        for u in names:
            last = found.last.get(u)
            self.user.addItem(f"{u} (last subject {last})" if last else u, u)
        self.user.setCurrentIndex(0 if len(names) == 1 else -1)
        if not several:
            self.user.lineEdit().setPlaceholderText("Choose, or type the user name of a new user" if names else "User name")
        v.addWidget(theme.form_field("User", self.user))
        self.buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.addButton("Open" if several else "Make folder", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setToolTip("Opens the folder of this subject" if several else "Makes a folder for this subject at this user")
        self.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setToolTip(theme.LEAVE)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)
        self.user.currentTextChanged.connect(self._changed)
        self._changed()

    def chosen(self) -> str:
        i = self.user.findText(self.user.currentText())
        return self.user.itemData(i) if i >= 0 else self.user.currentText().strip()

    def _changed(self, *_):
        self.ok.setEnabled(bool(self.chosen()))


class MouseId(QtWidgets.QWidget):
    """The field, and a line under it only while there is something to say. Whose mouse it is and how many places it has is the tooltip."""

    changed = QtCore.Signal()  # another mouse, or other places

    def __init__(self, engine, problem):
        super().__init__()
        self.engine, self.mouse, self.problem = engine, engine.mouse, problem
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        self.id = QtWidgets.QLineEdit()
        self.id.setPlaceholderText("e.g. AB_261224_001, then Enter")
        self.id.setAccessibleName("Subject ID")
        self.id.returnPressed.connect(self.enter)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(theme.label("Subject ID"))
        row.addWidget(self.id, 1)
        v.addLayout(row)
        self.status = theme.Status(short=True)
        v.addWidget(self.status)
        self.hold = theme.Status(short=True)
        self.same = QtWidgets.QPushButton("Not moved")
        self.same.setToolTip("The subject is still mounted as when its places were saved last, for example after a restart of the program: use "
                             "the positions as they are")
        self.same.clicked.connect(self._not_moved)
        self.held = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.held)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.hold, 1)
        row.addWidget(self.same)
        v.addWidget(self.held)
        self._work = None  # {"words", "thread", "then", "value", "error"}
        self._look_t = time.monotonic()
        self._newer = None
        self.update_state()

    # ------------------------------------------------------------------ in a thread
    def _do(self, words, do, then):
        work = self._work = {"words": words, "then": then}

        def run():
            try:
                work["value"] = do()
            except Exception as error:
                work["error"] = error
        work["thread"] = threading.Thread(target=run, name="mouse folder", daemon=True)
        work["thread"].start()
        self.update_state()

    def _finish(self):
        work = self._work
        if work is None or work["thread"].is_alive():
            return
        self._work = None
        if "error" in work:
            self.problem(f"Subject: {work['error']}")
        else:
            work["then"](work["value"])

    # ------------------------------------------------------------------ choosing
    def enter(self, *_):
        if self._work is not None:
            return
        text = self.id.text().strip()
        try:
            self.mouse._free()
            if not text:
                self.mouse.leave()
                self.changed.emit()
                return self.update_state()
        except Exception as error:
            return self.problem(str(error))
        self._do("Looking for the folder", lambda: self.mouse.look(text), self._looked)

    def _looked(self, found):
        user = found.owners[0] if len(found.owners) == 1 else None
        if user is None:
            dialog = OwnerDialog(found, self)
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                self.id.setText(self.mouse.mouse)
                return self.update_state()
            user = dialog.chosen()

        def read():
            if not found.owners:
                self.mouse.folders.make(found, user)
            return self.mouse.read(found, found.owners[0] if len(found.owners) == 1 else user)
        self._do("Reading its places", read, self._opened)

    def _opened(self, opened):
        try:
            keep = False
            if opened.data is None and not opened.iris:
                keep = self._keep(opened)
            self.mouse.use(opened, keep)
            if opened.data is None and opened.iris and self._ask(
                    f"Iris list {opened.iris[0].name}", f"{opened.mouse} has no places of pyRIS yet, but a list of Iris ({opened.iris[0].name}). "
                    "Start with its places and images? The files of Iris are not changed.", "Read the list", "Start empty"):
                self._do("Reading the list of Iris", lambda: self.mouse.read_iris(opened.iris[0]), lambda rows: self._take(rows, opened))
                return
        except Exception as error:
            self.problem(f"Subject: {error}")
        self._ready()

    def _take(self, rows, opened):
        try:
            self.mouse.take_iris(rows, opened.iris[0].name)
        except Exception as error:
            self.problem(f"Subject: {error}")
        self._ready()

    def _ready(self):
        self.id.setText(self.mouse.mouse)
        self.changed.emit()
        self.update_state()

    def _keep(self, opened) -> bool:
        own = self.mouse.before(opened.mouse)
        return bool(own) and self._ask("Saved locations", f"{len(own)} locations were saved before the subject was chosen: "
                                       f"{', '.join(x.name for x in own[:6])}. Are they of {opened.mouse}?", "Move them to this subject", "No")

    def _ask(self, title, words, yes, no) -> bool:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, title, words, parent=self)
        go = box.addButton(yes, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.addButton(no, QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is go

    def _not_moved(self):
        try:
            self.mouse.not_moved()
        except Exception as error:
            self.problem(str(error))
        self.changed.emit()
        self.update_state()

    # ------------------------------------------------------------------ state
    def update_state(self):
        self._finish()
        m, e = self.mouse, self.engine
        free = self._work is None and e.state != "recording" and not e.busy_with
        self.id.setEnabled(free)
        self.held.setVisible(bool(m.hold))
        self.same.setEnabled(free and bool(m._stage.get("origin")) and not m._convert_first)
        if m.hold:
            self.hold.set("warning", m.hold)
        n = len(e.map.locations)
        about = (f"{m.mouse}, {m.user}: {n} place{'' if n == 1 else 's'}{' (test folder)' if m.test else ''}" if m.mouse else
                 "No subject: the locations belong to this setup")
        self.id.setToolTip(f"{about}. Press Enter to open the places and reference images of another subject. Empty: no subject")
        typed = self.id.text().strip()
        if self._work is not None:
            kind, words = "busy", self._work["words"]
        elif typed != m.mouse:
            kind, words = "warning", f"Press Enter to {'open' if typed else 'close'} {typed or m.mouse}"
        elif not m.mouse:
            kind = words = ""
        elif m.note:
            kind, words = "warning", m.note
        elif m.folders.error:
            kind, words = "warning", f"Not on the server: {m.folders.error}"
        elif m.dummy:
            kind, words = "warning", "Dummy folder on this computer, not the server: enter the real one before recording"
        elif not m.test and m.folders.server is None:
            kind, words = "warning", "Only on this computer: no folder on the server in Settings"
        else:
            kind = words = ""
        self.status.setVisible(bool(words))
        self.status.set(kind, words)
        if not m.mouse or self._work is not None:
            return
        if time.monotonic() - self._look_t > LOOK_AGAIN_S and (self._newer is None or not self._newer.is_alive()):
            self._look_t = time.monotonic()
            self._newer = threading.Thread(target=m.look_for_newer, name="newer places", daemon=True)
            self._newer.start()
