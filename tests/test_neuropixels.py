"""Neuropixels probes: the maps, and the drivers for the three systems with imitations of imec's library and of the maker's package for the XDAQ."""

import copy
import ctypes
import subprocess
import sys
import time
import types

import numpy as np
import pytest
from test_electrodes import until

from pyris.drivers import neuropix as imec
from pyris.drivers import neuropixels as np_
from pyris.drivers.electrodes import neuropixels_onebox, neuropixels_pxi, neuropixels_xdaq
from pyris.engine import newrig
from pyris.engine.ephys.device import usual_channels
from pyris.engine.ephys import oefile
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, check, electrodes, input_of

SERIAL = "19011119461"
ONE, TWO, FOUR, OPTO = (np_.PROBES[p] for p in ("NP1000", "NP2003", "NP2013", "NP1300"))


def settings(**probe) -> dict:
    cfg = copy.deepcopy(ELECTRODES)
    cfg["channels"] = [{"name": f"CH{k}", "input": f"P1-{k}", "units": "uV"} for k in (1, 3, 384)]
    cfg["neuropixels"].update({"without_calibration": True, **probe})
    return cfg


# ------------------------------------------------------------------ the probes
def test_every_electrode_has_a_channel_and_no_two_of_a_bank_share_one():
    for p in (ONE, TWO, FOUR, OPTO):
        for shank in range(p.shanks):
            for bank in range(-(-p.electrodes // 384)):
                sites = [p.site(shank, e) for e in range(bank * 384, min(p.electrodes, (bank + 1) * 384))]
                assert {b for _, b in sites} == {bank}
                channels = [c for c, _ in sites]
                assert len(set(channels)) == len(channels) and set(channels) <= set(range(384))


def test_the_maps_are_those_of_imec():
    """Known pairs: from the tables of SpikeGLX (IMROTbl_T21base.cpp, IMROTbl_T24base.cpp)."""
    assert [ONE.site(0, e) for e in (0, 383, 384, 959)] == [(0, 0), (383, 0), (0, 1), (191, 2)]
    assert [FOUR.site(s, 0)[0] // 48 for s in range(4)] == [0, 1, 4, 5]
    assert [FOUR.site(s, 48)[0] // 48 for s in range(4)] == [2, 3, 6, 7]
    assert [FOUR.site(s, 192)[0] // 48 for s in range(4)] == [5, 4, 1, 0]
    assert [TWO.site(0, e) for e in (0, 1, 2, 31, 32)] == [(0, 0), (1, 0), (2, 0), (31, 0), (32, 0)]
    assert [TWO.site(0, 384 + e)[0] for e in (0, 1, 2, 3)] == [0, 9, 14, 23]
    assert ONE.is_reference(191) and ONE.is_reference(575) and not FOUR.is_reference(191)


def test_electrodes_are_chosen_with_words():
    assert np_.choose("", ONE) == {k: (0, k) for k in range(384)}
    chosen = np_.choose("1:0-95, 2:0-95, 3:0-95, 4: 0-95", FOUR)
    assert len(chosen) == 384 and {s for s, _ in chosen.values()} == {0, 1, 2, 3}
    for words, probe, why in (("0-384", ONE, "same channel"), ("2:0-95", ONE, "no shank 2"), ("0-960", ONE, "not within"), ("5-2", ONE, "not within"),
                              ("all", ONE, "no range"), ("0:3", FOUR, "no shank 0")):
        with pytest.raises(ValueError, match=why):
            np_.choose(words, probe)


# ------------------------------------------------------------------ imec's library
class Library:
    """In place of the class Neuropix: what is called, in its order, and probes at (slot, port, dock)."""

    here = [(imec.PXI, 7)]
    parts = {(3, 1, 1): "NP1000"}
    broken_shanks = None
    fails: dict = {}  # name of a function: how often

    def __init__(self, path=None):
        self.calls, self.fails, self.n, self.opened = [], dict(self.fails), 0, set()
        self.lose, self.first = {}, 2 ** 30 - 100  # number of a sample: how many are missing from there on; the time begins at 0 again soon

    def call(self, name, *args):
        self.calls.append((name, *args))
        if self.fails.get(name, 0) > 0:
            self.fails[name] -= 1
            raise RuntimeError(f"{name}: it went wrong (8)")
        if name == "openBS":
            self.opened.add(args[0])
        if name == "closeBS":
            self.opened.remove(args[0])

    def named(self, name):
        return [args for n, *args in self.calls if n == name]

    def devices(self):
        return self.here

    def slot(self, platform, number):
        return {7: 3, 8: 5}.get(number)

    def headstage(self, slot, port):
        return any(w[:2] == (slot, port) for w in self.parts)

    def docks(self, slot, port):
        return 2

    def flex(self, *where):
        return where in self.parts

    def probe(self, *where):
        return self.parts[where], SERIAL

    def broken(self, *where):
        return self.broken_shanks

    def attenuation(self, *where):
        return 0.25

    def _times(self, n):
        at = []
        while len(at) < n:
            self.n += self.lose.pop(self.n, 0)
            at.append(self.n)
            self.n += 1
        at = np.array(at)
        return at, (self.first + np.rint(at * 100 / 30)).astype(np.int64) % 2 ** 30

    def packets(self, *where, most):
        out = np.zeros(most, imec.PACKET)
        at, times = self._times(12 * most)
        out["time"], out["status"] = times.reshape(-1, 12), ((at >= 600) << imec.SYNC_BIT | 1).reshape(-1, 12)
        out["ap"] = (at[:, None] % 500 + 1000 * (np.arange(384) % 7)).reshape(-1, 12, 384)
        out["lfp"] = -(at[::12] // 12 % 500)[:, None] - np.arange(384)
        return out

    def samples(self, *where, most):
        at, times = self._times(most)
        info = np.zeros(most, imec.INFO)
        info["time"], info["status"] = times, (at >= 600) << imec.SYNC_BIT
        return info, (at[:, None] % 500 + 1000 * (np.arange(384) % 7)).astype(np.int16)


def imitated(monkeypatch, cfg, cls=neuropixels_pxi.NeuropixelsPxi, **has):
    lib = type("Library", (Library,), has)()
    board = cls(cfg)
    monkeypatch.setattr(board, "_library", lambda: lib)
    monkeypatch.setattr(neuropixels_pxi.time, "sleep", lambda s: None)
    return board, lib


def read(board, n):
    parts = [board.read()]
    while sum(map(len, parts)) < n:
        parts.append(board.read())
    return np.concatenate(parts)


def test_a_probe_1_0_from_opening_to_closing(monkeypatch):
    cfg = settings(ap_gain=1000, lfp_gain=125, electrodes="384-767")
    cfg["channels"].append({"name": "LFP3", "input": "P1-3lfp", "units": "uV"})
    check(cfg)
    board, lib = imitated(monkeypatch, cfg, fails={"init": 2})
    assert "1.0" in board.open() and SERIAL in board.label
    where = (3, 1, 1)
    assert len(lib.named("init")) == 3  # the first two failed
    chosen = lib.named("selectElectrode")
    assert len(chosen) == 383 and [*where, 191, 0, 1] not in chosen and all(c[-1] == 1 for c in chosen)
    assert lib.named("setGain")[5] == [*where, 5, 4, 1] and len(lib.named("setGain")) == 384
    assert lib.named("setAPCornerFrequency")[0] == [*where, 0, False]
    assert lib.named("setReference")[9] == [*where, 9, 0, imec.EXTERNAL, 0]
    names = [n for n, *_ in lib.calls]
    assert names.index("selectElectrode") < len(names) - 1 - names[::-1].index("writeProbeConfiguration") < names.index("arm")
    assert [3, imec.STATUS, imec.SMA, True] in lib.named("switchmatrix_set") and [3, imec.ACQUISITION, imec.SOFTWARE, True] in lib.named("switchmatrix_set")
    assert board.per_bit(cfg["channels"][0]) == pytest.approx(1e6 * 1.2 / 1024 / 1000)
    assert board.per_bit(cfg["channels"][3]) == pytest.approx(1e6 * 1.2 / 1024 / 125)
    assert board.place(cfg["channels"][0]) == {"shank": 1, "electrode": 384, "x_um": 27.0, "y_um": 3840.0}
    assert "without calibration" in " ".join(board.about()["headstages"])
    lib.calls.clear()
    lib.lose = {300: 24}
    board.start()
    assert [n for n, *_ in lib.calls] == ["arm", "setSWTrigger"]
    x = read(board, 1200)
    at = np.arange(len(x))
    held = np.where((at >= 300) & (at < 324), 299, at)
    assert board.lost == 24
    assert (x[:, 0] == held % 500).all() and (x[:, 1] == held % 500 + 2000).all() and (x[:, 2] == held % 500 + 1000 * (383 % 7)).all()
    assert (x[:, 3] == -(held // 12 % 500) - 2).all()
    assert (x[:, 4] == (held >= 600)).all()
    board.stop()
    board.close()
    assert [n for n, *_ in lib.calls][-3:] == ["arm", "closeProbe", "closeBS"] and not lib.opened


def test_a_probe_2_0_with_four_shanks(monkeypatch):
    cfg = settings(electrodes="1:0-95, 2:0-95, 3:0-95, 4:0-95", reference="tip 3")
    board, lib = imitated(monkeypatch, cfg, parts={(3, 2, 2): "NP2013"}, broken_shanks=[2])
    board.open()
    where = [3, 2, 2]
    assert not lib.named("setGain") and not lib.named("setOPMODE") and len(lib.named("selectElectrode")) == 384
    references = lib.named("setReference")
    assert references[:4] == [[*where, 0, k, imec.NOTHING, 0] for k in range(4)]
    assert references[4:] == [[*where, c, 2, imec.TIP, 0] for c in range(384)]
    assert board.per_bit(cfg["channels"][0]) == pytest.approx(3.027, abs=0.001)
    assert "shank 2" in " ".join(board.about()["headstages"])
    board.start()
    x = read(board, 1000)
    assert board.lost == 0 and (x[:, 0] == np.arange(len(x)) % 500).all() and (x[:, -1] == (np.arange(len(x)) >= 600)).all()
    board.close()
    board.close()  # again: nothing happens

    cfg["neuropixels"]["reference"] = "external"
    board, lib = imitated(monkeypatch, cfg, parts={(3, 2, 2): "NP2013"})
    board.open()
    assert {(c, s) for *_, c, s, r, _ in lib.named("setReference")[4:]} == {(c, s) for c, (s, _) in board.chosen.items()}


def test_opto_leads_the_light_only_where_it_is_wanted(monkeypatch):
    board, lib = imitated(monkeypatch, settings(blue_site=14), parts={(3, 1, 1): "NP1300"})
    board.open()
    assert lib.named("setEmissionSite") == [[3, 1, 1, 0, 13]] and lib.named("disableEmissionPath") == [[3, 1, 1, 1]]
    lib.calls.clear()
    lib.fails = {"disableEmissionPath": 1}
    with pytest.raises(RuntimeError, match="disableEmissionPath"):
        board.close()
    assert [n for n, *_ in lib.calls] == ["disableEmissionPath", "disableEmissionPath", "closeProbe", "closeBS"]  # all of them all the same
    board, _ = imitated(monkeypatch, settings(red_site=1))
    with pytest.raises(RuntimeError, match="gives no light"):
        board.open()


def test_which_probe_it_is_when_there_are_several(monkeypatch):
    both = {"here": [(imec.PXI, 7), (imec.USB, 900), (imec.PXI, 8)], "parts": {(3, 1, 1): "NP1000", (5, 2, 2): "NP2003"}}
    board, lib = imitated(monkeypatch, settings(), **both)
    with pytest.raises(RuntimeError, match="(?s)2 probes.*basestation 3, port 1, dock 1: NP1000.*basestation 5, port 2, dock 2: NP2003"):
        board.open()
    board.close()
    assert not lib.opened
    board, lib = imitated(monkeypatch, settings(port=2), **both)
    board.open()
    assert board.where == (5, 2, 2) and lib.opened == {5}
    board, lib = imitated(monkeypatch, settings(basestation="3"), **both)
    board.open()
    assert board.where == (3, 1, 1) and lib.named("openBS") == [[3]]
    board, _ = imitated(monkeypatch, settings(basestation=4), **both)
    with pytest.raises(RuntimeError, match="No probe was found at the place"):
        board.open()
    board, _ = imitated(monkeypatch, settings(), fails={"openBS": 1})
    with pytest.raises(RuntimeError, match="No probe.*went wrong"):
        board.open()


def test_a_onebox(monkeypatch):
    board, lib = imitated(monkeypatch, settings(), neuropixels_onebox.NeuropixelsOneBox, here=[(imec.PXI, 7), (imec.USB, 900)],
                          parts={(16, 2, 1): "NP2003"})
    board.open()
    assert lib.calls[:2] == [("mapBS", 900, 16), ("openBS", 16)]
    board.start()
    x = read(board, 700)
    assert (x[:, -1] == (np.arange(len(x)) >= 600)).all()
    board.close()
    assert [n for n, *_ in lib.calls][-3:] == ["closeProbe", "closeBS", "unmapBS"]


@pytest.mark.parametrize("change, part, why", [
    ({}, "NP2020", "not known"), ({"electrodes": "0-100"}, "NP1000", "no electrode is chosen for P1-384"), ({"reference": "tip 2"}, "NP1000", "no reference"),
    ({"reference": "ground"}, "NP2010", "no reference"), ({"ap_gain": 60}, "NP1000", "gain 60"), ({"without_calibration": False}, "NP1000", "ADCCalibration"),
])
def test_what_does_not_fit_is_refused(monkeypatch, change, part, why):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("PROGRAMDATA", raising=False)
    board, lib = imitated(monkeypatch, settings(**change), parts={(3, 1, 1): part})
    with pytest.raises(RuntimeError, match=why):
        board.open()
    board.close()
    assert not lib.opened


@pytest.mark.parametrize("name", ["A1-3", "P1-385", "P1-3dc", "ADC1"])
def test_other_inputs_are_refused(monkeypatch, name):
    cfg = settings()
    cfg["channels"][0]["input"] = name
    board, _ = imitated(monkeypatch, cfg)
    with pytest.raises(RuntimeError, match="Channel CH1"):
        board.open()


def test_the_calibration_of_the_probe_is_loaded(monkeypatch, tmp_path):
    folder = tmp_path / "Open Ephys" / "CalibrationInfo" / SERIAL
    folder.mkdir(parents=True)
    for name in ("ADCCalibration", "gainCalValues"):
        (folder / f"{SERIAL}_{name}.csv").write_text("")
    for place in ("", str(folder), str(folder.parent)):
        monkeypatch.setenv("PROGRAMDATA", str(tmp_path) if not place else "")
        board, lib = imitated(monkeypatch, settings(without_calibration=False, calibration=place))
        board.open()
        assert lib.named("setADCCalibration") == [[3, 1, folder / f"{SERIAL}_ADCCalibration.csv"]]
        assert lib.named("setGainCalibration") == [[3, 1, 1, folder / f"{SERIAL}_gainCalValues.csv"]]


def test_a_probe_that_goes_silent_is_an_error(monkeypatch):
    board, lib = imitated(monkeypatch, settings())
    board.open()
    board.start()
    monkeypatch.setattr(lib, "packets", lambda *where, most: np.zeros(0, imec.PACKET))
    monkeypatch.setattr(np_, "NO_DATA_S", 0.02)
    with pytest.raises(RuntimeError, match="nothing any more"):
        board.read()


def test_the_structures_are_those_of_the_header():
    assert (imec.PACKET.itemsize, imec.INFO.itemsize) == (12 * 4 + 12 * 384 * 2 + 384 * 2 + 12 * 2, 8)
    assert (ctypes.sizeof(imec._Hardware), ctypes.sizeof(imec._Device)) == (8 + 64 + 16 + 16, 8)


def test_how_the_functions_of_the_library_are_called(monkeypatch, tmp_path):
    """The class Neuropix itself, with a library in Python: what it fills in are the variables that it is given."""
    class Function:
        def __init__(self, do):
            self.do = do

        def __call__(self, *args):
            return self.do(*args)

    def put(value):
        def do(*args):
            args[-1]._obj.value = value
            return 0
        return do

    def device_list(here, most):
        here[0].platform, here[0].id = imec.USB, 900
        return 1

    def hardware(slot, port, dock, out):
        out._obj.product, out._obj.serial = b"NP2013", int(SERIAL)
        return 0

    def samples(slot, port, dock, source, info, data, channels, most, n):
        ctypes.cast(info, ctypes.POINTER(ctypes.c_uint32))[2] = 77  # the time of the second one
        ctypes.cast(data, ctypes.POINTER(ctypes.c_int16))[channels + 5] = -9
        n._obj.value = 2
        return 0

    def self_test(slot, port, dock, good):
        good._obj.value = 0b1101
        return 14

    names = []
    lib = types.SimpleNamespace(**{f"np_{k}": Function(f) for k, f in {
        "getErrorMessage": lambda code: b"it is so", "tryGetSlotID": lambda *a: False, "scanBS": lambda: 0, "getDeviceList": device_list, "openBS": lambda slot: 8,
        "detectFlex": put(True), "getHSSupportedProbeCount": put(2), "getProbeHardwareID": hardware, "readPackets": samples, "bistSR": self_test,
        "setGainCalibration": lambda *args: names.append(args) or 0}.items()})
    monkeypatch.setattr(imec.ctypes, "CDLL", lambda path: lib)
    monkeypatch.setattr(imec.os, "add_dll_directory", lambda path: None, raising=False)
    n = imec.Neuropix(tmp_path / "x.dll")
    assert n.devices() == [(imec.USB, 900)] and n.slot(imec.PXI, 1) is None
    assert n.flex(3, 1, 1) is True and n.docks(3, 1) == 2 and n.probe(3, 1, 1) == ("NP2013", SERIAL) and n.broken(3, 1, 1) == [2]
    info, x = n.samples(3, 1, 1, most=50)
    assert len(info) == len(x) == 2 and info["time"][1] == 77 and x[1, 5] == -9
    n.call("setGainCalibration", 3, 1, 1, tmp_path)
    assert names == [(3, 1, 1, str(tmp_path).encode())]
    with pytest.raises(RuntimeError, match=r"openBS: it is so \(8\)"):
        n.call("openBS", 3)


@pytest.mark.skipif(sys.platform == "win32", reason="there it may be installed")
def test_imecs_library_needs_windows():
    with pytest.raises(RuntimeError, match="Windows"):
        imec.find_library()


# ------------------------------------------------------------------ XDAQ
class Handle:
    """A probe 2.0 of pylibxdaq, and the stream with its samples."""

    def __init__(self, part, four):
        self.info, self.four, self.calls, self.stream, self.n = types.SimpleNamespace(probe_pn=part, serial=int(SERIAL)), four, [], self, 0

    def select_electrode(self, *args):
        assert len(args) == 4 if self.four else 3
        self.calls.append(("select", *args))

    def set_reference(self, *args):
        assert len(args) == (3 if self.four else 2)
        self.calls.append(("reference", *args))

    def __getattr__(self, name):
        return lambda *args: self.calls.append((name, *args))

    def read(self, most, timeout_ms=0):
        at = np.arange(self.n, self.n + most)
        self.n += most
        return types.SimpleNamespace(ap=np.repeat(at[:, None] % 500, 384, 1).astype(np.int16), timestamps=(5000 + np.rint(at / 0.03)).astype(np.uint64))


class Inputs:
    """Its own samples begin before those of the probe: input 1 is high from 25000 us on, ADC2 counts."""

    def __init__(self):
        self.k, self.on = 0, False

    def start(self):
        self.on = True

    def stop(self):
        self.on = False

    def read(self):
        k = np.arange(self.k, self.k + 50)
        self.k += 50
        at = (4000 + np.rint(k / 0.030003)).astype(np.uint64)
        adc = np.full((50, 8), 0x8000, np.uint16)
        adc[:, 1] += (k % 1000).astype(np.uint16)
        return type("Frames", (), {"timestamps": at, "di": (at >= 25000).astype(np.uint32) | 0x8000, "adc": adc, "__len__": lambda self: 50})()


@pytest.fixture
def xdaq(monkeypatch):
    """The parts of pylibxdaq that the driver uses."""
    class NP1Headstage:
        pass

    class NP2Headstage:
        def __init__(self, probes):
            self.probes = probes

        def init_probe(self, dock):
            if dock not in self.probes:
                raise RuntimeError("nothing answers")
            return self.probes[dock]

    class Port:
        def __init__(self, headstage):
            self.headstage, self.data = headstage, False

        def detect_headstage(self):
            if self.headstage is None:
                raise RuntimeError("no headstage")
            return self.headstage

        def switch_to_data_link(self):
            self.data = True

    lab = types.SimpleNamespace(ports=[None], closed=0, modes=[], inputs=Inputs(), np1=NP1Headstage, np2=NP2Headstage, serials=["XD1"])

    class Device:
        def __exit__(self, *_):
            lab.closed += 1

    class Info:
        def __init__(self, serial):
            self.serial_number = serial

        def with_mode(self, mode):
            lab.modes.append(mode)
            return self

        def create(self):
            return Device()

    class Controller:
        def __init__(self, device):
            self._ports, self.num_ports = {}, len(lab.ports)

        def port(self, k):
            return self._ports.setdefault(k, Port(lab.ports[k]))

        def create_io_stream(self):
            return lab.inputs

    words = types.SimpleNamespace
    package, device, xdaqnp = (types.ModuleType(n) for n in ("pylibxdaq", "pylibxdaq.device", "pylibxdaq.xdaqnp"))
    device.list_devices = lambda: [Info(s) for s in lab.serials]
    xdaqnp.Controller, xdaqnp.NP1Headstage, xdaqnp.NP2Headstage = Controller, NP1Headstage, NP2Headstage
    xdaqnp.Dock, xdaqnp.OpMode = words(FRONT="front", BACK="back"), words(RECORDING="recording")
    xdaqnp.ChannelReference = words(EXT_REF="ext", TIP_REF="tip", GND_REF="gnd", NONE_REF="none")
    package.device, package.xdaqnp = device, xdaqnp
    for module in (package, device, xdaqnp):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return lab


def test_an_xdaq(xdaq):
    probe = Handle("NP2013", four=True)
    xdaq.ports = [None, xdaq.np2({"back": probe})]
    cfg = settings()
    cfg["channels"].append({"name": "Sync", "input": "ADC2", "units": "V"})
    board = neuropixels_xdaq.NeuropixelsXdaq(cfg)
    assert SERIAL in board.open() and xdaq.modes == ["np"] and board.port.data
    names = [c[0] for c in probe.calls]
    assert names.count("select") == 384 and names[-1] == "apply_shift_register_config"
    assert [c[1:] for c in probe.calls if c[0] == "reference"][:5] == [(0, 0, "none"), (0, 1, "none"), (0, 2, "none"), (0, 3, "none"), (0, 0, "ext")]
    board.start()
    assert xdaq.inputs.on
    x = read(board, 2000)
    at = np.arange(len(x))
    assert board.lost == 0 and (x[:, 0] == at % 500).all()
    high = x[:, -1].view(np.uint16) & 1
    assert high[0] == 0 and abs(int(np.argmax(high)) - 600) <= 1 and (np.diff(high.astype(int)) >= 0).all() and (x[:, -1].view(np.uint16) & 0x8000).all()
    assert (abs((x[:, 3] - (at + 30)) % 1000 - 0) % 999 <= 1).all()  # its own numbers began 1 ms earlier
    board.close()
    assert not xdaq.inputs.on and probe.calls[-1] == ("stop",) and xdaq.closed == 1


def test_what_an_xdaq_does_not_have(xdaq):
    xdaq.ports = [xdaq.np1()]
    board = neuropixels_xdaq.NeuropixelsXdaq(settings())
    with pytest.raises(RuntimeError, match="1.0"):
        board.open()
    board.close()
    assert xdaq.closed == 1
    xdaq.serials = ["XD1", "XD2"]
    with pytest.raises(RuntimeError, match="XD1, XD2"):
        neuropixels_xdaq.NeuropixelsXdaq(settings()).open()
    xdaq.serials = []
    with pytest.raises(RuntimeError, match="No XDAQ"):
        neuropixels_xdaq.NeuropixelsXdaq(settings()).open()


# ------------------------------------------------------------------ in the program
def test_an_input_of_the_lfp_band_is_no_electrode_of_its_own():
    channel = {"name": "L", "input": "p1-7lfp", "units": "uV"}
    assert input_of(channel) == ("lfp", "P1", 7)
    cfg = settings()
    cfg["channels"].append(channel)
    assert "L" not in electrodes(cfg)


def test_a_new_setup_gets_the_channels_of_its_board():
    cfg = newrig.empty("electrodes")
    usual = copy.deepcopy(cfg["channels"])
    for name in ("neuropixels-pxi", "neuropixels-onebox", "neuropixels-xdaq"):
        newrig.choose(cfg, "electrodes", name)
        assert [c["input"] for c in cfg["channels"]] == [f"P1-{k}" for k in range(1, 385)]
    newrig.choose(cfg, "electrodes", "openephys-board")
    assert cfg["channels"] == usual == usual_channels("")
    cfg["channels"] = cfg["channels"][:4]  # chosen by hand: they stay
    newrig.choose(cfg, "electrodes", "neuropixels-pxi")
    assert len(cfg["channels"]) == 4


def test_nothing_of_it_is_loaded_for_another_board():
    """The setups of today do not notice that these drivers are there."""
    code = ("import sys; from pyris import drivers; import pyris.engine.ephys.core; [drivers.load('electrodes', d) for d in ('openephys', 'xdaq', 'simulated')]; "
            "drivers.devices(); drivers.choices('electrodes'); print([m for m in sys.modules if 'neuropix' in m or 'xdaqnp' in m])")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"


def test_a_recording_with_a_probe(monkeypatch, tmp_path):
    """Through the whole program: started by the pulse at the basestation, with the places of the electrodes in the description of the raw data."""
    class Paced(Library):
        parts, began = {(3, 1, 1): "NP1000"}, None

        def call(self, name, *args):
            super().call(name, *args)
            if name == "setSWTrigger":
                self.began = time.monotonic()

        def packets(self, *where, most):
            there = round((time.monotonic() - self.began) * np_.RATE) - self.n
            out = super().packets(*where, most=max(0, min(most, there // 12)))
            out["status"] = (out["status"] & 1) | ((self.n > 30000) & (self.n < 60000)) << imec.SYNC_BIT
            return out

    lib = Paced()
    monkeypatch.setattr(neuropixels_pxi.NeuropixelsPxi, "_library", lambda self: lib)
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    cfg = settings(electrodes="384-767")
    cfg["channels"].append({"name": "LFP3", "input": "P1-3lfp", "units": "uV"})
    cfg["hardware"]["electrodes"] = "neuropixels-pxi"
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               started_by="here", trigger={"channel": "TTL1", "threshold": 2.0}, _path=str(tmp_path / "rig.yaml"))
    (tmp_path / "ids").mkdir()
    cfg["recorder"].update(pre_s=0.2, post_s=0.1, late_ms=1e9)
    e = EphysEngine(cfg)
    try:
        e.wait_ready()
        assert e.device_error == "" and "Neuropixels 1.0" in e.label
        e.listen()
        until(lambda: e.now.get("pos", 0) > 9000)
        e.record()
        until(lambda: e.state == "recording")
        time.sleep(0.5)
        e.end_recording()
        until(lambda: e.recordings)
        e.stop()
        assert e.recordings[0]["status"] == "Saved", e.recordings[0]["problems"]
    finally:
        e.shutdown()
    r = oefile.read(next((tmp_path / "raw").rglob("*.oebin")).with_suffix(""))
    assert [(c["channel_name"], c["electrode"], c["y_um"]) for c in r["channels"]] == [("CH1", 384, 3840.0), ("CH3", 386, 3860.0), ("CH384", 767, 7660.0),
                                                                                       ("LFP3", 386, 3860.0)]
    assert (np.diff(r["data"][:, 0]) % 500 == 1).all()
    assert not lib.opened


def test_the_simulated_board_has_an_lfp_band_too():
    cfg = settings()
    cfg["channels"].append({"name": "LFP3", "input": "P1-3lfp", "units": "uV"})
    cfg["simulation"]["speed"] = 100.0
    from pyris.drivers.electrodes.simulated import SimulatedElectrodes
    board = SimulatedElectrodes(cfg)
    board.open()
    board.start()
    x = read(board, 3000)
    at = np.arange(len(x)) // 12 * 12
    assert (x[:, 3] == x[at, 1]).all() and x[:, 3].any()
