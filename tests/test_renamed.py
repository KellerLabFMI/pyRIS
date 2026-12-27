"""The auxiliary computer beside a setup is one setup, <setup>-aux, with parts. What was saved under the names from before is still used."""

import shutil

import pytest
import yaml

from pyris import rigs
from pyris.engine import config, profiles, renamed, streams, users
from pyris.engine.config import REPO_ROOT, load_config, rig_name


def test_every_auxiliary_computer_is_named_after_its_setup():
    known = rigs.rigs()
    for name, rig in known.items():
        if rig.engine in ("auxrec", "vrcontrol", "vr"):
            assert rig.setup.removesuffix("-aux") in known and (rig.setup.endswith("-aux") or rig.is_part), name
            assert (REPO_ROOT / rig.folder / "rig.yaml").exists()
    for old, new in renamed.OLD.items():
        assert old.replace("/", " ") not in known and renamed.new_name(old.replace("/", " ")) in known and (rigs.RIG_FOLDER / new / "rig.yaml").exists()
    assert renamed.new_name("rig1-wf-1c-4x-vrcontrol B") == "rig1-wf-1c-4x vrcontrol B" and renamed.new_name("rig4-2p") == "rig4-2p"


def test_a_part_has_its_own_settings_and_the_computer_of_its_setup(monkeypatch, tmp_path):
    known = rigs.rigs()
    part = known["rig4-2p-aux vrcontrol"]
    assert part.is_part and not known["rig4-2p-aux"].is_part and known["rig4-2p-aux"].units == {}
    cfg = load_config(part.path)
    assert cfg["rig"]["engine"] == "vrcontrol" and "analog_in" not in cfg and rig_name(cfg) == part.id == users.setup_name(part.path)
    assert rig_name(load_config(known["rig1-wf-1c-4x vr"].units["A"])) == "rig1-wf-1c-4x vr A"
    assert part.id not in [r.id for r in rigs.preselect(known)[0]]  # it opens with its setup

    monkeypatch.setenv("LAB_CONFIG", str(tmp_path))
    own = tmp_path / "pyris" / "rigs" / "rig4-2p-aux" / "rig.yaml"
    own.parent.mkdir(parents=True)
    own.write_text("rig: {computers: [PC-ONE]}\n", encoding="utf-8")
    known = rigs.rigs()
    assert known[part.id].computers == ("pc-one",) and known[part.id].missing == ""
    assert [r.id for r in rigs.for_computer(known, "pc-one")] == ["rig4-2p-aux"]
    assert "rig1-wf-2c-aux" in known["rig1-wf-2c-aux vrcontrol"].missing


def test_one_name_in_the_settings_stands_for_all_parts():
    cfg = load_config(rigs.rigs()["rig4-2p"].path)
    assert streams.places(cfg, "vr") == {"rig4-2p-aux vrcontrol": "aux", "rig4-2p-aux vr": "aux"}
    assert streams.places(cfg, "auxrec") == {"rig4-2p-aux": "aux"}
    assert streams.places({"auxrec": {"rig1-wf-2cx": "aux"}}, "auxrec") == {"rig1-wf-2c-aux": "aux"}
    for old in ("rig1-wf-1c-4x-aux", "rig1-wf-1c-4x"):  # a setup until 27 December 2026: also in saved settings it stood for both
        assert streams.places({"vr": {old: "imaging"}}, "vr") == {"rig1-wf-1c-4x vrcontrol": "imaging", "rig1-wf-1c-4x vr": "imaging"}
    assert streams.places({"vr": {"rig1-wf-optostim-aux": "imaging"}}, "vr") == {"rig1-wf-optostim vrcontrol": "imaging"}
    assert "rig4-2p-aux" in streams.choices("vr") and "rig4-2p-aux vr" not in streams.choices("vr")


@pytest.mark.parametrize("old, new", [("rig4-aux", "rig4-2p-aux"), ("rig4-vrcontrol", "rig4-2p-aux/vrcontrol"), ("rig1-wf-1c-4x-vrcontrol/A", "rig1-wf-1c-4x/vrcontrol/A"),
                                      ("rig1-wf-1c-4x-aux/A", "rig1-wf-1c-4x/vrcontrol/A"), ("rig1-wf-1c-4x-aux/vr", "rig1-wf-1c-4x/vr"), ("rig1-wf-optostim-aux", "rig1-wf-optostim/vrcontrol")])
def test_private_settings_under_the_old_name_are_used(monkeypatch, tmp_path, old, new):
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path))
    path = rigs.RIG_FOLDER / new / "rig.yaml"
    there = tmp_path / "pyris" / "rigs" / old / "rig.yaml"
    there.parent.mkdir(parents=True)
    there.write_text("save_folder: old\n", encoding="utf-8")
    assert config.private_file(path) == there and load_config(path, session=False)["save_folder"] == "old"
    now = tmp_path / "pyris" / "rigs" / new / "rig.yaml"
    now.parent.mkdir(parents=True)
    now.write_text("save_folder: new\n", encoding="utf-8")
    assert load_config(path, session=False)["save_folder"] == "new"


