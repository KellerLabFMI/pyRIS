"""The standard file formats of a lab, entered once in lab.yaml of its lab-config."""

from types import SimpleNamespace

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
from pyris.engine import config, labformats, newrig, profiles
from pyris.engine.config import REPO_ROOT, load_config
from pyris.gui.settings_page import SettingsPage

RIG, CAMERA = "rig1-wf-2c", "behaviour-camera"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def write(folder, place, **values):
    file = folder / "pyris" / "rigs" / place
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump(values), encoding="utf-8")


def cfg_of(name):
    return load_config(REPO_ROOT / "rigs" / name / "rig.yaml", session=False)


def all_setups() -> dict:
    return {p: {k: v for k, v in load_config(p, session=False).items() if k not in ("_lab", "_lab_formats")}
            for p in [*(REPO_ROOT / "rigs").glob("*/rig.yaml"), *(REPO_ROOT / "rigs").glob("*/*/rig.yaml")]}


def test_the_present_formats_entered_change_no_setup(private_settings):
    before = all_setups()
    assert not any(load_config(p, session=False)["_lab_formats"] for p in before)
    write(private_settings, "lab.yaml", file_prefix="S1-T", formats={**{k: next(iter(f)) for k, (_, f) in labformats.SOURCES.items()}, "compressed_copy": "none", "details_file": False})
    assert all_setups() == before
    assert set(cfg_of(RIG)["_lab_formats"]) == {"storage.record_nwb", "storage.online_compression", "storage.save_details"}


def test_an_entry_counts_wherever_there_is_such_a_setting(private_settings):
    write(private_settings, "lab.yaml", formats={"compressed_copy": "gzip", "details_file": True, "behaviour_camera": ".eye"})
    wide, two, camera = cfg_of(RIG), cfg_of("rig2-2p"), cfg_of(CAMERA)
    assert (wide["storage"]["online_compression"], wide["storage"]["codec"], wide["storage"]["save_details"]) == (True, "gzip", True)
    assert not wide["storage"]["delete_raw_after_verify"]
    assert two["storage"]["save_details"] and "codec" not in two["storage"] and two["_lab_formats"] == ["storage.save_details"]
    assert camera["save"]["format"] == "eye" and "save_details" not in camera["storage"]
    write(private_settings, f"{RIG}/rig.yaml", storage={"save_details": False})  # what this setup says itself
    wide = cfg_of(RIG)
    assert not wide["storage"]["save_details"] and "storage.save_details" not in wide["_lab_formats"] and wide["storage"]["codec"] == "gzip"
    write(private_settings, "lab.yaml", formats=None)
    assert not cfg_of(CAMERA)["_lab_formats"] and config.DEFAULTS["storage"]["codec"] == "zstd"


def test_nwb_files_for_all_setups_of_the_lab(private_settings):
    assert not cfg_of(RIG)["nwb"]
    write(private_settings, "lab.yaml", formats={"nwb_file": True})
    assert cfg_of(RIG)["nwb"] is True and cfg_of(RIG)["_lab_formats"] == ["nwb"]


def test_saved_settings_and_profiles_do_not_hide_it(private_settings, monkeypatch, tmp_path):
    rig = tmp_path / "rigs" / "x" / "rig.yaml"
    rig.parent.mkdir(parents=True)
    rig.write_text("rig: {engine: widefield}\n", encoding="utf-8")
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    profiles.save("Anna", load_config(rig), None)
    rig.with_name("session.yaml").write_text("storage: {save_details: false}\n", encoding="utf-8")
    write(private_settings, "lab.yaml", formats={"details_file": True})
    for cfg in (load_config(rig), profiles.load("Anna", rig)):
        assert cfg["storage"]["save_details"] and "save_details" not in profiles.snapshot(cfg)["storage"]
        assert not newrig.rig_file(cfg).get("storage", {}).get("save_details") and cfg["storage"]["save_details"]


