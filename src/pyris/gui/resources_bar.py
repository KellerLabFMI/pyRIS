"""How busy the computer is, in the top bar: the part of pyRIS, and in brackets the whole computer (engine/resources.py)."""

from __future__ import annotations

from html import escape
from pathlib import PureWindowsPath

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine.resources import WATCHER, Use
from . import theme

ALARM = 0.895  # shown as 90 %. From here on a value is red: frames may get lost, or the next recording may not fit
GAP = "\u00a0"  # as wide as a digit in this font, so that nothing moves when a number gets longer; rich text keeps it


def percent(share: float) -> str:
    return f"{min(100, round(100 * share)):{GAP}>2} %"


def gb(size: float) -> str:
    return f"{size / 1e9:,.1f} GB"


def speed(per_s: float) -> str:
    return f"{per_s / 1e6:{GAP}>4,.0f}"


def in_all(text: str) -> str:
    """In brackets, with the empty places before them."""
    number = text.lstrip(GAP)
    return GAP * (len(text) - len(number)) + f"({number})"


def red_if(on: bool, text: str) -> str:
    return theme.alarm(text) if on else text


def drive_name(folder: str) -> str:
    """"D:", or the name of the share for a network folder."""
    drive = PureWindowsPath(folder).drive
    return drive.rstrip("\\").rsplit("\\", 1)[-1] or folder


def drives_of(free: dict) -> dict:
    """{folder: (free, all bytes of its drive), or None if it cannot be reached} to {drive: (name, the same)}, each drive once.
    Of more than four, those with the least space."""
    drives = {}
    for folder, space in free.items():
        drives[PureWindowsPath(folder).drive.upper() or folder] = (drive_name(folder), space)
    if len(drives) > 4:
        fullest = sorted(drives, key=lambda d: (drives[d][1] or (0,))[0])[:4]
        drives = {d: v for d, v in drives.items() if d in fullest}
    return drives


def by_drive(cells) -> str:
    """cells: (name of the drive, value, red). More than one: two rows, and a second column from the third on."""
    if len(cells) == 1:
        return red_if(cells[0][2], cells[0][1])
    rows = ["", ""]
    for c in range(0, len(cells), 2):
        column = [(name if len(name) <= 8 else name[:7] + "…", value, red) for name, value, red in cells[c:c + 2]]
        wide = [max(len(cell[k]) for cell in column) for k in (0, 1)]
        for row, (name, value, red) in enumerate(column):
            rows[row] += 2 * GAP * (c > 0) + red_if(red, escape(f"{name:{GAP}<{wide[0]}} {value:{GAP}>{wide[1]}}"))
    return "<br>".join(rows)


def words(use: Use | None, folders) -> list[tuple[str, str, str]]:
    """(name, value as rich text, line of the tooltip) of each."""
    if use is None:
        return [(name, "–", "") for name in ("CPU", "RAM", *(["Disk write", "Disk free"] if folders else []))]
    out = [("CPU", red_if(use.cpu >= ALARM, f"{percent(use.cpu_own)} {in_all(percent(use.cpu))}"),
            f"CPU: {percent(use.cpu_own).strip(GAP)} by pyRIS, {percent(use.cpu).strip(GAP)} in all, of all {use.cores} cores together"),
           ("RAM", red_if(use.ram[0] >= ALARM * use.ram[1], f"{percent(use.ram_own / use.ram[1])} {in_all(percent(use.ram[0] / use.ram[1]))}"),
            f"RAM: {gb(use.ram_own)} by pyRIS, {gb(use.ram[0])} in all, of {gb(use.ram[1])}")]
    if folders:
        free = {f: use.free.get(f) for f in dict.fromkeys(map(str, folders))}
        drives, busy = drives_of(free), use.drives
        out.append(("Disk write", by_drive([(name, f"{speed(busy[d][2])} MB/s" if d in busy else "–", d in busy and busy[d][0] >= ALARM)
                                            for d, (name, _) in drives.items()]),
                    "\n".join(f"Drive {d} {speed(wrote).strip(GAP)} MB/s written and {speed(got).strip(GAP)} MB/s read by all programs, "
                              f"busy {percent(share).strip(GAP)} of the time" for d, (share, got, wrote) in sorted(busy.items()))
                    or "Disk write: not known for this kind of drive"))
        out.append(("Disk free", by_drive([(name, "–" if space is None else f"{space[0] / 1e9:,.0f} GB",
                                            space is None or 1 - space[0] / space[1] >= ALARM) for name, space in drives.values()]),
                    "\n".join(f"Free for recordings in {f}: " + ("cannot be reached" if v is None else f"{v[0] / 1e9:,.0f} of {v[1] / 1e9:,.0f} GB")
                              for f, v in free.items())))
    return out


class ResourcesBar(QtWidgets.QWidget):
    """folders(): where the recordings go now. A value that has no room is left out, from the right; the tooltip has all."""

    PARTS = (("CPU", "RAM"), ("Disk write",), ("Disk free",))  # what stands in one part is one above the other

    def __init__(self, folders):
        super().__init__()
        self._folders = folders
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["padding"])
        lay.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Preferred)
        self.parts, self.values, self._wanted = {}, {}, []
        for names in self.PARTS:
            part = QtWidgets.QWidget()
            grid = QtWidgets.QGridLayout(part)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(5)
            grid.setVerticalSpacing(0)
            for row, name in enumerate(names):
                grid.addWidget(theme.label(name), row, 0)
                self.values[name] = theme.label("–", "numbers")
                self.values[name].setTextFormat(QtCore.Qt.TextFormat.RichText)
                grid.addWidget(self.values[name], row, 1)
            lay.addWidget(part)
            self.parts[names] = part
        lay.addStretch(1)
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(1000)
        self.refresh()

    def refresh(self) -> None:
        if self.isHidden():
            return
        folders = list(self._folders())
        self.show_use(WATCHER.use(folders), folders)

    def show_use(self, use: Use | None, folders) -> None:
        shown = words(use, folders)
        for name, value, _ in shown:
            if self.values[name].text() != value:
                self.values[name].setText(value)
        lines = [line for *_, line in shown if line]
        self.setToolTip("\n".join([
            "The part of pyRIS, in brackets the whole computer"
            + (f". pyRIS runs as {use.processes} processes" if use and use.processes > 1 else ""), *lines,
            "Red: 90 % or more in all, a drive that is busy or full to that extent, or one that cannot be reached."]) if lines else "No values yet")
        there = {name for name, *_ in shown}
        self._wanted = [names for names in self.PARTS if there.issuperset(names)]
        self._fit()
        self.updateGeometry()

    def _needs(self, parts) -> int:
        widths = [self.parts[names].sizeHint().width() for names in parts]
        return sum(widths) + self.layout().spacing() * max(0, len(widths) - 1)

    def _fit(self) -> None:
        fit = list(self._wanted)
        while fit and self._needs(fit) > self.width():
            fit.pop()
        for names, part in self.parts.items():
            part.setVisible(names in fit)

    def sizeHint(self):
        return QtCore.QSize(self._needs(self._wanted), super().sizeHint().height())

    def minimumSizeHint(self):
        return QtCore.QSize(0, 0)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()
