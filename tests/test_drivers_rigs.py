"""Drivers, device definitions (devices/) and setups (rigs/)."""

import copy
import sys
import threading
import time
from dataclasses import replace

import pytest
import yaml

from pyris import drivers, rigs
from pyris.engine import profiles
from pyris.engine.auxrec.device import AnalogIn
from pyris.engine.behaviour.device import BehaviourCamera, PulseIn, TriggerIn
from pyris.engine.camera import Camera
from pyris.engine.config import DEFAULTS, complete, defaults, installed_cameras, load_config, shipped
from pyris.engine.engine import Engine
from pyris.engine.ephys.device import ElectrodeBoard, LineBoard, PatchBoard
from pyris.engine.laser import shortest_pulse_us, shutter_ms
from pyris.engine.photometry.device import Modulation
from pyris.engine.vrcontrol.device import Ball, Outputs
from pyris.engine.laser import Laser
from pyris.engine.manipulator import ManipulatorDevice
from pyris.engine.twophoton import devices as twophoton
from pyris.engine.waveforms import OutputLines


def cfg_with(**hardware):
    cfg = complete(copy.deepcopy(DEFAULTS))
    cfg["hardware"].update(hardware)
    return cfg


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """Three lasers of the lab, of which `lab.there` is plugged in."""
    class Fake(Laser):
        driver, title = "fake", "Fake laser"
        there, closed = "", []

        def open(self):
            self.check_identity(Fake.there)
            self.label, self.connected = Fake.there, True

        def close(self):
            Fake.closed.append(self.match)

    names, load = drivers.drivers, drivers.load
    monkeypatch.setattr(drivers, "drivers", lambda kind: names(kind) + (("fake",) if kind == "laser" else ()))
    monkeypatch.setattr(drivers, "load", lambda kind, name: Fake if name == "fake" else load(kind, name))
    monkeypatch.setattr(drivers, "DEVICE_FOLDER", tmp_path)
    for name, power, extra in (("blue", 100, {}), ("red", 30, {}), ("hand", 10, {"automatic": False})):
        (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(
            {"name": f"{name} laser", "kind": "laser", "driver": "fake", "match": name, **extra,
             "settings": {"laser": {"name": name, "max_power_mw": power}}}), encoding="utf-8")
    return Fake


def test_every_driver_and_device_file_can_be_used():
    for kind, base in (("camera", Camera), ("laser", Laser), ("scanner", twophoton.Scanner), ("digitizer", twophoton.Digitizer),
                       ("detector", twophoton.Detector), ("imaging_laser", twophoton.ImagingLaser),
                       ("power", twophoton.Power), ("stage", twophoton.Stage), ("analog_in", AnalogIn), ("ball", Ball),
                       ("analog_out", Outputs), ("modulation", Modulation), ("patch", PatchBoard), ("electrodes", ElectrodeBoard),
                       ("lines", LineBoard), ("manipulator", ManipulatorDevice),
                       ("behaviour_camera", BehaviourCamera), ("trigger_in", TriggerIn), ("pulse_in", PulseIn)):
        assert all(issubclass(drivers.load(kind, n), base) for n in drivers.drivers(kind))
    for kind in drivers.KINDS:
        assert drivers.load(kind, "simulated").simulated
    known = drivers.devices()
    assert known
    for d in known.values():
        if d.kind in drivers.ENTRY_KINDS:
            continue  # an entry of a list: test_catalogue.py
        # its settings go into sections that exist; the opto lasers are on both kinds of setups
        engines = [e for e in ("widefield", "twophoton", "auxrec", "vrcontrol", "vr", "photometry", "ephys", "electrodes", "behaviour", "miniscope")
                   if (not d.engines or e in d.engines) and all(k == "camera" or k in defaults(e) for k in d.settings)
                   and d.kind in defaults(e)["hardware"]]
        assert engines, d.id
        have = {}
        for e in engines:
            cfg = complete(copy.deepcopy(defaults(e)))
            drivers.apply(cfg, d.id)
            for section in d.settings:
                have.setdefault(section, set()).update(
                    defaults(e)["cameras"][0] if section == "camera" else defaults(e)[section])
        for section, values in d.settings.items():
            assert not set(values) - have[section], d.id


