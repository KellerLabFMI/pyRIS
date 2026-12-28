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


def with_models(cfg, **models):
    cfg["_models"] = models
    return cfg


def test_rates_of_a_board_for_two_galvos():
    cfg = setup("twophoton", scanner="ni-galvos", digitizer="ni-analog-pmts", detector="pmt-h7422")
    assert not said(cfg, kind="scanner")  # nobody knows which board
    slow = said(with_models(cfg, scanner="PCIe-6321"), kind="scanner")
    assert "500 kS/s" in slow and "125 kS/s" in slow and "8 µs" in slow
    assert "0.5 or less" in said(with_models(cfg, scanner="PCIe-6363"), kind="scanner")
    cfg["digitizer"]["input_rate_mhz"] = 0.5
    assert not said(cfg, kind="scanner")
    cfg["scanner"]["piezo"] = "ao2"
    cfg["scan"]["pixel_us"] = 0.6  # 1.67 MS/s: two outputs can do it, three cannot
    assert "3 analog outputs get 1.54 MS/s" in said(cfg, kind="scanner")


def test_the_opto_laser_and_its_modulator_need_a_board_that_follows_the_scanner():
    cfg = setup("twophoton", scanner="ni-resonant", digitizer="ni5772-7965r", detector="pmt-h7422", laser="uncaging-laser")
    cfg["hardware"]["opto"] = True
    assert not said(with_models(cfg, scanner="PCIe-6321", laser="PCIe-6321"))
    assert "24 kS/s" in said(with_models(cfg, scanner="PCIe-6321", laser="USB-6001"), kind="laser")
    assert "no clock" in said(with_models(cfg, scanner="USB-6211"), kind="scanner")
    cfg["hardware"]["opto_scan_head"] = True
    assert "3 analog outputs" in said(with_models(cfg, laser="PCIe-6321"), kind="laser")


def test_a_slow_laser_does_not_fit_between_two_lines():
    cfg = setup("twophoton", scanner="ni-resonant", digitizer="ni5772-7965r", detector="pmt-h7422", laser="cobolt-06-dpl")
    cfg["hardware"]["opto"] = True
    assert "500 µs" in said(cfg, kind="laser")
    cfg["acquisition"]["opto_turn_round"] = False
    assert not said(cfg, kind="laser")
    cfg["acquisition"]["opto_turn_round"] = True
    newrig.choose(cfg, "laser", "obis-473")
    assert not said(cfg, kind="laser")


def test_rates_of_boards_for_signals():
    patch = with_models(setup("ephys", patch="ni-patch"), patch="USB-6009")
    assert "8 signals with 20 kS/s" in said(patch) and not said(with_models(patch, patch="PCIe-6321"))
    lights = setup("photometry", analog_in="ni-inputs", modulation="ni-lights")
    assert "10 kS/s" in said(with_models(lights, modulation="USB-6001"), kind="modulation")
    assert "counter" in said(with_models(setup("vrcontrol", ball="encoder-ab"), ball="USB-6001"), kind="ball")


def test_boards_for_electrodes_and_their_rates():
    cfg = setup("electrodes", electrodes="onix-headstage-64")
    assert "wrong one can break" in said(cfg) and "30,000" not in said(cfg)
    assert not any(m.fix for m in needs.missing(cfg))  # the headstage is entered by a person: no button gives a voltage
    cfg["onix"]["headstage"] = "headstage-64"
    assert not said(cfg)
    cfg["electrodes"]["sample_rate_hz"] = 25000.0
    assert "30,000" in said(cfg)
    newrig.choose(cfg, "electrodes", "blackrock-nsp")
    assert "2,000" in said(cfg)
    cfg["electrodes"]["sample_rate_hz"] = 2000.0
    assert not said(cfg)


def test_inputs_of_boards_that_are_not_from_ni():
    cfg = setup("auxrec", analog_in="ced-inputs")
    assert not said(cfg)
    cfg["analog_in"]["terminal"] = "DIFF"
    assert "against ground" in said(cfg)
    newrig.choose(cfg, "analog_in", "labjack-inputs")
    assert not said(cfg)
    cfg["analog_in"]["terminal"], cfg["analog_in"]["sample_rate_hz"] = "NRSE", 200000.0
    assert "AI SENSE" in said(cfg) and "At most 50,000" in said(cfg)  # 2 channels


def test_a_card_of_alazartech_needs_a_resonant_scanner():
    cfg = setup("twophoton", digitizer="alazar", scanner="ni-galvos", detector="pmt-h7422")
    assert "resonant scanner" in said(cfg, kind="digitizer")
    newrig.choose(cfg, "scanner", "ni-resonant")
    assert not said(cfg)
    cfg["digitizer"]["samples_per_pixel"] = 20  # 750 pixels: 15000 samples, in 41.7 us at 200 MS/s
    assert "15,000" in said(cfg, kind="digitizer") and "8,333" in said(cfg, kind="digitizer")


