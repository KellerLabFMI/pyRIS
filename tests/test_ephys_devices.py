"""The page Devices of an ephys setup: states, wires, outputs by hand, and the log."""

import copy
import time
from pathlib import Path

import pytest

from pyris.engine.config import load_config
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, EPHYS
from test_ephys_window import make  # noqa: F401

RIGS = Path(__file__).parents[1] / "rigs"
LINES = {**ELECTRODES["lines"], "device": "Dev2", "sync": "Dev2/port0/line0", "start_line": "Dev2/port0/line2"}
TWO = {"electrodes": "simulated", "lines": "simulated", "manipulator": "none"}
LASER = [{"name": "Laser", "counter": "ctr0", "terminal": "PFI12"}]


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    made = []

    def of(defaults, **changes):
        cfg = copy.deepcopy(defaults)
        cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
                   min_free_disk_gb=0, **changes)
        made.append(e := EphysEngine(cfg))
        e.wait_ready()
        return e
    yield of
    for e in made:
        e.shutdown()


def on(e) -> dict:
    return {o["key"]: o["on"] for o in e.outputs()}


def test_the_outputs_are_switched_by_hand_only_while_the_board_is_not_read(engine):
    e = engine(ELECTRODES, started_by="here", hardware=TWO, lines=LINES, pulse_outputs=LASER)
    assert [(o["name"], o["line"], o["kind"]) for o in e.outputs()] == [
        ("pyRIS start trigger out", "Dev2/port0/line2", "trigger"), ("Sync pulse", "Dev2/port0/line0", "trigger"), ("Laser", "ctr0, PFI12", "pulse")]
    start, sync, laser = on(e)
    e.set_output(start, True)
    e.set_output(sync, True)
    assert on(e) == {start: True, sync: True, laser: False} and e.testing
    e.set_output(sync, False)
    e.set_output(laser, True)
    assert on(e) == {start: True, sync: False, laser: True}
    time.sleep(0.12)  # one pulse of 0.1 s
    assert not on(e)[laser]
    e.set_output(laser, True)  # and another one
    e.tests_off()
    assert not e.testing and not any(on(e).values())
    e.set_output(start, True)
    e.listen()  # nothing that was tried stays on: a high start trigger would let the other programs record
    assert not e.testing and not any(on(e).values())
    with pytest.raises(RuntimeError, match="Press Stop first"):
        e.set_output(start, True)
    e.stop()
    with pytest.raises(ValueError, match="No output called TTL"):
        e.set_output("TTL", True)


def test_what_listens_has_no_start_trigger_to_give(engine):
    e = engine(EPHYS, started_by="trigger")
    assert [(o["name"], o["kind"]) for o in e.outputs()] == [("Opto", "pulse")]
    e = engine(EPHYS, started_by="here")
    assert [(o["name"], bool(o["line"])) for o in e.outputs()] == [("pyRIS start trigger out", False), ("Opto", True)]
    with pytest.raises(ValueError, match="pyRIS start trigger out has no line"):
        e.set_output(e.outputs()[0]["key"], True)


def test_the_missing_one_of_two_boards_is_named(engine, monkeypatch):
    from pyris.drivers.lines.simulated import SimulatedLines
    monkeypatch.setattr(SimulatedLines, "open", lambda self: 1 / 0)
    with pytest.raises(RuntimeError, match="Board for the sync pulses: division by zero"):
        engine(ELECTRODES, hardware=TWO, lines=LINES)


def words(page) -> list[str]:
    from PySide6 import QtWidgets
    return [x.text() for x in page.findChildren(QtWidgets.QLabel) if x.text()]


def test_the_page_shows_the_devices_and_tries_the_wires(make):  # noqa: F811
    w = make(ELECTRODES, started_by="here", hardware={"electrodes": "simulated", "lines": "simulated", "manipulator": "simulated"}, lines=LINES,
             pulse_outputs=LASER)
    w.show_page("Devices")
    page, line = w.devices, w.engine._core
    w.until(lambda: "Running" in words(page.cards["electrodes"]) and "Moved by the hand control" in words(page.cards["manipulator"]) and w.stop_btn.isEnabled())
    assert "Simulated electrodes, Simulated lines, 30,000 Hz" in words(page.cards["electrodes"])[-2] and not page.connect_btn.isEnabled()
    assert any("Listening." in text for text in page.log.view.toPlainText().splitlines())
    sync = page.tests.rows["line:sync"]
    assert not sync.button.isEnabled()
    w.stop_btn.click()
    w.until(lambda: sync.button.isEnabled() and "Connected" in words(page.cards["electrodes"]))
    sync.button.click()
    w.until(lambda: sync.button.text() == "Switch off" and w.engine.testing)
    w.show_page("Channels")
    w.until(lambda: not w.engine.testing)
    w.show_page("Devices")
    w.until(lambda: sync.button.text() == "Switch on")
    assert line.is_alive() and w.problem_text() == ""


