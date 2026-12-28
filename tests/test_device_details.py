"""What a person reads about a device while choosing it: details, limits, and what the NI boards of this computer can do."""

import pytest
from PySide6 import QtCore, QtWidgets

from pyris.drivers import catalogue, details, devices, found, ni_models
from pyris.engine import newrig
from pyris.gui import device_details, theme
from pyris.gui.rig_dialog import RigDialog

TIP = QtCore.Qt.ItemDataRole.ToolTipRole


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def chosen(engine, **hardware):
    cfg = newrig.empty(engine)
    for kind, device in hardware.items():
        newrig.choose(cfg, kind, device)
    return cfg


@pytest.fixture
def window(app, monkeypatch):
    monkeypatch.setattr(RigDialog, "_in_thread", lambda self, ask, take, name: None)
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData("widefield"))
    d.name_edit.setText("rig9-wf")
    d.title_edit.setText("Widefield, test")
    d.next_btn.click()
    yield d
    d.close()


def pick(d, kind, device):
    box = d.findChild(QtWidgets.QComboBox, f"device {kind}")
    box.setCurrentIndex(box.findData(device))
    return box


def test_every_device_with_a_driver_says_something():
    """Limits are sentences, and nothing is said twice."""
    silent, bad = [], []
    for i, d in devices().items():
        about = details.of(i)
        if d.driver and not about.facts and not about.limits:
            silent.append(i)
        bad += [f"{i}: {words}" for words in about.limits if not words.endswith(".")]
        assert len(set(about.limits)) == len(about.limits), i
        assert not about.source or about.source.startswith("https://"), i
        assert device_details.hover(i).startswith("<qt>")
    assert not bad, bad
    assert not silent, f"add `details` or `limits` to devices/<name>.yaml: {silent}"


def test_every_device_can_be_asked_for_every_setup_that_can_have_it():
    from pyris import rigs
    for engine, made in rigs.ENGINES.items():
        if made is not None:
            cfg = newrig.empty(engine)
            for d in (d for known in catalogue.for_engine(engine).values() for d in known):
                assert details.of(d.id, cfg).title == d.words


def test_camera_facts_come_from_its_settings():
    facts = dict(details.of("prime-95b").facts)
    assert facts["Image"].startswith("1200 x 1200 pixels") and "11 µm" in facts["Image"]
    assert "rolling" in facts["Shutter"]


def test_a_small_usb_board_is_refused_for_triggers_only():
    cfg = chosen("widefield", board="ni-usb-6001")
    board = ni_models.known("USB-6001")
    cfg["board"]["frames_started_by"] = "board"
    assert "X Series" in " ".join(ni_models.against(board, "board", "ni", cfg).cannot)
    cfg["board"]["frames_started_by"] = "camera"
    verdict = ni_models.against(board, "board", "ni", cfg)
    assert not verdict.cannot and verdict.know
    recorder = chosen("auxrec", analog_in="ni-inputs")
    assert ni_models.against(board, "analog_in", "ni", recorder).cannot == ()
    assert ni_models.against(board, "valves", "ni", recorder).cannot


def test_an_m_series_board_has_no_clock_for_triggers():
    cfg = chosen("widefield", board="ni-board")
    cfg["board"]["frames_started_by"] = "board"
    cfg["hardware"]["opto"] = False
    assert "M Series" in " ".join(ni_models.against(ni_models.known("PCI-6259"), "board", "ni", cfg).cannot)
    assert not ni_models.against(ni_models.known("PCIe-6363"), "board", "ni", cfg).cannot


