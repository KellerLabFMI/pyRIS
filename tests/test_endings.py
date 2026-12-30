"""Raw files with another ending than the usual one: recorded, found again without the settings of the setup, and nothing changed for the setups of the lab."""

import copy
import os
import time
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris import rigs
from pyris.engine import endings, recorded
from pyris.engine.compression import main as compress
from pyris.engine.config import SESSION_KEYS, defaults, load_config
from pyris.engine.playback import BinMovie, Movie, Recording, find_recordings

ENGINES = {"widefield": ".wid", "twophoton": ".bin", "auxrec": ".lvd", "photometry": ".lvd", "ephys": ".dat", "electrodes": ".dat"}


def until(done, seconds=30):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def look(rec):
    return recorded.everything(rec.base, [rec.folder])


# ------------------------------------------------------------------ the setting
def test_which_endings_can_be_used():
    assert endings.raw_ending({}, ".wid") == endings.raw_ending({"raw_ending": " "}, ".wid") == ".wid"
    assert endings.raw_ending({"raw_ending": "raw"}, ".wid") == endings.raw_ending({"raw_ending": ".raw"}, ".wid") == ".raw"
    assert endings.raw_ending({"raw_ending": "WID"}, ".wid") == ".wid"  # Windows takes them for the same
    assert endings.raw_ending({"raw_ending": "bin"}, ".wid") == ".bin"
    for bad in ("a b", "../x", "raw.gz", "x" * 17, "h5", "wii", "INI", "tif", "json", "eye", "exe"):
        with pytest.raises(ValueError, match="raw files"):
            endings.raw_ending({"raw_ending": bad}, ".wid")


def test_every_program_has_the_setting_and_the_usual_ending_without_it():
    for engine in ENGINES:
        assert defaults(engine)["raw_ending"] == ""
    assert "raw_ending" not in SESSION_KEYS  # only what somebody has entered in Settings or in the rig file


def test_the_setups_of_the_lab_keep_their_endings_and_do_not_have_the_field():
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    from pyris.gui.settings_page import own_ending
    for name, rig in rigs.rigs().items():
        cfg = load_config(rig.path)
        assert not cfg.get("raw_ending"), name
        assert own_ending(cfg, ".wid") == [], name


# ------------------------------------------------------------------ which file it is
def test_a_file_is_known_by_what_the_settings_file_says(tmp_path):
    def put(name, text=""):
        (tmp_path / name).write_text(text)
        return tmp_path / name
    put("a_ch1.wii", "[widefield config]\nFrameRate = 50\nRaw_ending = raw\n")
    put("b_ch1.ini", 'pyris.raw_ending="DAT"\n')
    put("c.ach", '[main]\npyris.raw_ending = "bin"\n')
    put("d_LFP.oebin", '{"continuous": [], "raw_ending": "raw"}')
    for name, usual in (("a_ch1.raw", ".wid"), ("b_ch1.dat", ".bin"), ("c.bin", ".lvd"), ("d_LFP.raw", ".dat")):
        path = put(name)
        assert endings.format_of(path) == usual == endings.format_of(path, {p.name for p in tmp_path.iterdir()})
        assert endings.raw_beside(path.with_suffix(endings.SETTINGS[usual])).name.lower() == name.lower()
    put("e.ach", "[main]\n")
    for name in ("e.vrd", "e.face", "e.docx", "f.raw", "a_ch1.wii", "a_ch1.txt", "g.wid", "g.bin"):  # what is not said is not guessed
        assert endings.format_of(put(name)) == Path(name).suffix


