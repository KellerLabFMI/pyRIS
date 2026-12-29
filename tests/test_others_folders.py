"""Where the other computers of a setup save, entered after the setup was made (gui/others_folders.py, linked.as_entered)."""

import json
import os
import socket
import time

import pytest
import yaml
from PySide6 import QtWidgets

from pyris.engine import helpers, linked, shared
from pyris.engine.config import REPO_ROOT, load_config
from pyris.gui.others_folders import OthersDialog, OthersFolders
from pyris.gui.shared_part import SharedPart
from test_acquire_layout import window  # noqa: F401
from test_ephys_traces import aux, images

MAIN, AUX = "rig4-2p", "rig4-2p-aux"
RIGS = REPO_ROOT / "rigs"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def until(app, what, seconds=15):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "took too long"
        app.processEvents()
        time.sleep(0.02)


@pytest.fixture
def preset(private_settings, tmp_path, monkeypatch):
    """As on a setup that got all its paths from the private settings: the stack ID goes through a server, and nobody was asked for a folder."""
    monkeypatch.setattr(helpers, "recording", lambda: False)
    (tmp_path / "server").mkdir()
    for setup, computer in ((MAIN, "pc-main"), (AUX, "pc-aux")):
        file = private_settings / "pyris" / "rigs" / setup / "rig.yaml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(yaml.safe_dump({"rig": {"computers": [computer]}, "current_stack_id_file": str(tmp_path / "server" / "now.json"),
                                        "save_folder": str(tmp_path / f"own_{setup}")}), encoding="utf-8")
    return tmp_path


def cfg_of(setup):
    return load_config(RIGS / setup / "rig.yaml", session=False)


def told(preset, setup=AUX, computer="PC-AUX", network="", recording=False, local="D:\\Raw"):
    folder = preset / "server" / "now_computers"
    folder.mkdir(exist_ok=True)
    (folder / f"{computer}_{setup}.json").write_text(json.dumps({"computer": computer, "setup": setup, "recording": recording, "count": str(time.time()), "folders": [
        {"local": local, "network": network, "records": False}, {"local": f"{local}\\records", "network": "", "records": True}]}), encoding="utf-8")


def test_what_was_entered_counts_for_all_folders_inside():
    P = linked.Place
    said = [P("PC", "aux", "D:\\Raw", "", False), P("PC", "aux", "d:\\raw\\records", "", True), P("PC", "aux", "E:\\x", "\\\\PC\\x", True),
            P("PC", "other", "D:\\Raw", "", False), P("HERE", "aux", "C:\\a", "C:\\a", False)]
    now = linked.as_entered(said, {"aux": "/far", "new": "/new"}, "HERE")
    assert [p.path for p in now] == [os.path.join(os.sep, "far"), os.path.join(os.sep, "far", "records"), "\\\\PC\\x", "", "C:\\a", "/new"]
    assert linked.as_entered(said, {}, "HERE") == said


def test_the_entry_of_a_user_counts_at_once(preset):
    far = preset / "far"
    (far / "records").mkdir(parents=True)
    told(preset)
    one = linked.Linked(cfg_of(MAIN))
    try:
        one.saves_to([preset])
        until_ = time.monotonic() + 10
        while "is not shared" not in one.words()[2]:
            assert time.monotonic() < until_ and one.folders() == []
            time.sleep(0.05)
        shared.enter_saves("rig2-2p-aux", str(preset))  # of another setup in the same pyRIS folder
        shared.enter_saves(AUX, str(far))
        while one.folders() != [far, far / "records"]:
            assert time.monotonic() < until_
            time.sleep(0.05)
        assert one.records_of(far) == far / "records" and one.words()[:2] == ("idle", "Also from PC-AUX")
        told(preset, recording=True)  # a recording there comes first, as before
        while not one.recording():
            assert time.monotonic() < until_
            time.sleep(0.05)
        told(preset)
        shared.enter_saves(AUX, "")
        while one.folders():
            assert time.monotonic() < until_ + 10
            time.sleep(0.05)
    finally:
        one.close()


def test_without_the_common_folder_nothing_is_read(preset, monkeypatch):
    monkeypatch.setattr(linked, "UNSURE_S", 0.2)
    (preset / "server").rmdir()
    shared.enter_saves(AUX, str(preset))
    one = linked.Linked(cfg_of(MAIN))
    try:
        one.saves_to([preset])
        end = time.monotonic() + 10
        while one.words()[1] != "Nothing is read":
            assert time.monotonic() < end and one.folders() == []
            time.sleep(0.05)
        assert "server" in one.words()[2]
    finally:
        one.close()


