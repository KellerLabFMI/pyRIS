"""The logo that opens at the start of the program and closes at its end."""

import math
import os
import re
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app():
    from PySide6 import QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_open_it_is_the_logo():
    from labstyle import COLOR
    from pyris.gui.iris import PUPIL, TILE, fibres
    svg = (ROOT / "docs" / "logo" / "pyris-icon.svg").read_text(encoding="utf-8")
    logo = re.findall(r'<line x1="(.+?)" y1="(.+?)" x2="(.+?)" y2="(.+?)" stroke="(.+?)"', svg)
    assert len(logo) == len(fibres()) == 40
    for (*ends, colour), (angle, tip, bright) in zip(logo, fibres()):
        mine = [TILE / 2 + r * f(math.radians(angle)) for r in (PUPIL, tip) for f in (math.cos, math.sin)]
        assert mine == pytest.approx([float(x) for x in ends], abs=0.01)
        assert colour == COLOR["accent" if bright else "accent_pressed"]


def test_stiff_blades_close_the_pupil_completely():
    from pyris.gui.iris import BEHIND, BLADES, PUPIL, blades
    smallest = []
    for i in range(101):
        outline, *edges = blades(i / 100)
        smallest.append(min((math.hypot(*at) for at in outline), default=0))
        assert len(edges) in (0, BLADES)  # none: all hidden behind the fibres
        for edge in edges:
            assert math.hypot(*edge[0]) == pytest.approx(BEHIND)
            (x1, y1), (x2, y2), (x3, y3) = edge[0], edge[8], edge[16]  # the circle through them: always the same bend
            sides = math.dist(edge[0], edge[8]) * math.dist(edge[8], edge[16]) * math.dist(edge[0], edge[16])
            assert sides / 2 / abs((x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)) == pytest.approx(PUPIL)
            assert outline == [] or min(math.dist(edge[16], at) for at in outline) < 1e-6  # it ends at a corner of the opening
    assert smallest[0] == 0 and smallest[-1] == pytest.approx(PUPIL) and smallest == sorted(smallest)


def test_the_last_picture_has_nothing_but_the_logo(app):
    """Painted with the blades and dark lines and without them."""
    from PySide6 import QtGui

    from pyris.gui.iris import TILE, paint_logo
    pictures = []
    for opening in (0.0, 0.99999, 1.0):
        picture = QtGui.QImage(TILE, TILE, QtGui.QImage.Format.Format_ARGB32)
        picture.fill(0)
        p = QtGui.QPainter(picture)
        paint_logo(p, opening)
        p.end()
        pictures.append(picture)
    middle = [picture.pixelColor(TILE // 2 + 12, TILE // 2 + 5).lightness() for picture in pictures]
    assert middle[0] > 100 > 40 > middle[1] == middle[2]


def test_closing_is_opening_backwards(app):
    from pyris.gui.iris import Iris
    opens, closes = Iris(), Iris(closing=True)
    seen = []
    for ms in range(0, Iris.LASTS + 1, 20):
        opens.show_at(ms)
        closes.show_at(Iris.LASTS - ms)
        assert closes.opening == opens.opening
        seen.append(opens.opening)
    assert seen[0] == 0 and seen[-1] == 1 and seen == sorted(seen)


def test_it_turns_counter_clockwise_to_open_and_clockwise_to_close(app):
    from pyris.gui.iris import FIBRES, TURN, Iris
    for closing in (False, True):
        film, angles = Iris(closing), []
        for i in range(int(Iris.LASTS * 0.06) + 2):  # the pictures of a screen with 60 per second
            film.show_at(i / 0.06)
            angles.append(TURN * (1 - film.opening))  # clockwise, as in paint_logo
        steps = [(b - a) * (1 if closing else -1) for a, b in zip(angles, angles[1:])]
        assert (angles[0], angles[-1]) == ((0, TURN) if closing else (TURN, 0))
        assert min(steps) >= 0 and max(steps) < 360 / FIBRES / 2  # more would look like turning the other way


@pytest.mark.parametrize("closing", [False, True])
def test_the_film_ends_by_itself_and_does_not_end_the_program(app, closing):
    from PySide6 import QtCore, QtWidgets

    from pyris.gui import iris
    start = time.monotonic()
    iris.play(closing)
    assert iris.Iris.LASTS / 1000 <= time.monotonic() - start < iris.Iris.LASTS / 1000 + 1
    dialog = QtWidgets.QDialog()  # as the choice of the profile: it must stay open
    QtCore.QTimer.singleShot(300, dialog, dialog.accept)
    assert dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted
    dialog.deleteLater()


def test_a_click_ends_it(app):
    from PySide6 import QtCore, QtTest

    from pyris.gui.iris import Iris
    film, over = Iris(), []
    film.finished.connect(lambda: over.append(True))
    film.play()
    QtTest.QTest.mouseClick(film, QtCore.Qt.MouseButton.LeftButton)
    assert over == [True] and film.isHidden()


@pytest.mark.parametrize("answer", ["open", "cancel"])
def test_the_program_plays_it_before_the_first_window_and_after_the_last(app, answer, monkeypatch):
    """main() with the windows replaced: the order in which things are shown."""
    from PySide6 import QtWidgets

    import labstyle
    from pyris import main, rigs
    from pyris.engine import journal, profiles
    from pyris.gui import actions, base_window, iris, profile_dialog, startup_panel, theme
    order = []

    class Dialog:
        def __init__(self, path, **_):
            self.chosen, self.cfg_path, self.simulate = "", path, True

        def exec(self):
            order.append("choice")
            code = QtWidgets.QDialog.DialogCode
            return code.Accepted if answer == "open" else code.Rejected

    class Window:
        next_profile = None

        def __init__(self, engine):
            order.append("window")

        def show(self):
            pass

    class App:
        def __init__(self, *_):
            pass

        def exec(self):
            order.append("closed")
            return 0
    monkeypatch.setattr(QtWidgets, "QApplication", App)
    for module, name in ((theme, "set_program_icon"), (labstyle, "apply_style"), (labstyle, "apply_plot_style"),
                         (base_window, "tell_unexpected_errors"), (base_window, "free_memory_between_events"),
                         (startup_panel, "start_up"), (profiles, "remember"), (rigs, "remember"), (journal, "start"), (actions, "Actions")):
        monkeypatch.setattr(module, name, lambda *_: None)
    monkeypatch.setattr(iris, "play", lambda closing=False: order.append("iris closes" if closing else "iris opens"))
    monkeypatch.setattr(profile_dialog, "ProfileDialog", Dialog)
    monkeypatch.setattr(rigs, "load_class", lambda _name, window=False: Window if window else lambda cfg: None)
    assert main.main(["--rig", "rig1-wf-2c", "--simulate"]) == 0
    assert order == ["iris opens", "choice"] + (["window", "closed", "iris closes"] if answer == "open" else [])
