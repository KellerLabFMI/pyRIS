import datetime as dt
import os
from pathlib import Path

import numpy as np
import pytest

from pyris.engine.widfile import WidReader, WidWriter, decode_pco_timestamp, encode_pco_timestamp, read_wii, write_wii


def test_roundtrip_and_layout(tmp_path):
    frames = [np.random.randint(0, 4000, (1107, 1200), dtype=np.uint16) for _ in range(3)]
    for i, f in enumerate(frames):
        encode_pco_timestamp(f, i + 1, dt.datetime(2026, 11, 6, 16, 42, 37, 179117))
    w = WidWriter(tmp_path / "a.wid")
    for f in frames:
        w.write(f)
    w.close()
    raw = (tmp_path / "a.wid").read_bytes()
    assert len(raw) == 3 * 2656804  # record size of the existing recordings
    assert raw[:4] == bytes.fromhex("b0045304")  # 1200, 1107 as in the lab files
    r = WidReader(tmp_path / "a.wid")
    assert len(r) == 3 and r.shape == (1107, 1200)
    assert np.array_equal(r.frame(2), frames[2])
    ts = decode_pco_timestamp(r.frame(1))
    assert ts["counter"] == 2 and ts["time"].microsecond == 179117


def test_wii(tmp_path):
    write_wii(tmp_path / "a.wii", 50, 9, [0, 0, 2048, 2048], (2048, 2048), {"Mode": "minimal_crosstalk"})
    text = (tmp_path / "a.wii").read_bytes()
    assert text.startswith(b"[widefield config]\r\nFrameRate = 50\r\nExpTime (90% duty cycle) = 9\r\n")
    assert read_wii(tmp_path / "a.wii")["Mode"] == "minimal_crosstalk"


def test_reads_existing_lab_file_if_present():
    folder = os.environ.get("PYRIS_TESTDATA")  # with S1-T287067_ch525.wid
    if not folder:
        pytest.skip("PYRIS_TESTDATA is not set")
    p = Path(folder) / "S1-T287067_ch525.wid"
    r = WidReader(p)  # read only
    assert r.shape == (1107, 1200)
    assert decode_pco_timestamp(r.frame(0))["time"].year == 2026
