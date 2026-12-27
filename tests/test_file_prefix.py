"""How the names of the files begin: S1-T, or what a lab enters once in its lab-config."""

import json

import numpy as np
import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
from pyris.engine import config, files, listing, newrig, profiles, recorded
from pyris.engine.config import REPO_ROOT, load_config, prefix_problem, read_rig
from pyris.engine.playback import find_recordings
from pyris.engine.widfile import WidWriter
from pyris.gui.settings_page import SettingsPage

RIG = "rig1-wf-2c"
PATH = REPO_ROOT / "rigs" / RIG / "rig.yaml"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def write(folder, place, **values):
    file = folder / "pyris" / "rigs" / place
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump(values), encoding="utf-8")


def all_prefixes() -> dict:
    """Of every program of every setup that writes files."""
    paths = [*(REPO_ROOT / "rigs").glob("*/rig.yaml"), *(REPO_ROOT / "rigs").glob("*/*/rig.yaml"), *(REPO_ROOT / "rigs").glob("*/*/*/rig.yaml")]
    return {p.parent.relative_to(REPO_ROOT / "rigs").as_posix(): cfg["file_prefix"] for p in paths if "file_prefix" in (cfg := load_config(p, session=False))}


def test_without_an_entry_and_with_that_of_our_lab_it_is_as_before(private_settings):
    assert set(all_prefixes().values()) == {"S1-T"}
    write(private_settings, "lab.yaml", file_prefix="S1-T")
    assert set(all_prefixes().values()) == {"S1-T"}


def test_one_entry_counts_for_every_program_and_a_setup_can_have_its_own(private_settings):
    write(private_settings, "lab.yaml", file_prefix="Mouse-")
    found = all_prefixes()
    assert set(found.values()) == {"Mouse-"} and {RIG, "rig1-wf-1c-4x/A", "behaviour-camera", "rig2-2p", "rig8-fiber", "rig2-wf-1c/eeg"} <= set(found)
    write(private_settings, "rig1-wf-1c-4x/rig.yaml", file_prefix="Four-")
    write(private_settings, "rig1-wf-1c-4x/B/rig.yaml", file_prefix="B-")
    found = all_prefixes()
    assert (found["rig1-wf-1c-4x/A"], found["rig1-wf-1c-4x/B"], found[RIG]) == ("Four-", "B-", "Mouse-")


def test_settings_and_profiles_do_not_hide_it(app, private_settings, monkeypatch, tmp_path):
    rig = tmp_path / "rigs" / "x" / "rig.yaml"
    rig.parent.mkdir(parents=True)
    rig.write_text("rig: {engine: widefield}\n", encoding="utf-8")
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    profiles.save("Anna", load_config(rig), None)
    rig.with_name("settings.yaml").write_text("file_prefix: Own-\n", encoding="utf-8")
    assert load_config(rig)["file_prefix"] == "Own-" and profiles.load("Anna", rig)["file_prefix"] == "S1-T"
    write(private_settings, "lab.yaml", file_prefix="Mouse-")
    for cfg in (load_config(rig), profiles.load("Anna", rig)):
        assert cfg["file_prefix"] == "Mouse-" and cfg["_lab"] == ["file_prefix"] and "file_prefix" not in profiles.snapshot(cfg)


def test_a_file_outside_the_setups_does_not_ask_the_lab(private_settings, tmp_path):
    write(private_settings, "lab.yaml", file_prefix="Mouse-")
    (tmp_path / "own.yaml").write_text("file_prefix: Own-\n", encoding="utf-8")
    assert load_config(tmp_path / "own.yaml")["file_prefix"] == "Own-"


@pytest.mark.parametrize("prefix", ["S1-T", "Mouse-", "a", "2026-lab-", "L" * 30])
def test_prefixes_that_can_be_used(prefix):
    assert prefix_problem(prefix) == ""


@pytest.mark.parametrize("prefix", ["", "S1", 12, "my_lab", "a.b-", "a b", "../x", "a/b", "-T", "Mäuse", "L" * 31, "T\n"])
def test_prefixes_that_are_refused(private_settings, prefix):
    assert prefix_problem(prefix)
    write(private_settings, "lab.yaml", file_prefix=prefix)
    with pytest.raises(ValueError, match="lab.yaml"):
        read_rig(PATH)


def test_settings_refuses_one_and_shows_that_of_the_lab_locked(app, private_settings, tmp_path):
    from types import SimpleNamespace

    def page(cfg):
        p = SettingsPage(SimpleNamespace(cfg=cfg, state="idle"))
        return p, next(f for f in p.fields["General"] if f.path == ("file_prefix",))
    own = tmp_path / "own.yaml"
    own.write_text("{}\n", encoding="utf-8")
    p, field = page(load_config(own))
    assert field.widget.isEnabled() and "lab-config" in field.widget.toolTip()
    field.widget.setText("my_lab")
    p.apply()
    assert "stack ID" in p.msg.text() and not own.with_name("settings.yaml").exists()
    field.widget.setText("Lab-")
    p.apply()
    assert load_config(own)["file_prefix"] == "Lab-"
    p.deleteLater()
    write(private_settings, "lab.yaml", file_prefix="Mouse-")
    p, field = page(load_config(PATH, session=False))
    assert not field.widget.isEnabled() and field.widget.text() == "Mouse-"
    p.deleteLater()


def test_a_new_setup_does_not_keep_that_of_the_lab_in_its_own_file(private_settings):
    cfg = load_config(PATH, session=False)
    cfg["file_prefix"] = "Own-"
    assert newrig.rig_file(cfg)["file_prefix"] == "Own-"
    write(private_settings, "lab.yaml", file_prefix="Mouse-")
    assert "file_prefix" not in newrig.rig_file(load_config(PATH, session=False))


def test_recordings_with_any_prefix_are_found(tmp_path):
    cfg = {**load_config(PATH, session=False), "save_folder": str(tmp_path), "camera_folders": ["", ""], "records_folder": str(tmp_path / "records")}
    names = ("S1-T350012", "Mouse-350013", "2026-lab-T350014")
    for base in names:
        assert files.stack_id_of(base) == int(base[-6:]) and files.record_folder("r", base).name == "350"
        assert files.recording_names({**cfg, "file_prefix": base[:-6]}, int(base[-6:]))["base"] == base
        w = WidWriter(tmp_path / f"{base}_ch525.wid")
        w.write(np.zeros((20, 30), np.uint16))
        w.close()
        (tmp_path / f"{base}.lvd").write_bytes(b"x")
        (tmp_path / f"{base}_rois.json").write_text(json.dumps({}))
        for end in ("_ch525.wid", ".lvd", "_LFP.dat", "_DIs.npy", "_eye.json", "_ch525_frames.csv"):
            assert recorded.base_of(base + end) == base, end
        assert listing._HEAD.match(f"{base}_ch525_frames.csv")[1] == base
    assert {e["base"] for e in find_recordings(tmp_path, signals=True)} == set(names)


def test_a_wrong_entry_is_told_before_a_setup_opens(private_settings):
    write(private_settings, "lab.yaml", file_prefix="my_lab")
    with pytest.raises(ValueError, match="lab.yaml.*my_lab"):
        rigs.rigs()


def test_a_program_that_saves_nothing_gets_none(private_settings):
    write(private_settings, "lab.yaml", file_prefix="Mouse-")
    cfg = load_config(rigs.rigs()["rig1-wf-1c-4x vr"].path, session=False)
    assert "file_prefix" not in cfg and "file_prefix" not in cfg["_lab"]
