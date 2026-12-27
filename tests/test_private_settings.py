"""The private settings of the lab, from a clone of its private repository."""

import subprocess
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
from pyris.drivers.digitizer.iris_fpga import IrisFpga
from pyris.engine import config, profiles
from pyris.engine.config import REPO_ROOT, load_config, read_rig
from pyris.gui.profile_dialog import ProfileDialog
from pyris.gui.settings_page import SettingsPage

RIG = "rig1-wf-2c"
PATH = REPO_ROOT / "rigs" / RIG / "rig.yaml"


# The program with RIG ready for its hardware, whatever its file says at present
READY = f"""
import os
import sys
from dataclasses import replace
from pathlib import Path
from pyris import main, rigs
from pyris.engine import profiles, users
own = Path(os.environ["LAB_CONFIG"])  # the fixture own_users does not reach this process
users.LOCAL, users.LAB_FILE, profiles.REPO_ROOT = own / "users", own / "lab.yaml", own
known = rigs.rigs()
known[{RIG!r}] = replace(known[{RIG!r}], ready=True)
rigs.rigs = lambda: known
sys.exit(main.main(sys.argv[1:]))
"""


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def write(folder, place, **values):
    file = folder / "pyris" / "rigs" / place / "rig.yaml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump(values), encoding="utf-8")


def test_private_file_is_merged_over_the_public_one(private_settings):
    public = read_rig(PATH)
    write(private_settings, RIG, stack_id_folder="//nas/ids", rig={"computers": ["PC-1"]})
    cfg = read_rig(PATH)
    assert cfg["stack_id_folder"] == "//nas/ids" and cfg["rig"] == {**public["rig"], "computers": ["PC-1"]}
    assert cfg["leds"] == public["leds"]
    known = rigs.rigs()
    assert [r.id for r in rigs.for_computer(known, "pc-1")] == [RIG] and not known[RIG].missing


def test_units_take_the_private_file_of_the_setup_and_their_own(private_settings):
    setup = "rig1-wf-1c-4x"
    write(private_settings, setup, stack_id_folder="//nas/ids")
    write(private_settings, f"{setup}/B", save_folder="E:/B")
    cfgs = {n: load_config(p) for n, p in rigs.rigs()[setup].units.items()}
    assert {c["stack_id_folder"] for c in cfgs.values()} == {"//nas/ids"}
    assert cfgs["B"]["save_folder"] == "E:/B" != cfgs["A"]["save_folder"]
    assert len({c["current_stack_id_file"] for c in cfgs.values()}) == 4
    assert not config.private_missing(rigs.rigs()[setup].units["A"])


