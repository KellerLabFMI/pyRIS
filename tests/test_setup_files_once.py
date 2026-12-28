"""The files of the setups are read once, as long as they stay the same."""

import os
import time

import pytest
import yaml

from pyris.engine import config


@pytest.fixture
def loads(monkeypatch):
    real, made = yaml.load, []
    monkeypatch.setattr(config, "_known", {})
    monkeypatch.setattr(config.yaml, "load", lambda text, Loader: (made.append(1), real(text, Loader=Loader))[1])
    return made


def older(monkeypatch):
    """The clock of the computer goes on by a minute: files that were just written are no longer new."""
    now = time.time
    monkeypatch.setattr(config.time, "time", lambda: now() + 60)


def test_a_file_that_stays_the_same_is_read_once_and_everybody_gets_their_own(tmp_path, monkeypatch, loads):
    file = tmp_path / "rig.yaml"
    file.write_text("rig: {computers: [a]}\nwhen: 2026-12-28\n")
    older(monkeypatch)
    first = config.read_yaml(file)
    was = yaml.safe_load(file.read_text())
    first["rig"]["computers"].append("b")
    second = config.read_yaml(file)
    assert len(loads) == 2 and second == was  # the other one is that of `was`
    second["rig"].clear()
    assert config.read_yaml(file) == was


def test_every_change_is_seen(tmp_path, monkeypatch, loads):
    file = tmp_path / "rig.yaml"
    for k in range(20):  # as quickly as possible, and always of the same size
        file.write_text(f"a: {k + 10}\n")
        assert config.read_yaml(file) == {"a": k + 10}
    s = file.stat()
    older(monkeypatch)
    assert config.read_yaml(file) == {"a": 29}
    new = tmp_path / "new"
    new.write_text("a: 99\n")
    os.utime(new, ns=(s.st_atime_ns, s.st_mtime_ns))
    os.replace(new, file)  # same size, same time
    assert config.read_yaml(file) == {"a": 99}
    file.write_text("a: [\n")
    with pytest.raises(ValueError, match="cannot be read"):
        config.read_yaml(file)
    file.unlink()
    assert config.read_yaml(file) == {}


def test_opening_a_setup_reads_no_file_twice(monkeypatch, loads):
    from pyris import rigs
    path = rigs.rigs()["rig1-wf-2c"].path
    del loads[:]
    older(monkeypatch)
    config._known.clear()
    config.load_config(path)
    once = len(loads)
    config.load_config(path)
    config.load_config(path)
    assert once and len(loads) == once
