"""A setup that records with several programs at once, such as widefield and two-photon: an overview, and for each of them its own page, which is the whole usual
window with its own engine.

What records by itself beside the setup is a part of it whose rig file says `rig: {beside: shared}` or `separate` (engine/lightpath.py). On a shared
optical path only one of them can be active, which the engines refuse; here the buttons follow. On separate paths they record at the same time, each with
its own stack ID, files and settings; started together means one after the other, not on the same clock. Modules that follow the imaging, such as the
patch clamp, are pages in the window of the setup itself (engine/streams.py)."""

from __future__ import annotations

from PySide6 import QtWidgets

from .. import rigs
from ..engine import lightpath
from ..engine.ephys import host
from . import theme
from .together_window import Tile, TogetherWindow


class _Path(QtWidgets.QWidget):
    """Whether this program can be active now."""

    def __init__(self, about):
        super().__init__()
        self.about = about
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.path, self.now = theme.label("", wrap=True), theme.Status(short=True)
        lay.addWidget(self.path)
        lay.addWidget(self.now)
        lay.addStretch(1)

    def draw(self) -> None:
        words, taken, busy = self.about()
        self.path.setText(words)
        self.now.set(*(("warning", taken) if taken else ("active", f"In use: {busy}") if busy else ("ok", "Can be started")))


class _Tile(Tile):
    about = None  # set by the window before the engine is shown

    def __init__(self, name: str):
        super().__init__(name)
        self.box.setText(MixedWindow.words(name))

    def make_view(self, engine) -> QtWidgets.QWidget:
        return _Path(self.about)


class MixedWindow(TogetherWindow):
    TILE = _Tile
    SHARED_VR = False  # it is in the window of the setup itself
    ALL = "Overview"
    BUTTONS = (("rec_btn", "Record", "record", "Record with everything that is ticked, each with its own settings and its own stack ID, one after the other"),
               ("live_btn", "Live", "crosshair", "Live view of everything that is ticked; nothing is saved"),
               ("stop_btn", "Stop", "stop", "Stop everything that is ticked"))

    def __init__(self, rig, simulate: bool, user: str | None = None, step=lambda words: None):
        known = rigs.rigs()
        self.engines = {rig.engine: rig.engine, **{name: known[f"{rig.id} {name}"].engine for name in rig.beside}}
        self.sharing = [rig.engine, *(name for name in rig.beside if lightpath.path_of(known[f"{rig.id} {name}"].about["beside"]) == lightpath.SHARED)]
        # one whose wiring is not checked stays closed: never simulated devices beside real ones
        self.closed_parts = {name: why for name in rig.beside if (why := host.why_not(known[f"{rig.id} {name}"], simulate))}
        super().__init__(rig, simulate, user, step)
        for name, why in self.closed_parts.items():
            self.problems.add(f"{self.words(name)} was not opened: {why}")
        for k, name in enumerate(n for n in self.sharing if n in self.tiles):
            self.tiles[name].box.setChecked(k == 0)
            self.tiles[name].box.toggled.connect(lambda on, n=name: self._ticked(n, on))
        self.tabs.setCurrentIndex(1)

    def _build_overview(self):
        w = super()._build_overview()
        w.layout().setStretch(w.layout().count() - 1, 0)  # there are no images: the tiles are as high as their words
        w.layout().addStretch(1)
        return w

    def units_of(self, rig) -> dict:
        return {name: path for name, path in rig.programs.items() if name not in self.closed_parts}

    @staticmethod
    def words(name: str) -> str:
        said = rigs.ENGINE_NAMES.get(name, name)
        return said[0].upper() + said[1:]

    def new_page(self, name: str, cfg: dict):
        engine = rigs.load_class(self.engines[name])(cfg)
        engine.meanwhile = lambda: self._look_after(name)
        engine.other_needs = lambda: [n for k, w in self.wins.items() if k != name for n in getattr(w.engine, "still_needs", list)()]
        if name in self.sharing:
            engine.other_light = lambda: self.light_taken(name)
        return rigs.load_class(self.engines[name], window=True)(engine)

    def page_made(self, name: str, win) -> None:
        self.tiles[name].about = lambda: self._about(name)
        super().page_made(name, win)

    # ------------------------------------------------------------------ the optical path
    def _others(self, name: str) -> list:
        return [n for n in self.sharing if n != name and n in self.units] if name in self.sharing else []

    def light_taken(self, name: str) -> str:
        """Why this one has to stay dark now, or an empty text."""
        return lightpath.taken({self.words(n): self.wins[n].engine for n in self._others(name) if n in self.wins})

    def _about(self, name: str) -> tuple[str, str, str]:
        others = ", ".join(map(self.words, self._others(name)))
        return (f"Shares its optical path with {others}: only one of them can be active." if others else
                "It has an optical path or devices of its own and can record while the others do."), self.light_taken(name), \
            getattr(self.wins[name].engine, "light_in_use", "") if name in self.wins else ""

    def _ticked(self, name: str, on: bool) -> None:
        for other in self._others(name) if on else ():
            self.tiles[other].box.setChecked(False)

    def _ready_for(self, name: str) -> list:
        """Not all have each button: an auxiliary recorder only listens."""
        return [w for n, w in self.chosen().items() if (b := getattr(w, name, None)) is not None and b.isEnabled()
                and (name == "stop_btn" or not self.light_taken(n))]

    def ask_before_closing(self):
        recording = [self.words(n) for n, w in self.wins.items() if any(x.engine.state == "recording" for x in w.windows)]
        return ("Recording", f"{', '.join(recording)}: recording. Stop and quit?") if recording else None