def test_one_file_for_everything_on_a_computer(private_settings):
    """The name of the computer is entered once, and each other program there has a section."""
    write(private_settings, "rig2-wf-1c", rig={"computers": ["MAIN"]})
    write(private_settings, "rig2-wf-1c-aux", rig={"computers": ["LISTENER"]},
          parts={"behaviour": {"camera": {"name": "cam7"}}, "vrcontrol": {"ball": {"resource": "USB::1"}}, "rig2-wf-1c/eeg": {"save_folder": "E:/eeg"}})
    write(private_settings, "rig1-wf-optostim", rig={"computers": ["ALONE"]}, stack_id_folder="//nas/ids", parts={"photometry": {"analog_in": {"device": "Dev8"}}})
    write(private_settings, "rig1-wf-1c-4x", rig={"computers": ["FOUR"]}, save_folder="D:/all", parts={"B": {"save_folder": "E:/B"}, "vrcontrol/B": {"ball": {"input": "Dev9/ai0"}}})
    known = rigs.rigs()
    assert known["rig2-wf-1c"].computers == ("main",)
    for name in ("rig2-wf-1c-aux", "rig2-wf-1c-aux behaviour", "rig2-wf-1c-aux vrcontrol", "rig2-wf-1c eeg"):
        assert known[name].computers == ("listener",) and not known[name].missing, name
    for name in ("rig1-wf-optostim", "rig1-wf-optostim vrcontrol", "rig1-wf-optostim photometry"):
        assert known[name].computers == ("alone",) and not known[name].missing, name
    assert known["rig1-wf-1c-4x vr"].computers == known["rig1-wf-1c-4x vrcontrol"].computers == ("four",)
    assert [r.id for r in rigs.for_computer(known, "four")] == ["rig1-wf-1c-4x"] and [r.id for r in rigs.for_computer(known, "listener")] == ["rig2-wf-1c-aux"]

    def cfg(name):
        return load_config(known[name].path, session=False)
    assert cfg("rig2-wf-1c-aux behaviour")["camera"]["name"] == "cam7" and cfg("rig2-wf-1c-aux vrcontrol")["ball"]["resource"] == "USB::1"
    assert cfg("rig2-wf-1c eeg")["save_folder"] == "E:/eeg" and cfg("rig1-wf-optostim photometry")["analog_in"]["device"] == "Dev8"
    assert "parts" not in cfg("rig2-wf-1c-aux") and cfg("rig1-wf-optostim")["stack_id_folder"] == "//nas/ids"
    four = {n: load_config(p, session=False)["save_folder"] for n, p in known["rig1-wf-1c-4x"].units.items()}
    assert four["B"] == "E:/B" and load_config(known["rig1-wf-1c-4x vrcontrol"].units["B"], session=False)["ball"]["input"] == "Dev9/ai0"


def test_a_file_of_its_own_comes_over_the_section(private_settings):
    write(private_settings, "rig1-wf-2c-aux", rig={"computers": ["ONE"]}, parts={"behaviour": {"camera": {"name": "section"}, "save_folder": "E:/b"}})
    write(private_settings, "rig1-wf-2c-aux/behaviour", camera={"name": "own"}, rig={"computers": ["OTHER"]})
    camera = rigs.rigs()["rig1-wf-2c-aux behaviour"]
    cfg = load_config(camera.path, session=False)
    assert cfg["camera"]["name"] == "own" and cfg["save_folder"] == "E:/b" and camera.computers == ("other",)


def test_the_files_of_the_main_do_not_count_for_what_runs_on_the_listener(private_settings):
    write(private_settings, "rig2-wf-1c", rig={"computers": ["MAIN"]}, parts={"eeg": {"save_folder": "E:/eeg"}})
    known = rigs.rigs()
    assert known["rig2-wf-1c eeg"].missing and "rig2-wf-1c-aux" in known["rig2-wf-1c eeg"].missing and not known["rig2-wf-1c eeg"].computers
    assert "eeg" in rigs.not_used(known["rig2-wf-1c"])  # it belongs into the file of the Listener


def test_a_section_with_a_wrong_name_is_told(app, private_settings):
    write(private_settings, "rig1-wf-2c-aux", parts={"behavior": {"camera": {"name": "cam0"}}, "vrcontrol": {}, "rig1-wf-2c": {}, "": {}})
    known = rigs.rigs()
    said = rigs.not_used(known["rig1-wf-2c-aux"])
    assert "behavior" in said and "rig1-wf-2c-aux" in said and "vrcontrol" not in said and not rigs.not_used(known[RIG])
    d = ProfileDialog(known["rig1-wf-2c-aux"].path, rigs=known.values(), simulate=True)
    assert "behavior" in d.private.text() and not d.private.isHidden()
    d.deleteLater()
    write(private_settings, "rig1-wf-2c-aux", parts=["behaviour"])
    with pytest.raises(ValueError, match="parts has no sections"):
        rigs.rigs()


