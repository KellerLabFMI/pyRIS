"""rigs/rig4-2p/no-stage.yaml: with it pyRIS moves neither stage nor wave plate nor piezo, whatever is pressed. The drivers of stage, wave plate
and lasers are the real ones; every serial port that is opened is noted. Scanner, card and PMTs are simulated in the first test."""

import json
import sys
import time
import types

import pytest

from pyris import drivers, rigs
from pyris.drivers.scanner.ni_resonant import NiResonant
from pyris.engine.config import load_config
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.scan import make_plan

FILE = rigs.RIG_FOLDER / "rig4-2p" / "no-stage.yaml"


@pytest.fixture
def ports(monkeypatch):
    opened, serial = [], types.ModuleType("serial")

    def port(*args, **more):
        opened.append(args)
        raise RuntimeError("a port was opened")
    serial.Serial = port
    monkeypatch.setitem(sys.modules, "serial", serial)
    return opened


def test_no_port_is_opened_from_start_to_close(ports, tmp_path):
    cfg = load_config(FILE)
    assert cfg["hardware"]["stage"] == "mcm5000" and cfg["hardware"]["power"] == "waveplate-by-steps" and not cfg["hardware"]["opto"]
    cfg["hardware"].update(scanner="simulated", digitizer="simulated", detector="simulated")
    cfg["digitizer"]["dark_ms"] = 100  # as the card of this setup
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0)
    cfg["storage"]["save_details"] = True  # the _acq.json is looked into below
    e = TwoPhotonEngine(cfg)

    def until(state):
        end = time.time() + 20
        while e.state != state:
            assert time.time() < end, e.log
            e.poll()
            time.sleep(0.01)
    try:
        until("idle")
        assert not any(e.device_state(k)["connected"] for k in ("stage", "power", "imaging_laser"))
        e.connect_devices()  # the button of the Devices page
        until("idle")
        e.start_live()
        until("live")
        for press in (lambda: e.step_stage("z_fine", 10), lambda: e.step_stage("z_coarse", 10), lambda: e.step_stage("rotation", 1),
                      lambda: e.go({"x": 5.0}), lambda: e.go_to({"x": 5.0, "z_fine": 3.0}), lambda: e.set_origin(), lambda: e.go_to_z(1.0),
                      lambda: e.set_power(5), lambda: e.set_power(0), lambda: e.set_wavelength(920), lambda: e.stop_stage()):
            try:
                press()
            except (RuntimeError, ValueError):
                pass
        e.stop()
        until("idle")
        e.start_recording(settings={**e.cfg, "acquisition": {**e.cfg["acquisition"], "duration_s": 0.5}})
        e.wait_idle(30)
        saved = json.loads(next((tmp_path / "data").rglob("*_acq.json")).read_text(encoding="utf-8"))
        ini = next((tmp_path / "data").rglob("*.ini")).read_text(encoding="utf-8")
        assert 'laser_power_percent="not known"' in ini and 'wavelength_nm="not known"' in ini
        assert saved["result"]["channels"]["ch525"]["written"] == 30 and not saved["result"]["problems"]
        assert saved["fpga"] == {"bitfile": "simulated", "signature": ""}
        e.cfg["hardware"]["digitizer"] = "ni5772-7975r"
        drivers.apply(e.cfg, "ni5772-7975r")
        e.cfg["digitizer"]["bitfile"] = r"C:\path\to\Iris_v0.lvbitx"
        real = e._fpga(e.cfg)
        assert real["bitfile"] == "Iris_v0.lvbitx" and real["signature"].startswith("B4053CBF")
    finally:
        e.shutdown()
    assert ports == []


def test_nothing_is_written_to_the_piezo(monkeypatch):
    cfg = load_config(FILE)
    drivers.apply(cfg, "ni5772-7975r")
    written = []
    monkeypatch.setattr(NiResonant, "_volts", lambda self, names, values: written.extend(names))
    monkeypatch.setattr(NiResonant, "set_shutter", lambda self, on: None)
    used = []

    class Task:
        ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda name, **k: used.append(name))
        timing = types.SimpleNamespace(cfg_samp_clk_timing=lambda *a, **k: None)
        out_stream = types.SimpleNamespace()
        write = start = close = lambda self, *a, **k: None
    ni, constants = types.ModuleType("nidaqmx"), types.ModuleType("nidaqmx.constants")
    ni.Task = Task
    constants.AcquisitionType = constants.RegenerationMode = types.SimpleNamespace(CONTINUOUS=1, ALLOW_REGENERATION=1)
    monkeypatch.setitem(sys.modules, "nidaqmx", ni)
    monkeypatch.setitem(sys.modules, "nidaqmx.constants", constants)
    s = NiResonant(cfg)
    s.connected = True
    s.start(make_plan(cfg))
    s.close()
    assert set(written) == {"galvo_y", "resonant_amplitude"} and used == ["Dev2/ao0", "Dev2/ao2"]
    for change in ({"layers": 4}, {"piezo_offset_v": 1.0}):
        cfg["acquisition"].update(layers=1, piezo_offset_v=0.0)
        cfg["acquisition"].update(change)
        with pytest.raises(RuntimeError, match="scanner.piezo"):
            s.start(make_plan(cfg))
