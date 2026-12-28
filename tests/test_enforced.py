"""What a lab-config enforces: no user can change it, whichever way."""

import json
from types import SimpleNamespace

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import drivers, rigs
from pyris.engine import config, enforced, labformats, newrig, profiles
from pyris.engine.config import REPO_ROOT, load_config, save_overrides
from pyris.gui import lab_lock, theme
from pyris.gui.settings_page import SettingsPage

RIG, TWO = "rig1-wf-2c", "rig2-2p"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def write(folder, place, **values):
    file = folder / "pyris" / "rigs" / place
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump(values), encoding="utf-8")


def cfg_of(name, **more):
    return load_config(REPO_ROOT / "rigs" / name / "rig.yaml", session=False, **more)


def paths():
    return [*(REPO_ROOT / "rigs").glob("*/rig.yaml"), *(REPO_ROOT / "rigs").glob("*/*/rig.yaml")]


def test_without_it_nothing_is_different(private_settings):
    before = {p: load_config(p, session=False) for p in paths()}
    assert not any("_enforced" in cfg for cfg in before.values())
    write(private_settings, "lab.yaml", enforce=None)
    write(private_settings, f"{RIG}/rig.yaml", enforce={})
    assert {p: load_config(p, session=False) for p in paths()} == before


def test_it_comes_over_the_setup_the_profile_and_the_saved_settings(private_settings, monkeypatch, tmp_path):
    monkeypatch.setenv("PYRIS_USER_FOLDER", str(tmp_path / "users"))
    path = REPO_ROOT / "rigs" / RIG / "rig.yaml"
    cfg = cfg_of(RIG)
    cfg["laser"]["max_power_mw"], cfg["storage"]["max_file_min"], cfg["leds"][0]["current_percent"] = 99, 60.0, 77
    write(private_settings, "lab.yaml", enforce={"laser": {"max_power_mw": 40}, "storage": {"max_file_min": 4}, "board": {"sample_rate_hz": 5000}})
    write(private_settings, f"{RIG}/rig.yaml", laser={"max_power_mw": 60}, enforce={"laser": {"max_power_mw": 30}, "leds": {0: {"current_percent": 55}}})
    data = {"config": profiles.snapshot(cfg), "optics": None}
    for now in (cfg_of(RIG), profiles._load("Ann", data, path)):
        assert (now["laser"]["max_power_mw"], now["storage"]["max_file_min"], now["board"]["sample_rate_hz"], now["leds"][0]["current_percent"]) == (30, 4, 5000, 55)
        assert now["leds"][0]["suffix"] == cfg["leds"][0]["suffix"] and "enforce" not in now
        kept = profiles.snapshot(now)
        assert "max_power_mw" not in kept["laser"] and "max_file_min" not in kept["storage"] and "_enforced" not in kept
        assert labformats.fixed(now, "laser", "max_power_mw") and labformats.fixed(now, "leds", 0, "current_percent")
        assert not labformats.fixed(now, "leds", 1, "current_percent") and not labformats.fixed(now, "laser", "com_port")
    data = {"config": profiles.snapshot(cfg_of(RIG)), "optics": None}  # a profile from this time is whole again when nothing is enforced any more
    write(private_settings, "lab.yaml")
    write(private_settings, f"{RIG}/rig.yaml")
    now = profiles._load("Ann", data, path)
    assert now["laser"]["max_power_mw"] == cfg_of(RIG)["laser"]["max_power_mw"] and set(now["leds"][0]) == set(cfg_of(RIG)["leds"][0])


def test_a_part_and_a_unit_have_their_own(private_settings):
    write(private_settings, "rig1-wf-1c-4x/rig.yaml", enforce={"storage": {"max_file_min": 3}}, parts={"B": {"enforce": {"storage": {"max_file_min": 2}}}})
    assert [cfg_of(f"rig1-wf-1c-4x/{u}")["storage"]["max_file_min"] for u in "AB"] == [3, 2]
    assert not rigs.not_used(rigs.rigs()["rig1-wf-1c-4x"])


@pytest.mark.parametrize("entry", [{"laser": 5}, {"laser": {"max_power_mw": "much"}}, {"laser": {"max_power_mw": float("nan")}}, {"storage": {"limit_file": 1}},
                                   {"board": {"device": {"a": 1}}}, {"leds": 5}, {"leds": {"first": {"name": "a"}}}, {"shutters": {"a": 1}}, "all", ["laser"]])
def test_a_value_that_cannot_be_used_stops_the_setup_and_names_the_file(private_settings, entry):
    write(private_settings, "lab.yaml", enforce=entry)
    with pytest.raises(ValueError, match=r"lab\.yaml.*cannot be used: enforce"):
        cfg_of(RIG)


def test_what_is_not_enforced_is_told_and_stops_nothing(private_settings):
    rig = rigs.rigs()[RIG]
    assert not rigs.not_used(rig)
    write(private_settings, "lab.yaml", enforce={"laser": {"max_powr_mw": 5, "max_power_mw": 5}, "lasr": {"max_power_mw": 5}, "acquisition": {"exposure_ms": 5},
                                                 "digitizer": {"dark_ms": 100}, "save": {"format": "eye"}, "stack_id_folder": "x"})
    write(private_settings, f"{RIG}/rig.yaml", enforce={"digitizer": {"dark_ms": 100}, "leds": {7: {"current_percent": 5}}})
    said = rigs.not_used(rig)
    assert "does not know it: laser.max_powr_mw, lasr.max_power_mw." in said and "locked anyway: acquisition.exposure_ms, save.format, stack_id_folder." in said
    assert "does not know it: digitizer.dark_ms, leds.7.current_percent." in said
    cfg = cfg_of(RIG)
    assert cfg["laser"]["max_power_mw"] == 5 and cfg["acquisition"]["exposure_ms"] != 5 and "digitizer" not in cfg


