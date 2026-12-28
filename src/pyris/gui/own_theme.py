"""The editor for a theme of one's own: it begins with a theme that is there, and only the colours that are changed are kept (users.themes).

What a colour means is the same in every theme (guidelines, 04-colour-meaning), and text can be read in all of them: problem() refuses the rest."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import users
from . import theme
from .profile_dialog import _buttons

WORDS = {"window": ("Window", "Behind everything"), "panel": ("Panels", "Panels, top bar and status bar"),
         "control": ("Buttons and fields", "Buttons, fields and the titles of panels"), "border": ("Lines", "Around buttons, fields and panels"),
         "text": ("Text", "Text, numbers and icons"), "text_secondary": ("Labels", "Names of fields, units, axes of graphs"),
         "accent": ("Accent", "Main button, what is chosen, progress"), "ok": ("OK", "Works as it should. Stays green"),
         "warning": ("Warning", "Needs attention soon. Stays yellow to orange"),
         "error": ("Error", "Errors, data at risk, stop of a stage. Stays red")}
HUES = {"ok": (80, 175, "green"), "warning": (25, 65, "yellow to orange"), "error": (-20, 15, "red")}  # degrees on the colour circle
TEXT, LABELS, SIGNS = 4.5, 3.0, 3.0  # least contrast (WCAG 2) of text, of labels, and of what shows a state


def contrast(a: str, b: str) -> float:
    """1: the same, 21: black on white."""
    def light(code):
        parts = (QtGui.QColor(code).redF(), QtGui.QColor(code).greenF(), QtGui.QColor(code).blueF())
        r, g, b = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    low, high = sorted((light(a), light(b)))
    return (high + 0.05) / (low + 0.05)


def _has_hue(code: str, low: int, high: int) -> bool:
    c = QtGui.QColor(code)
    hue = c.hsvHue()  # -1: grey
    return hue >= 0 and c.hsvSaturation() >= 70 and (low <= hue <= high or low <= hue - 360 <= high)


def problem(c: dict) -> tuple[str, str]:
    """(role to change, why this theme cannot be used), or two empty texts. c: all colour roles."""
    for role, (low, high, words) in HUES.items():
        if not _has_hue(c[role], low, high):
            return role, f"{WORDS[role][0]} has to stay {words}, so that it means the same in every theme."
    if _has_hue(c["accent"], *HUES["error"][:2]):
        return "accent", "The accent cannot be red: red is for errors and for stopping a stage."
    for role, least in (("text", TEXT), ("text_secondary", LABELS)):
        for on in ("window", "panel", "control"):
            if contrast(c[role], c[on]) < least:
                return role, f"{WORDS[role][0]} cannot be read well on this colour: {WORDS[on][0]}. Make one of them lighter or darker."
        if contrast(c[role], c["image_background"]) < least:
            return role, f"{WORDS[role][0]} cannot be read well on black. Images and graphs are black in every theme, so dark text cannot be used."
    for role in ("accent", *HUES):
        if contrast(c[role], c["panel"]) < SIGNS:
            return role, f"{WORDS[role][0]} is hard to see on the panels. Make it lighter, or the panels darker."
    return "", ""


def wrong(name: str, t) -> str:
    """Why this theme from elsewhere, one entry of users.themes, cannot be taken over; empty: it can. Whether the user has one of this name is not asked."""
    if name.lower() in {n.lower() for n in [*theme.THEMES, *(theme.title(n) for n in theme.THEMES)]}:
        return f"{name} is a theme of pyRIS."
    if users.check_name(name):
        return users.check_name(name)
    if not isinstance(t, dict) or set(t) - {"from", "colors"} or not isinstance(t.get("colors"), dict):
        return "It is not a theme."
    if t.get("from") not in list(theme.THEMES):
        return f"The theme it begins with is not known: {t.get('from')}."
    for role, code in t["colors"].items():
        if role not in theme.EDITABLE or not theme.is_code(code):
            return f"This is not a colour of a theme: {role} {code}."
    return problem(theme.colors(name, theme.own({name: t})))[1]


class Preview(QtWidgets.QWidget):
    """A small window with one of everything, in colours that the program itself does not have yet."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 330)
        self.setAccessibleName("Preview of the theme")
        self.colors = theme.colors(theme.DEFAULT)

    def show_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def paintEvent(self, _ev):
        p, gap, high = QtGui.QPainter(self), SIZE["gap"], SIZE["control_height"]
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        left, middle = QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft, QtCore.Qt.AlignmentFlag.AlignCenter

        def color(role):
            return QtGui.QColor(self.colors[role])

        def box(area, fill, line="border"):
            p.setPen(color(line))
            p.setBrush(color(fill))
            p.drawRoundedRect(QtCore.QRectF(area).adjusted(0.5, 0.5, -0.5, -0.5), SIZE["radius"], SIZE["radius"])

        def words(area, text, role="text", at=left):
            p.setPen(color(role))
            p.drawText(area, at, text)
        whole = self.rect()
        box(whole, "window")
        panel = whole.adjusted(gap, gap, -gap, -gap)
        box(panel, "panel")
        title = QtCore.QRect(panel.left(), panel.top(), panel.width(), high)
        box(title, "control")
        words(title.adjusted(gap, 0, 0, 0), "Panel")
        inside = panel.adjusted(gap, high + gap, -gap, -gap)
        x, y, wide, half = inside.left(), inside.top(), inside.width(), (inside.width() - gap) // 2
        words(QtCore.QRect(x, y, half, 18), "Exposure (ms)", "text_secondary")
        words(QtCore.QRect(x + half + gap, y, half, 18), "Chosen field", "text_secondary")
        y += 20
        for k, line in enumerate(("border", "accent")):
            field = QtCore.QRect(x + k * (half + gap), y, half, high)
            box(field, "control", line)
            words(field.adjusted(gap, 0, 0, 0), ("9.0", "20.0")[k])
        y += high + gap
        for k, (text, fill, on) in enumerate((("Main button", "accent", "on_accent"), ("Button", "control", "text"),
                                              ("Not now", "control_disabled", "text_disabled"), ("Stop stage", "error", "on_error"))):
            button = QtCore.QRect(x + k % 2 * (half + gap), y + k // 2 * (high + gap), half, high)
            box(button, fill, fill if fill in ("accent", "error") else "border")
            words(button, text, on, middle)
        y += 2 * (high + gap)
        for k, (role, text) in enumerate((("ok", "OK"), ("warning", "Warning"), ("error", "Error"), ("idle", "Off"))):
            cell = QtCore.QRect(x + k * wide // 4, y, wide // 4, 20)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(color(role))
            p.drawEllipse(QtCore.QRect(cell.left(), cell.top() + 6, 8, 8))
            words(cell.adjusted(12, 0, 0, 0), text)
        y += 20 + gap
        graph = QtCore.QRect(x, y, wide, max(40, inside.bottom() - y))
        p.fillRect(graph, color("image_background"))
        words(graph.adjusted(gap, 0, 0, 0), "Images and graphs", "text_secondary")
        p.end()


class _Color(QtWidgets.QWidget):
    """One colour: a button with it that opens the colour window, its hex code, and the way back to the theme it began with."""

    changed = QtCore.Signal()

    def __init__(self, role: str):
        super().__init__()
        name, about = WORDS[role]
        self.role, self.begun = role, ""
        self.pick = QtWidgets.QPushButton()
        self.pick.setToolTip(f"Choose the colour: {about}")
        self.pick.setAccessibleName(f"Choose the colour of {name}")
        self.pick.setIconSize(QtCore.QSize(32, 16))
        self.pick.clicked.connect(self._choose)
        self.edit = QtWidgets.QLineEdit()
        self.edit.setPlaceholderText("#rrggbb")
        self.edit.setAccessibleName(f"Hex code of {name}")
        self.edit.setToolTip("Hex code: # and two digits each for red, green and blue")
        self.edit.setValidator(QtGui.QRegularExpressionValidator("#?[0-9a-fA-F]{6}", self))
        self.edit.setFixedWidth(100)
        self.edit.textChanged.connect(self._typed)
        self.back = QtWidgets.QPushButton("Reset")
        set_kind(self.back, "quiet")
        self.back.clicked.connect(lambda: self.edit.setText(self.begun))
        label = QtWidgets.QLabel(name)
        label.setToolTip(about)
        label.setMinimumWidth(130)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(label, 1)
        for w in (self.pick, self.edit, self.back):
            lay.addWidget(w)

    def begin(self, code: str, chosen: str = "", of: str = "") -> None:
        """code: the colour in the theme `of`, with which this one begins. chosen: the user's own, if there is one."""
        self.begun = code.lower()
        self.back.setToolTip(f"The colour that it has in {of}")
        self.edit.setText((chosen or code).lower())
        self._typed()

    def code(self) -> str:
        """Empty while the code is not complete."""
        return "#" + self.edit.text().lstrip("#").lower() if self.edit.hasAcceptableInput() else ""

    def is_own(self) -> bool:
        return self.code() != self.begun

    def _typed(self) -> None:
        code = self.code()
        theme.set_error(self.edit, not code)
        self.back.setEnabled(self.is_own())
        if code:
            pix = QtGui.QPixmap(32, 16)
            pix.fill(QtGui.QColor(theme.COLOR["text_secondary"]))  # a frame, for the colour that the button itself has
            p = QtGui.QPainter(pix)
            p.fillRect(1, 1, 30, 14, QtGui.QColor(code))
            p.end()
            self.pick.setIcon(QtGui.QIcon(pix))
        self.changed.emit()

    def _choose(self) -> None:
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.code() or self.begun), self, f"Colour: {WORDS[self.role][0]}")
        if c.isValid():
            self.edit.setText(c.name())