def test_files_of_the_old_folders_go_on_in_the_new_ones(tmp_path):
    folder = tmp_path / "rigs"
    shutil.copytree(rigs.RIG_FOLDER, folder, ignore=shutil.ignore_patterns("session.yaml", "settings.yaml", "profiles", "this_computer.yaml"))
    old = folder / "rig4-vrcontrol"
    old.mkdir(exist_ok=True)  # still there on a computer where pyRIS ran under the old names
    (old / "ball_calibration.yaml").write_text("cm_per_count: 0.01\n", encoding="utf-8")
    (old / "settings.yaml").write_text("ball: {calibration_file: rigs/rig4-vrcontrol/ball_calibration.yaml}\n", encoding="utf-8")
    (folder / "rig1-wf-1c-4x-vrcontrol" / "A").mkdir(parents=True)
    (folder / "rig1-wf-1c-4x-vrcontrol" / "A" / "session.yaml").write_text("feedback: {speed_gain: 3.0}\n", encoding="utf-8")
    before = folder / "rig1-wf-1c-4x-aux"  # what git leaves there: the last settings of both parts
    (before / "vr" / "A").mkdir(parents=True)
    (before / "vr" / "A" / "settings.yaml").write_text("position: {input: Dev9/ai0}\n", encoding="utf-8")
    (before / "B").mkdir()
    (before / "B" / "settings.yaml").write_text("ball: {calibration_file: rigs/rig1-wf-1c-4x-aux/B/ball_calibration.yaml}\n", encoding="utf-8")
    assert len(renamed.carry_files(folder)) == 5 and renamed.carry_files(folder) == []
    new = folder / "rig4-2p-aux" / "vrcontrol"
    assert (new / "ball_calibration.yaml").exists() and (old / "ball_calibration.yaml").exists()
    assert load_config(new / "rig.yaml")["ball"]["calibration_file"] == "rigs/rig4-2p-aux/vrcontrol/ball_calibration.yaml"
    four = folder / "rig1-wf-1c-4x"
    assert load_config(four / "vrcontrol" / "A" / "rig.yaml")["feedback"]["speed_gain"] == 3.0
    assert load_config(four / "vr" / "A" / "rig.yaml")["position"]["input"] == "Dev9/ai0" and not (four / "vrcontrol" / "vr").exists()
    assert load_config(four / "vrcontrol" / "B" / "rig.yaml")["ball"]["calibration_file"] == "rigs/rig1-wf-1c-4x/vrcontrol/B/ball_calibration.yaml"
    (old / "rig.yaml").write_text("rig: {engine: vrcontrol}\n", encoding="utf-8")  # somebody's own setup with this name
    (new / "settings.yaml").unlink()
    assert renamed.carry_files(folder) == []


def test_profiles_of_the_old_names_go_on(monkeypatch, tmp_path):
    root = tmp_path / "users"
    monkeypatch.setattr(users, "LOCAL", root)
    monkeypatch.setattr(profiles, "_rounds", -1)
    path = rigs.RIG_FOLDER / "rig4-2p-aux" / "rig.yaml"
    users.save("Anna", "", root)
    cfg = load_config(path, session=False)
    cfg["recorder"]["pre_s"] = 7.0
    data = {"name": "Anna", "saved": users.now(), "config": profiles.snapshot(cfg), "optics": None}
    users.write(root / "Anna" / "rig4-aux" / "Standard.yaml", data)
    users.write(root / "Anna" / "rig4-aux" / "Opto.yaml", data)
    users.remember(root, {"user": "Anna", "open": {"rig4-aux": "Anna/Opto"}, "profiles": {"rig4-aux": {"Anna": "Anna/Opto"}}, "carried": {}})
    assert profiles.of_user("Anna", path) == [] and profiles.last_of("Anna", path) == "Anna/Opto" == profiles.last_used(path)
    assert profiles.of_user("Anna", path) == ["Anna", "Anna/Opto"] and profiles.load("Anna", path)["recorder"]["pre_s"] == 7.0
    assert (root / "Anna" / "rig4-aux" / "Opto.yaml").exists()
    profiles.delete("Anna/Opto", path)
    monkeypatch.setattr(profiles, "_rounds", -1)  # the next start
    assert profiles.names(path) == ["Anna"]


def test_the_last_choice_of_this_computer(tmp_path):
    (tmp_path / "this_computer.yaml").write_text(yaml.safe_dump({"rig": "rig4-vrcontrol", "simulate": True}), encoding="utf-8")
    assert rigs.preselect(rigs.rigs(), tmp_path, "nowhere")[1:] == ("rig4-2p-aux", True)


def test_the_eeg_is_a_part_of_its_imaging_setup():
    known = rigs.rigs()
    cfg = load_config(known["rig2-wf-1c"].path)
    assert "rig2-eeg" not in known and known["rig2-wf-1c eeg"].is_part and known["rig2-wf-1c"].units == {}
    assert streams.places(cfg, "ephys") == {"rig2-wf-1c eeg": "aux"} and streams.places(cfg, "vr") == {"rig2-wf-1c-aux vrcontrol": "aux"}
    assert "It is on Listener 1" in streams.lock_reasons({**cfg, "_simulate": True}, "imaging")["ePhys"]
    listener = load_config(known["rig2-wf-1c-aux"].path)
    assert not streams.lock_reasons({**listener, "_simulate": True}, "aux")["ePhys"]
    assert streams.places({"ephys": {"rig2-eeg": "aux"}}, "ephys") == {"rig2-wf-1c eeg": "aux"}  # settings from before
    assert "rig2-wf-1c eeg" not in [r.id for r in rigs.preselect(known)[0]]
