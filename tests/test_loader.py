"""Modules are loaded while the logo is shown."""

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _run(code: str) -> str:
    """In a Python that has loaded nothing yet."""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_in_the_order_asked_for_and_wait_waits_for_all():
    out = _run("""
import sys, threading
from pyris.loader import Loader
who = []
class Look:
    def find_spec(self, name, *_):
        if name in ("wave", "sndhdr_missing", "colorsys"):
            who.append((name, threading.current_thread() is threading.main_thread()))
sys.meta_path.insert(0, Look())
loader = Loader()
first = loader.load("wave", "sndhdr_missing", "colorsys")
loader.load("colorsys")
loader.wait()
assert first.is_set() and "wave" in sys.modules and "colorsys" in sys.modules, who
print(who)
""")
    # one that is missing does not end the thread: whoever needs it gets the error
    assert out.startswith("[('wave', False), ('sndhdr_missing', False)") and "('colorsys', False)" in out


def test_the_logo_needs_neither_numpy_nor_pyqtgraph():
    """They take the longest to load; the logo is there before."""
    assert _run("""
import sys
import pyris.main
from PySide6 import QtWidgets
import labstyle
from pyris import rigs
from pyris.engine import journal, profiles, users
from pyris.engine.config import load_config
from pyris.gui import iris, theme
rigs.rigs()
app = QtWidgets.QApplication([])
theme.use(users.theme("", users.folder(None)))
iris.Iris()
print([m for m in ("numpy", "pyqtgraph") if m in sys.modules])
""") == "[]"


def test_loading_makes_no_qt_object():
    """It would belong to the loading thread, and Qt does not allow its use in the main one."""
    assert _run("""
import gc
import shiboken6
from PySide6 import QtCore, QtWidgets
app = QtWidgets.QApplication([])
from pyris import rigs
from pyris.loader import Loader
from pyris.main import WINDOWS
gc.disable()
loader = Loader()
loader.load(*WINDOWS)
for rig in rigs.rigs().values():
    loader.load(*rigs.modules(rig))
loader.wait()
import sys
assert all(m in sys.modules for m in WINDOWS) and "pyris.gui.main_window" in sys.modules
print([type(o).__name__ for o in gc.get_objects()
       if isinstance(o, QtCore.QObject) and shiboken6.isValid(o) and o.thread() != app.thread()])
""") == "[]"


def test_matrix_products_take_one_thread_in_all_processes(monkeypatch):
    """Several threads wait for each other by counting: with a busy processor that takes a hundred times as long, and takes it from those that record."""
    monkeypatch.delenv("OPENBLAS_NUM_THREADS")
    assert _run("""
import os, sys
from pyris import main
early = [m for m in ("numpy", "scipy") if m in sys.modules]  # they look at it only once, when they are loaded
try:
    main.main(["--rig", "there is none"])
except SystemExit:
    pass
print(early, os.environ["OPENBLAS_NUM_THREADS"])
""") == "[] 1"


def test_the_first_trace_loads_nothing_more():
    """It is drawn in the thread of the window, often just after Record."""
    assert _run("""
import sys
import numpy as np
import pyris.gui.twophoton.window
from pyris.engine.playback import divide_by_median
before = set(sys.modules)
divide_by_median(np.arange(5.0))
print(sorted(set(sys.modules) - before))
""") == "[]"


def test_a_two_photon_window_opens_without_scipy():
    """It takes 0.4 s and 30 MB. What needs it loads it when it is used."""
    assert _run("""
import sys
import PySide6
import pyris.gui.twophoton.window
print("scipy" in sys.modules)
""") == "False"
