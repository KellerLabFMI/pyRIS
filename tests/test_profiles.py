"""User profiles: everything back as it was saved, nothing of the animal, nothing of other profiles touched."""

import pytest
import yaml

from pyris.engine import optics as om
from pyris.engine import profiles
from pyris.engine.config import load_config, save_overrides, save_session


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "widefield.yaml"
    p.write_text(yaml.safe_dump({"file_prefix": "RIG", "laser": {"max_power_mw": 20}}), encoding="utf-8")
    return p


def _cfg(path):
    cfg = load_config(path)
    cfg["optics_file"] = str(path.with_name("optics.yaml"))
    return cfg


def test_all_settings_come_back(path):
    cfg = _cfg(path)
    cfg["acquisition"].update(roi=[424, 470, 1200, 1108], exposure_ms=7.5)
    cfg["camera_folders"] = ["D:/a", "E:/b"]
    cfg["display"]["channel_colors"] = {"ch525": "cyan", "ch610": "#ff8000"}
    cfg["session_info"].update(subject_id="M-1", notes="n", experimenter="Zoë")
    optics = om.load_optics(cfg)
    optics["microscopes"][0]["name"] = "Mine"
    profiles.save("Zoë 1", cfg, optics)
    got = profiles.load("Zoë 1", path)
    want = {k: v for k, v in cfg.items() if not k.startswith("_")}
    want["session_info"] = {**want["session_info"], "subject_id": "", "notes": ""}  # belong to the animal
    assert {k: v for k, v in got.items() if not k.startswith("_")} == want
    assert om.load_optics(got)["microscopes"][0]["name"] == "Mine"
    assert om.load_optics(_cfg(path))["microscopes"][0]["name"] != "Mine"
    assert profiles.names(path) == ["Zoë 1"] and profiles.exists("zoë 1", path)


def test_an_open_profile_leaves_the_rig_and_other_profiles_alone(path):
    cfg = _cfg(path)
    for name in ("A", "B"):
        profiles.save(name, cfg, om.load_optics(cfg))
    b = (profiles.folder("B", path) / "Standard.yaml").read_bytes()
    a = profiles.load("A", path)
    a["session_info"]["subject_id"] = "M-2"
    a["session_info"]["experimenter"] = "me"
    a["acquisition"]["exposure_ms"] = 3.0  # not saved: only Update does that
    save_overrides(a, {"laser": {**a["laser"], "max_power_mw": 5}})
    save_session(a)
    om.save_optics(a, {**om.load_optics(a), "current": "other"})
    again = profiles.load("A", path)
    assert again["laser"]["max_power_mw"] == 5 and again["acquisition"]["exposure_ms"] != 3.0
    assert again["session_info"]["experimenter"] == "me" and again["session_info"]["subject_id"] == ""
    assert om.load_optics(again)["current"] == "other"
    assert (profiles.folder("B", path) / "Standard.yaml").read_bytes() == b
    assert sorted(p.name for p in path.parent.iterdir()) == ["users", "widefield.yaml"]
    assert profiles.device_differences("A", path) == [("laser max power mw", 20, 5)]
    assert profiles.device_differences("B", path) == []


def test_device_settings_waiting_for_a_restart_are_saved(path):
    cfg = _cfg(path)
    cfg["_pending"] = {"file_prefix": "NEW"}
    profiles.save("A", cfg, None)
    assert profiles.load("A", path)["file_prefix"] == "NEW" and cfg["file_prefix"] == "RIG"


def test_computed_rate_is_no_change(path):
    cfg = _cfg(path)
    cfg["acquisition"]["enforce"] = "exposure"
    before = profiles.comparable(profiles.snapshot(cfg))
    cfg["acquisition"]["fps"] += 1
    assert profiles.comparable(profiles.snapshot(cfg)) == before
    cfg["acquisition"]["exposure_ms"] += 1
    assert profiles.comparable(profiles.snapshot(cfg)) != before