def test_usual_endings_open_no_settings_file(tmp_path, monkeypatch):
    for name in ("a_ch1.wid", "a_ch1.wii", "b_ch1.bin", "b_ch1.ini", "c.lvd", "c.ach", "c.vrd", "c.eye", "d_EEG.dat", "d_EEG.oebin", "d_EEG.npy"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setattr(endings, "_read", lambda settings: pytest.fail(f"{settings} was read"))
    names = {p.name for p in tmp_path.iterdir()}
    for name in names:
        assert endings.format_of(tmp_path / name, names) == endings.format_of(tmp_path / name) == Path(name).suffix


# ------------------------------------------------------------------ recorded and found again
def test_widefield(tmp_path):
    from test_saved_channels import _cfg

    from pyris.engine.engine import Engine
    cfg = _cfg(tmp_path, "separate")
    cfg["raw_ending"] = "raw"
    cfg["storage"]["save_details"] = False
    e = Engine(cfg)
    try:
        e.wait_ready()
        e.start_recording(duration_s=1.5)
        r = e.wait_idle(30)
    finally:
        e.shutdown()
    folder = tmp_path / "rec"
    assert not r["problems"] and len(r["files"]) == 2 and {p.suffix for p in folder.iterdir()} == {".raw", ".wii"}
    found = find_recordings(folder)
    assert [f["base"] for f in found] == ["S1-T2", "S1-T1"] and list(found[0]["channels"]) == ["ch525", "ch610"]
    rec = Recording.from_file(folder / "S1-T1_ch525.raw", look=look)
    assert [type(m) for m in rec.movies] == [Movie, Movie] and rec.fps and not rec.problems and rec.movies[0].frame(0).any()
    files = recorded.files_of("S1-T1", [folder])
    assert [p.name for p in files[:2]] == ["S1-T1_ch525.raw", "S1-T1_ch610.raw"]
    # the compressed copy, and back
    raw = folder / "S1-T1_ch525.raw"
    before = raw.read_bytes()
    assert compress([str(folder), "--delete-raw", "--codec", "gzip"]) == 0 and not raw.exists()
    assert find_recordings(folder)[1]["channels"]["ch525"].endswith("S1-T1_ch525.h5")
    assert compress([str(raw.with_suffix(".h5")), "--to-wid"]) == 0 and raw.read_bytes() == before


def test_a_widefield_movie_is_known_before_its_recording_has_ended(tmp_path):
    from pyris.engine.recorder import InfoWriter, Recorder
    (tmp_path / "x").mkdir()
    write = InfoWriter({"fps": 50.0, "exposure_s": 0.01, "roi": [0, 0, 8, 4]}, (4, 8), False)
    for name, more in (("a", {"Raw_ending": "raw"}), ("b", {})):
        raw, wii = tmp_path / f"{name}_ch1.{more.get('Raw_ending', 'wid')}", tmp_path / f"{name}_ch1.wii"
        spec = {"index": 0, "lost_file": str(tmp_path / "x" / name), "outputs": [{"wid": str(raw), "wii": str(wii), "frames_csv": "", "wii_extra": more}]}
        r = Recorder(spec, 100, 10, lambda *_: None, write)
        assert wii.exists() == bool(more)  # those of the lab are written at the end, as before
        r.close()
        assert endings.format_of(raw) == ".wid" and "Frames_saved = 0" in wii.read_text()


def test_two_photon(tmp_path):
    from test_twophoton_engine import light, make

    from pyris.engine.quests.sources import game_of
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    cfg = make(tmp_path)
    cfg["raw_ending"] = "dat"
    cfg["storage"]["save_details"] = False
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        light(e)
        e.start_recording()
        r = e.wait_idle(30)
    finally:
        e.shutdown()
    folder = tmp_path / "data"
    assert not r["problems"] and {p.suffix for p in folder.iterdir()} == {".dat", ".ini"}
    rec = Recording(find_recordings(folder)[0])
    assert all(type(m) is BinMovie and m.fps and m.format == ".bin" for m in rec.movies) and rec.movies[0].skip
    assert game_of(rec.movies[0].path) == "cells"
    assert all("=" in line for line in (folder / "S1-T1_ch525.ini").read_text().splitlines())  # readini.m stops at any other


@pytest.mark.parametrize("process", [False, True])
def test_electrodes(tmp_path, monkeypatch, process):
    from pyris.engine.ephys import oefile
    from pyris.engine.ephys.engine import EphysEngine
    from pyris.engine.ephys.settings import ELECTRODES, check
    monkeypatch.setattr(EphysEngine, "PROCESS", process)
    cfg = copy.deepcopy(ELECTRODES)
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               _path=str(tmp_path / "rig.yaml"), _simulate=True, raw_ending="raw")
    cfg["hardware"]["lines"] = "simulated"
    cfg["simulation"].update(first_s=3.0, high_s=4.0, period_s=50.0)  # long: when the computer pauses for a whole recording, it gets no stack ID
    cfg["recorder"].update(pre_s=0.5, post_s=0.25, late_ms=1e9)
    with pytest.raises(ValueError, match="raw files"):
        check({**cfg, "raw_ending": "npy"})
    e = EphysEngine(cfg)
    try:
        e.wait_ready()
        e.listen()
        until(lambda: e.recordings)
        e.stop()
        e.settle()
    finally:
        e.shutdown()
    folder = tmp_path / "raw"
    assert e.recordings[0]["base"] == "S1-T1", e.recordings[0]["problems"]
    assert (folder / "S1-T1_LFP.raw").exists() and not list(folder.glob("*.dat"))
    data = oefile.read(folder / "S1-T1_LFP")["data"]
    source, = recorded.everything("S1-T1", [folder]).sources
    assert source.kind == "LFP" and len(data) and np.array_equal(source.data(), data)
    assert Recording.from_file(folder / "S1-T1_LFP.raw", look=look).base == "S1-T1"


