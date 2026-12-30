"""Settings files that a power cut or a full disk has damaged: the program starts without them, or says which file it is."""

import shutil

import numpy as np
import pytest
import yaml

from pyris import main, rigs
from pyris.engine import config
from pyris.engine.config import load_config
from pyris.engine.engine import Engine
from pyris.engine.files import recordings_today
from pyris.engine.optics import load_optics
from pyris.engine.playback import Recording, find_recordings
from pyris.engine.widfile import WidWriter

DAMAGES = [b"\0" * 300, b"acquisition: {exposure_ms: [1, 2", b"- 1\n- 2\n", bytes(range(128, 256)), b"just words"]


@pytest.fixture
def rig(tmp_path):
    folder = tmp_path / "rig1-wf-2c"
    shutil.copytree(config.shipped(rigs.RIG_FOLDER / "rig1-wf-2c" / "rig.yaml").parent, folder, ignore=shutil.ignore_patterns("s*.yaml", "profiles"))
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


def test_a_damaged_recording_does_not_hide_the_others(tmp_path):
    """One channel is empty, because its camera failed at the start, and the details of a recording are damaged."""
    for name in ("S1-T1_ch525", "S1-T2_ch525", "S1-T2_ch610"):
        w = WidWriter(tmp_path / f"{name}.wid")
        w.write(np.full((8, 8), 7, np.uint16))
        w.close()
    (tmp_path / "S1-T1_ch610.wid").write_bytes(b"")
    for damage in ("[1, 2]", "", "{}"):
        (tmp_path / "S1-T2_acq.json").write_text(damage)
        found = {r["base"]: r for r in find_recordings(tmp_path)}
        assert set(found) == {"S1-T1", "S1-T2"} and len(Recording(found["S1-T2"]).movies) == 2
        assert recordings_today({"save_folder": str(tmp_path), "records_folder": str(tmp_path)}) is not None
    one = Recording(found["S1-T1"])
    assert [m.suffix for m in one.movies] == ["ch525"] and any("S1-T1_ch610.wid" in p for p in one.problems)
    (tmp_path / "S1-T1_ch525.wid").unlink()
    with pytest.raises(ValueError, match="has no frames"):
        Recording(find_recordings(tmp_path, base="S1-T1")[0])
