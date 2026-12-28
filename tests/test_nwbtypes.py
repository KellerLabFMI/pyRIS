"""What NWB has no type for, in the file with everything of a recording: photons of FLIM, fibre photometry, the EEG of people (engine/nwbtypes/)."""

import json
import subprocess
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest
from pynwb import NWBHDF5IO, validate
from test_ephys_traces import ephys
from test_fiber_engine import engine as fiber_engine, wait as wait_fibers  # noqa: F401
from test_flim import engine, scene, with_unit  # noqa: F401
from test_human_eeg import recorded as person  # noqa: F401
from test_saved_lifetimes import page, recorded, settled  # noqa: F401
from test_viewer_camera import photometry

from pyris.engine import combine, recorded as recorded_files
from pyris.engine.nwbtypes import photons, types
from pyris.engine.playback import Recording, Region
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.flim import offline, ptu
from pyris.engine.twophoton.flim.records import OVERFLOW, SPECIAL, WRAP, encode


def quiet(text):
    pass


def whole(base, folders, out, ending=".nwb"):
    """Everything in one .nwb, checked by the validator of NWB, and out of it again as it was."""
    out.mkdir(exist_ok=True)
    made = combine.combine(base, folders, out, say=quiet, images=True, ending=ending)
    assert not validate(path=str(made))
    originals = {p.name: p.read_bytes() for f in folders for p in combine.files_of(base, [f])}
    assert {p.name: p.read_bytes() for p in combine.restore(made, out / "back", say=quiet)} == originals
    return made


def without_pyris(file, code: str) -> str:
    """What a program sees that has only pynwb: the definitions come from the file."""
    code = f"import sys\nfrom pynwb import NWBHDF5IO\nio = NWBHDF5IO({str(file)!r}, 'r', load_namespaces=True)\nf = io.read()\nassert not any(m.startswith(('pyris', 'ndx')) for m in sys.modules)\n{code}"
    return subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True).stdout


# ------------------------------------------------------------------ photons
def test_a_recording_with_photons(engine, tmp_path):  # noqa: F811
    path = Path(recorded(engine, "time"))
    base = path.name.removesuffix("_photons.ptu")
    made = whole(base, [path.parent], tmp_path / "out")
    pieces = [r for r in ptu.read_records(path)]
    all_of_them = np.concatenate(pieces)
    events = all_of_them[all_of_them >> 25 != 127]
    view, _ = offline.load(path, only_saved=True)
    with NWBHDF5IO(str(made), "r") as io:
        f = io.read()
        p, image = f.acquisition["photons"], next(s for n, s in f.acquisition.items() if n.startswith("twophoton"))
        assert len(p.source) == len(events) and np.array_equal(p.source[:], events >> 25) and np.array_equal(p.arrival_step[:], events >> 10 & 0x7FFF)
        assert np.array_equal(p.laser_pulse[:] % WRAP, events % WRAP) and np.all(np.diff(p.laser_pulse[:]) >= 0)
        assert list(p.marker_names[:]) == ["line"] and p.laser_rate_hz == 80e6
        scan = json.loads(p.scan)
        # the first line of the first image is at the time of that image
        lines = p.laser_pulse[:][p.source[:] == 64 + p.marker_bits[0]]
        at = p.starting_time + lines * p.laser_pulse__resolution
        assert at[scan["dark_scans"] * scan["lines_per_scan"]] == pytest.approx(image.starting_time or 0.0, abs=2 / scan["line_rate_hz"])
        decays = f.processing["ophys"][next(iter(f.processing["ophys"].data_interfaces))]
        assert decays.photons is p and decays.data.shape == (1, scan["pixels"], scan["lines"], len(decays.bin_time))
        assert np.array_equal(decays.data[0].sum(axis=2).T, view.counts[0]) and decays.data.shape[1:3] == image.data.shape[1:3]
        assert np.array_equal(decays.data[0, :, view.info["flyback"]:].sum(axis=(0, 1)), view.decays[0, 0])
        assert decays.bin_steps[:].sum() == pytest.approx(decays.laser_period / p.arrival_step__resolution, abs=1)
        assert decays.response_time * 1e9 == pytest.approx(ptu.details_of(path)['calibration'][0]['t0_ns'])
    said = without_pyris(made, "p = f.acquisition['photons']\nprint(type(p).__name__, len(p.source), p.unit_model)\nprint(sum(int(d.data[:].sum()) for d in f.processing['ophys'].data_interfaces.values()))")
    assert said.split()[:2] == ["PhotonArrivals", str(len(events))] and int(said.split()[-1]) == view.counts.sum()
    with h5py.File(made) as f:  # and with nothing but h5py: every field is described in the file
        text = str(f["specifications/ndx-pyris/0.1.0/ndx-pyris.extensions"][()])
        assert "Every photon of a measurement" in text and "Number of the counted laser pulse" in text


