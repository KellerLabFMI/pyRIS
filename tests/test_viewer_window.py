"""Data viewer without a setup: the recordings in any folder, and the same page as in the imaging programs."""

import os
import shutil
import threading
import time

import pytest

from pyris.engine import helpers, viewer
from pyris.engine.viewer import Listing, Viewer
from test_playback import _make, _wait


@pytest.fixture(autouse=True)
def nobody_records(monkeypatch):
    """Another test, or a program on this computer, may record just now."""
    monkeypatch.setattr(helpers, "recording", lambda: False)


@pytest.fixture
def folder(tmp_path):
    """Two mice, a copy of one recording, the auxiliary recorder of the other in a folder of its own, and what is in every folder of a lab."""
    root = tmp_path / "recordings"
    for mouse, base in (("M1", "S1-T350001"), ("M2", "S1-T350002")):
        (root / mouse).mkdir(parents=True)
        _make(root / mouse, base, n=120, blank=(3,))
    shutil.copytree(root / "M1", root / "copy" / "M1")
    records = root / "records" / "350"
    records.mkdir(parents=True)
    for file in (root / "M2").glob("*_frames.csv"):
        file.rename(records / file.name)
    (root / "auxrec").mkdir()
    (root / "auxrec" / "S1-T350002.lvd").write_bytes(b"not a real one")
    for k in (1, 2):
        (root / f"figure {k}").mkdir()
        (root / f"figure {k}" / "image_1.tif").write_bytes(bytes(k))
        (root / f"figure {k}" / "image_1_config.h5").write_bytes(bytes(k))
    (root / "analysis").mkdir()
    for name in ("S1-T350005_cells.tif", "S1-T350005_eyeDLC_net.h5", "network.h5", "S1-T350005_eyeDLC_labeled.avi", "holiday_1.avi"):
        (root / "analysis" / name).write_bytes(b"no recording")
    (root / ".hidden").mkdir()
    shutil.copy(root / "M1" / "S1-T350001_ch525.wid", root / ".hidden" / "S1-T350009_ch525.wid")
    for k, name in enumerate(("M2", "M1", "copy/M1")):  # the newest last
        for file in (root / name).iterdir():
            os.utime(file, (1e9 + k, 1e9 + k))
    os.utime(root / "auxrec" / "S1-T350002.lvd", (1e9, 1e9))
    return root


def listed(root, below=True):
    listing = Listing()
    listing.look(root, below)
    _wait(lambda: not listing.looking())
    return listing, listing.take()


def test_a_folder_with_all_below_it(folder):
    before = {p: p.stat().st_mtime for p in folder.rglob("*")}
    listing, all_of_it = listed(folder)
    images = [e for e in all_of_it if e["base"].startswith("S1")]
    assert [(e["base"], e["where"].replace(os.sep, "/")) for e in images] == [("S1-T350001", "copy/M1"), ("S1-T350001", "M1"), ("S1-T350002", "M2")]
    assert sorted(e["where"] for e in all_of_it if e["base"] == "image_1") == ["figure 1", "figure 2"]
    assert len(all_of_it) == listing.recordings == 5 and not listing.problem
    copy, first, second = images
    assert copy["places"] == [folder / "copy" / "M1"] and first["places"] == [folder / "M1"]
    assert list(second["signals"]) == ["Aux"] and set(second["places"]) == {folder / "M2", folder / "auxrec", folder / "records" / "350"}
    assert second["records"] == str(folder / "records" / "350")
    assert {p: p.stat().st_mtime for p in folder.rglob("*")} == before


def test_what_only_looks_like_a_recording(tmp_path):
    for name in ("a_ch525.h5", "b_green.h5", "b_green.wii", "c_eye.avi", "c_eye_times.csv", "d_eye_repaired.avi", "d_eye.json", "e.eye", "f.tif", "f_aux.h5",
                 "x.tif", "x_1.h5", "x_eye.avi"):
        (tmp_path / name).write_bytes(b"x")
    assert sorted(e["base"] for e in listed(tmp_path)[1]) == list("abcdef")


def test_only_the_folder_itself(folder):
    assert listed(folder, below=False)[1] == []
    assert [e["base"] for e in listed(folder / "M1", below=False)[1]] == ["S1-T350001"]


def test_a_folder_that_is_not_there(tmp_path):
    listing, found = listed(tmp_path / "gone")
    assert found == [] and "gone cannot be read" in listing.problem


def test_only_the_newest_are_listed(folder, monkeypatch):
    monkeypatch.setattr(viewer, "MOST", 1)
    listing, found = listed(folder)
    assert len(found) == 1 and listing.recordings == 5


def test_the_search_waits_for_a_recording_and_an_older_one_ends(folder):
    records = True
    listing = Listing(lambda: records)
    listing.look(folder)
    time.sleep(0.3)
    assert listing.looking() and listing.folders == 0
    old = listing._thread
    listing.look(folder / "M1")
    old.join(2)
    assert not old.is_alive()
    records = False
    _wait(lambda: not listing.looking())
    assert [e["base"] for e in listing.take()] == ["S1-T350001"] and listing.folders == 1
    listing.look(folder)
    listing.stop()
    _wait(lambda: not listing.looking())


