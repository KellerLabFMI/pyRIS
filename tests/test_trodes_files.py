"""Recordings of Trodes (.rec) in the data viewer, with files made here as its source says."""

import struct

import numpy as np
import pytest

from pyris.engine.ephys.trace import Reader, find
from pyris.engine.formats import kind_of, trodes
from pyris.engine.playback import Recording
from pyris.engine.recorded import everything, what_is

SETTINGS = """<?xml version="1.0"?>
<Configuration>
 <GlobalConfiguration filePrefix="x" saveDisplayedChanOnly="{only}"/>
 <HardwareConfiguration numChannels="64" samplingRate="30000">
  <Device name="sensors" packetOrderPreference="30" available="1" numBytes="8">
   <Channel id="AccelX" dataType="analog" startByte="2" bit="0" interleavedDataIDByte="0" interleavedDataIDBit="3"/>
   <Channel id="GyroX" dataType="analog" startByte="2" bit="0" interleavedDataIDByte="0" interleavedDataIDBit="2"/>
  </Device>
  <Device name="MCU_IO" packetOrderPreference="10" available="1" numBytes="1">
   <Channel id="MCU_Din1" dataType="digital" startByte="0" bit="0"/>
   <Channel id="MCU_Din3" dataType="digital" startByte="0" bit="2"/>
  </Device>
  <Device name="ECU" packetOrderPreference="20" available="0" numBytes="32"/>
 </HardwareConfiguration>
 <AuxDisplayConfiguration>
  <DispChannel id="MCU_Din3" device="MCU_IO"/><DispChannel id="AccelX" device="sensors"/><DispChannel id="GyroX" device="sensors"/>
 </AuxDisplayConfiguration>
 <SpikeConfiguration{device}>
  <SpikeNTrode id="3"><SpikeChannel hwChan="33"/><SpikeChannel hwChan="2"/></SpikeNTrode>
  <SpikeNTrode id="7" spikeScalingToUv="0.5"><SpikeChannel hwChan="63"/></SpikeNTrode>
 </SpikeConfiguration>
</Configuration>"""


def made(path, n=5000, only=False, device="", missing=(), ending="\n"):
    """Electrode at the place p of the packet has the value 10 * p + number of the sample % 7. missing: (first sample after a gap, how many)."""
    places = np.arange(64) if not only else np.array([4, 3, 63]) if not device else np.array([2, 33, 63])
    number, out = 4294967000, bytearray((SETTINGS.format(only=int(only), device=device) + ending).encode())  # it begins at 0 again after 296
    gaps = dict(missing)
    for k in range(n):
        number = (number + gaps.get(k, 0)) % (1 << 32)
        turn = {0: 8, 20: 4}.get(k % 60, 0)
        out += struct.pack("<BB", 0x55, (k % 100 < 50) << 2) + struct.pack("<Bxhhh", turn, k // 60 if turn else 99, 0, 0) + struct.pack("<I", number)
        out += (10 * np.sort(places) + k % 7).astype("<i2").tobytes()
        number += 1
    path.write_bytes(out)
    return path


@pytest.mark.parametrize("only", [False, True])
@pytest.mark.parametrize("device, places", [("", (3, 4, 63)), (' device="neuropixels1"', (33, 2, 63))])
@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_every_signal_is_where_it_belongs(tmp_path, only, device, places, ending):
    s = trodes.Trodes(made(tmp_path / "a.rec", only=only, device=device, ending=ending))
    assert s.channels == [("3-1", "uV"), ("3-2", "uV"), ("7-1", "uV"), ("MCU_Din3", "0/1"), ("AccelX", "g"), ("GyroX", "deg/s")]
    assert s.samples == 5000 and s.rate == 30000 and s.per_bit[:4].tolist() == [0.195, 0.195, 0.5, 1] and s.per_bit[4] * 32767 == pytest.approx(2)
    for a, b in ((0, 5000), (1234, 1300), (4990, 6000), (10, 10)):
        x, k = s.data()[a:b], np.arange(a, min(b, 5000))
        assert (x[:, :3] == 10 * np.array(places) + k[:, None] % 7).all() and (x[:, 3] == (k % 100 < 50)).all()
        assert (x[:, 4] == k // 60).all() and (x[:, 5] == np.where(k < 20, 0, (k - 20) // 60)).all()  # from one new value to the next
    assert s.together(2) and not s.together(3) and s.signals() == {"uV": [0, 1, 2]} and not s.problems


def test_the_settings_of_an_older_version(tmp_path):
    path = made(tmp_path / "a.rec")
    path.write_bytes(path.read_bytes().replace(b"samplingRate", b"sampingRate"))
    assert trodes.Trodes(path).rate == 30000


def test_missing_samples_leave_a_gap(tmp_path):
    s = trodes.Trodes(made(tmp_path / "a.rec", missing=((100, 50), (101, 1), (4000, 30000))))
    assert s.problems == ["Trodes: 30,051 samples are missing at 3 places. The times are right"]
    assert [round(s.time(k) * 30000) for k in (0, 99, 100, 101, 3999, 4000, 4999)] == [0, 99, 150, 152, 4050, 34051 - 1 + 1, 35050]
    assert [s.sample(t / 30000) for t in (0, 99, 120, 150, 152, 4050, 20000, 34051, 35050, 99999)] == [0, 99, 100, 100, 101, 3999, 4000, 4000, 4999, 5000]
    assert np.allclose(s.time(np.arange(99, 102)) * 30000, [99, 150, 152])


def test_numbers_that_make_no_sense(tmp_path):
    path = made(tmp_path / "a.rec")
    data, h = bytearray(path.read_bytes()), trodes.Header(path)
    at = h.begin + 4999 * h.size + h.number
    data[at:at + 4] = bytes(4)
    path.write_bytes(data)
    s = trodes.Trodes(path)
    assert "not exact" in s.problems[0] and s.time(300) == pytest.approx(0.01)


def test_in_the_data_viewer(tmp_path):
    path = made(tmp_path / "a.rec", missing=((100, 50),))
    assert kind_of(path) == ("Trodes", "trodes") and what_is("a.rec") == "Electrodes and other inputs, Trodes"
    sources, problems = find("a.rec", [tmp_path])
    assert len(sources) == 1 and "50 samples are missing" in problems[0]
    rec = Recording.from_file(path, look=lambda rec: everything(rec.base, [rec.folder]))
    assert not rec.movies and len(rec.found.sources) == 1 and rec.time(rec.n) == pytest.approx(5050 / 30000, abs=0.01)
    reader = Reader(sources[0])
    try:
        reader.want([0, 3], 0, 0.1)
        for _ in range(500):
            if (got := reader.take()) and 0 in got.get("traces", got):
                break
            reader._wake.wait(0.01)
        assert not reader.error
    finally:
        reader.close()


@pytest.mark.parametrize("damage", [lambda d: d.replace(b"</Configuration>", b""), lambda d: d.replace(b'numChannels="64"', b'numChannels="32"'),
                                    lambda d: d.replace(b'hwChan="63"', b'hwChan="64"'), lambda d: d.replace(b'samplingRate="30000"', b""),
                                    lambda d: d[:d.find(b"</Configuration>") + 40]])
def test_a_file_that_contradicts_itself(tmp_path, damage):
    path = made(tmp_path / "a.rec")
    path.write_bytes(damage(path.read_bytes()))
    with pytest.raises(ValueError):
        trodes.Trodes(path)
    assert find("a.rec", [tmp_path])[1]