def test_a_disk_for_one_photon():
    cfg = setup("widefield", disk="xlight-v3", imaging_laser="mai-tai")
    assert "750 nm" in said(cfg, kind="disk")
    newrig.choose(cfg, "disk", "yokogawa-csu-mp")
    assert "750 nm" not in said(cfg, kind="disk")


def test_the_model_is_not_written_to_the_setup():
    assert "_models" not in newrig.rig_file(with_models(setup("ephys", patch="ni-patch"), patch="USB-6009"))


def test_the_window_compares_the_model(app, monkeypatch):
    monkeypatch.setattr(rig_dialog.RigDialog, "_in_thread", lambda self, ask, take, name: None)
    d = rig_dialog.RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("twophoton"))
    d.name_edit.setText("rig9-2p")
    d.title_edit.setText("Test")
    d.show()
    d.next_btn.click()
    app.processEvents()
    box, model = (d.findChild(QtWidgets.QComboBox, f"{what} scanner") for what in ("device", "model"))
    assert not model.isVisibleTo(d)
    box.setCurrentIndex(box.findData("ni-galvos"))
    assert model.isVisibleTo(d)
    model.setCurrentIndex(model.findData("PCIe-6321"))
    app.processEvents()
    assert "500 kS/s" in " ".join(w.text() for w in d.needs_window.findChildren(QtWidgets.QLabel))
    d.needs_window.close()
    d.close()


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


def test_a_light_modulator_splits_a_laser_of_its_own():
    cfg = setup("twophoton", scanner="ni-galvos", slm="meadowlark-slm-1024")
    assert "stimulation laser" in said(cfg, kind="slm")
    newrig.choose(cfg, "laser", "imaging-beam")
    assert "stimulation laser" in said(cfg, kind="slm")
    newrig.choose(cfg, "laser", "obis-561")
    assert not said(cfg, kind="slm")


def test_stimulation_with_the_imaging_beam():
    cfg = setup("twophoton", scanner="ni-resonant", laser="imaging-beam")
    cfg["hardware"]["opto"] = True
    assert "Two galvos" in said(cfg, kind="laser") and "Pockels cell" in said(cfg, kind="laser")
    newrig.choose(cfg, "scanner", "ni-galvos")
    newrig.choose(cfg, "power", "conoptics-302rm")
    assert "next page" in said(cfg, kind="laser") and "Two galvos" not in said(cfg, kind="laser")
    cfg["power"]["timed"] = True
    assert not said(cfg, kind="laser")


def test_a_modulator_that_the_board_switches():
    cfg = setup("twophoton", scanner="ni-galvos", digitizer="ni-analog-pmts", detector="pmt-h7422", imaging_laser="axon-920", power="aa-aom")
    cfg["power"]["timed"] = True
    cfg["scanner"]["device"], cfg["power"]["analog_line"] = "Dev1", "Dev2/ao0"
    assert "on the board that moves them" in said(cfg, kind="power")
    cfg["power"]["analog_line"] = "Dev1/ao2"
    assert not said(cfg, kind="power")
    assert "3 analog outputs" in said(with_models(cfg, scanner="PCIe-6321"), kind="scanner")  # it has 2
    cfg["power"]["timed"] = False
    assert "3 analog outputs" not in said(cfg, kind="scanner")


def test_a_laser_for_three_photons_needs_detectors_that_are_read_with_its_pulses():
    cfg = setup("twophoton", scanner="ni-resonant", digitizer="ni5772-7965r", detector="pmt-h7422", power="pockels-cell", imaging_laser="cronus-3p")
    words = said(cfg, kind="imaging_laser")
    assert "once for each pulse" in words and "two galvos" in words
    newrig.choose(cfg, "scanner", "ni-galvos"), newrig.choose(cfg, "digitizer", "ni-analog-pmts")
    need = next(m for m in needs.missing(cfg) if m.kind == "imaging_laser")
    assert "two galvos" not in need.words and need.fix[:2] == (("digitizer", "clock"), "laser")
    cfg["digitizer"]["clock"] = "laser"
    assert not said(cfg, kind="imaging_laser")
    cfg["digitizer"]["clock"] = "board"
    newrig.choose(cfg, "imaging_laser", "mai-tai")
    assert not said(cfg, kind="imaging_laser")


def test_an_attenuator_in_a_laser_needs_that_laser():
    cfg = setup("twophoton", imaging_laser="mai-tai", power="cronus-3p-attenuator")
    assert "CRONUS-3P" in said(cfg, kind="power")
    newrig.choose(cfg, "imaging_laser", "cronus-3p")
    assert not said(cfg, kind="power")
