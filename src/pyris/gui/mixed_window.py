"""A setup that records with several programs at once, such as widefield and two-photon: an overview, and for each of them its own page, which is the whole usual
window with its own engine.

What records by itself beside the setup is a part of it whose rig file says `rig: {beside: shared}` or `separate` (engine/lightpath.py). On a shared
optical path only one of them can be active, which the engines refuse; here the buttons follow. On separate paths they record at the same time, each with
its own stack ID, files and settings; started together means one after the other, not on the same clock. Modules that follow the imaging, such as the
patch clamp, are pages in the window of the setup itself (engine/streams.py). If there are several kinds of imaging, each such page records along with
whichever starts, or with the one that is chosen on it (setting `follows`). With real devices the start trigger of each imaging that is followed has to
reach the board of the page."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtWidgets

from .. import rigs
from ..engine import lightpath, newrig
from ..engine.config import setup_id
from ..engine.auxrec.settings import START_IN
from ..engine.ephys import host
from . import theme
from .together_window import Tile, TogetherWindow


class Follows(theme.ShortCombo):
    """On a page that records along: with which imaging."""

    def __init__(self, window, guest, name: str):
        """window: the MixedWindow; name: the setup of the page."""
        super().__init__(18)
        self.window_, self.guest, self.name = window, guest, name
        self.setAccessibleName("Records along with")
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self.help = ("Which imaging starts the recordings of this page and gives their stack ID; if both record, the one that began first. Its "
                     f"start trigger has to reach {START_IN} of this board")
        self.addItem(f"Follows {'any' if len(window.imaging()) > 2 else 'either'} imaging", host.EITHER)
        for n in window.imaging():
            self.addItem(f"Follows {window.words(n)} only", n)
        self.setCurrentIndex(max(0, self.findData(guest.engine.host.choice)))
        self.activated.connect(lambda _i: window.follow(name, self.currentData()))

    def update_state(self) -> None:
        self.setEnabled(self.guest.engine.state != "recording" and not any(w.engine.state == "recording" for w in self.window_.imaging().values()))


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
        self.called = {name: rigs.program_words(name, rigs.read(path).about) for name, path in rig.programs.items()}
        self.main = rig.engine  # the setup itself, whose window has the pages that record along
        self.follow_boxes: list[Follows] = []
        super().__init__(rig, simulate, user, step)
        for name, why in self.closed_parts.items():
            self.problems.add(f"{self.words(name)} was not opened: {why}")
        for name, tile in self.tiles.items():
            tile.box.setText(self.words(name))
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

    def words(self, name: str) -> str:
        return self.called[name]

    def new_page(self, name: str, cfg: dict):
        boards = ("ephys", "electrodes")
        if name != self.main and self.engines[name] in boards and self.engines[self.main] in boards:  # without imaging the first board leads
            engine = rigs.load_class(self.engines[name])(cfg, main=lambda: self.wins[self.main].engine)
        elif cfg.get("_simulate") and self.engines[name] in ("auxrec", "behaviour") and self.engines[self.main] in boards \
                and self.wins[self.main].engine.cfg["started_by"] == "here":
            engine = rigs.load_class(self.engines[name])(cfg, host.Led(lambda: self.wins[self.main].engine))
        else:
            engine = rigs.load_class(self.engines[name])(cfg)
        engine.meanwhile = lambda: self._look_after(name)
        engine.other_needs = lambda: [*(n for k, w in self.wins.items() if k != name for n in getattr(w.engine, "still_needs", list)()), *self._along(name)]
        if name in self.sharing:
            engine.other_light = lambda: self.light_taken(name)
        return rigs.load_class(self.engines[name], window=True)(engine)

    def page_made(self, name: str, win) -> None:
        self.tiles[name].about = lambda: self._about(name)
        super().page_made(name, win)
        if self.engines[name] in newrig.IMAGING:
            before = win.engine.before_start
            win.engine.before_start = lambda: self._begins(win, before)
            self._connect_pages()
        boards = {n: w for n, w in self.wins.items() if self.engines[n] in ("ephys", "electrodes")}
        if self.main in boards and len(self.units) > 1:
            for n, w in boards.items():
                w.among_boards(lambda n=n: [host.called(self.wins[k].cfg) for k in boards if k in self.wins and (k == self.main) != (n == self.main)] or ["others"])

    # ------------------------------------------------------------------ the pages that record along
    def imaging(self) -> dict:
        """Name -> window of each imaging that is open, if the pages can choose."""
        out = {n: self.wins[n] for n in self.units if n in self.wins and self.engines[n] in newrig.IMAGING}
        return out if self.main in out and len(out) > 1 else {}

    def _followers(self) -> dict:
        """Setup -> window of each page that records along."""
        main = self.wins.get(self.main)
        return {setup_id(Path(g.cfg["_path"])): g for g in (main.guests if main else ()) if isinstance(getattr(g.engine, "host", None), host.Host)}

    def _connect_pages(self) -> None:
        """Again whenever one of the windows was made anew."""
        windows = self.imaging()
        for box in self.follow_boxes:
            box.hide()
            box.deleteLater()
        self.follow_boxes = []
        for name, g in self._followers().items() if windows else ():
            g.engine.host.among({n: w.engine for n, w in windows.items()}, self.wins[self.main].cfg["follows"].get(name, host.EITHER))
            box = Follows(self, g, name)
            g.toolbar.layout().addWidget(box)
            self.follow_boxes.append(box)

    def _reopen(self, name: str) -> None:
        if name == self.main:
            self.follow_boxes = []  # they go with its window
        super()._reopen(name)

    def follow(self, name: str, choice: str) -> None:
        self.wins[self.main].cfg["follows"][name] = choice
        self._followers()[name].engine.host.among({n: w.engine for n, w in self.imaging().items()}, choice)

    def _along(self, name: str) -> list[tuple]:
        """What the boards of the page ephys will write while this one records. The window of the setup itself asks them by itself."""
        return self.wins[self.main].ephys.needs_of(self.wins[name]) if name != self.main and name in self.imaging() else []

    def _begins(self, win, before) -> None:
        """This imaging is about to give its start trigger."""
        for g in self._followers().values():
            g.engine.host.begins(win.engine)
        before()
        if self.imaging() and win is not self.wins[self.main]:  # a board can be the main one, and starts before the images
            self.wins[self.main].starter.start_board(win.engine)

    def _tick(self) -> None:
        super()._tick()
        for box in self.follow_boxes:
            box.update_state()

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
                and (name == "stop_btn" or not self.light_taken(n)) and not (name == "rec_btn" and self._waits_for_main(w))]

    def _waits_for_main(self, win) -> bool:
        """A board that records along with the first one: its own button would make another recording."""
        return getattr(win.engine, "main", None) is not None and win.engine.cfg["started_by"] == "trigger"

    def ask_before_closing(self):
        recording = [self.words(n) for n, w in self.wins.items() if any(x.engine.state == "recording" for x in w.windows)]
        return ("Recording", f"{', '.join(recording)}: recording. Stop and quit?") if recording else None
