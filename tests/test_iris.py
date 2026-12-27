"""The logo that opens at the start of the program and closes at its end."""

import os
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app():
    from PySide6 import QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _picture(paint):
    from PySide6 import QtGui
    picture = QtGui.QImage(256, 256, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(0)
    p = QtGui.QPainter(picture)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    paint(p)
    p.end()
    return np.frombuffer(picture.constBits(), dtype=np.uint8).reshape(256, 256, 4).astype(int)


def test_open_it_is_the_logo(app):
    from PySide6 import QtGui

    from pyris.gui import theme
    from pyris.gui.iris import paint_logo
    violet = theme.colors(theme.LOGO)
    logo = QtGui.QPixmap(str(ROOT / "docs" / "logo" / "pyris-icon.svg"), "SVG").toImage()
    assert (logo.width(), logo.height()) == (256, 256)
    differ = np.abs(_picture(lambda p: paint_logo(p, 1.0, violet)) - _picture(lambda p: p.drawImage(0, 0, logo))).max(axis=2)
    assert (differ > 60).mean() < 0.005  # only the smoothing of the edges is not the same


def test_the_recorded_pictures_are_the_painted_ones(app):
    from pyris.gui.iris import OPENING, PICTURE, Iris, paint_logo
    film = Iris()
    assert OPENING / PICTURE <= len(film.pictures) < OPENING / PICTURE + 2
    for ms in (0, 400, 560, 700, Iris.LASTS):
        film.show_at(ms)
        shown = _picture(lambda p: p.drawPicture(0, 0, film.pictures[film.picture]))
        nearest = min(np.abs(shown - _picture(lambda p: paint_logo(p, film.opening + d))).mean() for d in np.linspace(-0.02, 0.02, 9))
        assert nearest < 1, ms


def test_stiff_lines_on_pins_close_the_pupil_completely(app):
    from pyris.gui.iris import PINS, SLANT, WIDTH, paint_logo
    pupils, gaps = [], []
    y, x = np.mgrid[:256, :256] - 127.5
    r = np.hypot(x, y)
    for opening in (0.0, 0.25, 0.5, 0.75, 1.0):
        bright = _picture(lambda p: paint_logo(p, opening))[..., :3].max(axis=2) > 100
        pupils.append(r[bright].min())
        gaps.append((~bright[(r > pupils[-1] + 5) & (r < PINS)]).mean())
    assert pupils[0] < 4 and pupils == sorted(pupils), pupils  # closed: only the dark lines between them run together there
    assert pupils[-1] == pytest.approx(PINS * np.sin(np.radians(SLANT)) - WIDTH / 2, abs=1.5)
    assert max(gaps) < 0.12, gaps  # around the pupil the lines cover everything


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
    from pyris.gui.iris import LINES, SLANT, TURN, Iris
    for closing in (False, True):
        film, angles = Iris(closing), []
        for i in range(int(Iris.LASTS * 0.06) + 2):  # the pictures of a screen with 60 per second
            film.show_at(i / 0.06)
            angles.append((TURN + SLANT) * (1 - film.opening))  # of each line, clockwise, as in paint_logo
        steps = [(b - a) * (1 if closing else -1) for a, b in zip(angles, angles[1:])]
        assert (angles[0], angles[-1]) == ((0, TURN + SLANT) if closing else (TURN + SLANT, 0))
        assert min(steps) >= 0 and max(steps) < 360 / LINES / 2  # more would look like turning the other way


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


@pytest.mark.parametrize("loading, click", [(0, False), (1.8, False), (1.8, True)])
def test_it_stays_open_until_the_program_is_loaded(app, monkeypatch, loading, click):
    from PySide6 import QtCore

    from pyris.gui import iris
    start, seen = time.monotonic(), []

    class Film(iris.Iris):
        def __init__(self, *a):
            super().__init__(*a)
            seen.append(self)
            if click:
                QtCore.QTimer.singleShot(200, self._end)
    monkeypatch.setattr(iris, "Iris", Film)

    def prepare():
        seen.append((time.monotonic() - start, seen[0].opening, seen[0].isHidden()))
        time.sleep(0.4)  # the dialog is made; the film must not jump over its end
    iris.play(load=lambda: lambda: time.monotonic() - start > loading, prepare=prepare)
    whole = time.monotonic() - start
    (film, (at, opening, hidden)), opened = seen, (iris.FADE + iris.SHUT + iris.OPENING) / 1000
    if click:  # nothing to see any more, but what comes next needs the modules
        assert hidden and loading < at < loading + 0.5 and whole < at + 0.4 + 0.3
        return
    assert opening == 1 and not hidden and max(loading, opened) <= at < max(loading, opened) + 0.5
    assert film.isHidden() and at + 0.4 + iris.FADE / 1000 - 0.05 <= whole < at + 0.4 + 0.6


@pytest.mark.parametrize("answer", ["open", "cancel", "train", "view"])
def test_the_program_plays_it_before_the_first_window_and_after_the_last(app, answer, monkeypatch):
    """main() with the windows replaced: the order in which things are shown."""
    from PySide6 import QtWidgets

    import labstyle
    from pyris import main, rigs
    from pyris.engine import cleanup, journal, profiles
    from pyris.gui import actions, base_window, iris, profile_dialog, session_end, startup_panel, theme
    order, colors_of = [], []

    class Dialog:
        def __init__(self, path, **_):
            self.chosen, self.cfg_path, self.simulate, self.training, self.viewing = "", path, True, answer == "train", answer == "view"

        def exec(self):
            order.append("choice")
            code = QtWidgets.QDialog.DialogCode
            return code.Rejected if answer == "cancel" else code.Accepted

    class Window:
        next_profile, windows = None, []

        def __init__(self, engine):
            order.append("window")
            self.detach = SimpleNamespace(open_main=self.open_place)

        def open_place(self):
            order.append("place")

        def show(self):
            order.append("shown")

    class App:
        def __init__(self, *_):
            pass

        def exec(self):
            order.append("closed")
            return 0
    from pyris.gui import viewer_window
    from pyris.gui.quests import window
    monkeypatch.setattr(window, "TrainWindow", lambda user: Window(None))
    monkeypatch.setattr(viewer_window, "ViewerWindow", lambda user: Window(None))
    monkeypatch.setattr(theme, "wear", lambda *_: None)
    monkeypatch.setattr(QtWidgets, "QApplication", App)
    for module, name in ((theme, "set_program_icon"), (labstyle, "apply_style"), (labstyle, "apply_plot_style"),
                         (base_window, "tell_unexpected_errors"), (base_window, "free_memory_between_events"),
                         (startup_panel, "start_up"), (startup_panel, "opened"),
                         (session_end, "wait_for_us"), (profiles, "remember"), (rigs, "remember"), (journal, "start"), (cleanup, "start"),
                         (actions, "Actions")):
        monkeypatch.setattr(module, name, lambda *_: None)

    def play(closing=False, load=None, prepare=lambda: None, colors=None):
        colors_of.append(colors)
        order.append("iris closes" if closing else "iris opens")
        prepare()
    monkeypatch.setattr(iris, "play", play)
    monkeypatch.setattr(profile_dialog, "ProfileDialog", Dialog)
    monkeypatch.setattr(rigs, "load_class", lambda _name, window=False: Window if window else lambda cfg: SimpleNamespace(_msg=None))
    assert main.main(["--rig", "rig1-wf-2c", "--simulate"]) == 0
    assert order == ["iris opens", "choice"] + (["window", "place", "shown", "closed", "iris closes"] if answer != "cancel" else [])
    assert colors_of == [theme.colors(theme.LOGO), None][:len(colors_of)]  # violet while nobody is chosen, then as the theme


def test_the_logo_of_the_readme_moves_like_the_film(monkeypatch):
    """If this fails after a change of the film or its colours: uv run python tools/readme_logo.py"""
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    import readme_logo

    for name, colors in readme_logo.COLORS.items():
        text = (readme_logo.LOGO / name).read_text(encoding="utf-8")
        assert readme_logo.draw(text, colors) == text, name
        assert "<script" not in text and "prefers-reduced-motion" in text
