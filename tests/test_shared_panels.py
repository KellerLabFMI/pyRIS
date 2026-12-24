"""Panels that several windows have look the same in all of them."""

import datetime
import time

from test_acquire_layout import window  # noqa: F401
from test_auxrec_window import window as aux_window  # noqa: F401
from test_twophoton_lost_frames import window as twophoton_window  # noqa: F401


def test_times_and_lengths():
    from pyris.gui.recording_list import length_words, time_words
    now = time.time()
    today = time.strftime("%H:%M:%S", time.localtime(now))
    assert time_words(now) == today and time_words(time.strftime("%Y-%m-%d ", time.localtime(now)) + today) == today
    assert time_words("2026-01-02 03:04:05") == "2026-01-02 03:04"
    assert time_words(datetime.datetime(2026, 1, 2, 3, 4, 5).timestamp()) == "2026-01-02 03:04"
    assert time_words("") == time_words(None) == ""
    assert [length_words(s) for s in (None, 8, 59.96, 725.5, 3725)] == ["00:00.0", "00:08.0", "01:00.0", "12:05.5", "1:02:05.0"]


def heads(table):
    return [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]


def check_lists(w, tables):
    """Common columns stand in the same order, the title is the same, and windows kept in a profile are still found."""
    from pyris.gui.detach import part_name
    from pyris.gui.recording_list import COLUMNS, RecordingsPanel
    order = [words for words, _ in COLUMNS.values()]
    w.detach.find()
    for table, key in tables:
        shown = heads(table)
        assert shown == [x for x in order if x in shown]
        panel = w.detach.keys[key]
        assert isinstance(panel, RecordingsPanel) and panel.table is table and part_name(panel) == "Recordings"


def test_widefield(window):  # noqa: F811
    w = window
    check_lists(w, ((w.session.table, "Recordings, Recordings today 1"), (w.playback.table, "Playback, Recent recordings 1")))
    assert w.draw_btn.text() == "Region"
    w.session.add_failed("no camera")
    assert w.session.table.text(0, "status") == "Failed" and w.session.table.item(0, 0).toolTip() == "no camera"


def test_twophoton(twophoton_window):  # noqa: F811
    w = twophoton_window
    check_lists(w, ((w.session.table, "Recordings, Recordings today 1"), (w.playback.table, "Playback, Recent recordings 1")))
    assert w.draw_btn.text() == "Region" and w.full_btn.text() == "Full frame"


def test_auxiliary_recorder(aux_window):  # noqa: F811
    w = aux_window
    check_lists(w, ((w.table, "Record, Recordings since the start 1"),))
    w.until(lambda: w.table.rowCount() == 1)
    when, level, text = w.engine.log[0]
    assert w.log.view.toPlainText().splitlines()[0] == f"{when}  {level:<5}  {text}"