def test_main_and_aux_show_each_other(preset):
    [a] = linked.others(cfg_of(MAIN))
    assert (a.setup, a.words, a.computer, a.local) == (AUX, "Aux", "PC-AUX", "") and linked.state(a)[0] == "idle"
    [m] = linked.others(cfg_of(AUX))
    assert (m.setup, m.words, m.computer) == (MAIN, "Main", "PC-MAIN")
    told(preset)
    told(preset, setup="more", computer=socket.gethostname())  # on this computer: nothing to enter
    [a] = linked.others(cfg_of(MAIN))
    assert a.example == "\\\\PC-AUX\\Raw" and linked.state(a)[0] == "warning" and "D:\\Raw is not shared" in linked.state(a)[1]
    told(preset, network=str(preset))
    [a] = linked.others(cfg_of(MAIN))
    assert linked.state(a) == ("ok", f"Found by itself: {preset}") and linked.state(a, str(preset / "no"))[0] == "error"
    told(preset, network=str(preset), recording=True)
    assert "records now" in linked.state(linked.others(cfg_of(MAIN))[0])[1]


def test_it_is_entered_in_settings(app, preset):
    told(preset)
    part = SharedPart(cfg_of(MAIN))
    part.show()
    try:
        until(app, lambda: AUX in part.others.rows and "not shared" in part.others.rows[AUX].note._label.text())
        row = part.others.rows[AUX]
        assert "PC-AUX" in row.title.text() and row.edit.placeholderText() == "\\\\PC-AUX\\Raw"

        def enter(text):
            row.edit.setText(text)
            row.edit.editingFinished.emit()
        for bad in ("Raw", "D:\\Raw", str(preset / f"own_{MAIN}")):  # as it is called there, or a folder of this computer
            enter(bad)
            assert row.note._said[0] == "error" and "\\\\PC-AUX\\Raw" in row.note._said[1] and shared.saves() == {}
        enter(f'"{preset}"')
        until(app, lambda: row.note._said[0] == "ok")
        assert shared.saves() == {AUX: str(preset)} == {AUX: row.edit.text()}
        shared.enter("rig2-wf-1c", "//x/pyRIS")  # the other entries of this file stay
        assert shared.saves() == {AUX: str(preset)}
        enter("")
        until(app, lambda: row.note._said[0] == "warning")
        assert shared.saves() == {} and shared._read()["folders"] == {"rig2-wf-1c": "//x/pyRIS"}
        # the stack ID goes through the server: the shared folder is not missed
        until(app, lambda: "not needed" in part.note._said[1])
        assert part.note._said[0] == "idle"
    finally:
        part.close()
        part.deleteLater()


def test_a_named_file_that_is_away_is_an_error(preset):
    cfg = cfg_of(AUX)
    where = shared.of(cfg)
    file = shared.elsewhere(cfg, where)
    assert file == preset / "server" / "now.json" and shared.state(where, file)[0] == "idle"
    (preset / "server").rmdir()
    assert shared.state(where, file)[0] == "error" and "server" in shared.state(where, file)[1]


def test_the_main_does_not_call_it_unconnected(preset):
    beside = linked.common_folder(cfg_of(MAIN))
    assert "has not connected yet" in shared.listeners(MAIN, beside)[0][1]
    told(preset)
    kind, words = shared.listeners(MAIN, beside)[0]
    assert kind == "ok" and "on PC-AUX." in words and "D:\\Raw (not shared there)" in words


def test_the_window_grows_with_its_rows(app, preset):
    told(preset)
    w = OthersDialog(cfg_of(MAIN))
    w.show()
    try:
        until(app, lambda: AUX in w.folders.rows and w.folders.rows[AUX].note._said[0] == "warning")
        until(app, lambda: w.height() >= w.layout().totalHeightForWidth(w.width()))
        row = w.folders.rows[AUX]
        assert row.edit.height() >= row.edit.sizeHint().height()
    finally:
        w.close()
        w.deleteLater()


def test_a_setup_alone(app, tmp_path):
    folders = OthersFolders({"_path": str(tmp_path / "x.yaml")})
    folders.show()
    until(app, lambda: folders.note._said[1].startswith("No other computer"))
    folders.close()
    folders.deleteLater()


def test_the_viewer_finds_them_after_the_entry(window, tmp_path, monkeypatch):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    far = tmp_path / "far"
    far.mkdir()
    images(tmp_path)
    aux(far, "S1-T4")
    monkeypatch.setattr(helpers, "recording", lambda: False)
    monkeypatch.setattr(linked, "team", lambda cfg: {"aux": "Aux"})
    e.linked = linked.Linked({"_path": str(tmp_path / "setups" / "main" / "rig.yaml"), "current_stack_id_file": str(tmp_path / "current.json")})
    try:
        e.linked.saves_to([tmp_path])
        w.show_page("Playback")
        w.pump(1)
        assert page.others_btn.isVisible() and page.table.rowCount() == 1
        opened = []
        monkeypatch.setattr(OthersDialog, "exec", lambda self: opened.append(self))
        page.others_btn.click()
        assert opened
        shared.enter_saves("aux", str(far))
        end = time.monotonic() + 15
        while page.table.rowCount() != 2:
            assert time.monotonic() < end
            w.pump(0.05)
    finally:
        e.linked.close()
