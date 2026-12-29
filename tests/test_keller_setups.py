"""The setups of the Keller lab in keller-lab-setups: on any other computer they are examples that open with simulated devices, and for the program they are in rigs/."""

import shutil

import pytest

from pyris import drivers, rigs
from pyris.engine import brainmap, config, machines, newrig, profiles
from pyris.engine.savefile import write_text
from test_all_pages import opened  # noqa: F401
from test_lab_config import app  # noqa: F401

OWN = config.REPO_ROOT / config.OWN_SETUPS
NAMES = sorted(p.parent.name for p in (OWN / "rigs").glob("*/rig.yaml"))


@pytest.fixture
def elsewhere(tmp_path, monkeypatch):
    """A pyRIS of its own with this folder and without lab-config, as another lab gets it: also where the installer has put it."""
    shutil.copytree(OWN, tmp_path / config.OWN_SETUPS)
    (tmp_path / "rigs").mkdir()
    for module in (config, rigs):
        monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    return tmp_path


def test_a_new_user_is_offered_all_of_them_with_simulated_devices(elsewhere):
    known = rigs.rigs()
    offered, first, simulate = rigs.preselect(known, computer="somebodys-laptop")
    assert len(NAMES) > 15 and set(NAMES) <= {r.id for r in offered} and first and simulate
    for name in NAMES:
        assert not known[name].ready and known[name].folder == f"keller-lab-setups/rigs/{name}" and (elsewhere / known[name].folder / "TODO.md").is_file()
        assert known[name].path == elsewhere / "rigs" / name / "rig.yaml"


@pytest.mark.parametrize("name", [n for n in NAMES if n != "rig1-wf-1c-4x"])  # that one is four in one window: test_units.py
def test_each_opens_and_shows_its_devices_and_settings(opened, name):  # noqa: F811
    from PySide6 import QtWidgets
    w = opened(name)
    for page in ("Channels", "Devices", "Settings", *(["Optics"] if "Optics" in w.PAGES and "Optics" not in w.page_list.locked else [])):
        w.show_page(page)
        QtWidgets.QApplication.processEvents()
        assert w.PAGES[w.pages.currentIndex()] == page and w.pages.currentWidget().isVisible(), page


def test_the_four_in_one_are_all_there():
    assert list(rigs.rigs()["rig1-wf-1c-4x"].units) == ["A", "B", "C", "D"]


def test_what_is_saved_goes_to_rigs_and_counts(elsewhere):
    path = elsewhere / "rigs" / "rig1-wf-2c" / "rig.yaml"
    before = {p: p.read_bytes() for p in (elsewhere / config.OWN_SETUPS).rglob("*") if p.is_file()}
    cfg = config.load_config(path)
    assert cfg["_path"] == str(path) and not path.parent.exists()  # looking changes nothing
    write_text(path.with_name("settings.yaml"), "min_free_disk_gb: 123\n")
    assert config.load_config(path)["min_free_disk_gb"] == 123
    assert not cfg["optics_file"].startswith(config.OWN_SETUPS) and profiles.names(path) == []
    assert before == {p: p.read_bytes() for p in (elsewhere / config.OWN_SETUPS).rglob("*") if p.is_file()}


def test_a_file_in_rigs_comes_in_place_of_the_one_here(elsewhere):
    path = elsewhere / "rigs" / "rig1-wf-2c" / "rig.yaml"
    assert rigs.rigs()["rig1-wf-2c"].title != "Mine"
    path.parent.mkdir()
    text = config.shipped(path).read_text(encoding="utf-8")
    data = config.read_yaml(path)
    path.write_text(text.replace(data["rig"]["title"], "Mine"), encoding="utf-8")
    known = rigs.rigs()
    assert known["rig1-wf-2c"].title == "Mine" and known["rig1-wf-2c"].folder == "rigs/rig1-wf-2c" and set(NAMES) <= set(known)
    assert config.in_rigs(elsewhere / config.OWN_SETUPS / "rigs" / "rig2-2p" / "rig.yaml") == elsewhere / "rigs" / "rig2-2p" / "rig.yaml"


