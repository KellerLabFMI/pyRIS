"""The FPGA digitizer without a card: what the driver writes and how it reads the FIFO.

The bitfiles are not in this repository. With PYRIS_BITFILES = a folder that has them, the driver is also run on them
through the real nifpga, on a driver library that is replaced: names, types and lengths of all registers have to fit."""

import ctypes
import importlib.util
import math
import os
from pathlib import Path

import numpy as np
import pytest

from pyris import drivers, rigs
from pyris.drivers.digitizer.iris_fpga import IrisFpga
from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.twophoton.scan import make_plan

CARDS = {"rig2-2p": "ni5772-7965r", "rig4-2p": "ni5772-7975r"}


def config(rig):
    cfg = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
    drivers.apply(cfg, CARDS[rig])
    cfg["acquisition"]["roi"] = None
    return cfg


@pytest.mark.parametrize("rig", CARDS)
def test_values_of_the_bitfile_are_complete(rig):
    d = config(rig)["digitizer"]
    assert d["data_scaling"] == 1000 and d["packing"] == "interleaved" and d["samples_per_pixel"] * 4 == 16  # values of the 5772 in a pixel
    phase = [2 * math.pi * 3.01 * i / 32 for i in range(32)]
    assert d["cosine"] == [round(100 * math.cos(p)) for p in phase] and d["sine"] == [round(100 * math.sin(p)) for p in phase]


@pytest.mark.parametrize("rig", CARDS)
def test_image_is_in_the_middle_of_the_line(rig):
    cfg = config(rig)
    d, line = cfg["digitizer"], 1e6 / make_plan(cfg).line_rate_hz
    first, image = d["start_delay"] / d["sample_rate_mhz"], 750 * d["samples_per_pixel"] / d["sample_rate_mhz"]
    assert image == 15 and first + image < line and abs(first + image / 2 - line / 2) < 1


class Library:
    """Stands for NiFpga.dll: notes what is written and gives counting numbers."""

    def __init__(self):
        self.calls, self.n, self.factor = [], 0, 1000

    def __getattr__(self, name):
        return self[name]

    def __getitem__(self, name):
        def call(*args):
            self.calls.append((name, args))
            if name == "ConfigureFifo2":
                args[3].value = args[2]
            if name.startswith("ReadFifo"):
                np.frombuffer(args[2], np.int32)[:] = np.arange(self.n, self.n + args[3]) % 30000 * self.factor
                self.n += args[3]
                args[5].value = 0
        return call


def bitfile(signature):
    pytest.importorskip("nifpga", reason="uv sync --extra digitizer-ni-flexrio")
    folder = os.environ.get("PYRIS_BITFILES")
    if not folder:
        pytest.skip("PYRIS_BITFILES is not set")
    for path in Path(folder).glob("*.lvbitx"):
        if f"<SignatureRegister>{signature}<" in path.read_text(encoding="utf-8", errors="replace"):
            return path
    pytest.fail(f"no bitfile in {folder} has the signature {signature}")


@pytest.mark.parametrize("channels", [1, 2])
@pytest.mark.parametrize("rig, device", [*((rig, None) for rig in CARDS), ("rig4-2p", "ni5772-7975r-phase")])
def test_driver_fits_the_real_bitfile(rig, device, channels, monkeypatch):
    cfg = config(rig)
    if device:
        drivers.apply(cfg, device)
    cfg["channels"] = cfg["channels"][:channels]
    path = bitfile(cfg["digitizer"]["signature"])
    import nifpga.session
    library = Library()
    monkeypatch.setattr(nifpga.session, "_NiFpga", lambda: library)
    cfg["digitizer"]["bitfile"] = str(path)
    d, plan = IrisFpga(cfg), make_plan(cfg)
    d.open()
    d.start(plan)
    written = {}
    address = {r._resource: name for name, r in d.session.registers.items()}
    for name, args in library.calls:
        if name.startswith("WriteArray"):
            assert args[3] == 32
            written[address[args[1]]] = list(args[2])
        elif name.startswith("Write"):
            written[address[args[1]]] = getattr(args[2], "value", args[2])
    s = cfg["digitizer"]
    assert written == {"samps-per-pix": 4, "samps-per-line": 3000, "samples to wait after trigger": s["start_delay"],
                       "StartupDelay": 7552000, "cos coeff": s["cosine"], "sine coeff": s["sine"]}
    w, h = plan.full
    for k in range(2):  # the second frame shows that the first one took both channels out of the FIFO
        i, frame = d.read(0.1)
        first = 2 * w * h * k % 30000
        assert i == k and frame.shape == (channels, h, w) and frame[0, 0, :3].tolist() == [first, first + 2, first + 4]
        if channels == 2:
            assert frame[1, 0, 0] == first + 1
    # the buffer is made once, before the reset: the time from the reset to the first frame must not depend on it
    names = [name for name, _ in library.calls]
    assert names.index("ConfigureFifo2") < names.index("Reset") < names.index("StartFifo") < names.index("Run")
    d.stop()
    d.start(plan)
    names = [name for name, _ in library.calls]
    assert names.count("ConfigureFifo2") == 1 and names.count("Reset") == names.count("Run") == 2
    assert ctypes.sizeof(d.fifo._ctype_type) == 4
    library.n, library.factor = 0, 500  # rounded as LabVIEW does: 0.5 to 0, 1.5 to 2
    assert d.read(0.1)[1][0, 0, :4].tolist() == [0, 1, 2, 3]
    if channels == 2:
        library.n = 0
        assert d.read(0.1)[1][1, 0, :4].tolist() == [0, 2, 2, 4]
    library.n, library.factor = 0, 60000  # limited, not wrapped round
    assert d.read(0.1)[1].max() == 32767 and d.read(0.1)[1].min() >= 0
    d.close()


def card_test():
    spec = importlib.util.spec_from_file_location("card_test", REPO_ROOT / "tools" / "card_test.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("fails", [False, True])
def test_card_test_turns_the_scanner_off(fails, monkeypatch, tmp_path):
    """The real driver of the card and the real bitfile; the volts and the counter of the NI board are replaced."""
    path = bitfile(config("rig4-2p")["digitizer"]["signature"])
    import nifpga.session
    tool, library, volts = card_test(), Library(), []
    monkeypatch.setattr(nifpga.session, "_NiFpga", lambda: library)
    monkeypatch.setattr(tool.NiResonant, "_volts", lambda self, names, values: volts.append((names, values)))

    def count(self, terminal):
        if fails:
            raise RuntimeError("no such terminal")
        return 24000.0
    monkeypatch.setattr(tool.NiResonant, "pulses_per_second", count)
    monkeypatch.setattr("builtins.input", lambda text: "yes")
    code = tool.main(["rig4-2p", str(path), "--scan", "--seconds", "0.2", "--folder", str(tmp_path)])
    assert volts == [(["resonant_amplitude"], [4.5]), (["resonant_amplitude"], [0.0])]
    text = next(tmp_path.glob("*.txt")).read_text(encoding="utf-8")
    assert code == int(fails) and ("no such terminal" in text) == fails and "OK: the card is open" in text
    assert len(list(tmp_path.glob("*.npy"))) == (not fails)


def test_card_test_does_nothing_without_a_yes(monkeypatch, tmp_path):
    tool = card_test()
    monkeypatch.setattr("builtins.input", lambda text: "")
    monkeypatch.setattr(tool, "IrisFpga", None)
    assert tool.main(["rig4-2p", "none.lvbitx", "--scan", "--folder", str(tmp_path)]) == 1
    assert not list(tmp_path.iterdir())