# ------------------------------------------------------------------ the window
@pytest.fixture
def app():
    from PySide6 import QtWidgets

    from labstyle import apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    return app


@pytest.fixture
def open_window(app, tmp_path):
    from pyris.gui.viewer_window import ViewerWindow
    windows = []

    def make(user="Anna"):
        w = ViewerWindow(user, Viewer(user, tmp_path / "kept"))
        windows.append(w)
        w.show()
        w.until = lambda done: _wait(lambda: app.processEvents() or done())
        w.until(w.playback.isVisible)
        return w
    yield make
    for w in windows:
        w.close()


def test_a_chosen_folder_is_viewed(open_window, folder, monkeypatch):
    from PySide6 import QtWidgets
    w = open_window()
    page = w.playback
    assert "Choose a folder" in page.status._label.text() and page.table.rowCount() == 0
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *_: str(folder))
    w.choose_btn.click()
    w.until(lambda: "5 recordings" in w.found._label.text())
    w.until(lambda: page.table.rowCount() == 5)
    w.until(lambda: not page.far_status.busy())  # it does not say any more that it looks
    assert page._rec is None and "Choose a recording" in page.status._label.text()  # none is opened by itself
    row = [e["base"] for e in page._entries].index("S1-T350002")
    assert page.table.item(row, page.table.col("folder")).text() == "M2"
    page.table.selectRow(row)
    w.until(lambda: page._rec is not None and 0 in page._frames)
    assert [p.isVisible() for p in page.panels] == [True, True] and page._rec.base == "S1-T350002"
    assert page._rec.movies[0].blank[3]  # its list is in the folder of the records
    page._region_drawn("rect", 10, 10, 30, 30)
    w.until(lambda: page.player.trace(0, page.regions[0]) is not None and page.player.trace(0, page.regions[0]).count)
    w.until(lambda: any("auxrec" in str(p) for p in page.ephys.searched))
    w.below.setChecked(False)  # the recording on screen stays
    w.until(lambda: "0 recordings" in w.found._label.text())
    w.until(lambda: page.table.rowCount() == 0)
    assert page._rec.base == "S1-T350002"


def test_another_recording_after_one(open_window, folder):
    """A smaller one while an ROI is selected that is not on it, and one that cannot be read: nothing of the one before stays."""
    small = folder / "small"
    small.mkdir()
    _make(small, "S1-T350003", n=20, shape=(20, 30))
    (folder / "bad.h5").write_bytes(b"")
    import h5py
    with h5py.File(folder / "bad.h5", "w") as f:
        f["other"] = [1]
    w = open_window()
    page = w.playback
    ready = lambda base: lambda: page._rec is not None and page._rec.base == base and 0 in page._frames  # noqa: E731
    page.open(str(folder / "M1" / "S1-T350001_ch525.wid"))
    w.until(ready("S1-T350001"))
    page._region_drawn("rect", 45, 25, 55, 35)
    page._select(0)
    page.open(str(small / "S1-T350003_ch525.wid"))
    w.until(ready("S1-T350003"))
    assert page.regions == [] and page.chosen is None and not w.problem_text()
    page.open(str(folder / "bad.h5"))
    w.until(lambda: "holds no images" in page.status._label.text())
    assert not any(p.isVisible() for p in (*page.panels, *page.plots.values(), page.thumb)) and not page.files.paths
    assert page.hint.text() == "" and "No recording" in page.trace_status._label.text()
    page.open(str(folder / "M1" / "S1-T350001_ch525.wid"))
    w.until(ready("S1-T350001"))
    assert page.panels[0].isVisible() and any(p.isVisible() for p in page.plots.values())


def test_the_folder_of_each_is_in_view(open_window, folder):
    deep = folder / "a folder with a long name" / "and another one below it"
    shutil.copytree(folder / "M1", deep)
    w = open_window()
    w.choose(str(folder))
    table = w.playback.table
    w.until(lambda: table.rowCount() == 6)
    c = table.col("folder")
    assert c == 1 and table.columnWidth(c) <= 170
    assert any("below it" in table.item(row, c).toolTip() for row in range(6))


def test_the_choices_are_kept_for_each_user(open_window, folder):
    w = open_window()
    w.choose(f'"{folder / "M1"}"')  # as Windows copies a path
    w.below.setChecked(False)
    w._color_chosen("ch525", "magenta")
    w.close()
    again = open_window()
    again.until(lambda: again.playback.table.rowCount() == 1)
    assert again.folder.text() == str(folder / "M1") and not again.below.isChecked()
    assert again.cfg["display"]["channel_colors"]["ch525"] == "magenta"
    assert open_window("Bruno").folder.text() == ""


def test_a_spoiled_file_of_choices_is_told(open_window, tmp_path):
    (tmp_path / "kept").mkdir()
    (tmp_path / "kept" / "Anna.yaml").write_text("folder: [\n")
    w = open_window()
    w.until(w.problems.isVisible)
    assert "cannot be read" in w.problem_text() and w.folder.text() == ""


