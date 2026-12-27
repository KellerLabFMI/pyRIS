"""Where the ray diagram starts: at the light path of the setup."""

import copy
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_acquire_layout import window  # noqa: F401  (a fixture)
from test_rays import named, page, path_of, words  # noqa: F401  (page is a fixture)

from pyris.engine import optics as om
from pyris.engine import ray_start
from pyris.engine import rays as rm
from pyris.engine.config import load_config
from pyris.engine.timing import channels_from_config

RIGS = Path(__file__).parents[1] / "rigs"


def setup_of(rig):
    cfg = load_config(RIGS / rig / "rig.yaml")
    return cfg, om.load_optics(cfg)


def start(rig, change=None):
    cfg, optics = setup_of(rig)
    if change:
        change(cfg, om.microscope(optics))
    if "detectors" in cfg:
        return ray_start.two_photon(cfg, optics, 940)
    return ray_start.widefield(cfg, optics, channels_from_config(cfg))


def ends(elements):
    """{source: element that its light ends at, None if it leaves}"""
    return {p.source["name"]: elements[p.end]["name"] if p.end >= 0 else None for p in rm.paths(elements)}


def test_two_cameras():
    e, notes = start("rig1-wf-2c")
    assert ends(e) == {"LED 470": "Sample ch525", "LED 565": "Sample ch525", "Sample ch525": "Camera 0 (ch525)", "Sample ch610": "Camera 1 (ch610)"}
    for name in ("Sample ch525", "Sample ch610"):
        assert "In focus" in words(path_of(e, name)) and "1.3 µm per pixel" in words(path_of(e, name))
    for name in ("LED 470", "LED 565"):
        assert "Even light" in words(path_of(e, name))
    assert named(e, "Semrock FF395/495/610-Di01")["bands"] and named(e, "ET470/40x")["low"] == pytest.approx(450, abs=1)
    assert any("combined" in n for n in notes)
    example = next(n for n in notes if "example" in n)
    assert "ET470/40x" in example and "Semrock" not in example and "LED 565" not in example  # these two are entered
    assert "bands" not in named(e, "Semrock FF395/495/610-Di01")["assumed"] and "low" in named(e, "ET470/40x")["assumed"]


@pytest.mark.parametrize("rig", ["rig2-wf-1c", "rig1-wf-1c-4x", "surgery-wf-epi", "surgery-iron-maiden", "rig1-wf-optostim", "rig8-wf-2c", "rig8-fiber"])
def test_one_camera(rig):
    e, _ = start(rig)
    cfg, _ = setup_of(rig)
    assert sum(v["kind"] == "led" for v in e) == len(cfg["leds"]) and sum(v["kind"] == "camera" for v in e) == 1
    camera = [p for p in rm.paths(e) if p.end >= 0 and e[p.end]["kind"] == "camera"]
    assert camera and all("In focus" in words(p) for p in camera)


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
@pytest.mark.parametrize("use", ["reflect", "transmit"])
def test_two_photon(rig, use):
    def change(cfg, scope):
        scope["main_use"] = use
        if use == "transmit":
            next(c for c in scope["components"] if c["name"] == scope["main_dichroic"]).update(type="bandpass", bands=[[380, 680]])
    e, _ = start(rig, change)
    where = ends(e)
    assert where["Tuneable laser"].startswith("Sample") and "In focus" in words(path_of(e, "Tuneable laser"))
    assert where["Sample ch525"] == "PMT 1 (ch525)" and where["Sample ch610"] == "PMT 2 (ch610)"
    assert "100 %" in words(path_of(e, "Sample ch525"))
    groups = [v.get("group") for v in e if v["kind"] == "scanner"]
    assert len(set(groups)) == 1 and groups[0] not in {v.get("group") for v in e if v["kind"] == "sample"}


def test_follows_the_filters_of_the_light_path():
    def swap(cfg, scope):
        scope["camera_paths"]["0"]["splitter_use"], scope["camera_paths"]["1"]["splitter_use"] = "transmit", "reflect"
    assert ends(start("rig1-wf-2c", swap)[0])["Sample ch525"] != "Camera 0 (ch525)"  # a wrong filter shows here too


def test_nothing_chosen():
    def clear(cfg, scope):
        scope.update(main_dichroic=None, camera_paths={}, led_filters={}, components=[])
    for rig in ("rig1-wf-2c", "rig2-2p"):
        e, notes = start(rig, clear)
        assert rm.read(e) == e and any("dichroic is chosen" in n for n in notes) and notes


def test_what_is_not_known_is_marked():
    e, _ = start("rig1-wf-2c")
    lens, camera, led = named(e, "Tube lens"), named(e, "Camera 0 (ch525)"), named(e, "LED 470")
    assert {"pos", "f"} <= set(lens["assumed"])
    assert "pixel" not in camera["assumed"] and "nm" not in led["assumed"]
    assert rm.read(copy.deepcopy(e)) == e  # kept in the file


def test_bands():
    e = rm.new("dichroic", (0, 0, 0), (1, 0, 1))
    rm.set_bands(e, [[500, 550], [600, 700]])
    assert [rm.passes(e, nm) for nm in (490, 525, 575, 650, 720)] == [False, True, False, True, False]
    assert rm.read([e]) == [e]
    rm.set_bands(e, [[565, 2000]])
    assert "bands" not in e and e["edge"] == 565 and rm.passes(e, 600) and not rm.passes(e, 500)
    assert "bands" not in rm.read([{**e, "bands": "nonsense"}])[0]


def test_fields_on_the_page(page):  # noqa: F811
    from PySide6 import QtWidgets
    e, notes = start("rig1-wf-2c")
    page.show_setup(None, e, notes)

    def labels():
        return " | ".join(w.text() for w in page.findChildren(QtWidgets.QLabel) if w.isVisible())
    page.pump()
    assert notes[0] in labels() and "marked (assumed)" in labels()
    page.which.setCurrentIndex(page.which.findText("Tube lens"))
    page.pump()
    assert "Focal length (assumed)" in labels()
    page.fields["f"].setValue(180)
    page.pump()
    assert "f" not in named(page.elements, "Tube lens")["assumed"] and named(page.kept[-1], "Tube lens")["f"] == 180
    assert notes[0] not in labels()  # their own layout now
    page.which.setCurrentIndex(page.which.findText("Semrock FF395/495/610-Di01"))
    page.fields["bands"].setText("500-550, 600-700")
    page.fields["bands"].editingFinished.emit()
    page.pump()
    assert named(page.elements, "Semrock FF395/495/610-Di01")["bands"] == [[500, 550], [600, 700]]
    page._start_again()
    assert page.elements == e and page.kept[-1] is None


def test_page_of_the_setup(window):  # noqa: F811
    w = window
    w.show_page("Optics")
    tab = w.optics
    tab.show_view([tab.view_bar.tabText(i) for i in range(tab.view_bar.count())].index("Ray diagram"))
    w.pump()
    assert ends(tab.rays.elements)["Sample ch610"] == "Camera 1 (ch610)" and "rays" not in tab.scope
    tab.scope["led_filters"] = {}
    tab.refresh()
    assert not any(v["name"] == "ET470/40x" for v in tab.rays.elements)  # follows the light path until the user changes something
    tab.rays.which.setCurrentIndex(tab.rays.which.findText("Tube lens"))
    tab.rays.fields["f"].setValue(180)
    w.pump()
    tab.scope["main_dichroic"] = None
    tab.refresh()
    assert named(tab.rays.elements, "Dual-band dichroic 495/580") and named(tab.rays.elements, "Tube lens")["f"] == 180  # theirs stays
