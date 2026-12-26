"""The page Recordings: the files of the day are looked at in a thread beside the window, and never while something is recorded."""

import os
import threading
import time
import types

import pytest
from test_acquire_layout import window  # noqa: F401
from test_twophoton_lost_frames import window as twophoton_window  # noqa: F401


def saved(number, started):
    return {"base": f"S{number}", "folder": "", "started": started, "duration_s": 2.0, "channels": ["ch470"], "frames": 10, "frames_planned": 10, "mouse": "", "status": "Saved",
            "problems": []}


@pytest.fixture
def page(tmp_path, monkeypatch):
    """Without a window. The files of the day are not read before page.answer is set."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.engine.config import load_config
    from pyris.gui import session_page
    app, answer, looks = QtWidgets.QApplication.instance() or QtWidgets.QApplication([]), threading.Event(), []

    def look(cfg, stop):
        looks.append(threading.current_thread() is threading.main_thread())
        assert answer.wait(30)
        return None if stop() else [saved(100, "2026-01-01 08:00:00")]
    monkeypatch.setattr(session_page, "recordings_today", look)
    p = session_page.SessionPage(types.SimpleNamespace(cfg=load_config(str(tmp_path / "none.yaml")), session={}, state="idle", recordings=[]))

    def looked():
        """Until the look at the files has ended."""
        end = time.monotonic() + 30
        while p._waiting.isActive():
            assert time.monotonic() < end
            app.processEvents()
            time.sleep(0.005)
    p.answer, p.looks, p.looked, p.shown = answer, looks, looked, lambda: [r["base"] for r in p.table.rows]
    yield p
    answer.set()
    p.deleteLater()


def test_the_window_does_not_wait_for_the_files(page):
    assert page.shown() == []  # a folder that does not answer: the page is there all the same
    page.engine.recordings.append(saved(101, "2026-01-01 09:00:00"))
    page.refresh()
    assert page.shown() == ["S101"]  # what was recorded since the start is known
    page.answer.set()
    page.looked()
    assert page.shown() == ["S101", "S100"]
    page.refresh()  # after each recording, and with each letter of another mouse
    assert page.shown() == ["S101", "S100"] and page.looks == [False]


def test_no_folder_is_searched_while_it_records(page):
    page.engine.state = "recording"  # before the files have been looked at: the rest of them is left
    page.answer.set()
    page.looked()
    page.refresh(look=True)
    assert page.shown() == [] and page.looks == [False]
    page.engine.state = "idle"
    page.refresh(look=True)
    page.looked()
    assert page.shown() == ["S100"] and page.looks == [False, False]


@pytest.mark.parametrize("setup", ["window", "twophoton_window"])
def test_only_who_opens_the_page_looks_at_the_files(setup, request):
    from pyris.gui.main_window import PAGES as WIDEFIELD
    from pyris.gui.twophoton.window import PAGES as TWOPHOTON
    w, asked = request.getfixturevalue(setup), []
    show = w.session.refresh
    w.session.refresh = lambda look=False: (asked.append(look), show(look))
    w.nav.setCurrentRow((WIDEFIELD if setup == "window" else TWOPHOTON).index("Recordings"))
    assert asked == [True]