def test_a_z_series_has_the_decays_of_each_depth(engine, tmp_path):  # noqa: F811
    path = Path(recorded(engine, "z"))
    made = whole(path.name.removesuffix("_photons.ptu"), [path.parent], tmp_path / "out")
    with h5py.File(made) as f:
        detectors = list(f["processing/ophys"].values())
        assert len(detectors) == 2 and all(list(d["depth"]) == [p[2] for p in ptu.details_of(path)["segments"]] for d in detectors)
        for k in range(3):
            one = offline.load(path, piece=k, only_saved=True)[0]
            assert sum(int(d["data"][k].sum()) for d in detectors) == one.counts.sum()


def test_lifetimes_from_the_nwb_file_alone(engine, page, tmp_path):  # noqa: F811
    path = Path(recorded(engine, "time"))
    base = path.name.removesuffix("_photons.ptu")
    made = whole(base, [path.parent], tmp_path / "out")
    alone = (tmp_path / "alone")
    alone.mkdir()
    made = made.rename(alone / made.name)  # nothing is beside it
    inside = photons.first_in(made)
    assert inside == made / path.name and ptu.exists(inside) and not ptu.exists(made / "other.ptu") and ptu.count_records(inside) == ptu.count_records(path)
    a, b = offline.load(path, only_saved=True)[0], offline.load(inside, only_saved=True)[0]
    assert np.array_equal(a.counts, b.counts) and np.array_equal(a.decays, b.decays) and np.array_equal(a.info["course"].photons, b.info["course"].photons)
    assert Recording.from_file(made).photons == inside
    page.open(made)
    page.until(lambda: page._rec is not None and page._rec.photons == inside)
    page.until(page.lifetimes_btn.isEnabled)
    page.lifetimes_btn.click()
    page.until(lambda: page.lifetimes_window.saved and settled(page.lifetimes_window))
    f = page.lifetimes_window
    assert f.own and np.array_equal(f.saved[0].counts, a.counts) and f.which.count() == 1
    # a ROI on the images of the file has the photons under it
    r, skip = Region("A", "rect", 40, 30, width=30, height=20), a.info["flyback"]
    page.regions = [r]
    page._regions_changed()
    page.until(lambda: settled(f) and f.saved[0].decays.shape[1] == 2)
    assert f.saved[0].decays[:, 1].sum() == a.counts[:, 20:40, 25:55].sum() > 0 and page._rec.movies[0].height == a.counts.shape[1] and skip < 20


def test_two_boards(tmp_path):
    cfg = with_unit(tmp_path)
    cfg["lifetime"].update(inputs=[1, 1], boards=[1, 2], serials=["A1", "B2", "", ""])
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        path = Path(recorded(e, "time"))
    finally:
        e.shutdown()
    made = whole(path.name.removesuffix("_photons.ptu"), [path.parent], tmp_path / "out")
    view = offline.load(path, only_saved=True)[0]
    with NWBHDF5IO(str(made), "r") as io:
        f = io.read()
        assert f.acquisition["photons"].unit_serial == "A1" and f.acquisition["photons_2"].unit_serial == "B2"
        decays = list(f.processing["ophys"].data_interfaces.values())
        assert {d.photons.name for d in decays} == {"photons", "photons_2"}
        assert sorted(int(d.data[:].sum()) for d in decays) == sorted(view.counts.sum(axis=(1, 2)).astype(int))
    inside = photons.first_in(made)
    assert inside.name == path.name and np.array_equal(offline.load(inside, only_saved=True)[0].counts, view.counts)