@pytest.mark.parametrize("formats", [{"compressed_copy": "zip"}, {"details_file": "no"}, {"details_file": 1}, {"behaviour_camera": ["avi"]}, {"widefield": "tif"}, {"widefield": {"form": "wid"}}, {"two_photon": {"ending": "a.b"}}, {"fibers": {"ending": "raw"}},
                                     {"compressed_copy": False}, ["details_file"]])
def test_a_wrong_value_is_told_at_the_start(private_settings, formats):
    write(private_settings, "lab.yaml", formats=formats)
    with pytest.raises(ValueError, match="lab.yaml cannot be used: formats"):
        rigs.rigs()


def test_an_entry_of_a_newer_version_stops_nothing_and_is_told(private_settings):
    write(private_settings, "lab.yaml", formats={"of_tomorrow": "x", "details_file": True})
    assert cfg_of(RIG)["storage"]["save_details"]
    assert "of_tomorrow" in rigs.not_used(rigs.rigs()[RIG]) and "details_file" not in rigs.not_used(rigs.rigs()[RIG])


def test_its_inputs_are_locked_and_the_others_are_not(app, private_settings):
    write(private_settings, "lab.yaml", formats={"details_file": True})
    p = SettingsPage(SimpleNamespace(cfg=cfg_of(RIG), state="idle", file_bytes_per_s=1.0))
    p.show_field(("storage", "save_details"))
    fields = {f.path[-1]: f.widget for f in p.fields["Storage"]}
    assert not fields["save_details"].isEnabled() and "lab-config" in fields["save_details"].toolTip() and fields["codec"].isEnabled()
    p.restore_defaults()
    assert fields["save_details"].isChecked()
    p.deleteLater()


def test_every_program_that_records_has_an_entry():
    saves_nothing = {"vr", "vrcontrol"}
    assert {e for engines, _ in labformats.SOURCES.values() for e in engines} == set(rigs.ENGINES) - saves_nothing


def test_an_own_ending_counts_for_its_source_only_and_is_told_where_there_is_none(private_settings):
    lab = {"formats": {"two_photon": {"format": "bin", "ending": ".raw"}, "widefield": {"ending": "wid"}}}
    two, wide = ({"rig": {"engine": e}, "raw_ending": ""} for e in ("twophoton", "widefield"))
    assert labformats.apply(two, lab, []) == ["raw_ending"] and two["raw_ending"] == "raw"
    assert labformats.apply(wide, lab, []) == [] and wide["raw_ending"] == ""
    assert labformats.unknown(lab, two) == [] and labformats.unknown(lab, {"rig": {"engine": "twophoton"}}) == ["two_photon: ending"]
    write(private_settings, "lab.yaml", formats={"auxiliary_recorder": {"ending": "raw"}})
    known = rigs.rigs()
    aux = next(r for r in known.values() if r.engine == "auxrec")
    can = "raw_ending" in load_config(aux.path, session=False)
    assert ("auxiliary_recorder: ending" in rigs.not_used(aux)) != can and not rigs.not_used(known[RIG])


def test_images_straight_into_nwb_for_all_setups_of_the_lab(private_settings):
    """Entered for a kind of images, it counts there and nowhere else; without an entry the lab's setups keep their files."""
    assert not any(cfg_of(r)["storage"].get("record_nwb") for r in (RIG, "rig2-2p"))
    write(private_settings, "lab.yaml", formats={"widefield": "nwb"})
    assert cfg_of(RIG)["storage"]["record_nwb"] and "storage.record_nwb" in cfg_of(RIG)["_lab_formats"]
    assert not cfg_of("rig2-2p")["storage"].get("record_nwb")
    write(private_settings, "lab.yaml", formats={"two_photon": "nwb"})
    assert cfg_of("rig2-2p")["storage"]["record_nwb"] and not cfg_of(RIG)["storage"].get("record_nwb")
