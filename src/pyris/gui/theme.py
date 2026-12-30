"""Small helpers on top of the lab style (labstyle/, Keller lab GUI guidelines).

There are no colours, fonts or style sheets here: every value comes from labstyle's tokens. The theme of a user (themes.yaml) gives
other values to the colour roles there, for everything that is made afterwards. So never keep a colour in a constant of a module.
"""

from __future__ import annotations

import html
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import yaml
from PySide6 import QtCore, QtGui, QtWidgets

import labstyle.apply
from labstyle import COLOR, SIZE, Panel, StatusDot, icon, set_kind, set_state  # noqa: F401
from labstyle.tokens import IMAGE_COLORMAP_ALTERNATIVE, IMAGE_COLORMAP_DEFAULT, PLOT_LINES

from ..engine import users

# plot lines, opto targets, LED rows in the timing diagram: colours that carry no meaning
SET2 = PLOT_LINES
# Pseudocolours of the image channels: black to this colour. They are image data, not part of the look.
PSEUDOCOLORS = {"green": ("Green", (0, 255, 0)), "red": ("Red", (255, 0, 0)), "blue": ("Blue", (0, 0, 255)),
                "cyan": ("Cyan", (0, 255, 255)), "magenta": ("Magenta", (255, 0, 255)),
                "yellow": ("Yellow", (255, 255, 0)), IMAGE_COLORMAP_DEFAULT: ("Grey", None),
                IMAGE_COLORMAP_ALTERNATIVE: ("Magma", None)}
STATUS_KINDS = ("ok", "warning", "error", "idle", "active")


DEFAULT = "carbon"  # for whoever has not chosen another one, if the lab has not entered its own (default_theme in lab-config)
LABSTYLE = "graphite"  # the colours of labstyle as they are, before use() is called for the first time
LOGO = "carbon"  # the logo has the colours of this theme: gui/logo, docs/logo, and the opening film while the user is not known
_LAB_COLORS = dict(COLOR)
THEMES = yaml.safe_load((Path(__file__).parent / "themes.yaml").read_text(encoding="utf-8"))
_worn = LABSTYLE, THEMES
# The colours that a user can change, in the order of the editor (own_theme.py). The others follow from them.
EDITABLE = ("window", "panel", "control", "border", "text", "text_secondary", "accent", "ok", "warning", "error")

# on hover, of buttons that every window has
CANCEL = "Forgets what you have changed here and shows what is used now"
APPLY = "Uses what is entered here from now on, and keeps it for the next start"
CLOSE = "Closes this window. pyRIS goes on"
LEAVE = "Closes this window without a change"
STOP_LISTENING = "Ends the waiting for the start trigger. A recording that runs is ended and saved"
LIVE_SECONDS = "How far back the signals on the screen go. The files have everything"



def is_code(code) -> bool:
    """Is it "#rrggbb"?"""
    return isinstance(code, str) and re.fullmatch("#[0-9a-fA-F]{6}", code) is not None


def own(themes: dict) -> dict[str, dict]:
    """Themes that a user has made (users.themes) in the form of THEMES. What cannot be used in one, such as a damaged code, is as in the theme it began with."""
    out = {}
    for name, t in themes.items():
        if name.lower() in THEMES:
            continue
        begun = known(str(t.get("from")))
        chosen = t.get("colors") if isinstance(t.get("colors"), dict) else {}
        chosen = {r: c for r, c in chosen.items() if r in EDITABLE and is_code(c)}
        out[name] = {"title": name, "about": f"Your own, made from {THEMES[begun]['title']}", "from": begun, "chosen": chosen,
                     "colors": {**THEMES[begun]["colors"], **chosen, **_following(colors(begun), chosen)}}
    return dict(sorted(out.items(), key=lambda item: item[0].lower()))


def mix(a: str, b: str, share: float) -> str:
    """Colour a with this share of colour b in it."""
    a, b = QtGui.QColor(a).getRgb()[:3], QtGui.QColor(b).getRgb()[:3]
    return QtGui.QColor(*(round(x + (y - x) * share) for x, y in zip(a, b))).name()


def _following(begun: dict, chosen: dict) -> dict:
    """The colour roles that nobody chooses, for those that were changed."""
    c, out = {**begun, **chosen}, {}
    if "accent" in chosen:
        out.update(accent_hover=mix(c["accent"], "white", 0.25), accent_pressed=mix(c["accent"], "black", 0.2), active=c["accent"],
                   on_accent=mix(c["accent"], "black", 0.85))
    if "error" in chosen:
        out["on_error"] = mix(c["error"], "black", 0.85)
    if {"text", "window"} & set(chosen):
        out["text_disabled"] = out["idle"] = mix(c["window"], c["text"], 0.4)
    if {"panel", "control"} & set(chosen):
        out["control_disabled"] = mix(c["panel"], c["control"], 0.5)
    return out


def of_user(user: str, root: Path) -> tuple[str, dict]:
    """(theme of the user, all themes that the user can choose), as wear() takes them."""
    among = {**THEMES, **own(users.themes(user, root))}
    return known(users.theme(user, root), among), among


def colors(name: str, among: dict = THEMES) -> dict:
    """All colour roles of a theme. among: the themes there are, THEMES and perhaps those of a user (of_user)."""
    return {**_LAB_COLORS, **among[name]["colors"]}


def default() -> str:
    """The theme of whoever has not chosen one: that of the lab, or else that of pyRIS."""
    name = users.theme_of_lab()
    return name if name in THEMES else DEFAULT


def default_problem() -> str:
    """Why the theme that the lab has entered cannot be used, or an empty text."""
    name = users.theme_of_lab()
    return "" if not name or name in THEMES else (
        f"There is no theme {name} (default_theme in lab.yaml of the lab-config), only {', '.join(THEMES)}. {THEMES[DEFAULT]['title']} is used.")


def title(name: str, among: dict = THEMES) -> str:
    """The name of a theme as it is shown."""
    return among[name]["title"] + (" (default)" if name == default() else "")


def known(name: str, among: dict = THEMES) -> str:
    """This theme, or the default if there is none of this name."""
    return name if name in among else default()


def worn() -> str:
    return _worn[0]