@pytest.mark.parametrize("kind", ["usual", "few", "none", "only overflows", "anything", "cut off"])
def test_every_record_comes_back(tmp_path, monkeypatch, kind):
    """Also those that no unit gives, and with the ends of the pieces at every place."""
    monkeypatch.setattr(photons, "AT_ONCE", 1000)
    monkeypatch.setattr(photons, "CHUNK", 64)
    rng = np.random.default_rng(4)
    n = {"few": 5, "none": 0}.get(kind, 20_000)
    special = rng.random(n) < 0.05
    records = encode(np.sort(rng.integers(0, 40_000_000, n)), rng.integers(0, 1 << 15, n), np.where(special, rng.integers(1, 16, n), rng.integers(0, 5, n)), special)
    if kind == "only overflows":
        records = np.full(3000, SPECIAL | OVERFLOW << 25 | 1, np.uint32)
    if kind == "anything":
        records = rng.integers(0, 1 << 32, n, dtype=np.uint32)
    unit = {"model": "TimeHarp 260 P", "serial": "1", "record_type": 0x00010306, "resolution_ps": 25.0, "divider": 2, "sync_hz": 80_000_000, "line_marker": 1, "frame_marker": 0}
    (tmp_path / "scene").mkdir()
    details = {"pixels": 750, "lines": 400, "segments": [], "unit": unit, "inputs": [0, None], "channels": ["ch525", "ch610"], "line_offset": 0, "shift_us": 0.0,
               "digitizer": {"start_delay": 10, "samples_per_pixel": 2, "sample_rate_mhz": 100.0}, "scan": scene(tmp_path / "scene")[1].to_dict()}
    path = tmp_path / "S1-T7_photons.ptu"
    w = ptu.PtuWriter(path, unit, details)
    w.write(records)
    w.close()
    if kind == "cut off":
        path.write_bytes(path.read_bytes()[:-3])
    made = whole("S1-T7", [tmp_path], tmp_path / "out", ".h5" if kind == "few" else ".nwb")
    with h5py.File(made) as f:
        g = f["general/pyris/originals/S1-T7_photons.ptu"]
        assert g.attrs["kept"] == "photons" and np.isnan(f["acquisition/photons"].attrs["starting_time"])
    if n and kind != "only overflows":
        with h5py.File(made, "r+") as f:
            f["acquisition/photons/arrival_step"][3] ^= 1
        assert not all(combine.check(made).values())


def test_photons_of_another_program_stay_as_they_are(tmp_path):
    (tmp_path / "S1-T7_photons.ptu").write_bytes(b"PQTTTR\0\0something else")
    made = whole("S1-T7", [tmp_path], tmp_path / "out")
    with h5py.File(made) as f:
        assert f["general/pyris/originals/S1-T7_photons.ptu"].attrs["kept"] == "whole"
    assert photons.first_in(made) is None and photons.first_in(tmp_path / "no.nwb") is None


# ------------------------------------------------------------------ fibre photometry
def test_photometry_with_a_detector(tmp_path):
    folder = tmp_path / "raw"
    folder.mkdir()
    lights = photometry(folder)
    with open(folder / "S1-T5.ach", "a") as f:
        f.write('pyris.photometry.detector = "FiberPhotometry"\npyris.photometry.light0.power_mw = "2.5"\npyris.photometry.light1.power_mw = "set by hand"\n')
    made = whole("S1-T5", [folder], tmp_path / "out")
    with NWBHDF5IO(str(made), "r") as io:
        f = io.read()
        table = f.lab_meta_data["fiber_photometry"].fiber_photometry_table
        assert len(table) == 2
        for k, (light, nm) in enumerate((("405 nm", 405), ("561 nm", 560.5))):
            s = f.acquisition[f"photometry_{light.replace(' ', '_')}"]
            assert type(s).__name__ == "FiberPhotometryResponseSeries" and np.allclose(s.data[:], lights[light][1]) and np.allclose(s.timestamps[:], lights[light][0] - 2, atol=1e-3)
            assert list(s.fiber_photometry_table_region.data[:]) == [k] and table["excitation_wavelength_in_nm"][k] == nm
            assert table["photodetector"][k].name == "FiberPhotometry" and table["excitation_source"][k].power_in_W == (0.0025 if k == 0 else None)
        assert "Control light" in table["notes"][0] and "Control light" not in table["notes"][1] and np.isnan(table["emission_wavelength_in_nm"][0])
    assert "FiberPhotometryResponseSeries" in without_pyris(made, "print([type(s).__name__ for s in f.acquisition.values()])")