def test_what_is_chosen_in_a_window_exists_in_a_program():
    known = [config.defaults(e) for e in rigs.ENGINES]
    assert not [s for s in enforced.CHOSEN if not any(labformats.has(d, s) for d in known)]
    left = {k for k in config.SESSION_KEYS if k not in enforced.CHOSEN}
    assert left == {"save_folder", "storage", "command"}  # their inputs outside the page Settings are locked one by one


def test_no_way_of_saving_changes_it(private_settings):
    write(private_settings, "lab.yaml", enforce={"laser": {"max_power_mw": 30}, "board": {"laser_line": "port0/line5"}})
    cfg = cfg_of(RIG)
    cfg["laser"]["max_power_mw"] = 80  # as a window that enters it first
    with pytest.raises(ValueError, match="laser.max_power_mw: enforced for the lab"):
        save_overrides(cfg, {"laser": dict(cfg["laser"])})
    assert cfg["laser"]["max_power_mw"] == 30
    enforced.allow(cfg, {"laser": {**cfg["laser"], "max_power_mw": 20}, "board": dict(cfg["board"]), "display": {}})  # a device with a lower limit
    with pytest.raises(ValueError, match="board.laser_line"):
        enforced.allow(cfg, {"board": {**cfg["board"], "laser_line": ""}})


def test_of_the_limit_of_a_device_and_of_the_lab_the_lower_one_counts(private_settings):
    device = next(d for d in drivers.devices().values() if d.kind == "laser" and "max_power_mw" in d.settings.get("laser", {}))
    its = device.settings["laser"]["max_power_mw"]
    for lab in (its / 2, its * 2):
        write(private_settings, "lab.yaml", enforce={"laser": {"max_power_mw": lab}})
        cfg = cfg_of(RIG)
        drivers.apply(cfg, device.id)
        assert cfg["laser"]["max_power_mw"] == min(its, lab)
        enforced.allow(cfg, {"laser": dict(cfg["laser"])})  # another field of the same section can be saved


def test_the_page_settings_shows_it_locked(app, private_settings, tmp_path):
    write(private_settings, "lab.yaml", enforce={"storage": {"max_file_min": 4}, "shutters": [{"name": "S", "line": "port0/line7", "mode": "auto", "covers": ["laser"], "open_ms": 20}]})
    cfg = cfg_of(RIG)
    cfg["_path"] = str(tmp_path / "rig.yaml")
    page = SettingsPage(SimpleNamespace(cfg=cfg, state="idle", file_bytes_per_s=1e6))
    rows = [name for name, *_ in page.sections]
    page.nav.setCurrentRow(rows.index("Storage"))
    f = next(f for f in page.fields["Storage"] if f.path == ("storage", "max_file_min"))
    assert not f.widget.isEnabled() and f.widget.toolTip() == lab_lock.WORDS and f.value() == 4
    page.restore_defaults()
    assert f.value() == 4
    page.nav.setCurrentRow(next(i for i, s in enumerate(page.sections) if s[3] == "shutters"))
    assert not any(w.isEnabled() for w in page.sh_inputs)
    page.sh_table.removeRow(0)
    page.apply()
    assert "enforced" in page.msg.text() and not (tmp_path / "settings.yaml").exists() and len(cfg["shutters"]) == 1


def test_an_enforced_save_folder_is_the_only_one(app, private_settings):
    write(private_settings, "lab.yaml", enforce={"save_folder": "D:/RawData"})
    for path in paths():
        cfg = load_config(path, session=False)
        if "save_folder" in cfg:
            assert cfg["save_folder"] == "D:/RawData" and not cfg.get("save_folders") and not any(cfg.get("camera_folders") or [])
    edit = theme.PathEdit("D:/RawData")
    row = theme.folder_row(edit, lambda: None)
    assert row and lab_lock.folder(cfg_of(RIG), edit) and edit.isReadOnly() and edit.browse.isHidden()


@pytest.mark.parametrize("name", [RIG, TWO])
def test_the_windows_keep_it(app, private_settings, tmp_path, name):
    folder = str(tmp_path / "raw").replace("\\", "/")
    write(private_settings, "lab.yaml", enforce={"save_folder": folder, "storage": {"limit_file": True, "max_file_min": 4}})
    cfg = cfg_of(name)
    engine_class, window_class = (rigs.load_class(cfg["rig"]["engine"], window=w) for w in (False, True))
    cfg.update(_path=str(tmp_path / "rig.yaml"), records_folder=str(tmp_path / "records"), _simulate=True)
    engine = engine_class(cfg)
    w = window_class(engine)
    try:
        assert w.folder.isReadOnly() and w.folder.browse.isHidden()
        w.folder.setText("C:/mine")
        w._folder_changed() if name == TWO else w._folders_changed()
        if name == TWO:
            w.acq.max_file.setValue(9)
            w._params()
            assert not w.acq.max_file.isEnabled()
        else:
            assert w.split_folders.isHidden()
        assert engine.cfg["save_folder"] == folder and engine.cfg["storage"]["max_file_min"] == 4
    finally:
        engine.shutdown()
        w.deleteLater()


def test_a_new_setup_does_not_take_it_along(private_settings):
    write(private_settings, "lab.yaml", enforce={"laser": {"max_power_mw": 7}, "stim_lines": {"own1": {"trigger": "port0/line3"}}})
    cfg = newrig.empty("widefield")
    config.apply_lab(cfg, REPO_ROOT / "rigs" / RIG / "rig.yaml")
    assert cfg["laser"]["max_power_mw"] == 7 and "7" not in json.dumps(newrig.rig_file(cfg).get("laser", {}).get("max_power_mw", ""))
