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


def test_every_table_is_set_up_the_same_way(window, twophoton_window, aux_window):  # noqa: F811
    from PySide6 import QtWidgets

    from pyris.gui.tables import _Cells
    for w in (window, twophoton_window, aux_window):
        found = w.findChildren(QtWidgets.QTableWidget)
        assert found
        for t in found:
            assert isinstance(t.itemDelegate(), _Cells) and not t.showGrid(), heads(t)
            for c, words in enumerate(heads(t)):
                right = bool(t.horizontalHeaderItem(c).textAlignment() & 2)  # AlignRight
                assert right == (c in t.itemDelegate().numbers), words


def test_channel_words():
    from pyris.engine.twophoton.settings import channel_words
    cfg = {"channels": [{"suffix": "ch525"}, {"suffix": "ch610"}], "detectors": [{"name": "PMT 1"}, {"name": "PMT 2"}]}
    assert channel_words(cfg, "ch610") == "PMT 2 (ch610)"
    assert channel_words(cfg, "ch700") == "ch700" and channel_words({}, "ch525") == "ch525"


def test_measurements_keep_their_window(twophoton_window):  # noqa: F811
    from pyris.gui.detach import part_name
    w = twophoton_window
    assert w.psf  # made when it is asked for
    w.detach.find()
    for page in ("Laser power", "PSF"):
        assert part_name(w.detach.keys[f"{page}, Log 1"]) == "Measurements"


def test_delete_all_rois_in_playback(window):  # noqa: F811
    from pyris.engine.playback import Region
    page = window.playback
    page.regions[:] = [Region("R1", "circle", 5, 5, radius=2), Region("R2", "circle", 9, 9, radius=2)]
    page._regions_changed(1)
    assert page.chosen == 1
    page._select(0)
    page._delete_region()
    assert [r.name for r in page.regions] == ["R2"] and page.chosen is None
    page._delete_all()
    assert page.regions == [] and not page.delete_btn.isEnabled() and not page.delete_all_btn.isEnabled()


def test_a_page_has_the_same_icon_in_every_window():
    from pyris.gui import main_window, page_lists
    from pyris.gui.auxrec import window as auxrec
    from pyris.gui.ephys import window as ephys
    from pyris.gui.fiber import window as fiber
    from pyris.gui.twophoton import window as twophoton
    icons = dict(zip(ephys.PAGES, page_lists.icons(ephys.PAGES), strict=True))
    for w in (main_window, auxrec, fiber, twophoton):
        assert [(page, icon) for page, icon in zip(w.PAGES, w.PAGE_ICONS, strict=True) if icons.setdefault(page, icon) != icon] == []
