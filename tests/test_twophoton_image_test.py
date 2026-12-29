"""tools/image_test.py with simulated devices: what it saves, and that the shutter and the PMTs are off afterwards."""

import importlib.util
import time

import numpy as np
import pytest

from pyris import rigs
from pyris.drivers.detector.simulated import SimulatedDetector
from pyris.drivers.digitizer.simulated import SimulatedDigitizer
from pyris.drivers.scanner.simulated import SimulatedScanner
from pyris.engine.config import REPO_ROOT, shipped
from pyris.engine.twophoton.devices import WORLD


@pytest.fixture
def tool(monkeypatch):
    spec = importlib.util.spec_from_file_location("image_test", REPO_ROOT / "tools" / "image_test.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    world = module.world = np.zeros(len(WORLD))
    world[WORLD.index("power")] = 20
    log = module.log = []

    def simulated(kind, name):
        class Device(kind):
            def __init__(self, cfg):
                cfg["simulation"]["speed"] = 5
                super().__init__(cfg, world)

            def _tell(self, **values):
                log.append(values)
                super()._tell(**values)
        monkeypatch.setattr(module, name, Device)
    for kind, name in ((SimulatedScanner, "NiResonant"), (SimulatedDigitizer, "IrisFpga"), (SimulatedDetector, "NiPmt")):
        simulated(kind, name)
    monkeypatch.setattr(module, "SETTLE_FRAMES", 3)
    monkeypatch.setattr("builtins.input", lambda text: "yes")
    return module


def is_dark(tool):
    return all(tool.world[WORLD.index(k)] == 0 for k in ("shutter", "on0", "on1", "gain0", "gain1"))


def test_images_are_saved_and_all_is_off(tool, tmp_path):
    assert tool.main(["rig4-2p", "none", "--gain", "50", "--frames", "10", "--folder", str(tmp_path)]) == 0
    saved = np.load(next(tmp_path.glob("*.npz")))
    assert {"pmts_off", "pmts_on", "image", "pmts_off_sd", "pmts_on_sd", "image_sd", "bitfile", "signature", "gain", "coefficients"} == set(saved)
    assert saved["image"].shape == (2, 400, 750)
    assert saved["image"].std() > 2 * saved["pmts_on"].std() and len(list(tmp_path.glob("*.png"))) == 2
    assert "OK: 0 frames were lost" in next(tmp_path.glob("*.txt")).read_text(encoding="utf-8")
    first_open = tool.log.index({"shutter": True})
    assert {"on0": True} in tool.log[:first_open] and is_dark(tool)


def test_dark_with_a_settings_file(tool, tmp_path):
    """The bitfile comes from the file, its folder names the results, and the shutter stays closed."""
    file = tmp_path / "bitfile-x" / "rig.yaml"
    file.parent.mkdir()
    text = shipped(rigs.RIG_FOLDER / "rig4-2p" / "no-stage.yaml").read_text(encoding="utf-8")
    file.write_text(text.replace('bitfile: ""', "bitfile: the_v0.lvbitx"), encoding="utf-8")
    assert tool.main([str(file), "--gain", "50", "--frames", "10", "--dark", "--raw", "--folder", str(tmp_path)]) == 0
    saved, raw = np.load(next(tmp_path.glob("bitfile-x_*.npz"))), np.load(next(tmp_path.glob("bitfile-x_*.npy")))
    assert str(saved["bitfile"]).endswith("v0.lvbitx") and str(saved["signature"]).startswith("B4053CBF")
    assert raw.shape == (10, 2, 400, 750) and np.allclose(raw.mean(axis=0), saved["image"], atol=1e-3)
    assert {"shutter": True} not in tool.log and {"on0": True} in tool.log and is_dark(tool)


def test_reversed_coefficients(tool, tmp_path, monkeypatch):
    used, init = [], tool.IrisFpga.__init__
    monkeypatch.setattr(tool.IrisFpga, "__init__", lambda self, cfg: (used.append(cfg["digitizer"]), init(self, cfg))[1])
    for more in ([], ["--reversed"]):
        assert tool.main(["rig4-2p", "none", "--gain", "50", "--frames", "5", "--folder", str(tmp_path), *more]) == 0
    for key in ("cosine", "sine"):
        assert used[1][key] == np.reshape(used[0][key], (8, 4))[:, ::-1].ravel().tolist() != used[0][key]
    assert str(np.load(next(tmp_path.glob("*_reversed.npz")))["coefficients"]).startswith("reversed")


def test_all_is_off_after_an_error(tool, tmp_path, monkeypatch):
    read, n = tool.IrisFpga.read, []

    def fails(self, timeout_s):
        n.append(1)
        if tool.world[WORLD.index("shutter")]:
            raise RuntimeError("card gone")
        return read(self, timeout_s)
    monkeypatch.setattr(tool.IrisFpga, "read", fails)
    assert tool.main(["rig4-2p", "none", "--gain", "50", "--frames", "10", "--folder", str(tmp_path)]) == 1
    assert {"shutter": True} in tool.log and is_dark(tool) and not list(tmp_path.glob("*.npz"))


def test_slow_pmts_do_not_fill_the_buffer(tool, tmp_path, monkeypatch):
    """On rig4 the test ended with a full buffer (2026-12-23): nothing was read while the PMTs were turned on."""
    set_on = tool.NiPmt.set_on

    def slow(self, k, on):
        time.sleep(1.5 if on else 0)
        set_on(self, k, on)
    monkeypatch.setattr(tool.NiPmt, "set_on", slow)
    start = tool.IrisFpga.start

    def real_speed(self, plan):
        self.cfg["simulation"]["speed"] = 1  # the simulated card then fills up as the real one
        start(self, plan)
    monkeypatch.setattr(tool.IrisFpga, "start", real_speed)
    assert tool.main(["rig4-2p", "none", "--gain", "50", "--frames", "10", "--folder", str(tmp_path)]) == 0
    text = next(tmp_path.glob("*.txt")).read_text(encoding="utf-8")
    assert "OK: 0 frames were lost" in text and "PMT 2: on" in text


def test_too_much_gain_is_refused(tool, tmp_path):
    with pytest.raises(ValueError, match="outside"):
        tool.main(["rig4-2p", "none", "--gain", "95", "--folder", str(tmp_path)])
    assert not tool.log
