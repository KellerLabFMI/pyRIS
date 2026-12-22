import numpy as np

from pyris.engine.calibration import calibrate, find_spot, grid_points
from pyris.engine.compression import compress_wid, h5_to_wid, verify
from pyris.engine.widfile import WidWriter


def test_calibration_recovers_map():
    volts = grid_points((0, 0), 2, 5)
    true = lambda v: np.array([180 * v[0] + 8 * v[1] + 1024 + 0.6 * v[0] ** 2, -6 * v[0] + 175 * v[1] + 1024])
    spots = [[{"sx": true(v)[0], "sy": true(v)[1], "snr": 50} for v in volts]]
    cal = calibrate(volts, spots, model="poly2")
    vx, vy = cal.pixel_to_volts(*true((0.7, -1.3)))
    assert abs(vx - 0.7) < 1e-3 and abs(vy + 1.3) < 1e-3


def test_find_spot():
    img = np.full((200, 300), 100.0)
    yy, xx = np.mgrid[0:200, 0:300]
    img += 2000 * np.exp(-((xx - 140.3) ** 2 + (yy - 60.7) ** 2) / 18)
    s = find_spot(img.astype(np.uint16), np.full((200, 300), 100, np.uint16))
    assert abs(s["x"] - 140.3) < 0.3 and abs(s["y"] - 60.7) < 0.3 and s["snr"] > 10


def test_compression_roundtrip(tmp_path):
    w = WidWriter(tmp_path / "m.wid")
    for i in range(5):
        w.write(np.random.default_rng(i).integers(0, 3000, (64, 80), dtype=np.uint16))
    w.close()
    for codec in ("zstd", "gzip"):
        out = compress_wid(tmp_path / "m.wid", tmp_path / f"m_{codec}.h5", codec=codec)
        assert verify(tmp_path / "m.wid", out)
    back = h5_to_wid(tmp_path / "m_zstd.h5", tmp_path / "back.wid")
    assert back.read_bytes() == (tmp_path / "m.wid").read_bytes()