class ThemeEditor(QtWidgets.QDialog):
    """own: the themes that the user has made. name: which of them to change; empty: a new one, from the theme `begin`, which may be an own one too."""

    def __init__(self, parent, own: dict, name: str = "", begin: str = theme.DEFAULT):
        super().__init__(parent)
        self.own, self.old = own, name
        self.among = {**theme.THEMES, **theme.own(own)}
        first = theme.known(name or begin, self.among)
        t = self.among[first]
        self.setWindowTitle(f"Change theme {name}" if name else "Your own theme")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        self.edit = QtWidgets.QLineEdit(name or self._free_name(first))
        self.edit.setToolTip("The name of the theme in your list")
        self.base = QtWidgets.QComboBox()
        self.base.setToolTip("The theme whose colours it has where you change nothing")
        for n in theme.THEMES:
            self.base.addItem(theme.theme_icon(n), theme.title(n), n)
        self.base.setCurrentIndex(self.base.findData(t.get("from", first)))
        lay.addLayout(theme.side_by_side((theme.form_field("Name", self.edit), 1), (theme.form_field("Begins with", self.base), 1)))
        columns, left = QtWidgets.QHBoxLayout(), QtWidgets.QVBoxLayout()
        columns.setSpacing(2 * SIZE["gap"])
        left.setSpacing(4)
        self.rows = {role: _Color(role) for role in theme.EDITABLE}
        for row in self.rows.values():
            left.addWidget(row)
        left.addStretch(1)
        self.preview = Preview()
        columns.addLayout(left)
        columns.addWidget(self.preview, 1)
        lay.addLayout(columns)
        lay.addWidget(theme.label("It is yours on every setup. Colours of images, traces and wavelengths are the same in every theme.", wrap=True))
        self.said = theme.Status()
        lay.addWidget(self.said)
        row, self.ok = _buttons(self, "Save theme")
        lay.addLayout(row)
        self._begin(t.get("chosen", {}))
        self.edit.textChanged.connect(self._look)
        self.base.currentIndexChanged.connect(lambda: self._begin(self.chosen()))
        for r in self.rows.values():
            r.changed.connect(self._look)
        self._look()

    def _free_name(self, begin: str) -> str:
        first = "My " + (begin if begin in self.own else begin.capitalize())
        taken, name, n = {k.lower() for k in self.among}, first[:36], 2
        while name.lower() in taken:
            name, n = f"{first[:36]} {n}", n + 1
        return name

    def _begin(self, chosen: dict) -> None:
        base = self.base.currentData()
        for role, row in self.rows.items():
            row.begin(theme.colors(base)[role], chosen.get(role, ""), theme.title(base))

    def chosen(self) -> dict:
        """The colours that differ from the theme it began with."""
        return {role: row.code() for role, row in self.rows.items() if row.code() and row.is_own()}

    def made(self) -> tuple[str, dict]:
        """(name, all own themes of the user with this one)"""
        name = self.edit.text().strip()
        new = {"from": self.base.currentData(), "colors": self.chosen()}
        return name, {**{n: t for n, t in self.own.items() if n != self.old}, name: new}

    def _wrong_name(self, name: str) -> str:
        taken = {theme.title(n).lower() for n in theme.THEMES} | {n.lower() for n in [*theme.THEMES, *self.own] if n != self.old}
        return users.check_name(name) or (f"There is already a theme {name}." if name.lower() in taken else "")

    def _look(self) -> None:
        name, own = self.made()
        c = theme.colors("new", {"new": next(iter(theme.own({"new": own[name]}).values()))})
        self.preview.show_colors(c)
        role, why = problem(c)
        half = next((WORDS[r][0] for r, row in self.rows.items() if not row.code()), "")
        for r, row in self.rows.items():
            theme.set_error(row.edit, r == role or not row.code())
        error = self._wrong_name(name) or (f"{half}: the hex code is not complete." if half else why)
        self.ok.setEnabled(not error)
        self.said.set("error", error) if error else self.said.clear()


def edit_theme(parent, own: dict, name: str = "", begin: str = theme.DEFAULT) -> tuple[str, dict] | None:
    """(name of the theme, the own themes of the user from now on), or None when cancelled. Nothing is saved here."""
    d = ThemeEditor(parent, own, name, begin)
    try:
        return d.made() if d.exec() == QtWidgets.QDialog.DialogCode.Accepted else None
    finally:
        d.deleteLater()
