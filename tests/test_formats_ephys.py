"""Recordings of electrodes and cells that other programs have made, in the data viewer. The files are made up here, as their makers describe them; those of Plexon, Spike2 and
TDT cannot be made in a few lines, and were only tried by hand."""

import json
import struct
import warnings

import numpy as np
import pytest

from pyris.engine import formats, helpers
from pyris.engine.formats import pieces, recordings
from pyris.engine.formats.pieces import Piece, Pieces
from pyris.engine.playback import Recording, find_recordings
from pyris.engine.recorded import everything, files_of, what_is
from pyris.engine.stim.rows import Row


@pytest.fixture(autouse=True)
def nobody_records(monkeypatch):
    monkeypatch.setattr(helpers, "recording", lambda: False)


def _found(path):
    """What the data viewer has of it: without images, so it is opened with all its signals."""
    rec = Recording.from_file(path, look=lambda rec: everything(rec.base, [rec.folder]))
    assert not rec.found.problems, rec.found.problems
    return rec.found


def _listed(folder) -> list[str]:
    names = [p.name for p in folder.iterdir()]
    assert not find_recordings(folder, signals=True)  # they are not taken for files of pyRIS
    return sorted(e["base"] for e in formats.found_in(folder, names))


# ---------------------------------------------------------------------- pieces
def test_pieces_with_gaps(tmp_path):
    a, b = np.arange(20, dtype=np.int16).reshape(10, 2), np.arange(100, 112, dtype=np.int16).reshape(6, 2)
    s = Pieces(tmp_path / "x", "Board", [("a", "uV"), ("b", "microvolts")], [0.5, 2], 10.0, [Piece(6, 5.0, lambda i, j: b[i:j]), Piece(10, 0.0, lambda i, j: a[i:j])], electrodes=[0, 1])
    assert s.samples == 16 and s.span == (0.0, 5.6) and s.channels[1] == ("b", "uV") and s.signals() == {"uV": [0, 1]} and s.together(1)
    assert np.array_equal(s.data()[8:12], np.vstack([a[8:], b[:2]])) and np.array_equal(s[0:16:5, 1], [1, 11, 101, 111])
    assert np.allclose(s.time(np.array([0, 9, 10, 15])), [0, 0.9, 5.0, 5.5])
    assert [s.sample(t) for t in (-1, 0.5, 3.0, 5.1, 99)] == [0, 5, 10, 11, 16]  # in the pause: the last one before it has ended


def test_pieces_of_unsigned_numbers(tmp_path):
    raw = np.array([[0], [32768], [65535]], np.uint16)
    s = Pieces(tmp_path / "x", "Board", [("a", "uV")], 1.0, 10.0, [Piece(3, 0.0, lambda i, j: raw[i:j])], np.uint16, offset=[-32768])
    assert s.dtype == np.int16 and s[0:3, 0].tolist() == [-32768, 0, 32767]


def test_a_file_that_says_too_much_is_refused(tmp_path):
    with pytest.raises(ValueError, match="damaged"):
        Pieces(tmp_path / "x", "Board", [("a", "V")] * 30_000, 1.0, 10.0, [])
    with pytest.raises(ValueError, match="cannot be right"):
        pieces.counts_of(tmp_path / "x", [Row("unit", np.array([0.0, 1e15]), np.array([0.0, 1e15]))], "")


def test_gaps_in_the_numbers_of_samples():
    assert pieces.runs(np.r_[5:100, 200:260, 261:300]) == [(0, 5), (95, 200), (155, 261)]
    assert pieces.runs(np.arange(7)) == [(0, 0)] and pieces.runs([]) == []


def test_digital_lines():
    words = np.zeros((50, 1), np.int16)
    words[10:20] |= 1
    words[15:40] |= 4
    changed = pieces.changes_in([(50, 2.0, lambda a, b: words[a:b])], 10.0)
    rows = {bit: pieces.lines_of("line", *some) for (bit, _), some in changed.items()}
    assert sorted(rows) == [0, 2] and rows[0].on == pytest.approx([3.0]) and rows[0].off == pytest.approx([4.0]) and rows[2].on == pytest.approx([3.5])


