"""Spine by me in a VR headset. While somebody plays there, the page only shows this panel: how to connect is in the window that the hologram uses, too
(twophoton/headset_window.py), and what is seen and done in the headset is in engine/quests/vr.py.

The page asks `follow` with its timer. What takes longer than a moment, to bring a dendrite into the form that the headset gets, is done in a thread."""

from __future__ import annotations

import itertools
import threading
from dataclasses import replace
from xml.etree import ElementTree

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ...engine.quests import vr
from ...engine.quests.desk import RESTS, ROUND
from ...engine.quests.shapes import SPINE_SHAPES
from ...engine.twophoton import headset, solid
from ...engine.twophoton.hologram import Look
from .. import theme
from ..twophoton.headset_window import STEPS, HeadsetWindow

TITLE = "Spine by me in a VR headset"
HOW = ("Enter the code, then choose Show it on black. Put the tip of a controller to a mark: trigger, it is a spine; A or X, it is none; B or Y, not clear. Hold the "
       "trigger to move a mark. Where none is, the trigger adds one. The grip holds the dendrite. The panel to the right of it has the shapes of the spines and the rest.")
SHOWS = "The headset shows this image."
REBUILT = "Solid shapes in place of the images: the dendrite, and all marks that you have not said are none. They are made from the clearest images"
AUTO = (0.0, 1 / vr.SPAN, 1.0)  # limits and gamma: white is what is white on the screen at first
_number = itertools.count(1)


def _drawing(name: str) -> str:
    """The lines of an icon as one path."""
    root = ElementTree.fromstring((theme.OWN_ICONS / f"{name}.svg").read_bytes())
    out = []
    for e in root:
        if e.tag.endswith("circle"):
            x, y, r = (float(e.get(k)) for k in ("cx", "cy", "r"))
            out.append(f"M{x - r},{y} A{r},{r} 0 1 1 {x + r},{y} A{r},{r} 0 1 1 {x - r},{y} Z")
        else:
            out.append(e.get("d"))
    return " ".join(out)


KINDS = tuple((shape.name, _drawing(f"spine-{shape.name.lower()}")) for shape in SPINE_SHAPES)