def test_auxiliary_recorder(tmp_path):
    from test_auxrec import config, read_lvd

    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.engine.auxrec.settings import check
    from pyris.engine.vrcontrol.signals import read_playback
    cfg = {**config(tmp_path, speed=5.0), "raw_ending": "raw"}
    with pytest.raises(ValueError, match="raw files"):
        check({**cfg, "raw_ending": "ach"})
    e = AuxRecEngine(cfg)
    try:
        e.wait_ready()
        e.listen()
        until(lambda: e.recordings)
        e.stop()
        until(lambda: e.state == "idle")
    finally:
        e.shutdown()
    folder = tmp_path / "data"
    file = folder / "S1-T1.raw"
    assert e.recordings[0]["base"] == "S1-T1" and not list(folder.glob("*.lvd"))
    source, = recorded.everything("S1-T1", [folder]).sources
    assert source.known and np.array_equal(source.data(), read_lvd(file)[1])
    assert find_recordings(folder, signals=True)[-1]["signals"] == {"Aux": str(file)}
    assert Recording.from_file(file, look=look).base == "S1-T1"
    assert read_playback(file, {"shutter": "shutter", "speed": "Running"})[1] == 1000


def test_photometry(tmp_path):
    from test_photometry import config

    from pyris.engine.photometry.engine import PhotometryEngine
    e = PhotometryEngine({**config(tmp_path, first_s=4.0, high_s=2.0), "raw_ending": "raw"})
    try:
        e.wait_ready()
        e.listen()
        e.lights_on()
        until(lambda: e.recordings)
    finally:
        e.shutdown()
    assert not e.recordings[0]["problems"] and (tmp_path / "data" / "S1-T1.raw").exists()
    kinds = {s.kind: s for s in recorded.everything("S1-T1", [tmp_path / "data"]).sources}
    assert set(kinds) == {"Aux", "Photometry"} and kinds["Photometry"]._recorder is not None


# ------------------------------------------------------------------ the window
def test_the_field_in_settings(tmp_path):
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    from types import SimpleNamespace

    from pyris.engine.newrig import empty
    from pyris.gui.auxrec.window import sections as aux
    from pyris.gui.ephys.window import sections as ephys
    from pyris.gui.settings_page import SettingsPage, default_sections
    from pyris.gui.twophoton.settings import sections as twophoton
    for engine, of in (("widefield", default_sections), ("fiber", default_sections), ("twophoton", twophoton), ("auxrec", aux), ("ephys", ephys),
                       ("electrodes", ephys)):
        cfg = {**empty(engine), "_path": str(tmp_path / engine / "rig.yaml")}
        general = next(s for s in of(cfg) if s[0] == "General")
        there = [f for f in general[3] if f.path == ("raw_ending",)]
        assert len(there) == (engine != "fiber"), engine  # TIFF stays TIFF
        lab = next(s for s in of({**cfg, "rig": {"engine": engine}}) if s[0] == "General")
        assert [f.path for f in lab[3]] == [f.path for f in general[3] if f.path != ("raw_ending",)]
        if there:
            assert there[0].usual == ENGINES[engine] and there[0].widget.placeholderText() == ENGINES[engine][1:]
    (tmp_path / "widefield").mkdir()
    cfg = {**empty("widefield"), "_path": str(tmp_path / "widefield" / "rig.yaml")}
    page = SettingsPage(SimpleNamespace(cfg=cfg, state="idle"), sections=[s for s in default_sections(cfg) if s[0] == "General"])
    field = next(f for f in page.fields["General"] if f.path == ("raw_ending",))
    field.widget.setText("h5")
    page.apply()
    assert "other files have this ending" in page.msg.text() and not (tmp_path / "widefield" / "settings.yaml").exists()
    field.widget.setText("raw")
    page.apply()
    assert load_config(tmp_path / "widefield" / "rig.yaml")["raw_ending"] == "raw"
    page.deleteLater()
