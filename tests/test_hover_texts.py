"""Everything that can be clicked or changed says on hover, in one or two lines, what it does: on every page of every kind of program, and in the
3D windows of the Data viewer."""

import ast
import gc
import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest
import tifffile
from PySide6 import QtWidgets

from labstyle import apply_style
from pyris.engine import helpers
from pyris.engine.viewer import Viewer
from pyris.gui import settings_tips
from pyris.gui.quests.shapes import SpineShapes
from pyris.gui.viewer_window import ViewerWindow
from test_detach_everywhere import KINDS, app, start  # noqa: F401  (fixtures)
from test_playback import _wait

ROOT = Path(__file__).parent.parent
MOST = 200  # letters: two lines
PATH = r"\S*[/\\]\S*"  # of a folder: as long as it is
CONTROLS = (QtWidgets.QAbstractButton, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox, QtWidgets.QSlider, QtWidgets.QLineEdit)


def hover(w) -> str:
    """As Qt does it: a part without a text of its own shows that of what it is in."""
    while w is not None and not w.toolTip():
        w = None if w.isWindow() else w.parentWidget()
    return "" if w is None else w.toolTip()


def controls(top):
    """Not the parts that Qt itself makes, and not the buttons that a program has from its base but never shows."""
    never = [b for w in (top, *top.findChildren(QtWidgets.QWidget)) for b in (getattr(w, "live_btn", None), getattr(w, "draw_btn", None))
             if b is not None and b.isHidden()]
    for w in top.findChildren(QtWidgets.QWidget):
        inside_qt = type(w) in (QtWidgets.QAbstractButton, QtWidgets.QToolButton) and not w.isVisibleTo(w.parentWidget())  # corners of tables and the like
        inside_qt = inside_qt or type(w) is QtWidgets.QAbstractButton or isinstance(w.parentWidget(), QtWidgets.QTabBar)
        if isinstance(w, CONTROLS) and w.window() is top and not inside_qt and w not in never:
            yield w


def wrong(top) -> list:
    found = []
    for w in controls(top):
        words = w.text() if hasattr(w, "text") else w.accessibleName()
        text = hover(w) or getattr(w, "help", "")  # an empty list of choices shows it with the first one
        table = isinstance(w.parentWidget(), SpineShapes)  # the sizes of a kind of spine, one per line
        if not text or len(re.sub(PATH, "", text)) > MOST and not table:
            found.append((type(w).__name__, words, len(text), text))
    return found


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "recording", lambda: False)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    rng = np.random.default_rng(1)
    images = rng.poisson(20, (12, 48, 48)).astype(np.uint16)
    images[:, 20:23] += 300
    tifffile.imwrite(tmp_path / "z.tif", images, imagej=True, resolution=(4.0, 4.0), metadata={"axes": "ZYX", "unit": "um", "spacing": 1.0})
    w = ViewerWindow("Anna", Viewer("Anna", tmp_path / "kept"))
    w.show()
    w.playback.open(str(tmp_path / "z.tif"))
    _wait(lambda: app.processEvents() or w.playback.hologram_btn.isVisible() and w.playback.stack_btn.isVisible(), 30)
    yield w.playback
    w.playback.close_all()
    assert w.close()


def test_every_control_says_what_it_does(page):
    assert wrong(page.window()) == []
    page._show_hologram()
    page._show_stack()
    for w in (page.hologram_window, page.stack_window):
        assert len(list(controls(w))) > 20 and wrong(w) == []
        assert "Only for viewing" in w.short_z.toolTip() and "data really have a larger spread in z" in w.short_z.toolTip()


def test_the_start_window_says_what_everything_is(own_users):
    from pyris import rigs
    from pyris.gui import profile_dialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    known = rigs.rigs()
    d = profile_dialog.ProfileDialog(None, None, None, [r for r in known.values() if not r.is_part], True)
    d.show()
    for step in (0, 1):
        d._go(step)
        for name in d.rigs:  # those with devices that are checked, too
            d.choose(name)
            assert wrong(d) == [] and d.sim_box.toolTip()
    assert d.user_list.toolTip() and d.list.toolTip()
    new = profile_dialog.NewUser(d, d.cfg_path, preview=False)
    new.show()
    assert wrong(new) == []
    for w in (new, d):
        w.close()
        w.deleteLater()


@pytest.mark.parametrize("name", KINDS)
def test_every_control_on_every_page_does(app, start, name):  # noqa: F811
    w = start(name)
    getattr(w, "elsewhere", {}).clear()  # as if the devices of all pages were on this computer
    for page in w.PAGES:
        w.page_list.lock(page, "")
    found = {}
    for page in w.PAGES:
        w.show_page(page)
        app.settle()
        found[page] = wrong(w)
        for bar in w.pages.currentWidget().findChildren(QtWidgets.QTabBar):
            for tab in range(bar.count() if bar.isVisible() else 0):
                bar.setCurrentIndex(tab)
                app.settle(0.05)
                found[page] += wrong(w)
    assert {page: x for page, x in found.items() if x} == {}


def test_texts_of_the_settings_are_short_and_whole():
    assert len(settings_tips.TIPS) > 200
    assert [path for path, text in settings_tips.TIPS.items() if not text.strip() or len(text) > MOST] == []


def test_every_line_that_a_new_setup_asks_for_does():
    import importlib
    import pkgutil

    from pyris import drivers
    from pyris.engine.device import Wire
    for m in pkgutil.walk_packages(drivers.__path__, drivers.__name__ + "."):
        importlib.import_module(m.name)
    wires = {w.path: w for w in gc.get_objects() if isinstance(w, Wire)}
    assert len(wires) > 50
    assert [path for path, w in wires.items() if not 0 < len(w.hint or settings_tips.tip(path.split("."))) <= MOST] == []


def test_every_setting_in_the_code_does_also_those_that_only_some_setups_have():
    found = []
    for file in (ROOT / "src/pyris/gui").rglob("*.py"):
        for call in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(call, ast.Call) or getattr(call.func, "id", "") not in ("_Field", "F") or not call.args or not isinstance(call.args[0], ast.Tuple):
                continue
            path = [p.value if isinstance(p, ast.Constant) else "*" for p in call.args[0].elts]
            if "tip" not in {k.arg for k in call.keywords} and not settings_tips.tip(path):
                found.append(f"{file.name}:{call.lineno} {'.'.join(map(str, path))}")
    assert found == []
