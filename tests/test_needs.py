"""What a device needs from the others is said when it is chosen for a new setup, for every kind of device, and nothing is refused because of it."""

import pytest
from PySide6 import QtWidgets

from pyris import rigs
from pyris.drivers import KINDS, catalogue, devices, drivers, load, needs
from pyris.engine import newrig
from pyris.gui import device_details, rig_dialog


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def setup(engine, **hardware):
    cfg = newrig.empty(engine)
    for kind, device in hardware.items():
        newrig.choose(cfg, kind, device)
    return cfg


def said(cfg, beside=(), kind=None):
    return " ".join(m.words for m in needs.missing(cfg, beside) if kind in (None, m.kind))


def test_every_kind_was_thought_of():
    assert set(needs.OF_KIND) == {*KINDS, "led", "signal"}


def test_every_device_can_be_chosen_first_in_every_setup():
    """Nothing else is there then, so each function that looks for it has to stand that. All sentences are whole, and name a kind that the window shows."""
    for engine, made in rigs.ENGINES.items():
        if made is None:
            continue
        known = catalogue.for_engine(engine)
        for kind in catalogue.engine_kinds(engine):
            for d in known[kind]:
                cfg = setup(engine, **{kind: d.id})
                if kind == "laser" and "opto" in cfg["hardware"]:
                    cfg["hardware"]["opto"] = True
                for m in needs.missing(cfg):
                    assert m.words.endswith(".") and m.words[0].isupper(), m
                    assert not m.where or m.where in known, m


def test_needs_in_the_files_name_what_there_is():
    for d in devices().values():
        for n in d.needs:
            assert set(n) == {"words", "kind", "any"} and n["kind"] in KINDS, d.id
            assert all(name in devices(n["kind"]) or name in drivers(n["kind"]) for name in n["any"]), d.id


def test_a_fix_enters_a_setting_that_there_is():
    for kind in KINDS:
        for name in drivers(kind):
            for need in load(kind, name).needs:
                if need.fix:
                    (section, key), value, words = need.fix
                    engine = next(e for e, made in rigs.ENGINES.items() if made and kind in catalogue.engine_kinds(e))
                    assert key in newrig.empty(engine)[section] and words


def test_two_photon_devices_that_belong_together():
    cfg = setup("twophoton", scanner="ni-resonant")
    assert "FPGA" in said(cfg)
    newrig.choose(cfg, "digitizer", "ni-analog-pmts")
    assert "FPGA" in said(cfg, kind="scanner") and "two galvos" in said(cfg, kind="digitizer")
    newrig.choose(cfg, "digitizer", "ni5772-7965r")
    newrig.choose(cfg, "detector", "pmt-h7422")
    assert not said(cfg)
    newrig.choose(cfg, "stage", "focus-lens")
    assert "MEMS" in said(cfg, kind="stage")


def test_rates_and_outputs_of_a_mems_mirror():
    cfg = setup("twophoton", scanner="mini2p-mems-f", digitizer="ni-analog-pmts", detector="pmt-h7422")
    assert "MS/s" in said(cfg)
    newrig.choose(cfg, "digitizer", "ni-pxie-6386-pmts")
    assert not said(cfg)
    newrig.choose(cfg, "stage", "focus-lens")
    assert "free analog output" in said(cfg)  # this board has two, both for the mirror
    ucla = setup("twophoton", scanner="ucla-mems")
    assert "Varioptic" in said(ucla)
    newrig.choose(ucla, "stage", "varioptic-lens")
    assert "Varioptic" not in said(ucla)


def test_a_board_that_is_too_small_counts_once_there_is_a_camera():
    cfg = setup("widefield", board="ni-usb-6001")
    assert "X Series" not in said(cfg)
    newrig.choose(cfg, "camera", "pco-panda-42")
    assert "X Series" in said(cfg, kind="board")


def test_a_commutator_follows_the_head():
    cfg = setup("miniscope", camera="miniscope-v3", board="no-board", commutator="open-ephys-commutator")
    assert "orientation" in said(cfg)
    newrig.choose(cfg, "camera", "miniscope-v4-bno")
    assert not said(cfg)


def test_a_laser_as_the_light_of_a_camera():
    cfg = setup("widefield", imaging_laser="mai-tai", disk="yokogawa-csu-x1")
    assert "Laser as the light" in said(cfg, kind="imaging_laser") and "scanner" not in said(cfg)
    assert "A light source." in said(cfg, kind="disk")
    cfg["leds"].append({"name": "Laser", "laser": True})
    assert not said(cfg, kind="imaging_laser") and "light source" not in said(cfg, kind="disk")
    newrig.choose(cfg, "imaging_laser", "none")
    assert "An imaging laser" in said(cfg, kind="led")


def test_lifetimes_need_a_resonant_scanner():
    cfg = setup("twophoton", lifetime="multiharp150", scanner="ni-galvos")
    assert "resonant" in said(cfg, kind="lifetime")
    newrig.choose(cfg, "scanner", "ni-resonant")
    assert "resonant" not in said(cfg, kind="lifetime")


def test_a_plate_that_turns_needs_a_shutter():
    cfg = setup("twophoton", imaging_laser="axon-920", scanner="ni-resonant", power="thorlabs-rotation-mount")
    assert "shutter" in said(cfg, kind="power")
    cfg["scanner"]["shutter_line"] = "Dev1/port0/line1"
    assert not said(cfg, kind="power")
    cfg["scanner"]["shutter_line"] = ""
    newrig.choose(cfg, "imaging_laser", "mai-tai")
    assert not said(cfg, kind="power")


def test_another_program_of_this_computer():
    cfg = setup("behaviour", behaviour_camera="camera-ni-max", trigger_in="recorder-start-signal")
    assert "auxiliary recorder" in said(cfg)
    assert not said(cfg, [newrig.empty("auxrec")])


@pytest.fixture
def window(app, monkeypatch):
    monkeypatch.setattr(rig_dialog.RigDialog, "_in_thread", lambda self, ask, take, name: None)
    d = rig_dialog.RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("widefield"))
    d.name_edit.setText("rig9-wf")
    d.title_edit.setText("Test")
    d.show()
    d.next_btn.click()
    yield d
    d.close()


def test_the_window_says_it_when_it_is_chosen(window, app):
    def pick(kind, device):
        window.needs_window = None
        box = window.findChild(QtWidgets.QComboBox, f"device {kind}")
        box.setCurrentIndex(box.findData(device))
        app.processEvents()
        return window.needs_window
    shown = pick("camera", "thorlabs-cs235mu")
    words = " ".join(w.text() for w in shown.findChildren(QtWidgets.QLabel))
    assert "A board that starts its frames" in words and "Board for triggers" in words and "200" not in words
    button = shown.findChild(QtWidgets.QPushButton)
    assert button.text() == "Set 200 µs"
    button.click()
    assert window.cfg["board"]["trigger_pulse_us"] == 200
    lines = window.lines["camera"].needs
    assert "trigger pulse" not in " ".join(w.text() for w in lines.findChildren(device_details.theme.Status) if w.isVisibleTo(window))
    assert pick("board", "ni-pcie-6363") is None  # nothing is missing any more
    assert not lines.isVisibleTo(window)
    assert "X Series" in " ".join(w.text() for w in pick("board", "ni-usb-6001").findChildren(QtWidgets.QLabel))
    assert window.next_btn.isEnabled()
    window.needs_window.close()