def wearing() -> tuple[str, dict]:
    """What wear() was called with, to go back to it."""
    return _worn


def is_worn(name: str, among: dict = THEMES) -> bool:
    """Is it this theme that is seen, with the colours that it has now?"""
    return name == worn() and all(COLOR[role] == c for role, c in colors(name, among).items())


def use(name: str, among: dict = THEMES) -> bool:
    """The colours of this theme from now on. True: they are others than before."""
    global _worn
    name = known(name, among)
    changed, _worn = not is_worn(name, among), (name, among)
    COLOR.update(colors(name, among))
    return changed


def wear(app, name: str, among: dict = THEMES) -> None:
    """Change the program to this theme. Painted items that are there already keep their colours: open main windows are made anew."""
    if use(name, among):
        labstyle.apply._icon_folder = None  # Qt keeps the pictures of a style sheet by their file name: new files, new colours
        labstyle.apply_style(app)
        labstyle.apply_plot_style()


def theme_icon(name: str, among: dict = THEMES) -> QtGui.QIcon:
    """A small window in the colours of a theme."""
    c, pix = colors(name, among), QtGui.QPixmap(64, 40)
    p = QtGui.QPainter(pix)
    for role, x, y, w, h in (("border", 0, 0, 64, 40), ("window", 1, 1, 62, 38), ("panel", 5, 5, 54, 30), ("accent", 10, 22, 22, 8),
                             ("text", 10, 10, 30, 3), ("text_secondary", 10, 15, 22, 3), ("ok", 37, 23, 5, 5), ("warning", 44, 23, 5, 5),
                             ("error", 51, 23, 5, 5)):
        p.fillRect(x, y, w, h, QtGui.QColor(c[role]))
    p.end()
    return QtGui.QIcon(pix)


def current() -> SimpleNamespace:
    """The token colours by short name, for painted items (plots, the light path)."""
    return SimpleNamespace(window=COLOR["window"], panel=COLOR["panel"], control=COLOR["control"],
                           border=COLOR["border"], text=COLOR["text"], text2=COLOR["text_secondary"],
                           accent=COLOR["accent"], idle=COLOR["idle"])


def secondary(text: str) -> str:
    return f"<span style='color:{COLOR['text_secondary']}'>{text}</span>"


def alarm(text: str) -> str:
    """Red: data are at risk."""
    return f"<span style='color:{COLOR['error']}'>{text}</span>"


def label(text: str = "", kind: str = "secondary", wrap: bool = False, whole: bool = False) -> QtWidgets.QLabel:
    """wrap: at most two lines, see ShortText. whole: all of them, for what has to be read before going on."""
    if wrap and not whole:
        return ShortText(text, kind)
    lab = QtWidgets.QLabel(text)
    set_kind(lab, kind)
    lab.setWordWrap(wrap)
    return lab