def test_fibers_before_a_camera(fiber_engine, tmp_path):  # noqa: F811
    import time
    e = fiber_engine
    e.set_fibers([*e.fibers[:3], type(e.fibers[0])("dark", 440, 660, 15, number=9, is_background=True)])
    e.start_recording()
    wait_fibers(e, lambda: e.state != "idle")
    time.sleep(1)
    e.end_recording() if hasattr(e, "end_recording") else e.stop()
    wait_fibers(e, lambda: e.state == "idle")
    folder = Path(e.cfg["save_folder"])
    tif, = folder.glob("*.tif")
    made = whole(tif.stem, [folder], tmp_path / "out")
    with h5py.File(tif.with_name(f"{tif.stem}_aux.h5")) as f:
        values = f["roi_traces/values"][()]
    with NWBHDF5IO(str(made), "r") as io:
        f = io.read()
        s = f.acquisition["fiber_traces"]
        rows = s.fiber_photometry_table_region.data[:]
        table = s.fiber_photometry_table_region.table
        assert np.array_equal(s.data[:], values) and s.rate == 50 and [table["optical_fiber"][int(k)].name for k in rows] == ["fiber f0", "fiber f2", "fiber f3", "fiber dark"]
        assert set(table["excitation_wavelength_in_nm"][:]) == {595} and table["photodetector"][0].name == "simulated camera"
        assert [("no fibre" in n) for n in table["notes"][:]] == [False, False, False, True]


# ------------------------------------------------------------------ the EEG of a person
def test_the_eeg_of_a_person(person, tmp_path):  # noqa: F811
    e, raw, records = person
    (r,) = e.recordings
    made = whole(r["base"], [raw, records], tmp_path / "out")
    data = np.fromfile(raw / f"{r['base']}_EEG.dat", "<f4").reshape(-1, 9)
    with NWBHDF5IO(str(made), "r") as io:
        f = io.read()
        s, other = f.acquisition["EEG"], f.acquisition["EEG_inputs"]
        assert type(s).__name__ == "ScalpElectricalSeries" and isinstance(s, __import__("pynwb").ecephys.ElectricalSeries)
        assert np.array_equal(s.data[:], data[:, :8]) and np.array_equal(other.data[:, 0], data[:, 8]) and s.conversion == 1e-6
        assert list(s.electrodes.table["label"][:]) == ["Fp1", "Fp2", "C3", "C4", "P3", "P4", "O1", "O2"] and set(s.electrodes.table["reference"][:]) == {"A1"}
        assert (s.reference, s.ground) == ("A1", "Fpz") and set(s.electrodes.table["location"][:]) == {"scalp"}
        assert s.starting_time == other.starting_time and s.rate == other.rate == pytest.approx(250, rel=1e-3)
    assert "ScalpElectricalSeries" in without_pyris(made, "print(type(f.acquisition['EEG']).__mro__)")
    from pyris.engine.formats import nwb
    sources, problems = nwb.signals_of(made)
    eeg = next(x for x in sources if x.kind == "EEG")
    assert not problems and [n for n, _ in eeg.channels] == ["Fp1", "Fp2", "C3", "C4", "P3", "P4", "O1", "O2"]


def test_electrodes_of_an_animal_stay_a_plain_series(tmp_path):
    folder = tmp_path / "raw"
    folder.mkdir()
    ephys(folder, "S1-T5")
    made = whole("S1-T5", [folder], tmp_path / "out")
    with h5py.File(made) as f:
        assert f["acquisition/patch"].attrs["neurodata_type"] == "TimeSeries"


def test_photons_are_a_file_of_the_recording(tmp_path):
    """They were left out: since the data viewer opens .ptu files they counted as images of another program."""
    names = ["S1-T7_photons.ptu", "S1-T7_photons_2.ptu"]
    for n in (*names, "S1-T7_ch525.bin", "S1-T70_photons.ptu"):
        (tmp_path / n).write_bytes(b"")
    assert {p.name for p in recorded_files.files_of("S1-T7", [tmp_path])} == {*names, "S1-T7_ch525.bin"}
    assert {recorded_files.base_of(n) for n in names} == {"S1-T7"} and recorded_files.what_is(names[1]) == "Photons with their arrival times"


def test_every_field_is_described():
    import yaml
    from pyris.engine import nwbtypes
    text = yaml.safe_load(Path(nwbtypes.__file__).with_name("ndx-pyris.extensions.yaml").read_text(encoding="utf-8"))
    for t in text["groups"]:
        for x in (t, *t.get("attributes", ()), *t.get("datasets", ()), *(a for d in t.get("datasets", ()) for a in d.get("attributes", ()))):
            assert len(x["doc"]) > 5, x
    assert set(types()) == {t["neurodata_type_def"] for t in text["groups"]}
