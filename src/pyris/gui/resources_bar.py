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


def drive_name(folder: str) -> str:
    """"D:", or the name of the share for a network folder."""
    drive = PureWindowsPath(folder).drive
    return drive.upper() if len(drive) == 2 else drive.rstrip("\\").rsplit("\\", 1)[-1] or folder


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


def cells(use: Use | None, folders) -> dict[str, list[tuple[str, bool, str]]]:
    """name: [(value, red, tooltip)]. Of the disks one for each drive. A drive says its name only in the tooltip, and when it is red."""
    if use is None:
        return {name: [("–", False, "")] for name in ("CPU", "RAM", *(["Disk write", "Disk free"] if folders else []))}
    out = {"CPU": [(f"{percent(use.cpu_own)} {in_all(percent(use.cpu))}", use.cpu >= ALARM,
                    f"CPU: {percent(use.cpu_own).strip(GAP)} by pyRIS, {percent(use.cpu).strip(GAP)} in all, of all {use.cores} cores together")],
           "RAM": [(f"{percent(use.ram_own / use.ram[1])} {in_all(percent(use.ram[0] / use.ram[1]))}", use.ram[0] >= ALARM * use.ram[1],
                    f"RAM: {gb(use.ram_own)} by pyRIS, {gb(use.ram[0])} in all, of {gb(use.ram[1])}")]}
    if not folders:
        return out
    out["Disk write"], out["Disk free"] = [], []
    free = {f: use.free.get(f) for f in dict.fromkeys(map(str, folders))}
    for d, (name, space) in drives_of(free).items():
        here = name if len(name) <= 8 else name[:7] + "…"
        if d in use.drives:
            busy, got, wrote = use.drives[d]
            red = busy >= ALARM
            out["Disk write"].append((f"{here} {speed(wrote).strip(GAP)} MB/s" if red else f"{speed(wrote)} MB/s", red,
                                      f"Disk {name} {speed(wrote).strip(GAP)} MB/s written and {speed(got).strip(GAP)} MB/s read by all programs, "
                                      f"busy {percent(busy).strip(GAP)} of the time"))
        else:
            out["Disk write"].append(("–", False, f"Disk {name} write speed not known for this kind of drive"))
        saves = "\n".join(f"Recordings go to {f}" for f in free if (PureWindowsPath(f).drive.upper() or f) == d)
        if space is None:
            out["Disk free"].append((f"{here} –", True, f"Disk {name} cannot be reached\n{saves}"))
        else:
            full = 1 - space[0] / space[1]
            out["Disk free"].append((f"{here + ' ' if full >= ALARM else ''}{space[0] / 1e9:,.0f} GB", full >= ALARM,
                                     f"Disk {name} {space[0] / 1e9:,.0f} of {space[1] / 1e9:,.0f} GB free, {percent(full).strip(GAP)} full\n{saves}"))
    return out


class ResourcesBar(QtWidgets.QWidget):
    """folders(): where the recordings go now. What has no room is left out, from the right; the tooltip beside the values has all."""

    PARTS = (("CPU", "RAM"), ("Disk write",), ("Disk free",))  # what stands in one part is one above the other

    def __init__(self, folders):
        super().__init__()
        self._folders = folders
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["padding"])
        lay.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Preferred)
        self.parts, self.values, self._wanted, self._alone = {}, {}, [], {}
        for names in self.PARTS:
            part = QtWidgets.QWidget()
            grid = QtWidgets.QGridLayout(part)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(SIZE["padding"])
            grid.setVerticalSpacing(0)
            alone = len(names) == 1
            for row, name in enumerate(names):
                grid.addWidget(theme.label(name), row, 0, 2 if alone else 1, 1)
                self.values[name] = []
                for i in range(4 if alone else 1):  # two rows, then a second column
                    value = theme.label("", "numbers")
                    value.setTextFormat(QtCore.Qt.TextFormat.RichText)
                    value.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                    value.setVisible(False)
                    grid.addWidget(value, row + i % 2, 1 + i // 2)
                    self.values[name].append(value)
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
        shown = cells(use, folders)
        for name, values in self.values.items():
            alone = len(shown.get(name, ())) == 1
            if len(values) > 1 and alone != self._alone.get(name):  # one number stands in the middle of the two rows
                self._alone[name] = alone
                values[0].parentWidget().layout().addWidget(values[0], 0, 1, 2 if alone else 1, 1)
            for i, value in enumerate(values):
                text, red, tip = shown[name][i] if i < len(shown.get(name, ())) else ("", False, "")
                text = theme.alarm(escape(text)) if red else escape(text)
                if value.text() != text:
                    value.setText(text)
                value.setVisible(bool(text))
                value.setToolTip(f"{tip}\nRed: 90 % or more" if red and "cannot" not in tip else tip)
        self.setToolTip("\n".join([
            "The part of pyRIS, in brackets the whole computer"
            + (f". pyRIS runs as {use.processes} processes" if use.processes > 1 else ""),
            *(tip for of_one in shown.values() for *_, tip in of_one),
            "Red: 90 % or more in all, a disk that is busy or full to that extent, or one that cannot be reached."]) if use else "No values yet")
        self._wanted = [names for names in self.PARTS if shown.keys() >= set(names)]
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