class ShortText(QtWidgets.QLabel):
    """A text that takes at most two lines, whatever the width. If it needs more, the sentences that fit are shown (or the words, if the first sentence is longer
    than that), then the symbol "i": the whole text is seen while the mouse is over it, or after a click. text() is always the whole text."""

    LINES = 2
    _END = re.compile(r"(?<=[.!?])\s+|\n+")  # between two sentences
    _LOADS = re.compile(r"<\s*(img|link|style|body)\b|<[^>]*(\bbackground|\burl\s*\()", re.IGNORECASE)  # would open another file: shown as it is written

    def __init__(self, text: str = "", kind: str = "secondary"):
        super().__init__()
        self._full = self._plain = self._own_tip = ""
        self._whole, self._rich, self._format, self._fits, self._i_at = False, False, QtCore.Qt.TextFormat.AutoText, {}, None
        self.setWordWrap(True)
        set_kind(self, kind)
        self.setText(text)

    # ---- as with any label
    def setText(self, text: str) -> None:
        text = str(text)
        if text == self._full:
            return
        self._full, self._fits = text, {}
        self._rich = (self._format == QtCore.Qt.TextFormat.RichText or self._format == QtCore.Qt.TextFormat.AutoText and QtGui.Qt.mightBeRichText(text)) \
            and not self._LOADS.search(text)
        self._plain = QtGui.QTextDocumentFragment.fromHtml(text).toPlainText() if self._rich else text
        self._show()
        self.updateGeometry()

    def text(self) -> str:
        return self._full

    def clear(self) -> None:
        self.setText("")

    def setTextFormat(self, form) -> None:
        text, self._format, self._full = self._full, form, None
        self.setText(text)

    def setToolTip(self, text: str) -> None:
        self._own_tip = text
        self._tell()

    def show_whole(self, on: bool) -> None:
        """All of it, for an error."""
        if on != self._whole:
            self._whole, self._fits = on, {}
            self._show()
            self.updateGeometry()

    @property
    def shortened(self) -> bool:
        return self._i_at is not None

    # ---- what fits
    def _lines(self, text: str, width: int) -> tuple[int, float]:
        """(lines, width of the last one)"""
        n, last, option = 0, 0.0, QtGui.QTextOption()
        option.setWrapMode(QtGui.QTextOption.WrapMode.WordWrap)
        for paragraph in text.split("\n"):
            layout = QtGui.QTextLayout(paragraph, self.font())
            layout.setTextOption(option)
            layout.beginLayout()
            while (line := layout.createLine()).isValid():
                line.setLineWidth(max(1, width))
                n, last = n + 1, line.naturalTextWidth()
            layout.endLayout()
        return n, last

    def _side(self) -> int:
        """Of the symbol."""
        return self.fontMetrics().height()

    def _fit(self, width: int) -> tuple[str | None, int]:
        """(what is shown at this width, or None for the whole text; lines)"""
        if width not in self._fits:
            if len(self._fits) > 20:
                self._fits.clear()
            self._fits[width] = self._cut(width)
        return self._fits[width]

    def _cut(self, width: int) -> tuple[str | None, int]:
        n = self._lines(self._plain, width)[0]
        if n <= self.LINES or self._whole or "<a " in self._full:  # a link has to be seen
            return None, n
        room = width - self._side() - SIZE["gap"] // 2

        def fits(text):
            lines, last = self._lines(text, width)
            return lines < self.LINES or lines == self.LINES and last <= room
        ends = [m.start() for m in self._END.finditer(self._plain)]
        for end in reversed(ends):
            if fits(self._plain[:end]):
                cut = self._plain[:end]
                if self._lines(cut, width)[0] == self.LINES or end > len(self._plain) / 4:
                    return cut, self._lines(cut, width)[0]
                break  # so little of it: rather more words
        low, words = 0, [m.start() for m in re.finditer(r"\s+", self._plain)]
        high = len(words)
        while low < high:  # how many words fit
            k = (low + high) // 2
            if fits(self._plain[:words[k]] + "…"):
                low = k + 1
            else:
                high = k
        cut = (self._plain[:words[low - 1]] if low else self._plain[:1]).rstrip(" ,;:.\n") + "…"
        return cut, self._lines(cut, width)[0]

    def _show(self) -> None:
        width = self.contentsRect().width()
        cut, n = self._fit(width)
        shown = self._full if cut is None else cut
        if super().text() != shown or cut is not None:
            super().setTextFormat(QtCore.Qt.TextFormat.PlainText if cut is not None or not self._rich else QtCore.Qt.TextFormat.RichText)
            super().setText(shown)
        self._i_at = None if cut is None else self._lines(cut, width)
        self.setCursor(QtCore.Qt.CursorShape.WhatsThisCursor) if cut is not None else self.unsetCursor()
        self._tell()
        self.update()

    def _tell(self) -> None:
        whole = self._full if self._rich else html.escape(self._full).replace("\n", "<br>")
        super().setToolTip(self._own_tip if self._i_at is None else "<p>" + whole + "</p>" + (f"<p>{html.escape(self._own_tip)}</p>" if self._own_tip else ""))

    # ---- size, place
    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        m = self.contentsMargins()
        if self._rich and self._fit(width - m.left() - m.right())[0] is None:
            return super().heightForWidth(width) if super().text() == self._full else self.fontMetrics().lineSpacing() * self.LINES
        lines = self._fit(width - m.left() - m.right())[1] if self._full else 0
        return self._high(lines) + m.top() + m.bottom()

    def _high(self, lines: int) -> int:
        f = self.fontMetrics()
        return f.height() + max(0, lines - 1) * f.lineSpacing()

    def sizeHint(self) -> QtCore.QSize:
        f, m = self.fontMetrics(), self.contentsMargins()
        widest = max((f.horizontalAdvance(t) for t in self._plain.split("\n")), default=0) + 2
        width = min(widest, max(80 * f.averageCharWidth(), widest // self.LINES)) if self._full else 0
        width = min(width, 80 * f.averageCharWidth()) + m.left() + m.right()
        return QtCore.QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QtCore.QSize:
        f, m = self.fontMetrics(), self.contentsMargins()
        word = max((f.horizontalAdvance(w) for w in self._plain.split()), default=0)
        return QtCore.QSize(min(word, 24 * f.averageCharWidth()) + m.left() + m.right(), f.height() + m.top() + m.bottom())

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if ev.size().width() != ev.oldSize().width():
            self._show()

    def changeEvent(self, ev) -> None:  # the style sheet sets the font later
        super().changeEvent(ev)
        if ev.type() in (QtCore.QEvent.Type.FontChange, QtCore.QEvent.Type.StyleChange) and hasattr(self, "_fits"):
            self._fits = {}
            self._show()

    def paintEvent(self, ev) -> None:
        super().paintEvent(ev)
        if self._i_at is None:
            return
        (lines, last), f, area, side = self._i_at, self.fontMetrics(), self.contentsRect(), self._side()
        high, align = self._high(lines), self.alignment()
        top = area.top() if align & QtCore.Qt.AlignmentFlag.AlignTop else area.bottom() + 1 - high if align & QtCore.Qt.AlignmentFlag.AlignBottom \
            else area.top() + (area.height() - high) // 2
        left = area.left() + round(last) + SIZE["gap"] // 2
        if align & QtCore.Qt.AlignmentFlag.AlignHCenter:
            left += round((area.width() - last) / 2)
        p = QtGui.QPainter(self)
        icon("info", "text_secondary").paint(p, QtCore.QRect(min(left, area.right() - side), top + (lines - 1) * f.lineSpacing(), side, side))
        p.end()

    def mousePressEvent(self, ev) -> None:
        if self._i_at is not None:
            QtWidgets.QToolTip.showText(ev.globalPosition().toPoint(), super().toolTip(), self)
        super().mousePressEvent(ev)


class ElidedLabel(QtWidgets.QLabel):
    """One line that ends in an ellipsis when it does not fit; the whole text is then the tooltip.
    detail: a longer text for the tooltip, shown always. wrap(True) shows everything on several lines."""

    _full = _detail = ""

    def __init__(self, text: str = "", kind: str = "secondary"):
        super().__init__()
        set_kind(self, kind)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setMinimumWidth(1)
        self.setText(text)

    def setText(self, text: str, detail: str = "") -> None:
        text = str(text)
        if (text, detail) == (self._full, self._detail):  # most are set again with every step of a window
            return
        self._full, self._detail = text, detail
        self._elide()
        self.updateGeometry()

    def text(self) -> str:
        return self._full

    def wrap(self, on: bool) -> None:
        if on != self.wordWrap():
            self.setWordWrap(on)
            self._elide()

    def sizeHint(self):
        if self.wordWrap():
            return super().sizeHint()
        m = self.fontMetrics()
        return QtCore.QSize(m.horizontalAdvance(self._full) + 2, m.height())

    def minimumSizeHint(self):
        return super().minimumSizeHint() if self.wordWrap() else QtCore.QSize(1, self.fontMetrics().height())

    def _elide(self):
        shown = self._full
        if not self.wordWrap():
            shown = self.fontMetrics().elidedText(self._full, QtCore.Qt.TextElideMode.ElideRight, self.width())
        if shown != super().text():
            super().setText(shown)
        self.setToolTip(self._detail or (self._full if shown != self._full else ""))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._elide()

    def changeEvent(self, ev):  # the style sheet sets the font later
        super().changeEvent(ev)
        if ev.type() in (QtCore.QEvent.Type.FontChange, QtCore.QEvent.Type.StyleChange):
            self._elide()


class ShortCombo(QtWidgets.QComboBox):
    """A combo box that may be narrower than its choices: the chosen one ends in an ellipsis and is the first
    line of the tooltip, the list shows every choice in full."""

    def __init__(self, letters: int = 6):
        super().__init__()
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(letters)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.help = ""
        self.currentTextChanged.connect(self._tip)

    def _tip(self, *_):
        self.setToolTip("\n\n".join(t for t in (self.currentText(), self.help) if t))

    def showPopup(self):
        self.view().setMinimumWidth(self.view().sizeHintForColumn(0) + 2 * SIZE["gap"])
        super().showPopup()

    def paintEvent(self, _ev):
        p = QtWidgets.QStylePainter(self)
        opt = QtWidgets.QStyleOptionComboBox()
        self.initStyleOption(opt)
        area = self.style().subControlRect(QtWidgets.QStyle.ComplexControl.CC_ComboBox, opt,
                                           QtWidgets.QStyle.SubControl.SC_ComboBoxEditField, self)
        opt.currentText = self.fontMetrics().elidedText(opt.currentText, QtCore.Qt.TextElideMode.ElideRight,
                                                        area.width() - 4)
        p.drawComplexControl(QtWidgets.QStyle.ComplexControl.CC_ComboBox, opt)
        p.drawControl(QtWidgets.QStyle.ControlElement.CE_ComboBoxLabel, opt)


class Tabs(QtWidgets.QTabBar):
    """The views of a page. The chosen one is written in bold (labstyle), for which Qt leaves no room: here every tab is as wide as it is in bold,
    so that none is cut and none moves with a click. One that cannot be opened is fainter."""

    FAINT = 0.55  # how much of the background is over a tab that cannot be opened

    def __init__(self, *words: str):
        super().__init__()
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        for w in words:
            self.addTab(w)

    def tabSizeHint(self, k: int) -> QtCore.QSize:
        size, bold = super().tabSizeHint(k), self.font()
        bold.setWeight(QtGui.QFont.Weight.DemiBold)
        words = max(m.horizontalAdvance(self.tabText(k)) for m in (self.fontMetrics(), QtGui.QFontMetrics(bold)))
        picture = 0 if self.tabIcon(k).isNull() else self.iconSize().width() + 4
        return QtCore.QSize(words + 2 * SIZE["padding"] + 4 + picture, size.height())  # the padding is that of the style sheet

    def minimumTabSizeHint(self, k: int) -> QtCore.QSize:
        return self.tabSizeHint(k)

    def paintEvent(self, ev):
        super().paintEvent(ev)
        locked = [k for k in range(self.count()) if not self.isTabEnabled(k)]
        if locked:
            p, over = QtGui.QPainter(self), QtGui.QColor(COLOR["window"])
            over.setAlphaF(self.FAINT)
            for k in locked:
                p.fillRect(self.tabRect(k), over)


class PathEdit(QtWidgets.QLineEdit):
    """A line edit for long paths: while it is not edited a path that does not fit ends in an ellipsis,
    and the whole path is the tooltip."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.help = ""  # the tooltip while there is no path
        self.setToolTip(text)
        self.textChanged.connect(lambda t: self.setToolTip(t or self.help))

    def explain(self, words: str) -> None:
        self.help = words
        self.setToolTip(self.text() or words)

    def paintEvent(self, ev):
        opt = QtWidgets.QStyleOptionFrame()
        self.initStyleOption(opt)
        area = self.style().subElementRect(QtWidgets.QStyle.SubElement.SE_LineEditContents, opt, self)
        area.adjust(2, 0, -2, 0)
        m = self.fontMetrics()
        if self.hasFocus() or m.horizontalAdvance(self.text()) <= area.width():
            return super().paintEvent(ev)
        p = QtWidgets.QStylePainter(self)
        p.drawPrimitive(QtWidgets.QStyle.PrimitiveElement.PE_PanelLineEdit, opt)
        p.setPen(self.palette().color(QtGui.QPalette.ColorRole.Text))
        p.drawText(area, QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                   m.elidedText(self.text(), QtCore.Qt.TextElideMode.ElideRight, area.width()))


class Form(QtWidgets.QFormLayout):
    """A form with each field label above its field, in the secondary role."""

    def __init__(self):
        super().__init__()
        self.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapAllRows)
        self.setVerticalSpacing(SIZE["gap"])

    def addRow(self, *args):
        if len(args) == 2 and isinstance(args[0], str):
            return super().addRow(label(args[0]), args[1])
        return super().addRow(*args)


class TextPanel(Panel):
    """A panel with nothing but texts and fields, so nothing that can give way in a low window. It asks for all the lines that its texts need at
    its present width. Qt counts one line for a text that wraps, and presses all rows together if there is no room for the others."""

    def minimumSizeHint(self) -> QtCore.QSize:
        size = super().minimumSizeHint()
        if self.testAttribute(QtCore.Qt.WidgetAttribute.WA_Resized):  # it has its place, so the width is the right one
            size = size.expandedTo(QtCore.QSize(0, self.heightForWidth(self.width())))
        return size

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if ev.size().width() != ev.oldSize().width():
            self.updateGeometry()


def body_layout(panel: Panel, kind=QtWidgets.QVBoxLayout):
    """The layout to fill inside a panel: the panel's own column, or a form or row put into it."""
    if kind is QtWidgets.QVBoxLayout:
        return panel.body
    lay = Form() if kind is QtWidgets.QFormLayout else kind()
    panel.body.addLayout(lay)
    return lay


def form_field(text, widget, error: QtWidgets.QLabel | None = None) -> QtWidgets.QWidget:
    """A field: secondary label (or another widget) above the input, and an optional message line below it."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(ElidedLabel(text) if isinstance(text, str) else text)
    if isinstance(widget, QtWidgets.QLayout):
        lay.addLayout(widget)
    else:
        lay.addWidget(widget)
    if error is not None:
        lay.addWidget(error)
    return w


def info_sign(words: str) -> QtWidgets.QLabel:
    """An "i" that says more when the mouse is on it: what stands on a page itself is one or two lines."""
    sign = QtWidgets.QLabel()
    sign.setPixmap(icon("info", "text_secondary").pixmap(18, 18))
    sign.setToolTip("<qt>" + "<br>".join(map(html.escape, words.split("\n"))) + "</qt>")  # as rich text long lines wrap
    sign.setAccessibleName("More about this")
    sign.setAccessibleDescription(words)
    return sign


def set_aside(owner: QtWidgets.QWidget, *widgets) -> None:
    """Parts of a panel that the window may put elsewhere. Until then they are its hidden children: a widget without a parent would be a window, and flash."""
    holder = QtWidgets.QWidget(owner)
    holder.hide()
    for w in widgets:
        w.setParent(holder)


def side_by_side(*cells) -> QtWidgets.QHBoxLayout:
    """Fields in one row: widgets, or (widget, share of the width)."""
    row = QtWidgets.QHBoxLayout()
    row.setSpacing(SIZE["gap"])
    for c in cells:
        w, share = c if isinstance(c, tuple) else (c, 1)
        row.addWidget(w, share, QtCore.Qt.AlignmentFlag.AlignBottom)  # inputs in line under labels of any height
    return row


def folder_row(edit: QtWidgets.QLineEdit, choose) -> QtWidgets.QHBoxLayout:
    """The input for a folder with the button that opens the dialog to choose it (edit.browse)."""
    edit.browse = icon_button("folder-open", "Choose the folder", choose, own=False)
    return side_by_side((edit, 1), (edit.browse, 0))


class _Word(QtCore.QObject):
    def eventFilter(self, box, ev) -> bool:
        if ev.type() == QtCore.QEvent.Type.KeyPress and ev.text().strip() and box.text() == box.specialValueText():
            box.selectAll()
        return False


def word_at_lowest(box: QtWidgets.QAbstractSpinBox, words: str) -> None:
    """The field shows these words at its lowest value, and a number that is typed takes their place. Qt alone takes no digit after a click into them.
    Without words it shows the number, as always."""
    box.setSpecialValueText(words)
    if words and box.findChild(_Word) is None:
        box.installEventFilter(_Word(box))


def set_error(widget: QtWidgets.QWidget, on: bool) -> None:
    set_state(widget, "error" if on else "")


class StatusList(QtWidgets.QWidget):
    """A column of statuses (dot plus words) and plain heading lines."""

    def __init__(self, short: bool = False):
        super().__init__()
        self._short = short  # see Status
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self._lay.addStretch(1)

    def set_rows(self, rows) -> None:
        """rows: (kind, text) with kind a status, or "" for a heading line (rich text allowed)."""
        while self._lay.count() > 1:
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        for kind, text in rows:
            w = Status(kind, text, self._short) if kind in STATUS_KINDS else QtWidgets.QLabel(text)
            self._lay.insertWidget(self._lay.count() - 1, w)

    def set_error(self, text: str) -> None:
        self.set_rows([("error", text)])


def default_color(suffix: str) -> str:
    """Pseudocolour of a channel named after its emission wavelength (ch525 green, ch610 red)."""
    m = re.search(r"[4-9]\d\d", suffix or "")
    if m is None:
        return next((c for c in ("red", "green", "blue") if re.search(rf"\b{c}\b", suffix or "", re.IGNORECASE)), IMAGE_COLORMAP_DEFAULT)  # of a colour image
    nm = int(m.group())
    return "blue" if nm < 490 else "green" if nm < 565 else "yellow" if nm < 590 else "red"


def channel_color(cfg: dict, suffix: str) -> str:
    """The colour chosen for this channel (display.channel_colors), or its default."""
    chosen = (cfg.get("display", {}).get("channel_colors") or {}).get(suffix)
    if chosen in PSEUDOCOLORS or QtGui.QColor.isValidColorName(str(chosen or "")):
        return chosen
    return default_color(suffix)


def together_color(cfg: dict, suffix: str) -> str:
    """The same while channels lie on top of each other. Those in grey could not be told apart there, so they get the colour of their wavelength."""
    chosen = channel_color(cfg, suffix)
    return default_color(suffix) if rgb(chosen) is None else chosen


def color_name(name: str) -> str:
    return PSEUDOCOLORS[name][0] if name in PSEUDOCOLORS else f"Own colour {name}"


def rgb(name: str) -> tuple | None:
    """Of a pseudocolour or an own colour ("#rrggbb"). None: grey or magma."""
    return PSEUDOCOLORS[name][1] if name in PSEUDOCOLORS else QtGui.QColor(name).getRgb()[:3]


def over_colors(name: str) -> tuple[str, str]:
    """(live, reference) for a reference laid over the live image of a channel. The channel keeps its colour; the reference gets the
    one that gives white with it. Colours without such a partner (grey, magma, pale or dark ones) are green with magenta meanwhile."""
    own = rgb(name)
    if own is None or max(own) < 200 or min(own) > 100:
        return "green", "magenta"
    other = tuple(255 - c for c in own)
    return name, next((k for k, (_, c) in PSEUDOCOLORS.items() if c == other), QtGui.QColor(*other).name())


def colormap(name: str) -> "pyqtgraph.ColorMap":  # noqa: F821
    """Image colour map: a pseudocolour, an own colour ("#rrggbb"), grey or magma."""
    import pyqtgraph as pg  # not above: the logo is shown before pyqtgraph is loaded (main.py)
    if name == IMAGE_COLORMAP_ALTERNATIVE:
        return pg.colormap.get("magma")
    if name == IMAGE_COLORMAP_DEFAULT:
        return pg.colormap.get("CET-L1")
    return pg.ColorMap([0.0, 1.0], [(0, 0, 0), rgb(name)])


def set_program_icon(app: QtWidgets.QApplication) -> None:
    """The logo as the icon of every window and in the taskbar. Call it before the first window is shown."""
    app.setWindowIcon(QtGui.QIcon(str(Path(__file__).parent / "logo" / "pyris.ico")))
    if sys.platform == "win32":  # without a name of its own the program is shown under the icon of Python in the taskbar
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KellerLabFMI.pyRIS")


ICONS_KB = 64 * 1024  # an icon has 256 KB; in the 10 MB that Qt has by itself only 40 have room, and each window drew all of them again


def _kept(key: str, make) -> QtGui.QPixmap | None:
    """make(), or the same picture from before: Qt keeps them. A window needs some of them a dozen times."""
    if QtGui.QPixmapCache.cacheLimit() < ICONS_KB:
        QtGui.QPixmapCache.setCacheLimit(ICONS_KB)
    pix = QtGui.QPixmapCache.find(key)
    if pix is None and (pix := make()) is not None:
        QtGui.QPixmapCache.insert(key, pix)
    return pix


OWN_ICONS = Path(__file__).parent / "icons"


def _own_pixmap(name: str, role: str) -> QtGui.QPixmap | None:
    return _kept(f"pyris {name} {COLOR[role]}", lambda: _draw_own(name, role))


def _draw_own(name: str, role: str) -> QtGui.QPixmap | None:
    own = OWN_ICONS / f"{name}.svg"
    if not own.exists():
        return None
    pix = QtGui.QPixmap()
    pix.loadFromData(own.read_text(encoding="utf-8").replace("currentColor", COLOR[role]).encode(), "SVG")
    return pix


def own_icon(name: str, role: str = "text", on: str = "accent") -> QtGui.QIcon:
    """An icon for a button from gui/icons; grey while the button is disabled, in the colour role `on` while it is on."""
    out = QtGui.QIcon(_own_pixmap(name, role))
    out.addPixmap(_own_pixmap(name, "text_disabled"), QtGui.QIcon.Mode.Disabled)
    out.addPixmap(_own_pixmap(name, on), QtGui.QIcon.Mode.Normal, QtGui.QIcon.State.On)
    return out


def show_icon(button: QtWidgets.QAbstractButton, name: str) -> None:
    """For an icon that says what the button does now, set at every step of a window: it is drawn from its file only when it is another one."""
    if button.property("shown_icon") != name:
        button.setProperty("shown_icon", name)
        button.setIcon(icon(name))


def icon_button(name: str, words: str, clicked, own: bool = True) -> QtWidgets.QPushButton:
    """A square button with only an icon: what it does is its tooltip and its accessible name."""
    b = QtWidgets.QPushButton()
    its = own_icon(name) if own else icon(name)
    if not own:
        its.addPixmap(icon(name, "text_disabled").pixmap(64), QtGui.QIcon.Mode.Disabled)
    b.setIcon(its)
    b.setIconSize(QtCore.QSize(18, 18))
    b.setToolTip(words)
    b.setAccessibleName(words.split(".")[0])
    b.setFixedWidth(40)
    b.clicked.connect(lambda _checked=False: clicked())
    return b


def stop_motion_button(words: str, tip: str) -> QtWidgets.QPushButton:
    """The button that stops a stage or a manipulator: red whenever it can be pressed, the same in every panel, so that it is found at once."""
    b = QtWidgets.QPushButton(words)
    b.setIcon(icon("stop", "on_error"))
    b.setToolTip(tip)
    set_kind(b, "danger")
    return b


class Fold(QtWidgets.QWidget):
    """A part of a panel that a click on its heading opens and closes. Closed at first. Add its content with body.addWidget(...) or addLayout(...)."""

    def __init__(self, title: str):
        super().__init__()
        self.caret = QtWidgets.QPushButton()
        set_kind(self.caret, "quiet")
        self.caret.setCheckable(True)
        self.caret.setFixedWidth(28)
        self.caret.setToolTip("Opens and closes this part")
        self.caret.setAccessibleName(title)
        self.title = ElidedLabel(title, "")
        self.mark = QtWidgets.QLabel()
        self.head = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.head)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(self.caret)
        row.addWidget(self.title)
        row.addWidget(self.mark)
        row.addStretch(1)
        self.content = QtWidgets.QWidget()
        self.body = QtWidgets.QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(SIZE["gap"])
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self.head)
        lay.addWidget(self.content)
        self.caret.toggled.connect(self._open)
        self._open(False)

    def _open(self, on):
        self.content.setVisible(on)
        self.caret.setIcon(icon("caret-down" if on else "caret-right"))

    def set_mark(self, name: str) -> None:
        """An own icon beside the heading; empty: none."""
        self.mark.setPixmap(own_icon(name, "text_secondary").pixmap(SIZE["icon"], SIZE["icon"]) if name else QtGui.QPixmap())

    def mousePressEvent(self, ev):
        if self.head.geometry().contains(ev.position().toPoint()):
            self.caret.toggle()


def lock(widgets, why: str) -> None:
    """While there is a reason these cannot be used, and the mouse finds it on each. Empty: they say again what they do."""
    for w in widgets:
        if why and w.toolTip() != why:
            w.setProperty("own_tip", w.toolTip())
            w.setToolTip(why)
        elif not why and w.property("own_tip") is not None:
            w.setToolTip(w.property("own_tip"))
            w.setProperty("own_tip", None)
        if why:
            w.setEnabled(False)


class CopyIds(QtWidgets.QToolButton):
    """Copies stack IDs, the numbers alone, for the notes of the user. A tick shows for a moment that it was done.
    Not there while there is no ID."""

    TICK_MS = 1500

    def __init__(self, parent: QtWidgets.QWidget, ids=()):
        super().__init__(parent)  # it is shown as soon as there is an ID, and must not be a window of its own
        self.ids: list[int] = []
        self.setToolTip("Copies the stack ID")
        self._role = "text"
        self.setAutoRaise(True)
        self.setIconSize(QtCore.QSize(SIZE["icon"], SIZE["icon"]))
        self.setFixedSize(SIZE["icon"] + 8, SIZE["icon"] + 8)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self._back = QtCore.QTimer(self, singleShot=True, interval=self.TICK_MS)
        self._back.timeout.connect(self._show)
        self.clicked.connect(self._copy)
        self._show()
        self.hide()
        self.set_ids(ids)

    def set_ids(self, ids) -> None:
        ids = list(ids)
        if ids == self.ids:
            return
        self.ids = ids
        words = f"Copy the stack ID{'s' if len(ids) > 1 else ''} {self.words()}"
        self.setToolTip(words)
        self.setAccessibleName(words)
        self._back.stop()
        self._show()
        self.setVisible(bool(ids))

    def words(self) -> str:
        return ", ".join(map(str, self.ids))

    def set_role(self, role: str) -> None:
        """Colour of the icon, as the text beside it."""
        if role != self._role:
            self._role = role
            if not self._back.isActive():
                self._show()

    def _show(self):
        self.setIcon(own_icon("copy", self._role))

    def _copy(self):
        QtWidgets.QApplication.clipboard().setText(self.words())
        self.setIcon(icon("check", self._role))
        self._back.start()
        QtWidgets.QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), f"Copied: {self.words()}", self)


class RecordingName(QtWidgets.QWidget):
    """The name of a recording with the button that copies its stack ID. ids: of all its files."""

    def __init__(self):
        super().__init__()
        self._label = label("", "numbers")
        self.copy = CopyIds(self)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self._label)
        lay.addWidget(self.copy)

    def set(self, text: str, ids=()) -> None:
        self._label.setText(text)
        self.copy.set_ids(ids)

    def text(self) -> str:
        return self._label.text()

    def ids(self) -> list[int]:
        return self.copy.ids

    def clear(self) -> None:
        self.set("")


class _CopyCell(QtWidgets.QWidget):
    def __init__(self, table: QtWidgets.QTableWidget, stack_id: int):
        super().__init__()
        self.table, self.copy = table, CopyIds(self, [stack_id])

    def paintEvent(self, ev):  # painted before its button, and whenever its row is selected or not any more
        on = self.table.selectionModel().isSelected(self.table.indexAt(self.pos()))
        self.copy.set_role("on_accent" if on else "text")


def copy_in_cell(table: QtWidgets.QTableWidget, row: int, column: int, stack_id: int | None, space: int = 0) -> None:
    """The copy button right behind the text of a cell. space: left of the text, more than Qt leaves. A click elsewhere in the cell still selects the row."""
    if stack_id is None:
        table.removeCellWidget(row, column)
        return
    table.ensurePolished()
    cell = _CopyCell(table, stack_id)
    lay = QtWidgets.QHBoxLayout(cell)
    lay.setContentsMargins(table.fontMetrics().horizontalAdvance(table.item(row, column).text()) + space + 10, 0, 2, 0)
    lay.addWidget(cell.copy)
    lay.addStretch(1)
    table.setCellWidget(row, column, cell)


class LitButton(QtWidgets.QPushButton):
    """An on/off button that is filled in green while its device is on, and looks like any other button while it is off.
    set_lit takes what the device says, not what was clicked. The words must say on or off, too: never colour alone."""

    lit = False

    def set_lit(self, on: bool) -> None:
        if on != self.lit:
            self.lit = on
            self.update()

    def paintEvent(self, ev):
        if not (self.lit and self.isEnabled()):
            return super().paintEvent(ev)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        marked = self.hasFocus() or self.underMouse()
        p.setPen(QtGui.QPen(QtGui.QColor(COLOR["text" if marked else "ok"]), 1))
        p.setBrush(QtGui.QColor(COLOR["ok"]))
        p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), SIZE["radius"], SIZE["radius"])
        # icon and words in the middle, where the normal button has them
        side, gap, words = self.iconSize().width(), 4, self.fontMetrics().horizontalAdvance(self.text())
        x = (self.width() - side - gap - words) // 2
        own_icon("power", "on_accent").paint(p, x, (self.height() - side) // 2, side, side)
        p.setPen(QtGui.QColor(COLOR["on_accent"]))
        p.drawText(self.rect().adjusted(x + side + gap, 0, 0, 0),
                   QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft, self.text())


def add_trace(plot, pen):
    """A line of many noisy points, with gaps where a value is missing. Drawn piece by piece: Qt needs about ten times as long
    for one long line of this width, and the window would stand still."""
    line = plot.plot(pen=pen, connect="finite")
    line.curve.setSegmentedLineMode("on")
    return line


def signal_pen(index: int) -> QtGui.QPen:
    """plot_pen for signals of many thousand points, as those of the electrodes: one pixel wide. Qt has a way of its own for such lines, and draws
    40 of them in 20 ms instead of 400 ms. The window stood still that long for each picture, and a processor had nothing else to do."""
    pen = labstyle.apply.plot_pen(index)
    pen.setWidthF(1.0)
    return pen


def page_icon(name: str) -> QtGui.QIcon:
    """An icon of the page list: from labstyle, or one of gui/icons that labstyle does not have (drawn for
    this program in the same line style). Secondary colour, normal text colour while its page is open."""
    out = QtGui.QIcon()
    for mode, role in ((QtGui.QIcon.Mode.Normal, "text_secondary"), (QtGui.QIcon.Mode.Selected, "text")):
        out.addPixmap(_own_pixmap(name, role) or _kept(f"labstyle {name} {COLOR[role]}", lambda: icon(name, role).pixmap(256, 256)), mode)
    return out


def locked_icon(name: str) -> QtGui.QIcon:
    """page_icon(), with a lock while its entry is disabled. Only for a page that is locked: the lock takes 8 ms on Windows."""
    out = page_icon(name)
    out.addPixmap(_kept(f"pyris {name} locked {COLOR['text_secondary']} {COLOR['text']}", lambda: _with_lock(out)), QtGui.QIcon.Mode.Disabled)
    return out


def _with_lock(page: QtGui.QIcon) -> QtGui.QPixmap:
    locked = page.pixmap(256, 256).scaled(256, 256)
    paint = QtGui.QPainter(locked)
    paint.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
    paint.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Clear)
    paint.fillRect(116, 108, 140, 148, QtCore.Qt.GlobalColor.transparent)
    paint.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceOver)
    paint.drawPixmap(QtCore.QRect(108, 100, 156, 156), _own_pixmap("lock", "text"))
    paint.end()
    return locked


def shape_icon(shape: str) -> QtGui.QIcon:
    """Outline of a rect, circle or polygon; filled in the accent colour while its button is on."""
    P = QtCore.QPointF
    out = QtGui.QIcon()
    for state, role, fill in ((QtGui.QIcon.State.Off, "text", False), (QtGui.QIcon.State.On, "accent", True)):
        pix = QtGui.QPixmap(64, 64)
        pix.fill(QtCore.Qt.GlobalColor.transparent)
        paint = QtGui.QPainter(pix)
        paint.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        paint.setPen(QtGui.QPen(QtGui.QColor(COLOR[role]), 6))
        paint.setBrush(QtGui.QColor(COLOR[role]) if fill else QtCore.Qt.BrushStyle.NoBrush)
        if shape == "circle":
            paint.drawEllipse(P(32, 32), 24, 24)
        elif shape == "rect":
            paint.drawRect(8, 12, 48, 40)
        else:
            paint.drawPolygon(QtGui.QPolygonF([P(8, 26), P(30, 7), P(57, 20), P(48, 55), P(17, 53)]))
        paint.end()
        out.addPixmap(pix, QtGui.QIcon.Mode.Normal, state)
    return out


def swatch(name: str) -> QtGui.QIcon:
    """A small bar of the colour map, dark to bright."""
    pix = QtGui.QPixmap(16, 16)
    paint = QtGui.QPainter(pix)
    for x, c in enumerate(colormap(name).getLookupTable(0.25, 1.0, 16)):
        paint.fillRect(x, 0, 1, 16, QtGui.QColor(*(int(v) for v in c[:3])))
    paint.end()
    return QtGui.QIcon(pix)


class Spinner(QtWidgets.QWidget):
    """The loading symbol: an arc that turns as long as it is seen. It says that something goes on, also where nobody knows how long it takes."""

    def __init__(self, side: int = 16, gap: int = 0):
        """gap: that is left free beside it."""
        super().__init__()
        self._side = side
        self.setFixedSize(side + gap, side)
        self.setAccessibleName("Loading")
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self.update)

    def showEvent(self, ev):
        super().showEvent(ev)
        self._timer.start(50)

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._timer.stop()

    def paintEvent(self, _ev):
        p, thick = QtGui.QPainter(self), max(2.0, self._side / 9)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        at = QtCore.QRectF(0, 0, self._side, self._side).adjusted(thick, thick, -thick, -thick)
        for color, first, long in ((COLOR["border"], 0, 360), (COLOR["accent"], -int(time.monotonic() * 360) % 360, 100)):
            p.setPen(QtGui.QPen(QtGui.QColor(color), thick, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap))
            p.drawArc(at, first * 16, long * 16)


class StateDot(StatusDot):
    """The lab StatusDot with one kind more: "busy", for whatever makes the user wait. The loading symbol then turns in place of the dot."""
    _spinner = _said = None  # few of them ever need a spinner

    def set_status(self, status: str, text: str) -> None:
        busy = status == "busy"
        said = status, text, COLOR["active" if busy else status]
        if said == self._said:  # a window sets it at every step
            return
        self._said = said
        super().set_status("active" if busy else status, text)
        if busy and self._spinner is None:
            self._spinner = Spinner(12)
            self.layout().insertWidget(0, self._spinner)
        if self._spinner is not None:
            self._spinner.setVisible(busy)
        self._dot.setVisible(not busy)

    def busy(self) -> bool:
        return self._spinner is not None and self._spinner.isVisibleTo(self)


class Working(QtWidgets.QWidget):
    """How far something is that takes a while: a bar, the number, and the button that stops it. Seen only while it works."""
    stopped = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self._bar = QtWidgets.QProgressBar()
        self._bar.setTextVisible(False)
        self._bar.setFixedWidth(200)
        self._percent = label("100 %", "numbers")
        self._percent.ensurePolished()
        self._percent.setMinimumWidth(self._percent.sizeHint().width())
        self._percent.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("Ends this work. Nothing that was recorded is lost")
        self.stop_btn.clicked.connect(lambda: self.stopped.emit())
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        for w in (self._bar, self._percent, self.stop_btn):
            lay.addWidget(w)
        self.hide()

    def beside(self, status: QtWidgets.QWidget) -> QtWidgets.QHBoxLayout:
        """A row with the words of what is done. It keeps its height, so that nothing below it moves."""
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(status, 1)
        row.addWidget(self)
        row.addStrut(SIZE["control_height"])
        return row

    def set(self, part: float | None) -> None:
        """part: 0 to 1. None: nothing is being done."""
        self.setVisible(part is not None)
        if part is not None:
            self._bar.setValue(round(100 * part))
            self._percent.setText(f"{100 * part:.0f} %")

    def text(self) -> str:
        return self._percent.text()


class Status(QtWidgets.QWidget):
    """A status or message line that wraps: the lab StatusDot plus words, at most two lines of them (ShortText).

    set(kind, text) with kind ok, warning, error, idle or active shows the dot; setText(text) shows
    a plain note without a dot. kind "busy", or busy=True: in place of the dot a symbol turns, for whatever makes the user wait. With short=True it is one line that ends in an ellipsis (whole text as
    tooltip); an error is always shown in full. A window may set it at every step: nothing is done if it says that already.
    """

    _said = None

    def __init__(self, kind: str = "", text: str = "", short: bool = False):
        super().__init__()
        self._dot = StatusDot("idle", "")
        self._dot.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self._short = short
        self._label = ElidedLabel(kind="") if short else ShortText(kind="")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._dot)
        self._spinner = None  # few of them ever need one
        lay.addWidget(self._label, 1)
        self.set(kind, text)

    def set(self, kind: str, text: str, busy: bool = False) -> None:
        if kind == "busy":
            kind, busy = "active", True
        said = kind, str(text), busy, COLOR.get(kind)
        if said == self._said:
            return
        restyled, self._said = self._said is None or said[0] != self._said[0], said
        if busy and self._spinner is None:
            self._spinner = Spinner(gap=8)
            self.layout().insertWidget(1, self._spinner)
        if self._spinner is not None:
            self._spinner.setVisible(busy)
        self._dot.setVisible(kind in STATUS_KINDS and not busy)
        if kind in STATUS_KINDS:
            self._dot.set_status(kind, "")
        if restyled:
            set_kind(self._label, "" if kind in STATUS_KINDS else "secondary")
        if self._short:
            self._label.wrap(kind == "error")
        else:
            self._label.show_whole(kind == "error")
        self._label.setText(str(text))

    def setText(self, text: str) -> None:
        self.set("", text)

    def text(self) -> str:
        return self._label.text()

    def busy(self) -> bool:
        return self._spinner is not None and self._spinner.isVisibleTo(self)

    def clear(self) -> None:
        self.set("", "")