def test_saved_settings_and_profiles_do_not_hide_the_folder_of_the_lab(private_settings, monkeypatch, tmp_path):
    rig = tmp_path / "rigs" / "x" / "rig.yaml"
    rig.parent.mkdir(parents=True)
    rig.write_text("rig: {engine: widefield}\n", encoding="utf-8")
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    write(private_settings, "x")
    profiles.save("Anna", load_config(rig), None)  # made before the lab's folder was entered
    rig.with_name("settings.yaml").write_text("stack_id_folder: ''\n", encoding="utf-8")
    assert load_config(rig)["_lab"] == []
    write(private_settings, "x", stack_id_folder="//nas/ids")
    for cfg in (load_config(rig), profiles.load("Anna", rig)):
        assert cfg["stack_id_folder"] == "//nas/ids" and cfg["_lab"] == ["stack_id_folder"]
        assert "stack_id_folder" not in profiles.snapshot(cfg)


def test_missing_private_settings_are_said_and_stop_the_hardware(app, private_settings):
    known = rigs.rigs()
    known[RIG] = replace(known[RIG], ready=True)  # so it may use its hardware
    assert all("LAB_CONFIG" in r.missing for r in known.values())
    d = ProfileDialog(PATH, rigs=known.values(), simulate=False)
    assert not d.open_btn.isEnabled() and str(private_settings) in d.private.text() and not d.private.isHidden()
    assert not d.sim_box.isChecked()  # never changed to simulated devices by itself
    d.sim_box.click()
    assert d.open_btn.isEnabled() and d.simulate
    d.deleteLater()
    start = subprocess.run([sys.executable, "-c", READY, "--rig", RIG, "--profile", ""], capture_output=True, text=True, timeout=60)
    assert start.returncode == 2 and config.LAB_REPO in start.stderr


def test_settings_page_does_not_offer_what_the_lab_sets(app, private_settings):
    def field():
        cfg = load_config(PATH)
        page = SettingsPage(SimpleNamespace(cfg=cfg, state="idle"))
        page.load()
        return next(f for f in page._current()[3] if f.path == ("stack_id_folder",)).widget, page
    write(private_settings, RIG)
    widget, page = field()
    assert widget.isEnabled()
    write(private_settings, RIG, stack_id_folder="//nas/ids")
    widget, page = field()
    assert not widget.isEnabled() and config.LAB_REPO in widget.toolTip()
    page.restore_defaults()
    assert widget.text() == "//nas/ids"


def test_folder_of_the_private_repository(monkeypatch):
    monkeypatch.delenv("LAB_CONFIG")
    assert config.private_file(PATH) == REPO_ROOT.parent / config.LAB_REPO / "pyris" / "rigs" / RIG / "rig.yaml"
    assert f"github.com/KellerLabFMI/{config.LAB_REPO})" in (REPO_ROOT / "README.md").read_text(encoding="utf-8")


def test_file_outside_the_setups_needs_no_private_settings(tmp_path):
    (tmp_path / "rig.yaml").write_text("save_folder: x\n", encoding="utf-8")
    assert not config.private_missing(tmp_path / "rig.yaml") and load_config(tmp_path / "rig.yaml")["_lab"] == []


def test_damaged_private_file_is_named(private_settings):
    write(private_settings, RIG)
    file = private_settings / "pyris" / "rigs" / RIG / "rig.yaml"
    for text in ("a: [", "only words"):
        file.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match="rig.yaml cannot be read"):
            rigs.rigs()


def test_path_of_the_bitfile_comes_from_the_private_file(private_settings):
    path = REPO_ROOT / "rigs" / "rig4-2p" / "rig.yaml"
    public = read_rig(path)["digitizer"]
    write(private_settings, "rig4-2p")
    with pytest.raises(RuntimeError, match=f"digitizer.bitfile is not entered.*{config.LAB_REPO}"):
        IrisFpga(load_config(path)).open()
    write(private_settings, "rig4-2p", digitizer={"bitfile": "C:/path/to/the.lvbitx"})
    cfg = load_config(path)
    assert cfg["digitizer"] == {**load_config(path)["digitizer"], **public, "bitfile": "C:/path/to/the.lvbitx"}