def test_the_page_is_up_to_date_as_soon_as_it_is_opened(make):  # noqa: F811
    w = make(ELECTRODES, started_by="here", hardware=TWO, lines=LINES)
    w.until(lambda: w.engine.listening)
    w.show_page("Devices")
    assert "Running" in words(w.devices.cards["electrodes"]) and "Running" in words(w.devices.cards["lines"])


@pytest.mark.parametrize("setup, wires", [
    ("rig2-wf-1c/eeg", ["Sync pulse", "Dev2/port0/line0", "pyRIS start trigger in", "Dev2/port0/line1"]),
    ("rig4-ephys", ["Output for the command", "not entered", "COM port", "Input that gets its primary output"])])
def test_the_wires_are_those_of_the_setup_also_while_it_is_simulated(make, setup, wires):  # noqa: F811
    cfg = load_config(RIGS / setup / "rig.yaml")
    w = make({**cfg, "_simulate": True})
    shown = words(w.devices)
    assert all(text in shown for text in wires) and any(text.startswith("Simulated: ") for text in shown)


def test_an_amplifier_is_looked_for_again_by_itself(make):  # noqa: F811
    w = make(hardware={"patch": "simulated", "amplifier": "simulated", "manipulator": "none"})
    w.show_page("Devices")
    card = w.devices.cards["amplifier"]
    w.until(lambda: "Connected" in words(card) and any("Current clamp" in text for text in words(card)))
    w.engine.amplifier.device.told = lambda: 1 / 0
    w.until(lambda: "division by zero\nIt is looked for again every 2 s." in words(card))
    assert not w.devices.connect_btn.isEnabled()
    w.until(lambda: "Connected" in words(card))


def test_a_board_that_is_not_there_is_looked_for_again(make, monkeypatch):  # noqa: F811
    from pyris.drivers.patch.simulated import SimulatedPatch
    w = make()
    w.until(w.stop_btn.isEnabled)
    w.stop_btn.click()
    w.until(lambda: not w.engine.listening)
    w.engine.device_error, w.engine.label = "no board with this name", ""
    w.show_page("Devices")
    w.until(lambda: "Not found" in words(w.devices.cards["patch"]) and "no board with this name" in words(w.devices.cards["patch"]))
    assert w.devices.connect_btn.isEnabled()
    opened = []
    monkeypatch.setattr(SimulatedPatch, "open", lambda self: opened.append(1) or self.label)
    w.devices.connect_btn.click()
    w.until(lambda: "Running" in words(w.devices.cards["patch"]))  # and it listens again
    assert opened and not w.devices.connect_btn.isEnabled()


def test_inputs_and_outputs_are_tested_on_the_channels_page(make):  # noqa: F811
    w = make(ELECTRODES, started_by="here", hardware=TWO, lines=LINES, pulse_outputs=LASER)
    w.show_page("Channels")
    page, tests = w.channels, w.channels.inputs
    w.until(lambda: tests.table.item(0, 2).text().endswith("uV") and w.stop_btn.isEnabled())
    page.table.setCurrentCell(3, 0)
    assert tests.table.currentRow() == 3
    page.parts.tabs.setCurrentIndex(1)
    sync = page.tests.rows["line:sync"]
    assert not sync.button.isEnabled()
    w.stop_btn.click()
    w.until(lambda: sync.button.isEnabled())
    sync.button.click()
    w.until(lambda: sync.button.text() == "Switch off" and w.engine.testing and w._tested_on is page)
    w.show_page("Devices")  # which has the same outputs: leaving a page switches off all the same
    w.until(lambda: not w.engine.testing)
    assert "Press Listen" in tests.status.text() and w.problem_text() == ""
