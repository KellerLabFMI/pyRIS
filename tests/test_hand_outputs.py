"""Outputs that can do damage are switched by hand only after two warnings; the table of the outputs, its filters, and what is kept of them."""

import copy
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import yaml
from test_rig_options import config, settle
from test_twophoton_engine import make

from pyris.drivers import catalogue
from pyris.engine import line_edits
from pyris.engine.config import REPO_ROOT, load_config

SINE = {"shape": "sine", "hz": 5.0, "amplitude_v": 0.5}


def aux_settings(tmp_path):
    cfg = load_config(str(REPO_ROOT / "rigs" / "rig4-2p-aux" / "rig.yaml"))
    cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"), save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0)
    cfg["simulation"].update(first_s=1000.0)
    cfg["valves"]["water_a"]["line"] = "Dev1/port0/line20"
    return cfg


@pytest.fixture
def aux(tmp_path):
    from pyris.engine.auxrec.engine import AuxRecEngine
    e = AuxRecEngine(aux_settings(tmp_path))
    e.wait_ready()
    yield e
    e.shutdown()


@pytest.fixture
def two(tmp_path):
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    cfg = make(tmp_path)
    cfg["extra_outputs"] = {"out1": {"name": "Gate", "line": "port0/line30"}}
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


@pytest.fixture
def imaging(tmp_path):
    from pyris.engine.engine import Engine
    cfg = config(tmp_path, board="ni")
    cfg["_simulate"] = True
    cfg["extra_outputs"] = {"out1": {"name": "Gate", "line": "port0/line30"}, "out2": None, "out3": {"name": "Valve", "line": "port0/line29"}}
    e = Engine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def on(e):
    return {o["key"] for o in e.outputs() if o["on"]}


