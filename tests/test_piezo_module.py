"""The piezo as a module of a setup made with New setup: added, removed, and what is used then. The setups of the lab, written by hand, stay as they are."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris import drivers  # noqa: E402
from pyris.drivers import catalogue, needs  # noqa: E402
from pyris.engine import newrig  # noqa: E402
from pyris.engine.config import REPO_ROOT, load_config, read_yaml  # noqa: E402
from pyris.engine.twophoton import piezo  # noqa: E402
from pyris.engine.twophoton.scan import make_plan  # noqa: E402
from pyris.engine.twophoton.settings import with_piezo  # noqa: E402

OUTPUT, SCALE, WAY = ("scanner", "piezo"), ("piezo", "um_per_v"), ("piezo", "more_volts")


@pytest.fixture
def cfg():
    c = newrig.empty("twophoton")
    for kind, device in (("scanner", "ni-galvos"), ("digitizer", "ni-analog-pmts"), ("imaging_laser", "fixed-laser"), ("power", "obis-power")):
        newrig.choose(c, kind, device)
    c["rig"]["title"] = "test"
    return c


def places(cfg):
    return {p.path: p for p in catalogue.places(cfg)}


def add(cfg, output="ao2"):
    newrig.choose(cfg, "piezo", "voltage-piezo")
    for path, text in ((OUTPUT, output), (SCALE, "40"), (WAY, "deeper")):
        newrig.enter(cfg, places(cfg)[path], text)


def test_a_new_setup_has_none_until_it_is_added(cfg):
    assert not with_piezo(cfg) and not {OUTPUT, SCALE, WAY} & set(places(cfg))
    newrig.choose(cfg, "piezo", "voltage-piezo")
    here = places(cfg)
    assert with_piezo(cfg) and here[OUTPUT].needed and all(here[p].value(cfg) is None for p in (OUTPUT, SCALE, WAY))  # nothing is suggested
    assert [here["piezo", "limit_v", k].label.split(":")[0] for k in (0, 1)] == ["Lowest", "Highest"]
    assert any("Piezo" in line for line in newrig.not_ready(cfg))

    def asked():
        return any(m.kind == "piezo" and "in which direction" in m.words for m in needs.missing(cfg))
    assert asked()
    add(cfg)
    assert not asked()


@pytest.mark.parametrize("device", [d.id for d in drivers.devices().values() if d.kind == "piezo"])
def test_every_piezo_can_be_added_and_none_suggests_how_far_it_goes(cfg, device):
    newrig.choose(cfg, "piezo", device)
    here = places(cfg)
    assert with_piezo(cfg) and all(here[p].value(cfg) is None for p in (OUTPUT, SCALE, WAY))
    low, high = cfg["piezo"]["limit_v"]
    assert 0 <= low < high <= 10
    newrig.enter(cfg, here[OUTPUT], "ao2")
    assert cfg["scanner"]["piezo"] == "ao2"


def test_what_is_taken_out_leaves_nothing_behind(cfg):
    add(cfg)
    cfg["acquisition"].update(layers=3, piezo_offset_v=2.0)
    cfg["piezo"]["limit_v"] = [2.0, 8.0]
    newrig.choose(cfg, "piezo", "")
    assert make_plan(cfg).piezo_v == (0.0,) and cfg["piezo"]["limit_v"] == [0.0, 10.0]  # its limits do not refuse a scan without it
    assert not with_piezo(cfg) and cfg["scanner"]["piezo"] == "" and cfg["acquisition"]["layers"] == 1 and cfg["acquisition"]["piezo_offset_v"] == 0
    newrig.choose(cfg, "piezo", "voltage-piezo")  # another one
    assert cfg["piezo"]["um_per_v"] is None and cfg["piezo"]["more_volts"] is None


def test_wrong_values_are_said(cfg):
    add(cfg)
    assert not [p for p in catalogue.problems(cfg) if "iezo" in p]
    newrig.enter(cfg, places(cfg)["piezo", "limit_v", 0], "12")
    newrig.enter(cfg, places(cfg)[SCALE], "-40")
    said = " ".join(catalogue.problems(cfg))
    assert "lowest voltage has to be below" in said and "more than 0" in said
    newrig.enter(cfg, places(cfg)["scanner", "galvo_x"], "ao2")
    assert any("have the same ao2" in p for p in catalogue.problems(cfg))


def test_it_stays_in_the_files_and_an_older_setup_keeps_its_piezo(cfg, tmp_path, monkeypatch, private_settings):
    path = tmp_path / "rigs" / "rig9-1p" / "rig.yaml"
    newrig.write(path, cfg)
    assert not with_piezo(load_config(path)) and load_config(path)["scanner"]["piezo"] == ""
    add(cfg)
    newrig.write(path, cfg)
    for again in (load_config(path), newrig.read(path)):
        assert with_piezo(again) and again["scanner"]["piezo"] == "ao2" and again["piezo"]["um_per_v"] == 40 and again["piezo"]["more_volts"] == "deeper"
    text = path.read_text(encoding="utf-8")
    path.write_text("\n".join(line for line in text.splitlines() if line.strip() not in ("piezo: voltage-piezo",)), encoding="utf-8")
    assert "piezo" not in read_yaml(path)["hardware"]  # from before there was the module
    for again in (load_config(path), newrig.read(path)):
        assert with_piezo(again) and again["scanner"]["piezo"] == "ao2"


@pytest.mark.parametrize("where", ["rig", "settings", "profile", "nowhere"])
def test_a_setup_from_before_the_module(cfg, where, tmp_path, monkeypatch, private_settings):
    """Its output may be in the rig file, in Settings or in a profile. It works as before, also if nobody has entered the direction."""
    import yaml
    from pyris.engine import profiles
    path = tmp_path / "rigs" / "rig9-2p" / "rig.yaml"
    newrig.write(path, cfg)
    data, own = read_yaml(path), {"scanner": {"piezo": "ao2"}, "acquisition": {"layers": 3}}
    del data["hardware"]["piezo"]
    data["piezo"] = {"um_per_v": 40.0}
    data["scanner"]["piezo"] = "ao2" if where == "rig" else ""
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    if where == "settings":
        path.with_name("settings.yaml").write_text(yaml.safe_dump(own), encoding="utf-8")
    now = profiles._load("test", {"config": own if where == "profile" else {}}, path) if where in ("profile", "nowhere") else load_config(path)
    there = where != "nowhere"
    assert with_piezo(now) is there and now["scanner"]["piezo"] == ("ao2" if there else "")
    assert now["acquisition"]["layers"] == (3 if where in ("settings", "profile") else 1)
    assert not [line for line in newrig.not_ready(now) if "iezo" in line]
    assert not [name for name in newrig.not_checked(now) if "iezo" in name]
    assert with_piezo(newrig.read(path)) is (where in ("rig", "settings"))


def test_the_output_for_the_lens_of_a_mems_head_is_left_alone():
    cfg = newrig.empty("twophoton")
    newrig.choose(cfg, "scanner", "ni-mems")
    newrig.enter(cfg, places(cfg)[OUTPUT], "ao3")
    newrig.choose(cfg, "piezo", "")
    assert cfg["scanner"]["piezo"] == "ao3" and not with_piezo(cfg)
    newrig.choose(cfg, "piezo", "voltage-piezo")
    assert any(m.kind == "piezo" and "MEMS" in m.words for m in needs.missing(cfg))


def test_the_setups_of_the_lab_are_as_before():
    for name in ("rig2-2p", "rig4-2p"):
        cfg = load_config(REPO_ROOT / "rigs" / name / "rig.yaml", session=False)
        assert with_piezo(cfg) == bool(cfg["scanner"]["piezo"]) and "piezo" not in catalogue.present(cfg)
        assert OUTPUT in places(cfg) and not places(cfg)[OUTPUT].needed
        cfg["acquisition"].update(layers=4, roi=None)
        assert cfg["piezo"]["um_per_v_estimate"] and make_plan(cfg).layer_um == 0  # "not measured" in the files: an estimate stays on the screen
        cfg["piezo"]["more_volts"] = "deeper"
        assert piezo.um_per_v(cfg) is None and piezo.below_highest(cfg, (5.0,)) == 0  # nor does it count against the travel


def test_the_panel_says_what_is_only_an_estimate(cfg):
    import types
    from PySide6 import QtWidgets
    from pyris.gui.twophoton.piezo_panel import PiezoPanel
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    add(cfg)
    cfg["acquisition"].update(layers=4, piezo_amplitude_v=8.0, piezo_movement="steps")
    panel = PiezoPanel(types.SimpleNamespace(cfg=cfg, state="idle", busy_with="", piezo_not_counted=lambda: ""))
    for measured, estimate, words in ((None, None, "µm not measured"), (None, 7.0, "about 14 µm apart (estimate, not measured)"), (40.0, 7.0, "80.0 µm apart")):
        cfg["piezo"].update(um_per_v=measured, um_per_v_estimate=estimate)
        panel.show_plan(make_plan(cfg))
        assert words in panel.words.text()
    panel.deleteLater()


@pytest.mark.parametrize("there", [True, False])
def test_the_panel_offers_layers_only_with_it(cfg, there):
    from PySide6 import QtWidgets
    from pyris.gui.twophoton.piezo_panel import PiezoPanel
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    if there:
        add(cfg)
    cfg["acquisition"]["layers"] = 2
    import types
    panel = PiezoPanel(types.SimpleNamespace(cfg=cfg, state="idle", busy_with=""))
    cell = panel.layers_cell  # stands on the viewer, not in the panel
    assert panel.layers.isVisibleTo(cell.parentWidget()) is there and panel.offset.isVisibleTo(panel) is there and panel.steps.isVisibleTo(panel) is there
    assert cfg["acquisition"]["layers"] == (2 if there else 1)
