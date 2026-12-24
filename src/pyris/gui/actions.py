"""Writes what is pressed, chosen and typed in all windows of the program into the log file (engine/journal.py).

The buttons and fields of a window are found when one of them gets the focus for the first time, which happens when the window opens
and for what is added later when it is used. So no page has to do anything for it, and a dialog is covered as well.
"Pressed" is written before what the button does; for a menu, a list or a field Qt tells it here only after that.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import Panel, SliderWithBox

from ..engine import journal

_SEEN = "_in_log"  # property of a widget that is connected already


class Actions(QtCore.QObject):
    """One for the program. It keeps no window alive: Qt says with sender() which widget it was."""

    def __init__(self, app: QtWidgets.QApplication):
        super().__init__(app)
        app.focusChanged.connect(self._focus)

    def _focus(self, _old, new) -> None:
        if new is not None and not new.property(_SEEN):
            new.setProperty(_SEEN, True)
            self.watch(new.window())

    def watch(self, window: QtWidgets.QWidget) -> None:
        for w in window.findChildren(QtWidgets.QWidget):
            self._connect(w)
        for a in window.findChildren(QtGui.QAction):
            if self._new(a) and a.menu() is None:
                a.triggered.connect(self._chosen_in_menu)

    @staticmethod
    def _new(w) -> bool:
        if w.property(_SEEN + "_connected"):
            return False
        w.setProperty(_SEEN + "_connected", True)
        return True

    def _connect(self, w) -> None:
        W = QtWidgets
        if not isinstance(w, (W.QAbstractButton, W.QComboBox, W.QAbstractSpinBox, W.QAbstractSlider, W.QLineEdit, W.QTabBar,
                              W.QAbstractItemView)) or isinstance(w, W.QScrollBar) or not self._new(w):
            return
        if isinstance(w, W.QAbstractButton):
            w.pressed.connect(self._pressed)
        elif isinstance(w, W.QComboBox):
            w.activated.connect(self._chosen)
        elif isinstance(w, (W.QSpinBox, W.QDoubleSpinBox, W.QAbstractSlider)):
            w.valueChanged.connect(self._value)
        elif isinstance(w, W.QTabBar):
            w.tabBarClicked.connect(self._tab)
        elif isinstance(w, W.QAbstractItemView):
            if not isinstance(w.parent(), W.QFrame) or not isinstance(w.window(), W.QMenu):
                w.clicked.connect(self._item)
        elif isinstance(w, W.QLineEdit) and not isinstance(w.parent(), (W.QAbstractSpinBox, W.QComboBox)):
            w.textEdited.connect(self._typed)

    # ------------------------------------------------------------------ what happened
    def _pressed(self) -> None:
        b = self.sender()
        said = ""
        if b.isCheckable():
            one_of_many = b.autoExclusive() or (b.group() is not None and b.group().exclusive())
            said = " -> on" if one_of_many or not b.isChecked() else " -> off"
        self._write(b, "pressed" + said)

    def _chosen_in_menu(self) -> None:
        a = self.sender()
        journal.write("ACTION", f"Menu: {_plain(a.text()) or _first_line(a.toolTip())}"
                      + ((" -> on" if a.isChecked() else " -> off") if a.isCheckable() else ""))

    def _chosen(self, _i) -> None:
        c = self.sender()
        self._write(c, f"= {c.currentText()}")

    def _value(self, value) -> None:
        w = self.sender()
        if w.hasFocus() or (isinstance(w, QtWidgets.QAbstractSlider) and w.isSliderDown()):  # not what the program sets
            self._write(w, f"= {w.text()}" if isinstance(w, QtWidgets.QAbstractSpinBox) else f"= {value}", again=True)

    def _typed(self, text) -> None:
        w = self.sender()
        hidden = w.echoMode() != QtWidgets.QLineEdit.EchoMode.Normal
        self._write(w, "changed" if hidden else f"= {text!r}", again=True)

    def _tab(self, i) -> None:
        if i >= 0:
            self._write(self.sender(), f"tab {_plain(self.sender().tabText(i))}")

    def _item(self, index) -> None:
        v = self.sender()
        text = index.data() or index.data(QtCore.Qt.ItemDataRole.AccessibleTextRole) or f"row {index.row() + 1}"
        self._write(v, f"clicked {text}")

    def _write(self, w, what: str, again: bool = False) -> None:
        name = name_of(w)
        journal.write("ACTION", f"{name}: {what}", (name, "action") if again else None)


# ------------------------------------------------------------------ names
def name_of(w: QtWidgets.QWidget) -> str:
    """As the user knows it: window, panel, and the words on the widget or beside it."""
    parts, p = [], w.parentWidget()
    while p is not None:
        if isinstance(p, Panel):
            title = p.findChild(QtWidgets.QLabel, options=QtCore.Qt.FindChildOption.FindDirectChildrenOnly)
            if title is not None and title.text():
                parts.append(title.text())
        p = p.parentWidget()
    window = w.window().windowTitle()
    if window:
        parts.append(window)
    return " > ".join([*reversed(parts), _words(w)])


def _words(w) -> str:
    own = _plain(w.text()) if isinstance(w, QtWidgets.QAbstractButton) else ""
    own = own or w.accessibleName()
    at = w.parentWidget() if isinstance(w.parentWidget(), SliderWithBox) else w  # the label is beside the pair
    return own or _label(at) or _first_line(w.toolTip()) or _first_line(at.toolTip()) or w.objectName() or type(w).__name__


def _label(w) -> str:
    """Of the form, or the one before it in its layout."""
    parent = w.parentWidget()
    if parent is None or parent.layout() is None:
        return ""
    lay = _layout_with(parent.layout(), w)
    if isinstance(lay, QtWidgets.QFormLayout):
        label = lay.labelForField(w)
        return label.text() if isinstance(label, QtWidgets.QLabel) else ""
    before = ""
    for i in range(lay.count() if lay is not None else 0):
        x = lay.itemAt(i).widget()
        if x is w:
            return before
        if isinstance(x, QtWidgets.QLabel):
            before = _plain(x.text())
        elif x is not None and not isinstance(lay, QtWidgets.QGridLayout):
            before = ""  # that label was for another field
    return ""


def _layout_with(lay, w):
    if lay.indexOf(w) >= 0:
        return lay
    for i in range(lay.count()):
        inner = lay.itemAt(i).layout()
        found = _layout_with(inner, w) if inner is not None else None
        if found is not None:
            return found
    return None


def _plain(text: str) -> str:
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&").strip()


def _first_line(text: str) -> str:
    return text.strip().split("\n")[0][:60]