class InVr(QtCore.QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page, self.on = page, False
        self.window: HeadsetWindow | None = None
        self.panel = self._build()
        self._play = self._piece = self._shown = None  # that is in the headset; what is shown of it; all that was told to the page there
        self._key, self._how = "", ()  # of the marks; how it is shown
        self._making, self._made = False, []  # a thread is at work; what it brings: (play, how, piece or error, its solid shapes or None)
        self._solid = self._rebuilt = None  # (scene of the dendrites, of the spines), if they are shown; what makes them
        self._limits, self._auto, self._way = AUTO, True, "brightest"
        self._error = ""
        self._wish = self._edit = 0  # numbers of the last ones that are done
        self._told = None  # the offer that knows all this
        self._words = ()

    def _build(self) -> theme.Panel:
        p = theme.Panel("In the headset")
        p.detachable = False
        self.status = theme.Status()
        p.body.addWidget(self.status)
        self.counts = theme.label("", wrap=True)
        p.body.addWidget(self.counts)
        self.longer = QtWidgets.QCheckBox("Longer dendrites")
        self.longer.setToolTip("Up to about 44 µm of a dendrite in one piece, with all its marks, in place of single images. They are made of your z series when you choose this, "
                               "which can take a minute")
        self.longer.toggled.connect(lambda _on: self.on and self.page._use())
        p.body.addWidget(self.longer)
        self.rebuild = QtWidgets.QCheckBox("Reconstruction")
        self.rebuild.setToolTip(REBUILT)
        p.body.addWidget(self.rebuild)
        switches = self.page.board.switches
        self.choices = {"long": self.longer, "solid": self.rebuild, "sharp": switches.sharp, "flat": switches.flat, "short": switches.short_z}  # they are in the headset as well
        for box in (switches.sharp, switches.flat, switches.short_z):  # the same choices as for 3D
            mine = QtWidgets.QCheckBox(box.text())
            mine.setToolTip(box.toolTip())
            mine.setChecked(box.isChecked())
            mine.toggled.connect(box.setChecked)
            box.toggled.connect(mine.setChecked)
            p.body.addWidget(mine)
        row = QtWidgets.QHBoxLayout()
        self.show_btn = QtWidgets.QPushButton("Address and code")
        self.show_btn.setToolTip("The window that says how to connect the headset. To leave VR, close it or press the button beside this one")
        self.show_btn.clicked.connect(lambda: self.window.open())
        self.leave_btn = QtWidgets.QPushButton("Back to the screen")
        self.leave_btn.setToolTip("What was answered in this image stays, and you go on with the rest of it. A longer dendrite is put back")
        self.leave_btn.clicked.connect(self.leave)
        row.addWidget(self.show_btn)
        row.addStretch(1)
        row.addWidget(self.leave_btn)
        p.body.addLayout(row)
        p.hide()
        return p

    @property
    def wants_long(self) -> bool:
        return self.on and self.longer.isChecked()

    # ------------------------------------------------------------------ begin and end
    def begin(self) -> None:
        self.on = True
        self._play = self._told = None
        if self.window is None:
            self.window = HeadsetWindow(self.page, TITLE, (*STEPS[:2], HOW), SHOWS)
            self.window.finished.connect(lambda _code: self.leave())
        self.window.open()

    def leave(self) -> None:
        """Somebody wants to go on at the screen."""
        if self.on:
            self.page.board.switches.three.setChecked(True)  # it calls end()

    def end(self) -> None:
        self.on = False
        self._play = self._piece = self._shown = None
        if self.window is not None:
            self.window.close()

    def stop(self) -> None:
        """The program closes."""
        self.on = False
        if self.window is not None:
            self.window.stop()

    # ------------------------------------------------------------------ while it is there, from the timer of the page
    def follow(self) -> None:
        offer, waits = self.window.offer, self.page.resting
        if offer is not None and not waits:
            self._take(offer)
        if not self.on:
            return
        play = self.page.play
        if not waits:
            self._bring(play)
        shown = None if waits or offer is None else self._what(play, offer)
        self.window.follow(waits, shown)
        self._say(play, waits)

    def _take(self, offer) -> None:
        for edit in offer.take_edits():
            self._edit, self._words = edit["id"], ()
            if edit["what"] == "choice":  # of no image
                if edit["key"] in self.choices:
                    self.choices[edit["key"]].setChecked(edit["on"])
                continue
            if self._piece is None or edit["of"] != self._key or self.page.play is not self._play:
                continue  # of an image that is over
            end = vr.do(self._play, self._piece, edit)
            if end:
                self._piece = self._solid = None
                self.page.skip() if end == "skip" else self.page._went_on()
        wishes = offer.take_wishes()
        if wishes is not None:
            self._way = wishes.get("way", self._way)
            for limits in wishes["channels"].values():
                self._auto, self._limits = limits is None, limits or AUTO
            self._wish, self._words = wishes["done"], ()

    def _bring(self, play) -> None:
        """The image of the page, as it is chosen now, into the form for the headset."""
        s = self.page.board.switches
        how = ("deconvolved" if s.sharp.isChecked() else "averaged"), s.flat.isChecked(), s.short_z.isChecked()
        shapes_too = play is not None and self.rebuild.isChecked() and vr.can_be_solid(play.q)
        how = *how, tuple((k, play.place_of(k)) for k in vr.standing(play)) if shapes_too else None
        while self._made:
            of, made_as, got, shapes = self._made.pop()
            self._making = False
            if of is play and made_as == how:
                self._piece, self._error, self._words = (None, got, ()) if isinstance(got, str) else (got, "", ())
                self._solid = shapes
        if play is not self._play:
            self._play, self._piece, self._how, self._error = play, None, (), ""
            self._solid = self._rebuilt = None
            self._key = f"{next(_number)}"
        if play is None or self._making or self._how == how:
            return
        there = self._piece if self._how[:3] == how[:3] else None  # only its marks have changed, or how it is drawn
        self._how, self._making = how, True
        spines = vr.spines_of(play) if shapes_too else None

        def make():
            shapes = None
            try:
                if not vr.can_show(play.q):
                    raise ValueError("the size of its pixels is not known")
                got = there or vr.piece(play.q, *how[:3])
                if shapes_too:
                    if self._rebuilt is None or self._rebuilt[0] is not play:
                        self._rebuilt = play, vr.Rebuilt(play.q)
                    shapes = self._rebuilt[1].scenes(got, spines)
            except Exception as error:  # whatever it is: the next image has to come
                got = f"This image cannot be shown in the headset: {error}"
            self._made.append((play, how, got, shapes))
        threading.Thread(target=make, name="dendrite for the headset", daemon=True).start()

    def _what(self, play, offer) -> headset.Shown | None:
        """Only if there is something new."""
        title = f"Spine by me, {'dendrite' if self.wants_long else 'image'} {self.page.done + 1} of {ROUND}"
        ready = play is not None and self._piece is not None
        words = vr.counts(play) if ready else self._error or ("Bringing the next one" if play is not None else self._none()[1])
        color = tuple(np.asarray(self.page.board.lut.hist.getLookupTable(None, 256, False))[-1, :3].tolist())
        choices = tuple((key, box.text(), box.isChecked()) for key, box in self.choices.items() if box.isEnabled() and self._matters(key, play))
        news = title, words, ready, color, self._edit, self._wish, id(self._piece), id(self._solid), choices
        if news == self._words and offer is self._told:
            return None
        if not ready and self._shown is None:
            return None  # nothing was shown yet
        self._words, self._told = news, offer
        if ready:
            low, high = vr.bounds(play.q, self._piece)
            marks = headset.Marks(self._key, vr.ones(play, self._piece), low, high, title, words, True, self._edit, KINDS, choices)
            channel = headset.Channel("light", self._how[0].capitalize(), self._piece.scene, (np.linspace(0, 1, 256)[:, None] ** self._limits[2]) * color,
                                      self._limits[:2], self._limits[2], self._auto)
            channels, way = (channel,), self._way
            if self._solid is not None:
                parts = zip(("dendrites", "spines"), ("Dendrites", "Spines"), self._solid, (theme.SET2[0], theme.SET2[3]))
                channels = *(headset.Channel(key, name, scene, QtGui.QColor(c).getRgb()[:3], solid.LIMITS, shape=True) for key, name, scene, c in parts), channel
                way = "solid"
            self._shown = headset.Shown(channels, Look(way), None, vr.seen_from(play.q), "Spine by me", self._wish, marks)
        else:  # the one before stays until then
            self._shown = replace(self._shown, done=self._wish, marks=replace(self._shown.marks, title=title, words=words, open=False, done=self._edit, choices=choices))
        return self._shown

    def _matters(self, key: str, play) -> bool:
        """The solid shapes are always made from the clearest images."""
        can = play is not None and vr.can_be_solid(play.q)
        return can if key == "solid" else not (can and self.rebuild.isChecked() and key in ("sharp", "flat"))

    def _none(self) -> tuple[str, str]:
        """Why there is no image."""
        kind, words = self.page.desk.state()
        return kind, "Looking for the next one" if kind == "ok" and self.page.desk.open_for_me() else "All are answered. New ones come with the next recordings" if kind == "ok" else words

    def _say(self, play, waits: bool) -> None:
        if waits:
            kind, words = "idle", RESTS
        elif play is None:
            kind, words = self._none()
        elif self._error:
            kind, words = "error", self._error
        else:
            kind, words = self.window.state(waits)
        self.status.set(kind, words)
        self.counts.setText(vr.counts(play) if play is not None else "")
