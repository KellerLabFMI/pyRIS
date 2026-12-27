"""The images of the behaviour cameras on the page Data viewer, beside those of the microscope: the one that was on at the time in view, with the body parts as
they were followed during the recording. The files are read by engine/behaviour/film.py, for each camera in a thread of its own."""

from __future__ import annotations

from itertools import zip_longest

from PySide6 import QtWidgets

from ...engine.behaviour.film import FilmReader
from ...engine.behaviour.settings import BEHAVIOUR
from .. import theme
from ..detach import mark
from ..image_panel import ImagePanel
from .marks import Marks

CHANNEL = "behaviour camera"  # in display.channel_colors
PARTS = "body_parts"  # in the section display: they are drawn


class _View(QtWidgets.QWidget):
    """One camera."""

    def __init__(self, page):
        super().__init__()
        self.display, self.reader, self.shown = page.engine.cfg["display"], None, None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.panel = p = ImagePanel("", (640, 480), vertical_lut=True, kind="bytes")
        p.detachable = False  # all of this is
        p.set_channel(CHANNEL, theme.channel_color(page.engine.cfg, CHANNEL))
        p.color_chosen.connect(page.color_chosen)
        lay.addWidget(p)
        self.marks = Marks(p.vb, BEHAVIOUR["display"]["marker_px"])
        self.parts_btn = b = QtWidgets.QToolButton()  # as the button for the flyback lines
        b.setAutoRaise(True)
        b.setCheckable(True)
        b.setChecked(bool(self.display.get(PARTS, True)))
        b.setIcon(theme.own_icon("locations"))
        b.setIconSize(p.flyback_btn.iconSize())
        b.setFixedWidth(p.flyback_btn.minimumWidth())
        b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Ignored)  # as high as the text: images beside each other are in line
        b.setToolTip("Body parts and pupil in the image, as they were followed during the recording")
        b.setAccessibleName("Body parts in the image")
        b.clicked.connect(self._switched)
        p.title_row.addWidget(b)

    def open(self, camera, busy) -> None:
        self.camera, self.reader, self.shown, self._place = camera, FilmReader(camera, busy), None, None
        mark(self, camera.label).part_kind = "Behaviour camera"  # its first name: user profiles keep its own window under it
        self.panel.title.setText(camera.label)
        self.panel.clear_frame()
        self.parts_btn.setVisible(bool(camera.parts))
        self._show_parts()
        if camera.film.size:
            self._put(*camera.film.size)

    def close_film(self) -> None:
        if self.reader:
            self.reader.close()
        self.reader = None

    def _put(self, w: int, h: int) -> None:
        """All places count in the whole image of the camera, also if only a region of it was saved."""
        if self._place != (*self.camera.corner, w, h):
            self._place = *self.camera.corner, w, h
            self.panel.set_field(self._place)
            self.panel.set_sensor_size(w, h)

    def tick(self) -> None:
        if (shown := self.reader.take()) is None:
            return
        self.shown = shown
        self._put(*shown.image.shape[::-1])
        self.panel.show_frame(shown.image, self._place, 1)
        self.panel.info.setText(f"image {shown.number + 1}{f' of {self.camera.film.count}' if self.camera.few else ''}, {shown.time:.2f} s")
        self._show_parts()

    def _switched(self, on: bool) -> None:
        self.display[PARTS] = bool(on)
        self._show_parts()

    def _show_parts(self) -> None:
        places, outline = self.camera.points(self.shown.number if self.shown and self.parts_btn.isChecked() else -1)
        self.marks.show(self.camera.parts, places, outline, getattr(self.camera, "joints", ()))


class CameraImages:
    """All behaviour cameras of the recording on the page."""

    def __init__(self, page):
        self.page, self.views, self.cameras, self._errors = page, [], [], []

    def use(self, sources) -> None:
        """sources: what is known by now of the devices of the recording."""
        cameras = [s for s in sources if s.film]
        if cameras == self.cameras:
            return
        for view in self.views:
            view.close_film()
        self.cameras, self._errors, before = cameras, [], len(self.views)
        while len(self.views) < len(cameras):
            self.views.append(_View(self.page))
            self.page.images.add(self.views[-1], share=1)
        for view, camera in zip_longest(self.views, cameras):
            view.setVisible(camera is not None)
            if camera is not None:
                view.open(camera, self.page.ephys.waits)
        if len(self.views) > before:
            self.page.opened.emit()
        self.go(self.page.now())

    def go(self, t: float) -> None:
        for view in self.views[:len(self.cameras)]:
            view.reader.want(t)

    def tick(self) -> None:
        """Called often."""
        views = self.views[:len(self.cameras)]
        for view in views:
            view.tick()
        errors = [view.reader.error for view in views if view.reader.error]
        if errors != self._errors:
            self._errors = errors
            self.page._say_what()

    @property
    def problems(self) -> list[str]:
        """What they had during the recording, and what cannot be read now."""
        return [f"{c.label[0].lower()}{c.label[1:]}: {p}" for c in self.cameras for p in c.problems] + self._errors

    @property
    def panels(self) -> list[ImagePanel]:
        return [view.panel for view in self.views]