def saved(tmp_path):
    return yaml.safe_load((tmp_path / "settings.yaml").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ on and off
def test_stimulation_and_valves_need_both_warnings_and_go_off_before_listening(aux):
    risky = aux.outputs()
    assert all(o["risk"] for o in risky)
    line = next(o["key"] for o in risky if o["kind"] == "stim" and "port0" in o["line"])
    with pytest.raises(RuntimeError, match="both warnings"):
        aux.set_output(line, True)
    assert not on(aux)
    aux.set_output(line, True, sure=True)
    assert on(aux) == {line}
    aux.set_output("valves.water_a.line", True, sure=True)  # one at a time
    assert on(aux) == {"valves.water_a.line"}
    aux.tests_off()
    assert not on(aux)
    aux.set_output(line, True, wave={"shape": "square", "hz": 10.0}, sure=True)
    with pytest.raises(ValueError, match="1000 Hz"):
        aux.set_output(line, True, wave={"shape": "square", "hz": 2000.0}, sure=True)
    aux.listen()
    assert not on(aux)
    with pytest.raises(RuntimeError, match="Stop"):
        aux.set_output(line, True, sure=True)


def test_a_valve_is_never_open_longer_than_allowed(aux):
    from pyris.engine.licks.settings import joined
    longest = joined(aux.cfg)["outputs"]["water_a"]["longest_ms"]
    with pytest.raises(ValueError, match="allowed"):
        aux.set_output("valves.water_a.line", True, wave={"shape": "pulses", "hz": 0.1, "width_ms": longest + 1}, sure=True)
    assert not on(aux)


def test_two_photon_outputs(two):
    shutter = "scanner.shutter_line"
    with pytest.raises(RuntimeError, match="both warnings"):
        two.set_output(shutter, True)
    two.set_output(shutter, True, sure=True)
    settle(two)
    assert on(two) - {k for k in on(two) if "gain" in k} == {shutter}
    with pytest.raises(RuntimeError):  # light on a beam that stands still
        two.set_power(5)
    two.set_output("extra_outputs.out1.line", True, sure=True)
    settle(two)
    assert shutter not in on(two) and "extra_outputs.out1.line" in on(two)
    two.set_output("scanner.galvo_y", True, wave=SINE, sure=True)
    with pytest.raises(ValueError, match="limits"):
        two.set_output("scanner.piezo", True, wave={**SINE, "amplitude_v": 50.0}, sure=True)
    two.start_live()
    settle(two)
    assert not {"scanner.galvo_y", shutter} & on(two)
    two.stop()


def test_nothing_else_is_tried_while_a_pmt_is_on_and_the_shutter_needs_the_dark(two):
    two.set_power(10)
    two.set_laser_shutter(True)
    settle(two, 1.0)
    with pytest.raises(RuntimeError, match="stand still"):
        two.set_output("scanner.shutter_line", True, sure=True)
    two.set_laser_shutter(False)
    two.set_output("detectors.0.on_line", True, sure=True)
    settle(two, 1.0)
    with pytest.raises(RuntimeError, match="PMTs off"):
        two.set_output("scanner.shutter_line", True, sure=True)


def test_the_time_of_an_output_ends(two, imaging, monkeypatch):
    for e, name in ((two, "pyris.engine.twophoton.hand_tests.TRAIN_S"), (imaging, "pyris.engine.engine.TRAIN_S")):
        monkeypatch.setattr(name, 0.8)
        e.set_output("extra_outputs.out1.line", True, sure=True)
        settle(e, 0.4)
        assert "extra_outputs.out1.line" in on(e)
        settle(e, 1.2)
        assert "extra_outputs.out1.line" not in on(e)


def test_own_outputs_of_an_imaging_board(imaging):
    one, other = "extra_outputs.out1.line", "extra_outputs.out3.line"
    assert {o["name"] for o in imaging.outputs() if o["kind"] == "own"} == {"Gate", "Valve"}
    with pytest.raises(RuntimeError, match="both warnings"):
        imaging.set_output(one, True)
    imaging.set_output("led:0", True)
    imaging.set_output(one, True, wave={"shape": "square", "hz": 10.0}, sure=True)
    settle(imaging)
    assert on(imaging) == {"led:0", one}
    imaging.set_output(other, True, sure=True)
    settle(imaging)
    assert on(imaging) == {"led:0", other} and not imaging.board_static["waves"]
    imaging.start_live()
    settle(imaging)
    assert not on(imaging) & {one, other}
    imaging.stop()


def test_the_scanner_board_makes_the_wave_and_is_quiet_afterwards(monkeypatch, tmp_path):
    from nidaqmx_checked import install

    from pyris.drivers.scanner.ni_resonant import NiResonant
    ni = install(monkeypatch)
    cfg = make(tmp_path)
    cfg["scanner"]["device"] = "Dev2"
    cfg["extra_outputs"] = {"out1": {"name": "Gate", "line": "port0/line30"}}
    s = NiResonant(cfg)
    s.connected = True
    s.test("scanner.galvo_y", {**SINE, "offset_v": 0.0})
    wave = s.hand
    assert abs(wave.written[0]).max() == pytest.approx(0.5, abs=1e-3) and not wave.closed
    s.tests_off()
    assert wave.closed and float(np.ravel(ni.made[-1].written[-1])[0]) == float(cfg["scanner"]["galvo_park_v"])
    s.test("extra_outputs.out1.line", None)
    assert bool(ni.made[-1].written[-1]) is True
    s._test_ends = time.monotonic() - 1  # also if nobody asks for the end
    assert s.test_over() and bool(ni.made[-1].written[-1]) is False


# ------------------------------------------------------------------ the pop-ups and the panel
def test_both_pop_ups_have_to_be_confirmed(aux, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui import risk_dialog
    from pyris.gui.devices_page import TestPanel
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    seen, answers = [], []

    def ask(dialog):
        seen.append((dialog.windowTitle(), dialog.go.text(), dialog.cancel.isDefault()))
        return QtWidgets.QDialog.DialogCode.Accepted if answers.pop(0) else QtWidgets.QDialog.DialogCode.Rejected
    monkeypatch.setattr(risk_dialog.RiskDialog, "exec", ask)
    p = TestPanel(aux, by_itself=True)
    p.show()
    app.processEvents()
    key = next(iter(p.rows))
    row = p.rows[key]
    for given in ([False], [True, False]):
        answers[:] = given
        row.button.click()
        assert not on(aux) and not answers
    answers[:] = [True, True]
    row.button.click()
    p.update_state()
    assert on(aux) == {key} and row.on and [x[1] for x in seen[-2:]] == ["I understand", "Continue"] and all(x[2] for x in seen)
    row.button.click()
    p.update_state()
    row.button.click()  # not asked again on the same visit
    assert on(aux) == {key} and len(seen) == 5
    p.hide()
    app.processEvents()
    app.processEvents()
    assert not on(aux) and not p._sure


def test_the_function_generator_is_as_it_was_left_and_nothing_is_on(imaging, tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.devices_page import TestPanel
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    p = TestPanel(imaging)
    row = p.rows["led:0"]
    row.shape.setCurrentIndex(row.shape.findData("pulses"))
    row.hz.setValue(20.0)
    row.width.setValue(5.0)
    row.shape.activated.emit(0)
    p._save_signals()
    assert saved(tmp_path)["test_signals"] == {"led:0": {"shape": "pulses", "hz": 20.0, "width_ms": 5.0}}
    again = TestPanel(imaging)
    assert again.rows["led:0"].wave() == {"shape": "pulses", "hz": 20.0, "width_ms": 5.0} and again.rows["led:1"].wave() is None and not on(imaging)


# ------------------------------------------------------------------ the table
def outputs_of(e):
    from pyris.gui.in_out import lines_of
    return {x.key: x for _, x in lines_of(e)[1]}


def change(e, key, **entered):
    x = outputs_of(e)[key]
    line_edits.save(e, [x], [{"name": x.name, "line": x.line, "device": catalogue.board_name(x.device), "what": x.what, **entered}])
    return outputs_of(e)[key]


def test_names_count_at_once_and_lines_after_a_restart(imaging, tmp_path):
    key = "leds.0.do_line"
    before = imaging.cfg["leds"][0]["do_line"]
    x = change(imaging, key, name="Blue", what="Left arm", line="port0/line27")
    assert (x.name, x.what, x.line) == ("Blue", "Left arm", "port0/line27")
    assert imaging.cfg["leds"][0]["do_line"] == before and imaging.cfg["_pending"]["leds"][0]["do_line"] == "port0/line27"
    assert saved(tmp_path)["line_notes"][key] == {"name": "Blue", "what": "Left arm"}
    taken = outputs_of(imaging)["leds.1.do_line"].line
    for line in (taken, "ao1", ""):  # of another output, not a digital line, needed
        with pytest.raises(ValueError):
            change(imaging, key, line=line)
    assert outputs_of(imaging)[key].line == "port0/line27"


def test_outputs_are_added_and_removed(imaging, tmp_path):
    board = line_edits.addable(imaging)[0][2]
    with pytest.raises(ValueError, match="same|both on"):
        line_edits.add(imaging, line_edits.NEW, "Puff", imaging.cfg["leds"][0]["do_line"], board, "")
    line_edits.add(imaging, line_edits.NEW, "Puff", "port0/line26", board, "Relay")
    x = next(x for x in outputs_of(imaging).values() if x.name == "Puff")
    assert (x.line, x.what, x.module) == ("port0/line26", "Relay", "Own outputs") and "Puff" not in [o["name"] for o in imaging.outputs()]
    after = load_config(str(tmp_path / "none.yaml"))  # the next start
    assert after["extra_outputs"][x.path[1]] == {"name": "Puff", "line": "port0/line26"}
    line_edits.remove(imaging, x)
    assert x.key not in outputs_of(imaging)
    with pytest.raises(ValueError, match="belongs to a device"):
        line_edits.remove(imaging, outputs_of(imaging)["leds.0.do_line"])


def test_an_output_that_pyris_knows_is_removed_and_added_again(imaging):
    key = "board.frame_marker_line"
    change(imaging, key, line="port0/line25")
    line_edits.remove(imaging, outputs_of(imaging)[key])
    assert key not in outputs_of(imaging) and key in [k for k, *_ in line_edits.addable(imaging)]
    line_edits.add(imaging, key, "Marker", "port0/line24", "", "")
    assert outputs_of(imaging)[key].line == "port0/line24" and outputs_of(imaging)[key].name == "Marker"


def test_a_stimulation_line_is_added_and_can_be_tried_at_once(aux):
    count = len(aux.outputs())
    line_edits.add(aux, line_edits.NEW, "Shaker", "port0/line30", "Dev2", "")
    made = next(x for x in outputs_of(aux).values() if x.name == "Shaker")
    assert len(aux.outputs()) == count + 1
    aux.set_output(made.key, True, sure=True)
    assert on(aux) == {made.key}
    line_edits.remove(aux, made)  # it is off before its line goes
    assert not on(aux) and len(aux.outputs()) == count
    with pytest.raises(ValueError):
        line_edits.add(aux, line_edits.NEW, "Shaker", next(o["line"] for o in aux.outputs()).partition("/")[2], "Dev2", "")
    assert len(aux.outputs()) == count and "Shaker" not in [m.name for m in aux.stim.modules.values()]


def test_the_table_is_edited_filtered_and_kept(imaging, tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.devices_page import TestPanel
    from pyris.gui.in_out import DEVICE, MODULE, NAME, OUTPUTS, InOut
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = TestPanel(imaging)
    w = InOut((imaging,), tests=panel)
    w.show()
    app.processEvents()
    o, f = w.outputs, w.filters[OUTPUTS]
    assert not o.apply_btn.isEnabled() and o.add_btn.isVisible()
    r = next(r for r, (_, x) in enumerate(o.lines) if x.key == "leds.0.do_line")
    o.table.item(r, NAME).setText("Blue")
    assert o.apply_btn.isEnabled() and not o.add_btn.isEnabled()
    o.apply_btn.click()
    assert panel.rows["led:0"].title.text() == "Blue" and "Applied" in o.msg.text()
    o.table.item(r, DEVICE).setText("Dev7")  # the lines of one device are on one board
    assert {o.table.item(k, DEVICE).text() for k, (_, x) in enumerate(o.lines) if x.kind == "board"} == {"Dev7"}
    o.cancel_btn.click()
    f.module.setCurrentIndex(f.module.findData("Light sources"))
    f.module.activated.emit(0)
    shown = {o.table.item(k, MODULE).text() for k in range(o.table.rowCount()) if not o.table.isRowHidden(k)}
    assert shown == {"Light sources"} and saved(tmp_path)["channels_shown"] == {"outputs": {"module": "Light sources"}}
    again = InOut((imaging,))
    again.show()
    app.processEvents()
    assert again.filters[OUTPUTS].module.currentData() == "Light sources"


def test_all_of_it_belongs_to_the_profile_of_the_user_on_this_setup(imaging, tmp_path):
    from pyris.engine import profiles
    path = str(tmp_path / "none.yaml")
    profiles.create("one", path)
    profiles.create("two", path)
    imaging.cfg["_profile"] = "one"
    change(imaging, "leds.0.do_line", name="Blue", line="port0/line27")
    line_edits.add(imaging, line_edits.NEW, "Puff", "port0/line26", "", "")
    mine, others = (copy.deepcopy(profiles.load(n, path)) for n in ("one", "two"))
    assert mine["leds"][0]["do_line"] == "port0/line27" and mine["line_notes"]["leds.0.do_line"]["name"] == "Blue"
    assert "Puff" in [o["name"] for o in mine["extra_outputs"].values() if o]
    assert others["leds"][0]["do_line"] != "port0/line27" and not others.get("line_notes") and not others.get("extra_outputs")