# ---------------------------------------------------------------------- SpikeGLX
def _spikeglx(folder):
    """A run with a probe in a folder of its own, and an NI board."""
    probe = folder / "run_g0" / "run_g0_imec0"
    probe.mkdir(parents=True)
    for band, rate, gain, n in (("ap", 30000, 500, 3000), ("lf", 2500, 250, 250)):
        data = np.zeros((n, 3), "<i2")
        data[:, 0], data[:, 1], data[n // 2:, 2] = np.arange(n) % 100, 7, 64
        data.tofile(probe / f"run_g0_t0.imec0.{band}.bin")
        (probe / f"run_g0_t0.imec0.{band}.meta").write_text("\n".join([
            "typeThis=imec", "nSavedChans=3", f"imSampRate={rate}", f"snsApLfSy={'2,0,1' if band == 'ap' else '0,2,1'}", "snsSaveChanSubset=all", "imAiRangeMax=0.6", "imMaxInt=512", "firstSample=0",
            "~imroTbl=(0,2)(0 0 0 500 250 1)(1 0 0 500 250 1)", f"~snsChanMap=(2,0,1)({'AP0;0:0' if band == 'ap' else 'LF0;0:0'})", ""]))
        assert gain
    ni = np.zeros((1000, 2), "<i2")
    ni[:, 0], ni[100:200, 1] = 3277, 2
    ni.tofile(folder / "run_g0" / "run_g0_t0.nidq.bin")
    (folder / "run_g0" / "run_g0_t0.nidq.meta").write_text("\n".join(["typeThis=nidq", "nSavedChans=2", "niSampRate=1000", "snsMnMaXaDw=0,0,1,1", "snsSaveChanSubset=all", "niAiRangeMax=5",
                                                                     "niMNGain=1", "niMAGain=1", "niXDChans1=0:7", "firstSample=0", ""]))
    return probe


def test_spikeglx(tmp_path):
    probe = _spikeglx(tmp_path)
    ap = probe / "run_g0_t0.imec0.ap.meta"
    found = _found(ap.with_suffix(".bin"))  # whichever file is chosen
    spikes, lfp, ni = found.sources
    assert (spikes.rate, spikes.count, spikes.samples, lfp.rate, ni.rate) == (30000, 3, 3000, 2500, 1000)
    assert spikes.per_bit[0] == pytest.approx(0.6 / 512 / 500 * 1e6) and lfp.per_bit[0] == pytest.approx(0.6 / 512 / 250 * 1e6)
    assert spikes.signals() == {"uV": [0, 1]} and spikes.channels[2][1] == "bits"
    assert ni.per_bit[0] * ni[0:1, 0][0] == pytest.approx(0.5, abs=1e-3) and ni.channels[0][1] == "V"
    rows = {r.name: r for r in found.events}
    assert rows["NI board, line 1"].on == pytest.approx([0.1]) and rows["NI board, line 1"].off == pytest.approx([0.2]) and rows["probe 0, sync"].on == pytest.approx([0.05])
    assert len(files_of(ap.name, [probe])) == 6 and what_is(ap.name) == "Electrodes and other inputs, SpikeGLX"


def test_spikeglx_is_listed_once(tmp_path):
    probe = _spikeglx(tmp_path)
    assert _listed(probe) == ["run_g0_t0.imec0.ap.meta"] and _listed(probe.parent) == []
    (probe / "other.meta").write_text("nothing of SpikeGLX")
    assert _listed(probe) == ["run_g0_t0.imec0.ap.meta"]


def test_spikeglx_compressed_or_without_its_samples(tmp_path):
    probe = _spikeglx(tmp_path)
    (probe / "run_g0_t0.imec0.ap.bin").rename(probe / "run_g0_t0.imec0.ap.cbin")
    with pytest.raises(ValueError, match="mtscomp"):
        formats.open_file(probe / "run_g0_t0.imec0.ap.meta")


def test_large_files_are_not_searched_for_lines(tmp_path, monkeypatch):
    from pyris.engine.formats import spikeglx
    probe = _spikeglx(tmp_path)
    monkeypatch.setattr(spikeglx, "MOST_TO_SEARCH", 5000)  # the file of the slow signals is small enough, and has the same input
    found = _found(probe / "run_g0_t0.imec0.ap.meta")
    assert {r.name: r.on.tolist() for r in found.events}["probe 0, sync"] == pytest.approx([0.05])
    monkeypatch.setattr(spikeglx, "MOST_TO_SEARCH", 100)
    assert any("too large" in p for p in spikeglx.signals_of(probe / "run_g0_t0.imec0.ap.meta")[1])


# ---------------------------------------------------------------------- Open Ephys
def _open_ephys(folder, device="Rec-100.0", gap=0):
    folder.mkdir(parents=True, exist_ok=True)
    data, events = folder / "continuous" / device, folder / "events" / device / "TTL"
    data.mkdir(parents=True)
    events.mkdir(parents=True)
    n = 1000
    np.stack([np.arange(n), np.full(n, 5)], 1).astype("<i2").tofile(data / "continuous.dat")
    numbers = np.arange(n) + 50
    numbers[600:] += gap
    np.save(data / "sample_numbers.npy", numbers)
    np.save(events / "sample_numbers.npy", np.array([150, 250]))
    np.save(events / "states.npy", np.array([3, -3], np.int16))
    channels = [{"channel_name": "CH1", "bit_volts": 0.195, "units": "uV"}, {"channel_name": "ADC1", "bit_volts": 0.001, "units": "V"}]
    (folder / "structure.oebin").write_text(json.dumps({
        "GUI version": "0.6.4", "continuous": [{"folder_name": f"{device}/", "sample_rate": 1000, "num_channels": 2, "channels": channels, "source_processor_name": "Rec", "stream_name": "Rec"}],
        "events": [{"folder_name": f"{device}/TTL/", "sample_rate": 1000, "type": "int16", "stream_name": "Rec", "channel_name": "TTL"}], "spikes": []}), encoding="utf-8")
    return folder / "structure.oebin"


def test_open_ephys(tmp_path):
    path = _open_ephys(tmp_path / "Record Node 101" / "experiment1" / "recording1", gap=500)
    found = Recording.from_file(path, look=lambda rec: everything(rec.base, [rec.folder])).found
    assert found.problems == ["Rec: samples are missing at 1 places. The times are right"]
    source, = found.sources
    assert source.rate == 1000 and source.samples == 1000 and source.signals() == {"uV": [0]} and source.per_bit.tolist() == pytest.approx([0.195, 0.001])
    assert source.time(599) == pytest.approx(0.599) and source.time(600) == pytest.approx(1.1)  # samples were lost there
    line, = found.events
    assert line.name.endswith("line 3") and line.on == pytest.approx([0.1]) and line.off == pytest.approx([0.2])
    assert _listed(path.parent) == ["structure.oebin"]
    assert Recording.from_file(path.parent / "continuous" / "Rec-100.0" / "continuous.dat", look=lambda r: everything(r.base, [r.folder])).base == "structure.oebin"
    assert len(files_of("structure.oebin", [path.parent])) == 5


def test_open_ephys_does_not_leave_its_folder(tmp_path):
    path = _open_ephys(tmp_path / "recording1")
    (tmp_path / "elsewhere").mkdir()
    (path.parent / "continuous" / "Rec-100.0" / "continuous.dat").rename(tmp_path / "elsewhere" / "continuous.dat")
    about = json.loads(path.read_text(encoding="utf-8"))
    about["continuous"][0]["folder_name"] = "../../elsewhere/"
    path.write_text(json.dumps(about), encoding="utf-8")
    sources, problems = __import__("pyris.engine.formats.openephys", fromlist=["x"]).signals_of(path)
    assert not sources and problems


# ---------------------------------------------------------------------- read with Neo
neo = pytest.importorskip("neo", reason="the extra other-file-formats is not installed")


def _axon(path, sweeps, hz=10_000.0, unit="pA", tags=(), gap_s=1.0):
    """ABF 1.8 with one channel: a header of 4 blocks of 512 bytes, the samples, when each sweep began, the comments."""
    n, points = sweeps.shape
    blocks = -(-n * points * 2 // 512)
    data = bytearray((4 + blocks + 1 + 1) * 512)

    def put(kind, at, *values):
        struct.pack_into("<" + kind, data, at, *values)
    put("4sfh", 0, b"ABF ", 1.8, 5)
    put("i", 10, n * points)
    put("i", 16, n)
    put("i", 40, 4)  # where the samples begin
    put("ii", 44, 4 + blocks, len(tags))
    put("ii", 92, 5 + blocks, n)  # when the sweeps began
    put("h", 100, 0)
    put("h", 120, 1)
    put("f", 122, 1e6 / hz)
    put("f", 130, 100.0)  # one step of these times, us
    put("i", 138, points)
    put("f", 244, 10.0)
    put("i", 252, 32768)
    put("16h", 410, *[0] + [-1] * 15)
    for k in range(16):
        put("10s8s", 442 + 10 * k, b"cell".ljust(10), b"")
    for k in range(16):
        put("8s", 602 + 8 * k, unit.encode().ljust(8))
        put("f", 730 + 4 * k, 1.0)
        put("f", 922 + 4 * k, 0.01)
        put("f", 1050 + 4 * k, 1.0)
    data[2048:2048 + 2 * n * points] = sweeps.astype("<i2").tobytes()
    for k, (at, words) in enumerate(tags):
        put("i56shh", (4 + blocks) * 512 + 64 * k, round(at * 1e4), words.encode().ljust(56), 1, 0)
    for k in range(n):
        put("ii", (5 + blocks) * 512 + 8 * k, round(k * gap_s * 1e4), points)
    path.write_bytes(data)


def test_axon_sweeps_at_their_times(tmp_path):
    sweeps = np.arange(3000).reshape(3, 1000)
    _axon(tmp_path / "cell1.abf", sweeps, tags=[(1.05, "drug on")])
    found = _found(tmp_path / "cell1.abf")
    source, = found.sources
    assert source.samples == 3000 and source.rate == 10_000 and source.channels[0][1] == "pA" and np.array_equal(source[1000:1005, 0], sweeps[1, :5])
    assert source.per_bit[0] == pytest.approx(10 / 32768 / 0.01) and not source.together(0) and source.signals() == {"pA": [0]}
    assert source.time(np.array([0, 1000, 2000])) == pytest.approx([0, 1, 2])
    assert {r.name: r.on.tolist() for r in found.events} == {"Sweeps": pytest.approx([0, 1, 2]), "Tag drug on": pytest.approx([1.05])}
    assert _listed(tmp_path) == ["cell1.abf"] and what_is("cell1.abf") == "Patch clamp, Axon"


def test_a_damaged_axon_file(tmp_path):
    (tmp_path / "a.abf").write_bytes(b"something else" * 100)
    with pytest.raises(ValueError, match="another program"):
        formats.open_file(tmp_path / "a.abf")
    _axon(tmp_path / "b.abf", np.zeros((2, 100)))
    whole = (tmp_path / "b.abf").read_bytes()
    (tmp_path / "b.abf").write_bytes(whole[:900])
    with pytest.raises(ValueError):
        recordings.signals_of(tmp_path / "b.abf")


def _text(words: str) -> bytes:
    return struct.pack("<i", 2 * len(words)) + words.encode("utf-16-le") if words else b"\xff\xff\xff\xff"


def _intan(path, first: int, blocks: int, values=lambda t: (t % 50) + 32768):
    """A .rhd file of version 2.0 with two electrodes and a digital input: 128 samples in each block."""
    head = struct.pack("<Ihh", 0xC6912702, 2, 0) + struct.pack("<f", 20_000.0) + struct.pack("<hffffff", 0, 1, 1, 7500, 1, 1, 7500) + struct.pack("<hff", 0, 1000, 1000)
    head += _text("") * 3 + struct.pack("<hh", 0, 0) + _text("n/a")

    def channel(name, number, kind):
        return _text(name) * 2 + struct.pack("<hhhhhh", number, number, kind, 1, number, 0) + struct.pack("<hhhh", 0, 0, 0, 0) + struct.pack("<ff", 0, 0)
    head += struct.pack("<h", 2)
    head += _text("Port A") + _text("A") + struct.pack("<hhh", 1, 2, 2) + channel("A-000", 0, 0) + channel("A-001", 1, 0)
    head += _text("Digital") + _text("DIN") + struct.pack("<hhh", 1, 1, 0) + channel("DIN-03", 3, 4)
    with open(path, "wb") as f:
        f.write(head)
        for b in range(blocks):
            t = np.arange(first + 128 * b, first + 128 * (b + 1))
            f.write(t.astype("<i4").tobytes() + values(t).astype("<u2").tobytes() + np.full(128, 32768 + 10, "<u2").tobytes() + np.where((t // 256) % 2, 8, 0).astype("<u2").tobytes())


def test_intan_files_of_one_recording_are_one(tmp_path):
    for k, name in enumerate(("m1_270101_120000.rhd", "m1_270101_120100.rhd", "m1_270101_130000.rhd")):  # the last one began an hour later
        _intan(tmp_path / name, 1280 * k if k < 2 else 0, 10)
    assert _listed(tmp_path) == ["m1_270101_120000.rhd", "m1_270101_130000.rhd"]
    found = _found(tmp_path / "m1_270101_120100.rhd")
    electrodes = next(s for s in found.sources if s.signals())
    assert electrodes.kind == "Amplifier" and electrodes.samples == 2560 and electrodes.rate == 20_000 and electrodes.per_bit[0] == pytest.approx(0.195)
    assert electrodes.dtype == np.int16 and np.array_equal(electrodes[1278:1282, 0], np.arange(1278, 1282) % 50) and electrodes[0:1, 1][0] == 10
    line, = found.events
    assert line.name == "DIN-03" and line.on == pytest.approx((np.arange(5) * 512 + 256) / 20_000)
    assert len(files_of("m1_270101_120000.rhd", [tmp_path])) == 2


def test_blackrock(tmp_path):
    values = np.arange(300, dtype="<i2").reshape(100, 3)
    for k, period in ((2, 30), (5, 1)):
        (tmp_path / f"d.ns{k}").write_bytes(b"NEURALSG" + b"30 kS/s".ljust(16, b"\0") + struct.pack("<II", period, 3) + struct.pack("<3I", 1, 2, 3) + values.tobytes())
    assert _listed(tmp_path) == ["d.ns5"]
    found = _found(tmp_path / "d.ns2")
    assert sorted(s.rate for s in found.sources) == [1000, 30000] and all(np.array_equal(s[0:99], values[:99]) for s in found.sources)


def _neuralynx(folder):
    head = ("######## Neuralynx Data File Header\r\n-FileType NCS\r\n-FileVersion 3.4\r\n-RecordSize 1044\r\n-HardwareSubSystemName AcqSystem1\r\n-HardwareSubSystemType Cheetah64\r\n"
            "-SamplingFrequency 32000\r\n-ADMaxValue 32767\r\n-ADBitVolts 0.000000030518\r\n-NumADChannels 1\r\n-ADChannel {k}\r\n-InputRange 1000\r\n-InputInverted False\r\n-AcqEntName CSC{k}\r\n"
            "-CheetahRev 5.7.4\r\n-TimeCreated 2027/01/01 12:00:00\r\n-TimeClosed 2027/01/01 12:01:00\r\n-DSPDelayCompensation Disabled\r\n-DspFilterDelay_µs 0\r\n")
    record = np.dtype([("t", "<u8"), ("channel", "<u4"), ("hz", "<u4"), ("n", "<u4"), ("x", "<i2", 512)])
    for k in (1, 2, 10):
        r = np.zeros(20, record)
        r["t"] = 1_000_000 + np.arange(20) * 16_000 + np.where(np.arange(20) >= 12, 5_000_000, 0)  # us; a pause of 5 s
        r["channel"], r["hz"], r["n"], r["x"] = k, 32000, 512, k
        (folder / f"CSC{k}.ncs").write_bytes(head.format(k=k).encode("latin-1").ljust(16384, b"\0") + r.tobytes())
    event = np.dtype([("a", "<i2"), ("b", "<i2"), ("c", "<i2"), ("t", "<u8"), ("id", "<i2"), ("ttl", "<i2"), ("d", "<i2", 3), ("e", "<i4", 8), ("words", "S128")])
    e = np.zeros(3, event)
    e["t"], e["ttl"], e["id"] = [1_010_000, 1_020_000, 1_030_000], [2, 0, 0], [11, 11, 4]
    e["words"] = [b"TTL Input on AcqSystem1_0 board 0 port 1 value (0x0002).", b"TTL Input on AcqSystem1_0 board 0 port 1 value (0x0000).", b"mouse in"]
    (folder / "Events.nev").write_bytes(head.format(k=0).replace("NCS", "Event").replace("-NumADChannels 1\r\n-ADChannel 0\r\n", "").replace("CSC0", "Events").encode("latin-1").ljust(16384, b"\0") + e.tobytes())


def test_neuralynx(tmp_path):
    _neuralynx(tmp_path)
    assert _listed(tmp_path) == ["CSC1.ncs"]  # the .nev is not one of Blackrock
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        found = _found(tmp_path / "Events.nev")
    source, = found.sources
    assert source.count == 3 and source.samples == 20 * 512 and source.time(12 * 512) == pytest.approx(5.192, abs=1e-3) and sorted(source[0:1][0].tolist()) == [1, 2, 10]
    rows = {r.name: r for r in found.events}
    assert rows["AcqSystem1_0 port 1, line 1"].on == pytest.approx([0.01]) and rows["AcqSystem1_0 port 1, line 1"].off == pytest.approx([0.02]) and any("mouse in" in n or n == "Events" for n in rows)


def test_plexon_pl2_says_what_to_do(tmp_path):
    (tmp_path / "a.pl2").write_bytes(b"PL2 file" * 10)
    with pytest.raises(ValueError, match="Save it as .plx"):
        formats.open_file(tmp_path / "a.pl2")


def test_what_to_do_without_the_package(tmp_path, monkeypatch):
    from pyris.engine.formats import extra
    _axon(tmp_path / "a.abf", np.zeros((1, 100)))
    monkeypatch.setattr(extra, "import_module", lambda name: (_ for _ in ()).throw(ImportError(f"No module named '{name}'")))
    with pytest.raises(ValueError, match="uv sync --extra other-file-formats"):
        formats.open_file(tmp_path / "a.abf")
