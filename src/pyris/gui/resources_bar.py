"""How busy the computer is, in the top bar: the part of pyRIS, and in brackets the whole computer (engine/resources.py)."""

from __future__ import annotations

from html import escape
from pathlib import PureWindowsPath

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine.resources import WATCHER, Use, drive_of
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


def free_space(free: dict) -> str:
    """{folder: (free, all bytes of its drive), or None if it cannot be reached}. Each drive once. More than one: two rows, and a second
    column from the third on. Of more than four, those with the least space."""
    drives = {}
    for folder, space in free.items():
        drives[PureWindowsPath(folder).drive.upper() or folder] = (drive_name(folder), space)
    if len(drives) > 4:
        fullest = sorted(drives, key=lambda d: (drives[d][1] or (0,))[0])[:4]
        drives = {d: v for d, v in drives.items() if d in fullest}
    cells = [(name if len(name) <= 8 else name[:7] + "…", "–" if space is None else f"{space[0] / 1e9:,.0f} GB",
              space is None or 1 - space[0] / space[1] >= ALARM) for name, space in drives.values()]
    if len(cells) == 1:
        return red_if(cells[0][2], cells[0][1])
    rows = ["", ""]
    for c in range(0, len(cells), 2):
        column = cells[c:c + 2]
        wide = [max(len(cell[k]) for cell in column) for k in (0, 1)]
        for row, (name, size, full) in enumerate(column):
            rows[row] += 2 * GAP * (c > 0) + red_if(full, escape(f"{name:{GAP}<{wide[0]}} {size:{GAP}>{wide[1]}}"))
    return "<br>".join(rows)


def words(use: Use | None, folders) -> list[tuple[str, str, str]]:
    """(name, value as rich text, line of the tooltip) of each."""
    if use is None:
        return [(name, "–", "") for name in ("CPU", "RAM", "Swap", *(["Disk write", "Disk free"] if folders else []))]
    out = [("CPU", red_if(use.cpu >= ALARM, f"{percent(use.cpu_own)} {in_all(percent(use.cpu))}"),
            f"CPU: {percent(use.cpu_own).strip(GAP)} by pyRIS, {percent(use.cpu).strip(GAP)} in all, of all {use.cores} cores together"),
           ("RAM", red_if(use.ram[0] >= ALARM * use.ram[1], f"{percent(use.ram_own / use.ram[1])} {in_all(percent(use.ram[0] / use.ram[1]))}"),
            f"RAM: {gb(use.ram_own)} by pyRIS, {gb(use.ram[0])} in all, of {gb(use.ram[1])}")]
    promised = f"RAM and swap together (committed): {gb(use.committed_own)} by pyRIS, {gb(use.committed[0])} in all, of {gb(use.committed[1])}"
    if use.swap[1]:
        out.append(("Swap", red_if(use.swap[0] >= ALARM * use.swap[1], in_all(percent(use.swap[0] / use.swap[1]))),
                    f"Swap (page file): {gb(use.swap[0])} in all, of {gb(use.swap[1])}. The system does not say how much is by pyRIS.\n{promised}"))
    else:
        out.append(("Swap", "none", f"Swap: this computer has no page file.\n{promised}"))
    drives = {d: use.drives[d] for d in sorted({d for d in map(drive_of, folders) if d}) if d in use.drives}
    if drives:
        lines = [f"Written: {speed(use.written_own).strip(GAP)} MB/s by pyRIS, to all drives"]
        lines += [f"Drive {d} {speed(wrote).strip(GAP)} MB/s written and {speed(got).strip(GAP)} MB/s read in all, "
                  f"busy {percent(busy).strip(GAP)} of the time" for d, (busy, got, wrote) in drives.items()]
        out.append(("Disk write", red_if(max(d[0] for d in drives.values()) >= ALARM,
                                         f"{speed(use.written_own)} {in_all(speed(sum(d[2] for d in drives.values())))} MB/s"), "\n".join(lines)))
    elif folders:  # a network folder
        out.append(("Disk write", f"{speed(use.written_own)} MB/s", f"Written: {speed(use.written_own).strip(GAP)} MB/s by pyRIS"))
    if folders:
        free = {f: use.free.get(f) for f in dict.fromkeys(map(str, folders))}
        out.append(("Disk free", free_space(free), "\n".join(
            f"Free for recordings in {f}: " + ("cannot be reached" if v is None else f"{v[0] / 1e9:,.0f} of {v[1] / 1e9:,.0f} GB") for f, v in free.items())))
    return out


class ResourcesBar(QtWidgets.QWidget):
    """folders(): where the recordings go now. A value that has no room is left out, from the right; the tooltip has all."""

    NAMES = ("CPU", "RAM", "Swap", "Disk write", "Disk free")

    def __init__(self, folders):
        super().__init__()
        self._folders = folders
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["padding"])
        lay.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Preferred)
        self.parts, self.values, self._wanted = {}, {}, set()
        for name in self.NAMES:
            part = QtWidgets.QWidget()
            row = QtWidgets.QHBoxLayout(part)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(5)
            row.addWidget(theme.label(name))
            self.values[name] = theme.label("–", "numbers")
            self.values[name].setTextFormat(QtCore.Qt.TextFormat.RichText)
            row.addWidget(self.values[name])
            lay.addWidget(part)
            self.parts[name] = part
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
            + (f". pyRIS runs as {use.processes} processes" if use and use.processes > 1 else ""), *lines, "Red: 90 % or more in all, a drive that is busy or full to that extent, or one that cannot be reached."]) if lines else "No values yet")
        self._wanted = {name for name, *_ in shown}
        self._fit()
        self.updateGeometry()

    def _needs(self, names) -> int:
        widths = [self.parts[n].sizeHint().width() for n in names]
        return sum(widths) + self.layout().spacing() * max(0, len(widths) - 1)

    def _fit(self) -> None:
        names = [n for n in self.NAMES if n in self._wanted]
        while names and self._needs(names) > self.width():
            names.pop()
        for name, part in self.parts.items():
            part.setVisible(name in names)

    def sizeHint(self):
        return QtCore.QSize(self._needs([n for n in self.NAMES if n in self._wanted]), super().sizeHint().height())

    def minimumSizeHint(self):
        return QtCore.QSize(0, 0)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()
