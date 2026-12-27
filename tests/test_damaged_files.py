"""Settings files that a power cut or a full disk has damaged: the program starts without them, or says which file it is."""

import shutil

import pytest
import yaml

from pyris import main, rigs
from pyris.engine.config import load_config
from pyris.engine.engine import Engine
from pyris.engine.optics import load_optics

DAMAGES = [b"\0" * 300, b"acquisition: {exposure_ms: [1, 2", b"- 1\n- 2\n", bytes(range(128, 256)), b"just words"]


@pytest.fixture
def rig(tmp_path):
    folder = tmp_path / "rig1-wf-2c"
    shutil.copytree(rigs.RIG_FOLDER / "rig1-wf-2c", folder, ignore=shutil.ignore_patterns("s*.yaml", "profiles"))
    return folder / "rig.yaml"


@pytest.mark.parametrize("damage", [*DAMAGES, b"acquisition: 5\nstorage: {}\n"])
def test_the_last_used_values_are_put_aside(rig, damage):
    whole, last = load_config(rig), rig.with_name("session.yaml")
    last.write_bytes(damage)
    assert load_config(rig) == whole and not main.settings_problem([rig])
    assert not last.exists() and last.with_name("session_damaged.yaml").read_bytes() == damage


@pytest.mark.parametrize("damage", DAMAGES)
@pytest.mark.parametrize("name", ["settings.yaml", "optics.yaml"])
def test_settings_with_limits_are_not_left_out_without_a_word(rig, name, damage):
    """The file is named, and it stays as it is."""
    file = rig.with_name(name)
    file.write_bytes(damage)
    assert name in main.settings_problem([rig]) and file.read_bytes() == damage
    file.unlink()
    assert not main.settings_problem([rig])


def test_settings_that_are_whole_are_read(rig):
    rig.with_name("settings.yaml").write_text(yaml.safe_dump({"file_prefix": "A"}))
    rig.with_name("session.yaml").write_text(yaml.safe_dump({"file_prefix": "B"}))
    assert load_config(rig, session=False)["file_prefix"] == "A" and load_config(rig)["file_prefix"] == "B"
    assert load_optics(load_config(rig))


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_damaged_calibration_is_told_and_imaging_goes_on(monkeypatch, tmp_path, damage):
    cfg = load_config(rigs.RIG_FOLDER / "rig1-wf-optostim" / "rig.yaml", session=False)
    cfg["_simulate"] = True
    cfg["calibration"]["file"] = str(tmp_path / "c.yaml")
    (tmp_path / "c.yaml").write_bytes(damage)
    e = Engine(cfg)
    try:
        assert e.calibration is None and any("calibration" in text and level == "ERROR" for _, level, text in e.log)
    finally:
        e.shutdown()
