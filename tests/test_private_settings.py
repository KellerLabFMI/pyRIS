"""The private settings of the lab, from a clone of its private repository."""

import subprocess
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest
import yaml
from PySide6 import QtWidgets

from pyris import rigs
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


def test_nothing_private_in_this_repository():
    """Network folders, and paths with the name of a user. Computer names: only the empty list."""
    found = subprocess.run(["git", "grep", "-nIE", r"\\\\[A-Za-z0-9-]+(\.[a-z]+)+\\|[A-Z]:\\+(RawData|Users)\\+[a-z]",
                            "--", ".", ":!uv.lock"], cwd=REPO_ROOT, capture_output=True, text=True)
    if found.returncode > 1:
        pytest.skip("not a git clone")
    assert found.stdout == ""
    for file in (REPO_ROOT / "rigs").rglob("rig.yaml"):
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
        assert not (data.get("rig") or {}).get("computers") and not data.get("stack_id_folder"), file