def test_a_new_setup_cannot_have_the_name_of_one_of_them(elsewhere):
    assert "already" in newrig.check_name("rig2-2p", elsewhere / "rigs")


def test_the_main_machine_of_another_computer_is_read_as_well(elsewhere):
    assert machines.read(elsewhere / "rigs").keys() == rigs.setups().keys()


def test_without_the_folder_pyris_has_no_setup_of_the_lab(elsewhere, monkeypatch):
    shutil.rmtree(elsewhere / config.OWN_SETUPS)
    monkeypatch.setattr(brainmap, "KELLER", elsewhere / config.OWN_SETUPS / "brain-map")
    monkeypatch.setattr(drivers, "DEVICE_FOLDER", elsewhere / "devices")
    shutil.copytree(config.Path(__file__).parents[1] / "devices", elsewhere / "devices")
    assert not rigs.rigs() and not machines.rooms() and not brainmap.region_sets()
    assert brainmap.places_of(brainmap.FOURTEEN) == brainmap.places_of("") == []
    assert not [d for d in drivers.devices().values() if d.id.startswith("signal-")] and "ni-pcie-6363" in drivers.devices()


def test_images_start_in_the_colour_of_the_wavelength_and_in_grey_where_the_setup_says_so(elsewhere):
    """The grey of this lab is in the files of its setups. It holds for nobody else, and not for who has chosen a colour."""
    from pyris.gui import theme
    for engine, channels in {"twophoton": ("ch525", "ch610"), "widefield": ("ch525", "ch610"), "miniscope": ("ch525",)}.items():
        assert {c: theme.channel_color(config.defaults(engine), c) for c in channels} == {c: theme.default_color(c) for c in channels}, engine
    for name in ("rig2-2p/rig.yaml", "rig4-2p/rig.yaml", "rig4-2p/no-stage.yaml"):
        path = elsewhere / "rigs" / name
        cfg = config.load_config(path)
        assert [theme.channel_color(cfg, c["suffix"]) for c in cfg["channels"]] == ["grey", "grey"], name
    cfg["display"]["channel_colors"]["ch610"] = "magenta"
    profiles.save("Anna", cfg, None)
    assert profiles.load("Anna", path)["display"]["channel_colors"] == {"ch525": "grey", "ch610": "magenta"}


def test_the_usual_places_on_the_brain_map():
    assert brainmap.region_sets()[0] == brainmap.FOURTEEN and len(places := brainmap.places_of(brainmap.FOURTEEN, 0.5)) == 14
    assert (places[0].name, places[0].ml, places[0].ap, places[0].size) == ("leftV1", -3.44, 0.02, 0.5)


@pytest.mark.parametrize("folder", ["rigs", "keller-lab-setups/rigs"])
def test_no_hardware_without_private_settings_by_either_path(app, monkeypatch, tmp_path, capsys, folder):  # noqa: F811
    """--config with the file itself: it is that setup, not a settings file from elsewhere."""
    from PySide6 import QtWidgets

    import pyqtgraph  # noqa: F401  (before the next line: it keeps the QApplication that it finds when it is loaded)
    from pyris import main
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path / "none"))
    monkeypatch.setattr(QtWidgets, "QApplication", lambda *a: app)
    monkeypatch.setattr("labstyle.apply_style", lambda app: None)
    monkeypatch.setattr("pyris.gui.base_window.tell_unexpected_errors", lambda: None)
    monkeypatch.setattr("pyris.gui.report_window.offer_crash", lambda: None)
    monkeypatch.setattr(rigs, "load_class", lambda *a, **k: pytest.fail("It would open the hardware."))
    with pytest.raises(SystemExit):
        main.main(["--config", str(config.REPO_ROOT / folder / "rig2-2p/rig.yaml"), "--profile", ""])
    assert "private settings of this setup are missing" in capsys.readouterr().err
