"""The logo as the program icon."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_every_window_gets_the_logo_in_all_icon_sizes():
    from PySide6 import QtCore, QtWidgets

    from pyris.gui.theme import set_program_icon
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    set_program_icon(app)
    window = QtWidgets.QWidget()
    detached = QtWidgets.QWidget(window, QtCore.Qt.WindowType.Window)  # as detach.PartWindow
    sizes = [{s.width() for s in w.windowIcon().availableSizes()} for w in (window, detached)]
    window.deleteLater()
    assert all({16, 24, 32, 48, 256} <= s for s in sizes), sizes


def middle_colors(picture_or_icon) -> set:
    """The colours of a picture of the logo that fill more than a few pixels."""
    from collections import Counter
    found = Counter(picture_or_icon.pixelColor(x, y).name().upper() for x in range(256) for y in range(256))
    return {c for c, n in found.items() if n > 500}


def test_the_logo_is_violet_until_a_user_is_known_and_then_has_the_accent_of_the_theme():
    from PySide6 import QtGui, QtWidgets

    from pyris.gui import iris, theme
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def film(**colors) -> set:
        logo = QtGui.QImage(256, 256, QtGui.QImage.Format.Format_ARGB32)
        logo.fill(0)
        p = QtGui.QPainter(logo)
        p.drawPicture(0, 0, iris.Iris(**colors).pictures[-1])
        p.end()
        return middle_colors(logo)

    def of(name) -> set:
        return {theme.colors(name)[role].upper() for role in ("window", "accent", "accent_pressed")}
    before = theme.worn()
    try:
        for name in theme.THEMES:
            theme.use(name)
            assert of(name) <= film() and of(theme.LOGO) <= film(colors=theme.colors(theme.LOGO))
    finally:
        theme.use(before)
    theme.set_program_icon(app)
    assert of(theme.LOGO) <= middle_colors(app.windowIcon().pixmap(256, 256).toImage())


def test_every_page_has_an_icon():
    from importlib import import_module

    from PySide6 import QtWidgets

    from pyris.gui import theme
    from pyris.gui.all_pages import ICONS
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    for name in ("main_window", "twophoton.window", "fiber.window", "auxrec.window"):
        w = import_module(f"pyris.gui.{name}")
        icons = dict(zip(w.PAGES, w.PAGE_ICONS, strict=True))
        assert icons["Record"] == "channels" and icons.get("Playback", "film-strip") == "film-strip" and icons.get("Channels", "bnc") == "bnc"
        assert not any(theme.page_icon(i).isNull() for i in icons.values())
        assert all(ICONS[p] == i for p, i in icons.items() if p in ICONS)  # the same on every machine of a setup
    assert not any(theme.page_icon(i).isNull() for i in ICONS.values())
