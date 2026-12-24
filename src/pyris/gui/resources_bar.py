"""How busy the computer is, in the top bar: the part of pyRIS, and in brackets the whole computer (engine/resources.py)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine.resources import WATCHER, Use, drive_of
from . import theme

GAP = "\u2007"  # as wide as a digit, so that nothing moves when a number gets longer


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


def words(use: Use | None, folders) -> list[tuple[str, str, str]]:
    """(name, value, line of the tooltip) of each."""
    if use is None:
        return [(name, "–", "") for name in ("CPU", "RAM", "Swap", *(["Disk write", "Disk free"] if folders else []))]
    out = [("CPU", f"{percent(use.cpu_own)} {in_all(percent(use.cpu))}",
            f"CPU: {percent(use.cpu_own).strip(GAP)} by pyRIS, {percent(use.cpu).strip(GAP)} in all, of all {use.cores} cores together"),
           ("RAM", f"{percent(use.ram_own / use.ram[1])} {in_all(percent(use.ram[0] / use.ram[1]))}",
            f"RAM: {gb(use.ram_own)} by pyRIS, {gb(use.ram[0])} in all, of {gb(use.ram[1])}")]
    promised = f"RAM and swap together (committed): {gb(use.committed_own)} by pyRIS, {gb(use.committed[0])} in all, of {gb(use.committed[1])}"
    if use.swap[1]:
        out.append(("Swap", in_all(percent(use.swap[0] / use.swap[1])),
                    f"Swap (page file): {gb(use.swap[0])} in all, of {gb(use.swap[1])}. The system does not say how much is by pyRIS.\n{promised}"))
    else:
        out.append(("Swap", "none", f"Swap: this computer has no page file.\n{promised}"))
    drives = {d: use.drives[d] for d in sorted({d for d in map(drive_of, folders) if d}) if d in use.drives}
    if drives:
        lines = [f"Written: {speed(use.written_own).strip(GAP)} MB/s by pyRIS, to all drives"]
        lines += [f"Drive {d} {speed(wrote).strip(GAP)} MB/s written and {speed(got).strip(GAP)} MB/s read in all, "
                  f"busy {percent(busy).strip(GAP)} of the time" for d, (busy, got, wrote) in drives.items()]
        out.append(("Disk write", f"{speed(use.written_own)} {in_all(speed(sum(d[2] for d in drives.values())))} MB/s", "\n".join(lines)))
    elif folders:  # a network folder
        out.append(("Disk write", f"{speed(use.written_own)} MB/s", f"Written: {speed(use.written_own).strip(GAP)} MB/s by pyRIS"))
    if folders:
        free = {f: use.free.get(f) for f in dict.fromkeys(map(str, folders))}
        known = [v for v in free.values() if v is not None]
        value = f"{min(known) / 1e9:,.0f} GB" if len(known) == len(free) else "–"
        out.append(("Disk free", value, "\n".join(
            f"Free for recordings in {f}: " + ("cannot be reached" if v is None else f"{v / 1e9:,.0f} GB") for f, v in free.items())))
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
            + (f". pyRIS runs as {use.processes} processes" if use and use.processes > 1 else ""), *lines]) if lines else "No values yet")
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