@pytest.mark.usefixtures("first_checks_done")
def test_swapped_device_is_found_with_its_own_settings(lab):
    cfg = cfg_with(laser="auto")
    for there, limit in (("blue", 50.0), ("red", 30.0)):  # never above the setup's own limit of 50 mW
        lab.there = there
        dev, _, device = drivers.connect(cfg, "laser")
        assert (device, dev.max_mw) == (there, limit)
        with pytest.raises(ValueError):
            dev.set_power(limit + 1)
    assert "blue" in lab.closed  # tried and closed before the red one was opened
    assert cfg["laser"]["name"] == "OBIS 594"  # connect itself changes nothing


def test_nothing_found_is_an_error_and_never_a_simulated_device(lab):
    lab.there = "hand"  # is there, but cannot be recognised by itself
    with pytest.raises(RuntimeError, match="no laser found.*blue laser.*red laser"):
        drivers.connect(cfg_with(laser="auto"), "laser")
    assert drivers.connect(cfg_with(laser="hand"), "laser")[2] == "hand"
    with pytest.raises(RuntimeError, match="found 'hand', not red"):
        drivers.connect(cfg_with(laser="red"), "laser")
    with pytest.raises(ValueError, match="no device or driver"):
        drivers.connect(cfg_with(laser="typo"), "laser")
    cfg = cfg_with(laser="red")
    cfg["_simulate"] = True
    dev, _, device = drivers.connect(cfg, "laser")
    assert dev.simulated and device == "red" and dev.max_mw == 30


def test_device_settings_win_but_are_not_kept_in_profiles(lab, tmp_path):
    cfg = cfg_with(laser="red")
    drivers.apply(cfg, "red")
    assert cfg["laser"]["name"] == "red" and cfg["_devices"] == {"laser": "red"}
    assert drivers.fixed_settings(cfg) == {("laser", "name"): "red laser"}
    assert "name" not in profiles.snapshot(cfg)["laser"]