def test_it_waits_while_a_program_records(open_window, folder, monkeypatch):
    monkeypatch.setattr(helpers, "recording", lambda: True)
    w = open_window()
    w.choose(str(folder))
    w.until(lambda: "Waits" in w.found._label.text())
    w.until(lambda: "has finished" in w.playback.trace_status._label.text())
    assert w.playback.table.rowCount() == 0
    w.engine.player.busy = w.engine.listing.busy = lambda: False
    w.until(lambda: w.playback.table.rowCount() == 5 and "Draw an ROI" in w.playback.trace_status._label.text())


def test_a_panel_in_a_window_of_its_own(open_window, folder):
    w = open_window()
    w.choose(str(folder / "M1"))
    w.until(lambda: w.playback.table.rowCount() == 1)
    w.playback.table.selectRow(0)
    w.until(lambda: w.playback._rec is not None and w.detach.keys)
    part = w.detach.keys["Playback, Recent recordings 1"]
    w.detach.take_out(part)
    w.until(lambda: w.detach.is_out(part))
    w.close()
    again = open_window()
    again.until(lambda: again.detach.out)


def test_closing_leaves_no_thread(open_window, folder):
    before = set(threading.enumerate())
    w = open_window()
    w.choose(str(folder))
    w.until(lambda: w.playback.table.rowCount() == 5)
    w.close()
    _wait(lambda: not [t for t in set(threading.enumerate()) - before if t.name in ("list recordings", "playback", "traces", "median")])


def test_the_button_in_the_start_window(app):
    from pyris.gui.profile_dialog import ProfileDialog
    d = ProfileDialog()
    d.view_btn.click()
    assert d.viewing and not d.training and d.result() == d.DialogCode.Accepted
    d.deleteLater()
    d = ProfileDialog(current="")
    assert d.view_btn.parent() is None or not d.view_btn.isVisibleTo(d)  # not while a setup is open
    d.deleteLater()


# ------------------------------------------------------------------ files of other microscopes (formats/)
def test_files_of_other_microscopes_in_the_window(open_window, tmp_path):
    import numpy as np
    from pyris.gui import theme
    from test_formats import _bruker, _images, _nwb
    for name in ("volumes", "times", "nwb"):
        (tmp_path / name).mkdir()
    images = _bruker(tmp_path / "volumes")
    _bruker(tmp_path / "times", "TSeries-2", kind="TSeries Timed Element", volts=True)
    _nwb(tmp_path / "nwb" / "a.nwb", _images(20, 12, 16))
    _nwb(tmp_path / "nwb" / "signals.nwb")
    w = open_window()
    page = w.playback

    def opened(path):
        page.open(str(path))
        w.until(lambda: page._rec is not None and page._rec.base == path.name)
        assert not page.player.take_errors()
    opened(tmp_path / "volumes" / "TSeries-1.xml")
    w.until(lambda: 1 in page._frames)
    assert page._layout.known and page.stack_row.isVisible() and page.hologram_btn.isVisible() and not page.cells_btn.isVisible() and not page.scale_btn.isVisible()
    assert np.array_equal(page._frames[1], images[0, 0, 1])
    assert [theme.channel_color(w.cfg, m.suffix) for m in page._rec.movies] == ["red", "green"]
    opened(tmp_path / "times" / "TSeries-2.xml")
    w.until(lambda: page.ephys.names)
    assert list(page.ephys.names) == ["Voltage Lick", "Voltage Speed"] and page._layout is None and page.cells_btn.isVisible()
    page._region_drawn("rect", 2, 2, 8, 8)
    w.until(lambda: page.player.trace(0, page.regions[0]) is not None and page.player.trace(0, page.regions[0]).count)
    opened(tmp_path / "nwb" / "a.nwb")
    w.until(lambda: "running running" in page.ephys.names)
    w.until(lambda: "mouse M7" in page.status._label.text())
    opened(tmp_path / "nwb" / "signals.nwb")
    w.until(lambda: page.ephys.names)
    assert not page._rec.movies and not page.panels[0].isVisible()


def test_layers_of_another_microscope(open_window, tmp_path):
    import tifffile

    from test_formats import _images
    images = _images(15, 3, 12, 16)
    tifffile.imwrite(tmp_path / "p.ome.tif", images, ome=True, metadata={"axes": "TZYX"})
    w = open_window()
    page = w.playback
    page.open(str(tmp_path / "p.ome.tif"))
    w.until(lambda: page._rec is not None)
    assert [page.layer.itemText(k) for k in range(page.layer.count())] == ["depth 1 of 3", "depth 2 of 3", "depth 3 of 3"] and page.layer.isVisible()
    page.layer.setCurrentIndex(2)
    w.until(lambda: page._rec.layer == 2 and 0 in page._frames)
    assert (page._frames[0] == images[0, 2]).all()
    assert page._step == 1  # so short: of 1 % of its frames there would be no trace
