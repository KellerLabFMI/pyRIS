"""The auxiliary computer beside a setup is one setup, <setup>-aux, with parts."""

from pyris import rigs
from pyris.engine import streams, users
from pyris.engine.config import REPO_ROOT, load_config, rig_name


def test_every_auxiliary_computer_is_named_after_its_setup():
    known = rigs.rigs()
    for name, rig in known.items():
        if rig.engine in ("auxrec", "vrcontrol", "vr"):
            assert rig.setup.removesuffix("-aux") in known and (rig.setup.endswith("-aux") or rig.is_part), name
            assert (REPO_ROOT / rig.folder / "TODO.md").exists()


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
    assert streams.places({"vr": {"rig1-wf-1c-4x": "imaging"}}, "vr") == {"rig1-wf-1c-4x vrcontrol": "imaging", "rig1-wf-1c-4x vr": "imaging"}
    assert "rig4-2p-aux" in streams.choices("vr") and "rig4-2p-aux vr" not in streams.choices("vr")


def test_the_eeg_is_a_part_of_its_imaging_setup():
    known = rigs.rigs()
    cfg = load_config(known["rig2-wf-1c"].path)
    assert "rig2-eeg" not in known and known["rig2-wf-1c eeg"].is_part and known["rig2-wf-1c"].units == {}
    assert streams.places(cfg, "ephys") == {"rig2-wf-1c eeg": "aux"} and streams.places(cfg, "vr") == {"rig2-wf-1c-aux vrcontrol": "aux"}
    assert "It is on Listener 1" in streams.lock_reasons({**cfg, "_simulate": True}, "imaging")["ePhys"]
    listener = load_config(known["rig2-wf-1c-aux"].path)
    assert not streams.lock_reasons({**listener, "_simulate": True}, "aux")["ePhys"]
    assert "rig2-wf-1c eeg" not in [r.id for r in rigs.preselect(known)[0]]
