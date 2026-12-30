"""Phase offset: how the lines of the two scan directions lie to each other."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import SIZE

from ...drivers import devices
from ...engine.twophoton.lines import PhaseWatch
from ...engine.twophoton.scan import GALVOS, RESONANT, by_laser
from .. import theme
from .piezo_panel import spin


def uneven(cfg: dict) -> str:
    """What to do if the zigzag is not the same everywhere, with the mirrors of this setup. The first sentence is seen, the rest on hover."""
    mirrors = cfg["scan"]["mirrors"]
    if mirrors == RESONANT:
        do = ("- Let the resonant scanner run for about half an hour, until it is warm. Then press Measure phase again.\n"
              "- Measure again at the start of each session, and after each change of the resonant amplitude (zoom).")
    elif mirrors == GALVOS:
        do = ("- The galvos may not follow near the ends of the lines. Give them more time: Program settings, Scanner, Turn at the end of each line, or a longer time "
              "for each pixel.\n- Then press Measure phase again.")
    else:
        do = ("- Check in Program settings, Scanner, after how long the fast axis follows its voltage, and the used share of each line.\n"
              "- Press Measure phase again after each change of the frequency or the amplitude.")
    return ("Uneven zigzag?\nThe zigzag is stronger in some parts of the image than in others. One phase offset cannot remove it everywhere, "
            "and the cause is not always known. Things to try:\n" + do +
            "\n- Measure on something with edges, such as cells, beads or a grid. An evenly bright slide shows no zigzag.\n"
            "If it changes from image to image, the animal moves: that is not the phase.")


def jumping(cfg: dict) -> str:
    """The same for single lines that are off."""
    known = devices("digitizer").get(cfg["hardware"]["digitizer"])
    driver = known.driver if known else cfg["hardware"]["digitizer"]
    if cfg["scan"]["mirrors"] == RESONANT:
        do = ("- Check the cable and the plugs of the line trigger, from the scanner to the digitizer, and its grounding.\n"
              "- Look at the trigger with an oscilloscope. Its level has to lie well above the noise, about half as high as the pulse"
              + (": Program settings, Digitizer, Level of the trigger." if driver == "alazar" else ". It is not set in pyRIS."))
    else:
        do = "- The board makes the lines itself, without a line trigger. Check the cables of the mirrors, their amplifier and its grounding."
        if by_laser(cfg):
            do += "\n- Check the cable that brings the pulses of the laser, too."
    return ("Single lines jump?\nSingle lines or pairs of lines stand beside their neighbours, at other places in each image. This is rare, and the phase offset does not "
            "change it. If you see it:\n"
            + do + "\nIf many lines in a row bend together, the animal moves.")


class PhasePanel(theme.Panel):
    """images(): the live images of all channels that are shown."""

    def __init__(self, engine, images, problem):
        super().__init__("Phase offset")
        self.engine, self.images, self.problem = engine, images, problem
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.line = spin(-1000, 1000, int(engine.cfg["acquisition"]["line_offset"]), " samples", 1, 0,
                         "Brings the lines of the two scan directions in line: change it until edges are smooth. "
                         f"{int(engine.cfg['digitizer']['samples_per_pixel'])} samples are one pixel. It is added to the start "
                         "delay of the setup. Not during a recording.")
        self.auto = QtWidgets.QPushButton("Measure phase")
        self.auto.setToolTip("Measures the phase offset in the live images and uses it. Needs cells in view. Do it at the start of each session: it can change. "
                             "During live view pyRIS says when it has.")
        self.auto.clicked.connect(self._measure)
        v.addLayout(theme.side_by_side((theme.form_field("Phase offset (Line)", self.line), 2),
                                       (theme.form_field("From the live image", self.auto), 1)))
        self.line.valueChanged.connect(self._line)
        self.watch = PhaseWatch()
        self.moved = theme.Status()
        self.notice = QtWidgets.QWidget()  # beside the images; takes room only while there is something to say
        again = QtWidgets.QPushButton("Measure phase")
        again.setToolTip("Measures the phase offset in the live images and uses it")
        again.clicked.connect(self._measure)
        row = QtWidgets.QVBoxLayout(self.notice)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.moved)
        row.addWidget(again)
        theme.set_aside(self, self.notice)
        self.notice.hide()
        self.hints = [theme.ShortText(words(engine.cfg)) for words in (uneven, jumping)]
        for w in self.hints:
            w.LINES = 1  # the question, then the symbol "i"
        v.addLayout(theme.side_by_side(*((w, 1) for w in self.hints)))

    def _line(self, samples):
        try:
            self.engine.set_line_offset(samples)
        except Exception as error:
            self.problem(str(error))
            self.line.blockSignals(True)
            self.line.setValue(int(self.engine.cfg["acquisition"]["line_offset"]))
            self.line.blockSignals(False)

    def _look(self, live: bool) -> None:
        """During live view: whether the phase has moved."""
        e = self.engine
        scan = e.job["scan"] if live and e.job else None
        if scan is None or scan.line_average > 1 or scan.roi[3] % 2:  # the directions are mixed, or change places in every frame
            self.watch.forget()
        else:
            images = self.images()
            self.watch.give(images, (int(e.cfg["acquisition"]["line_offset"]), scan, len(images)), scan.flyback_lines)
        apart = self.watch.apart
        if apart is not None:
            self.moved.set("warning", f"The lines are {abs(apart):.1f} pixels apart. Press Measure phase.")
        self.notice.setVisible(apart is not None)

    def _measure(self):
        try:
            apart = self.watch.apart  # while the notice is there: from 15 images, so it is more exact than from the one on the screen
            self.line.setValue(self.engine.line_offset_from(self.images()) if apart is None else self.engine.line_offset_for(apart))
        except Exception as error:
            self.problem(str(error))

    def update_state(self):
        e = self.engine
        free = e.state != "recording" and not e.busy_with
        self.line.setEnabled(free)
        self.auto.setEnabled(free and e.state == "live")
        self._look(free and e.state == "live")