def test_names_damaged_files_and_delete(path):
    for bad in ("", " ", "../x", "a/b", "a" * 41, "x.", "CON", "nul.x", "a:b"):
        assert profiles.check_name(bad), bad
    for good in ("Anna", "Anna M. 2", "p-012_widefield"):
        assert not profiles.check_name(good), good
    profiles.folder("Bad", path).mkdir(parents=True)
    for i, text in enumerate(("a: [", "just text", "config: {laser: 3}")):
        (profiles.folder("Bad", path) / f"bad{i}.yaml").write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            profiles.load(f"Bad/bad{i}", path)
    profiles.save("A", _cfg(path), None)
    profiles.remember("A", path)
    assert profiles.last_used(path) == "A"
    kept = profiles.delete("A", path)
    assert kept.exists() and "A" not in profiles.names(path) and profiles.last_used(path) == ""


SCRIPT = "def trigger(Running):\n    return Running[-1] > 2\n"


def _from_elsewhere(name, path, **changes):
    """As it comes from the folder of all users: changed on another computer."""
    file = profiles.folder(name, path) / "Standard.yaml"
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    data["config"].update(changes)
    file.write_text(yaml.safe_dump(data), encoding="utf-8")


def test_what_a_profile_would_run_is_asked_once(path, monkeypatch):
    asked = []
    monkeypatch.setattr(profiles, "ask", None)
    cfg = _cfg(path)
    cfg["rules"] = [{"trigger": {"script": SCRIPT}}]
    profiles.save("A", cfg, None)
    assert profiles.load("A", path)["rules"] == cfg["rules"]  # entered here
    other = [{"trigger": {"script": SCRIPT + "# other\n"}}]
    _from_elsewhere("A", path, rules=other, power_meter={"library": "D:/x.dll"})
    before = (profiles.folder("A", path) / "Standard.yaml").read_bytes()
    with pytest.raises(profiles.Unseen, match="Trigger script, Library|Library, Trigger script"):
        profiles.load("A", path)
    monkeypatch.setattr(profiles, "ask", lambda name, items: asked.append((name, items)) or len(asked) > 1)
    with pytest.raises(profiles.Unseen):
        profiles.load("A", path)
    assert (profiles.folder("A", path) / "Standard.yaml").read_bytes() == before  # nothing is taken out of it
    assert profiles.load("A", path)["rules"] == other and profiles.load("A", path)
    assert len(asked) == 2 and asked[1][0] == "A" and dict(asked[1][1]) == {"Trigger script": other[0]["trigger"]["script"], "Library": "D:/x.dll"}


def test_a_change_here_agrees_to_nothing_from_elsewhere(path, monkeypatch):
    monkeypatch.setattr(profiles, "ask", None)
    profiles.save("A", _cfg(path), None)
    cfg = profiles.load("A", path)
    _from_elsewhere("A", path, rules=[{"script": SCRIPT}])  # it comes while the profile is open
    profiles.update(cfg, {"file_prefix": "NEW"})
    with pytest.raises(profiles.Unseen):
        profiles.load("A", path)
    profiles.update(cfg, {"rules": [{"script": SCRIPT}]})
    assert profiles.load("A", path)["file_prefix"] == "NEW"


def test_what_the_setup_has_itself_is_not_asked(path, monkeypatch):
    monkeypatch.setattr(profiles, "ask", None)
    profiles.save("A", _cfg(path), None)
    _from_elsewhere("A", path, power_meter={"library": "D:/own.dll"})
    path.write_text(yaml.safe_dump({"file_prefix": "RIG", "power_meter": {"library": "D:/own.dll"}}), encoding="utf-8")
    assert profiles.load("A", path)["power_meter"]["library"] == "D:/own.dll"


def test_the_start_window_stays_if_somebody_does_not_agree(path, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui import profile_dialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    shown = []

    def press(box):
        shown.append((box.text(), box.informativeText(), box.detailedText()))
        use = next(b for b in box.buttons() if box.buttonRole(b) == box.ButtonRole.AcceptRole)
        (use if len(shown) > 1 else box.defaultButton()).click()
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", press)
    monkeypatch.setattr(profiles, "ask", profile_dialog.may_run)
    profiles.save("A", _cfg(path), None)
    profiles.remember("A", path)
    _from_elsewhere("A", path, rules=[{"script": SCRIPT}])
    d = profile_dialog.ProfileDialog(path, "A")
    d._open()
    assert len(shown) == 1 and d.result() == 0 and "nobody on this computer has agreed" in d.info.text()
    assert "2 lines" in shown[0][1] and SCRIPT in shown[0][2]
    d._open()
    assert len(shown) == 2 and d.result() == 1 and d.chosen == "A"
    d.deleteLater()
    app.processEvents()