def test_engine_with_a_missing_laser_still_starts(lab, tmp_path):
    cfg = cfg_with(laser="auto")
    cfg.update(save_folder=str(tmp_path), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"))
    e = Engine(cfg)
    try:
        e.wait_ready()
        assert e.state == "idle" and not e.laser.connected and "no laser found" in e.laser.message
        with pytest.raises(RuntimeError, match="not connected"):
            e.laser.set_power(1)
        lab.there = "red"  # plugged in now
        e.connect_devices()
        assert e.laser.connected and e.cfg["laser"]["max_power_mw"] == 30
    finally:
        e.shutdown()


@pytest.mark.parametrize("name", sorted(rigs.rigs()))
def test_every_setup(name):
    rig = rigs.rigs()[name]
    assert rig.title and shipped(rig.path.parent / "TODO.md").exists()
    cfg = load_config(rig.path)
    if rig.engine not in ("twophoton", "auxrec", "vrcontrol", "vr", "photometry", "ephys", "electrodes", "behaviour"):
        assert cfg["optics_file"] == f"rigs/{name}/optics.yaml"
        assert cfg["calibration"]["file"] == f"rigs/{name}/galvo_calibration.yaml"
    if not rig.available:
        assert not rig.ready and "not written yet" in rigs.why_not(rig)
        return
    if rig.engine == "widefield":
        OutputLines.from_config(cfg)
    for kind in drivers.kinds(cfg):
        drivers._candidates(cfg, kind)  # a device that does not exist is an error


@pytest.mark.parametrize("name", [r.id for r in rigs.rigs().values() if r.engine == "widefield"])
def test_every_setup_records_with_simulated_devices(name, tmp_path):
    rig = rigs.rigs()[name]
    cfg = load_config(rig.path)
    cfg.update(_simulate=True, save_folder=str(tmp_path), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0,
               optics_file=str(tmp_path / "optics.yaml"))
    cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    roi = [896, 960, 256, 128] if cfg["sensor"]["height"] > 1100 else [200, 160, 256, 128]  # on the sensor of a small camera as well
    cfg["acquisition"].update(roi=roi, exposure_ms=5.0)
    cfg["simulation"]["prerendered"] = True
    cfg["storage"]["save_details"] = True
    e = Engine(cfg)
    try:
        e.wait_ready()
        assert e.state == "idle" and all(e.cam_info[i] for i in installed_cameras(cfg)) and e.board_ok
        e.start_recording(duration_s=0.5)
        t = time.time()
        while e.state != "idle" and time.time() - t < 30:
            e.poll()
            time.sleep(0.02)
        assert e.recordings[-1]["status"] == "Saved", e.messages
        meta = yaml.safe_load(next(tmp_path.glob("*_acq.json")).read_text(encoding="utf-8"))
        assert meta["rig"] == name and "camera" in meta["simulated"]
    finally:
        e.shutdown()


def test_start_dialog_offers_setups_and_refuses_what_is_not_there(tmp_path, private_settings, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.profile_dialog import ProfileDialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    (private_settings / "pyris" / "rigs" / "rig1-wf-2c").mkdir(parents=True)
    (private_settings / "pyris" / "rigs" / "rig1-wf-2c" / "rig.yaml").write_text("", encoding="utf-8")
    known = rigs.rigs()
    known["rig1-wf-2c"] = replace(known["rig1-wf-2c"], ready=True)  # whatever its file says at present
    d = ProfileDialog(known["rig1-wf-2c"].path, rigs=known.values(), simulate=False)
    assert d.open_btn.isEnabled() and not d.simulate and d.cfg_path == known["rig1-wf-2c"].path
    d.choose("rig2-wf-1c")
    assert d.simulate and not d.sim_box.isEnabled() and d.open_btn.isEnabled()  # wiring not entered
    d.choose("rig2-2p")
    assert d.simulate and not d.sim_box.isEnabled() and d.open_btn.isEnabled()
    d.choose("rig8-fiber")
    assert d.simulate and not d.sim_box.isEnabled() and d.open_btn.isEnabled()
    monkeypatch.setitem(rigs.ENGINES, "fiber", None)  # a setup whose window is not written yet
    d.choose("rig2-2p")
    d.choose("rig8-fiber")
    assert not d.open_btn.isEnabled() and "photometry engine" in d.info._label.text()
    d.deleteLater()
    app.processEvents()


def test_setup_of_this_computer(tmp_path):
    def make(name, **rig):
        (tmp_path / name).mkdir()
        (tmp_path / name / "rig.yaml").write_text(yaml.safe_dump({"rig": rig}), encoding="utf-8")
    make("a", computers=["PC-1"], ready=True)
    make("b", computers=["pc-2"], ready=False)
    make("c", engine="fiber")
    known = rigs.rigs(tmp_path)

    def ids(computer):
        offered, rig, simulate = rigs.preselect(known, tmp_path, computer)
        return [r.id for r in offered], rig, simulate
    assert ids("pc-1") == (["a"], "a", False)  # its own hardware, no question about the setup
    assert ids("PC-2") == (["b"], "b", True)  # no wiring yet: never touches outputs
    assert ids("office") == (["a", "b", "c"], "a", True)
    rigs.remember("a", False, tmp_path)
    assert ids("office") == (["a", "b", "c"], "a", False)
    rigs.remember("b", False, tmp_path)
    assert ids("office")[1:] == ("b", True)


def _ni_with(monkeypatch, found):
    """nidaqmx on a computer with these boards {name: model}."""
    import sys
    import types
    system = types.ModuleType("nidaqmx.system")

    def device(name):
        if name not in found:
            raise RuntimeError(f"no {name}")
        return types.SimpleNamespace(name=name, product_type=found[name],
                                     do_max_rate=0 if "6001" in found[name] else 1e6)
    system.Device = device
    system.System = types.SimpleNamespace(local=lambda: types.SimpleNamespace(devices=[device(n) for n in found]))
    ni = types.ModuleType("nidaqmx")
    ni.system = system
    monkeypatch.setitem(sys.modules, "nidaqmx", ni)
    monkeypatch.setitem(sys.modules, "nidaqmx.system", system)


def test_ni_board_under_another_name_is_taken_only_if_it_is_the_defined_model(monkeypatch):
    from pyris.drivers.board.ni import NiBoard

    def opened(match):
        b = NiBoard(cfg_with())  # board.device: Dev1
        b.match = match
        b._hw_open()  # opens only: no output is written
        return b.dev
    _ni_with(monkeypatch, {"Dev3": "PCIe-6343", "Dev2": "USB-6001"})
    assert opened("6343") == "Dev3"
    with pytest.raises(RuntimeError):
        opened("")  # model not defined: the outputs of another program are not touched
    _ni_with(monkeypatch, {"Dev1": "USB-6001"})
    with pytest.raises(RuntimeError, match="found 'USB-6001', not 6343"):
        opened("6343")
    with pytest.raises(RuntimeError, match="cannot play digital lines"):
        opened("")  # the right name, but its lines are set by software only
    cfg = cfg_with(opto=False)
    cfg["board"].update(frames_started_by="camera")
    b = NiBoard(cfg)  # enough for one LED that stays on
    b._hw_open()
    assert not b.clocked and "one LED" in b.label
    _ni_with(monkeypatch, {"Dev2": "PCIe-6343", "Dev3": "PCIe-6343"})
    with pytest.raises(RuntimeError):
        opened("6343")  # two: not guessed


def test_obis_port_is_found_and_a_wrong_laser_gets_no_settings(monkeypatch):
    import types

    import serial
    from serial.tools import list_ports

    from pyris.drivers.laser.obis import ObisLaser
    sent = []

    class Port:
        def __init__(self, name, *a, **k):
            sent.append(name)
            self.answer = b"Coherent, Inc - OBIS 473nm LX 100mW\r\n"

        def reset_input_buffer(self): ...

        def write(self, data):
            sent.append(data.decode().strip())

        def readline(self):
            a, self.answer = self.answer, b""
            return a

        def close(self):
            sent.append("closed")

    def port(name, text):
        return types.SimpleNamespace(device=name, description=text, manufacturer=None, product=None)
    monkeypatch.setattr(serial, "Serial", Port)
    monkeypatch.setattr(list_ports, "comports", lambda: [port("COM1", "Treadmill"), port("COM7", "Coherent OBIS")])
    laser = ObisLaser(cfg_with())
    laser.match = "594"
    with pytest.raises(RuntimeError, match="not 594"):
        laser.open()
    assert sent == ["COM7", "*IDN?", "closed"]  # only asked for its name
    monkeypatch.setattr(list_ports, "comports", lambda: [port("COM1", "Treadmill")])
    with pytest.raises(RuntimeError, match="no COM port"):
        ObisLaser(cfg_with()).open()


class Talks:
    """A serial port of a laser that answers what `reply(text)` gives."""

    def __init__(self, reply):
        self.reply, self.sent, self.answer, self.open = reply, [], b"", True

    def __call__(self, *a, **k):
        return self

    def reset_input_buffer(self): ...

    def write(self, data):
        self.sent.append(data.decode().strip())
        self.answer = self.reply(self.sent[-1]).encode("ascii")

    def readline(self):
        return self.answer

    def close(self):
        self.open = False


@pytest.mark.usefixtures("first_checks_done")
def test_cobolt_laser(monkeypatch):
    import serial
    state = {"l": "1", "p": "0.0"}

    def reply(text):
        if text.startswith("p "):
            state["p"] = text[2:]
        if text in ("l0", "@cob1"):
            state["l"] = str(int(text == "@cob1"))
        return {"glm?": "0561-04-01-0100-100", "sn?": "12345", "l?": state["l"], "p?": state["p"]}.get(text, "OK") + "\r\n"
    port = Talks(reply)
    monkeypatch.setattr(serial, "Serial", port)
    cfg = cfg_with(laser="cobolt-561")
    with pytest.raises(RuntimeError, match="COM port of the Cobolt"):
        drivers.connect(cfg, "laser")
    cfg["laser"]["com_port"] = "COM3"
    laser = drivers.connect(cfg, "laser")[0]
    with pytest.raises(ValueError, match="Cobolt 561 is switched by a shutter"):  # not measured yet
        shutter_ms(laser.cfg)
    assert shortest_pulse_us({**laser.cfg, "shutter_open_ms": 15, "shutter_close_ms": 9}) == 15000
    assert laser.connected and "0561" in laser.label and state["l"] == "0"  # dark after the start
    laser.set_power(20)
    assert state["p"] == "0.02000" and laser.power_mw == 20
    with pytest.raises(ValueError):
        laser.set_power(1000)
    laser.set_emission(True)
    assert state["l"] == "1"
    laser.close()
    assert state["l"] == "0" and not port.open
    port.reply = lambda text: "Syntax error: illegal command"
    with pytest.raises(RuntimeError, match="not a Cobolt"):
        drivers.connect(cfg, "laser")


def test_chameleon_laser(monkeypatch):
    import serial
    state = {"nm": "920", "shutter": "0", "tuning": "0", "locked": "1"}

    def reply(text):
        if text.startswith("WAVELENGTH="):
            state.update(nm=text[11:], tuning="1")
        if text.startswith("SHUTTER="):
            state["shutter"] = text[8:]
        answer = {"?VW": state["nm"], "?S": state["shutter"], "?TS": state["tuning"], "?MDLK": state["locked"], "?UF": "2100"}.get(text, "")
        return f"CHAMELEON> {text} {answer}\r\n"  # with echo and prompt, in case it does not switch them off
    port = Talks(reply)
    monkeypatch.setattr(serial, "Serial", port)
    cfg = copy.deepcopy(defaults("twophoton"))
    cfg["hardware"]["imaging_laser"], cfg["imaging_laser"]["com_port"] = "chameleon", "COM4"
    laser = drivers.connect(cfg, "imaging_laser")[0]
    assert laser.status() == {"wavelength_nm": 920, "shutter": False, "ready": True, "output_w": 2.1, "text": "Ready"}
    laser.set_shutter(True)
    laser.set_wavelength(1000)
    assert laser.status()["text"] == "Tuning" and laser.status()["shutter"]
    state["tuning"] = "0"
    for locked, words in (("0", "Off"), ("2", "Not mode-locked"), ("1", "Ready")):
        state["locked"] = locked
        assert (laser.status()["text"], laser.status()["ready"]) == (words, locked == "1")
    with pytest.raises(ValueError):
        laser.set_wavelength(1200)
    laser.close()
    assert state["shutter"] == "0" and not port.open
    state["nm"] = "5"
    with pytest.raises(RuntimeError, match="not a Chameleon"):
        drivers.connect(cfg, "imaging_laser")


def test_a_device_opens_while_the_settings_change():
    """The devices are opened in threads of their own, while the engine still enters settings: the stage of a setup was missing now and then."""
    cfg = copy.deepcopy(defaults("twophoton"))
    cfg["hardware"]["stage"] = "simulated"
    over = threading.Event()

    def enter():
        k = 0
        while not over.is_set():
            k += 1
            for d in (cfg, cfg["stage"]):
                d[f"_new {k % 50}"] = k
                d.pop(f"_new {(k + 25) % 50}", None)

    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    thread = threading.Thread(target=enter)
    thread.start()
    try:
        for _ in range(100):
            drivers.connect(cfg, "stage", world=None)[0].close()
    finally:
        over.set()
        thread.join()
        sys.setswitchinterval(before)
