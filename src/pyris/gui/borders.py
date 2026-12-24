"""Panels beside or above each other with borders between them that can be dragged.

A column that the page gives a size keeps it, the others share the rest. All sizes are worked out from these few numbers and from what
is on the screen just now, never from the sizes before: so a panel that was hidden, or in its own window, comes back to its old size.
cfg["display"]["borders"] keeps what the user has dragged (see Detacher.store).
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from . import theme

Qt = QtCore.Qt
SIDE, UP = Qt.Orientation.Horizontal, Qt.Orientation.Vertical  # beside each other, above each other


def shared(total: int, parts: list) -> list[int]:
    """total px for parts of (share, least, most): in proportion, as far as the limits allow."""
    out, free, left = [0] * len(parts), list(range(len(parts))), float(total)
    while free:
        whole = sum(parts[i][0] for i in free) or 1.0
        want = {i: left * parts[i][0] / whole for i in free}
        held = {i: min(max(v, parts[i][1]), parts[i][2]) for i, v in want.items()}
        over = sum(held.values()) - left
        fixed = [i for i in free if (held[i] - want[i]) * over > 0] if abs(over) > 1e-6 else free
        for i in fixed:
            out[i] = held[i]
            left -= held[i]
        free = [i for i in free if i not in fixed]
    ends = [round(sum(out[:i + 1])) for i in range(len(out))]
    return [b - a for a, b in zip([0, *ends], ends)]


class _Handle(QtWidgets.QSplitterHandle):
    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setToolTip("Drag to change the sizes. Double click: back to the usual sizes")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)  # painted again when the mouse comes and goes

    def mouseDoubleClickEvent(self, ev):
        self.splitter().set_moved([])

    def paintEvent(self, _ev):
        t, p = theme.current(), QtGui.QPainter(self)
        r = QtCore.QRect(0, 0, 2, 32) if self.orientation() == SIDE else QtCore.QRect(0, 0, 32, 2)
        r.moveCenter(self.rect().center())
        p.fillRect(r, QtGui.QColor(t.text2 if self.underMouse() else t.border))


class Borders(QtWidgets.QSplitter):
    """name: what the settings call it, one of a kind on its page."""

    def __init__(self, orientation, name: str):
        super().__init__(orientation)
        self.border_name = name
        self.setChildrenCollapsible(False)
        self.setHandleWidth(SIZE["gap"])
        self.setOpaqueResize(False)  # a line follows the mouse: a new layout of the window at each step takes up to 0.2 s
        self._usual = []  # of each widget: share of the rest, or 0; its size in px, or None for what it asks for
        self._moved = []  # of each widget, once dragged: size in px, or share (1 or less); 0: as usual
        self._put = {}  # number of the widget: px, as last seen
        self._rest = None  # the one that got what nobody else could take
        self.splitterMoved.connect(self._dragged)

    def createHandle(self):
        return _Handle(self.orientation(), self)

    def add(self, w, size: int | None = None, share: float = 0, least: int | None = None, at: int | None = None):
        """share: of the rest, in proportion to the others. Otherwise size px, or what it asks for, and never less than least (the
        size itself if it is not given). at: before which one, instead of the last."""
        if size:
            least = least or size
            w.setMinimumWidth(least) if self.orientation() == SIDE else w.setMinimumHeight(least)
        at = self.count() if at is None else at
        self._usual.insert(at, (share, size))
        self.insertWidget(at, w)
        for i in range(at, self.count()):  # Qt puts each new one below the others; then Detacher.find would count them from the last to the first
            self.widget(i).raise_()
        return w

    def set_share(self, w, share: float) -> None:
        """Another share from now on; 0: only what it asks for."""
        i = self.indexOf(w)
        if i >= 0 and self._usual[i][0] != share:
            self._usual[i] = share, self._usual[i][1]
            self.arrange()

    # ------------------------------------------------------------------ the sizes
    def _along(self, size: QtCore.QSize) -> int:
        return size.width() if self.orientation() == SIDE else size.height()

    def _limits(self, w) -> tuple[int, int]:
        """As Qt sees them."""
        hint, policy = w.minimumSizeHint(), w.sizePolicy()
        policy = policy.horizontalPolicy() if self.orientation() == SIDE else policy.verticalPolicy()
        if not policy.value & QtWidgets.QSizePolicy.PolicyFlag.ShrinkFlag.value:
            hint = hint.expandedTo(w.sizeHint())
        most = self._along(w.maximumSize())
        return min(self._along(w.minimumSize()) or max(0, self._along(hint)), most), most

    def _share(self, i) -> float:
        """0: it does not share the rest."""
        moved = self._moved[i] if i < len(self._moved) else 0
        return moved if 0 < moved <= 1 and self._usual[i][0] else self._usual[i][0] / (sum(s for s, _ in self._usual) or 1)

    def _px(self, i) -> int:
        moved = self._moved[i] if i < len(self._moved) else 0
        w = self.widget(i)
        return int(moved) if moved > 1 else self._usual[i][1] or self._along(w.sizeHint())

    @staticmethod
    def _is_note(w) -> bool:
        """It stands for a panel that is in its own window."""
        return getattr(w, "stands_for_part", False)

    def arrange(self):
        there = [i for i in range(self.count()) if not self.widget(i).isHidden()]
        if not there or len(self._usual) != self.count():  # while a widget is changed for another
            return
        total = self._along(self.contentsRect().size()) - self.handleWidth() * (len(there) - 1)
        limits = {i: self._limits(self.widget(i)) for i in there}
        filling = [i for i in there if self._share(i) and not self._is_note(self.widget(i))]
        put = {}
        for i in there:
            if i not in filling:
                w = self.widget(i)
                put[i] = min(max(self._along(w.sizeHint()) if self._is_note(w) else self._px(i), limits[i][0]), limits[i][1])
        rest = total - sum(put.values())
        for i in reversed(list(put)):  # a low or narrow window
            less = min(put[i] - limits[i][0], max(0, sum(limits[k][0] for k in filling) - rest))
            put[i] -= less
            rest += less
        self._rest = None
        if filling:
            put.update(zip(filling, shared(rest, [(self._share(i), *limits[i]) for i in filling])))
        else:
            self._rest = next((i for i in there if self._is_note(self.widget(i))), there[-1])
            put[self._rest] += rest
        now = self.sizes()
        if any(now[i] != px for i, px in put.items()):
            self.setSizes([put.get(i, 0) for i in range(self.count())])
            now = self.sizes()
        self._put = {i: now[i] for i in there}

    def _dragged(self, *_):
        now = self.sizes()
        changed = {i for i, px in self._put.items() if now[i] != px}
        self._put = {i: now[i] for i in self._put}
        moved = [self._moved[i] if i < len(self._moved) else 0 for i in range(self.count())]
        filling = [i for i in self._put if self._share(i) and not self._is_note(self.widget(i))]
        if len(changed & set(filling)) > 1:  # what they have together stays, also for those that are not there now
            for i in range(self.count()):
                moved[i] = self._share(i) or moved[i]
            whole, px = sum(moved[i] for i in filling), sum(now[i] for i in filling)
            for i in filling:
                moved[i] = round(whole * now[i] / px, 4)
        for i in changed - set(filling) - {self._rest}:
            if not self._is_note(self.widget(i)):
                moved[i] = now[i]
        self._moved = moved

    def moved(self) -> list:
        """What was dragged, for the settings. Empty: everything as usual."""
        return list(self._moved) if any(self._moved) else []

    def set_moved(self, sizes):
        self._moved = [x if isinstance(x, (int, float)) and x > 0 else 0 for x in sizes]
        self.arrange()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.arrange()

    def event(self, ev):
        done = super().event(ev)
        if ev.type() == QtCore.QEvent.Type.LayoutRequest:  # one of them appeared, went or asks for another size
            self.arrange()
        return done