def test_boards_that_are_read_with_the_pulses_of_a_laser():
    cfg = chosen("twophoton", scanner="ni-galvos", digitizer="ni-analog-pmts", detector="pmt-h7422", imaging_laser="cronus-3p")
    cfg["digitizer"]["clock"], cfg["imaging_laser"]["pulse_mhz"] = "laser", 1.0

    def cannot(model):
        return " ".join(ni_models.against(ni_models.known(model), "scanner", "ni_galvos", cfg).cannot)
    assert len(cfg["channels"]) == 2
    assert not cannot("PCIe-6374") and not cannot("PXIe-6386")
    assert "one after the other" in cannot("PCIe-6363")
    assert "0.9" not in cannot("PCIe-6363") and "too slow for 1 million pulses" in cannot("PCIe-6343")
    cfg["imaging_laser"]["pulse_mhz"] = 4.0  # a value of the mirrors for each pulse
    assert "2 analog outputs get 3.3 MS/s" in cannot("PXIe-6386") and "detectors" not in cannot("PXIe-6386")


def test_a_model_that_is_not_known_is_never_refused():
    for kind, driver in ni_models.TASKS:
        cfg = next(c for c in (chosen(e) for e in ("twophoton", "widefield", "auxrec", "photometry", "vrcontrol", "ephys")) if kind in c["hardware"])
        assert not ni_models.against(ni_models.NiBoard("PXIe-9999"), kind, driver, cfg).cannot, (kind, driver)


def test_hover_and_lines_below_the_choice(window):
    box = pick(window, "camera", "kinetix")
    assert "USB" in box.itemData(box.currentIndex(), TIP) and "<b>Limits</b>" in box.itemData(box.currentIndex(), TIP)
    assert box.itemData(0, TIP) is None  # Not chosen yet
    lines = window.lines["camera"]
    assert lines.isVisibleTo(window) and "39 images" in lines.limits.findChildren(theme.Status)[0].text()
    box.setCurrentIndex(0)
    assert not lines.isVisibleTo(window)


def test_the_window_with_everything(window, app):
    pick(window, "camera", "pco-panda-42")
    pick(window, "board", "ni-board")
    lines = window.lines["board"]
    lines.button.click()
    words = [w.text() for w in lines.window_.findChildren(QtWidgets.QLabel)]
    assert "PCIe-6363" in words[words.index("Fits") + 1] and "USB-6001" in " ".join(words[words.index("Does not fit"):])
    lines.window_.close()


def test_boards_of_this_computer(window):
    pick(window, "camera", "pco-panda-42")
    pick(window, "board", "ni-board")
    window.next_btn.click()
    edit = window.fields["board", "device"][1]
    edit.setCurrentText("dev2")
    lines = next(b for b in window.board_lines if b.kind == "board")
    assert not lines.isVisibleTo(window)  # nobody has looked yet
    window._looked({"board": ["Dev1", "Dev2", "Dev3"], "com": [],
                    "about": {"Dev1": ni_models.known("PCIe-6363"), "Dev2": ni_models.known("USB-6001"), "Dev3": "It is entered in NI MAX, but does not answer"}})
    said = lambda: " ".join(w.text() for w in lines.rows.findChildren(theme.Status) if w.isVisibleTo(window))  # noqa: E731
    assert "Dev2 does not fit" in said() and "USB-6001" in edit.itemData(1, TIP)
    assert edit.currentText() == "dev2"
    edit.setCurrentText("Dev1")
    assert "PCIe-6363" in said() and "does not fit" not in said()
    edit.setCurrentText("Dev3")
    assert "does not answer" in said()


def test_boards_of_full_lines():
    cfg = newrig.empty("vrcontrol")
    newrig.choose(cfg, "analog_out", "ni-outputs")
    cfg["outputs"].update(running="Dev2/ao0", gate="Dev3/port0/line1")
    assert details.boards_of(cfg, "analog_out") == {"Dev2": [("analog_out", "ni")], "Dev3": []}


def test_a_board_that_fails_does_not_hide_the_others(monkeypatch):
    def ask(name):
        if name == "Dev2":
            raise RuntimeError("no answer")
        return ni_models.known("PCIe-6363")
    monkeypatch.setattr(found, "_boards", lambda: ["Dev1", "Dev2"])
    monkeypatch.setattr(ni_models, "ask", ask)
    about = found.here()["about"]
    assert about["Dev1"].model == "PCIe-6363" and about["Dev2"] == "no answer"
