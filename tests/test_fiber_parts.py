"""The parts of the fiber photometry engine without any device: protocols, fiber sets, traces, scan, files. Mostly the tests of FiberQuest."""

import json
import shutil
from datetime import datetime

import h5py
import numpy as np
import pytest
import tifffile

from pyris.engine.fiber import fiber_sets, fiberfile as files, protocol as p
from pyris.engine.fiber.aligned import TrialStore, trial_dff
from pyris.engine.fiber.scan import FiberScan, apply_affine, find_peak, fit_affine
from pyris.engine.fiber.traces import Roi, roi_means

CAMERA = {"exposure_ms": 11.0, "roi_x": 400, "binning": 1}


def test_tif_round_trip(tmp_path):
    rng = np.random.default_rng(0)
    frames = rng.integers(0, 65535, (5, 6, 4), dtype=np.uint16)  # 5 frames, 6 high, 4 wide
    path = tmp_path / "movie.tif"

    writer = files.TifWriter(path, fps=50)
    for frame in frames:
        writer.write(frame)
    writer.close()
    writer.close()  # closing twice is fine

    assert writer.n_frames == 5
    assert np.array_equal(files.read_tif(path), frames)


def test_tif_header_says_how_it_was_recorded(tmp_path):
    path = tmp_path / "movie.tif"
    writer = files.TifWriter(path, fps=50, acquisition_start="2026-12-21T14:43:40.123")
    writer.write(np.zeros((3, 3), dtype=np.uint16))
    writer.write(np.zeros((3, 3), dtype=np.uint16))
    writer.close()

    header = files.read_tif_header(path)
    assert header["technique"] == "fiber_photometry"
    assert header["fps"] == 50.0
    assert header["acquisition_start"] == "2026-12-21T14:43:40.123"
    assert header["software"].startswith("pyRIS")

    with tifffile.TiffFile(path) as tif:
        assert tif.is_bigtiff
        # Plain JSON in the standard tag of the first page, nothing on the others.
        assert set(json.loads(tif.pages[0].description)) == {"technique", "fps", "acquisition_start"}
        assert tif.pages[1].description == ""
        assert tif.pages[0].dtype == np.uint16


def test_tif_start_time_is_local_time_without_a_time_zone(tmp_path):
    path = tmp_path / "movie.tif"
    writer = files.TifWriter(path, fps=50)
    writer.write(np.zeros((3, 3), dtype=np.uint16))
    writer.close()
    text = files.read_tif_header(path)["acquisition_start"]
    start = datetime.fromisoformat(text)
    assert start.tzinfo is None and len(text) == len("2026-12-21T14:43:40.123")
    assert abs((datetime.now() - start).total_seconds()) < 60


def test_tif_is_complete_while_still_open(tmp_path):
    # Like a program that crashes: the file is never closed, a copy of it must be a movie.
    path = tmp_path / "movie.tif"
    writer = files.TifWriter(path, fps=50)
    writer.write(np.full((3, 3), 7, dtype=np.uint16))
    writer.write(np.full((3, 3), 8, dtype=np.uint16))
    copy = tmp_path / "copy.tif"
    shutil.copy(path, copy)
    writer.close()
    movie = files.read_tif(copy)
    assert movie.shape == (2, 3, 3) and movie[1, 0, 0] == 8
    assert files.read_tif_header(copy)["fps"] == 50.0


def test_tif_without_frames_is_an_empty_movie(tmp_path):
    path = tmp_path / "movie.tif"
    files.TifWriter(path, fps=50).close()
    assert files.read_tif(path).shape[0] == 0
    assert files.read_tif_header(path) == {}


def test_config_h5_holds_everything(tmp_path):
    rois = [
        Roi("fiber 1", 10.5, 20.25, 8.0, color="#4dd0e1", number=3),
        Roi("background, far", 100.0, 5.0, 12.5, is_background=True, number=1),
    ]
    path = tmp_path / "S1-T7_config.h5"
    files.write_config_h5(
        path, "S1-T7", 50, "2026-12-21T14:43:40.123", CAMERA, "camera X",
        "internal", "cable A", rois,
        sections={
            "galvo_calibration": {"summary": "ok", "x_v": [0.1, float("nan")], "fit": np.eye(2)},
            "protocol": {"seed": 4, "tables": {"trials": {"trial": [1, 2], "name": ["a", "b"]}}},
            "settings": {"hardware": {"board": "simulated"}, "presets": [1.0, 2.5]},
            "empty": {},
        },
    )
    values = files.read_h5(path)
    assert values["stack_name"] == "S1-T7" and values["technique"] == "fiber_photometry"
    assert values["fps"] == 50.0 and values["acquisition_start"] == "2026-12-21T14:43:40.123"
    assert values["movie_file"] == "S1-T7.tif" and values["aux_file"] == "S1-T7_aux.h5"
    assert values["frames_saved"] == 0 and not values["finished"]
    assert values["trigger_mode"] == "internal" and values["fiber_set"] == "cable A"
    assert {k: values["camera"][k] for k in CAMERA} == CAMERA
    assert values["camera"]["camera_model"] == "camera X"
    assert files.rois_from_config(values) == rois
    assert values["galvo_calibration"]["summary"] == "ok"
    assert np.isnan(values["galvo_calibration"]["x_v"][1])
    assert values["galvo_calibration"]["fit"].shape == (2, 2)
    assert values["protocol"]["seed"] == 4
    assert values["protocol"]["trials"]["name"] == ["a", "b"]
    assert list(values["protocol"]["trials"]["trial"]) == [1, 2]
    assert values["settings"]["hardware"]["board"] == "simulated"
    # True and false are saved as 1 and 0, which MATLAB reads as numbers.
    with h5py.File(path, "r") as f:
        assert f.attrs["finished"].dtype == np.uint8
        assert f["rois/is_background"].dtype == np.uint8
    assert "empty" not in values

    files.finish_config_h5(path, 123, 2)
    values = files.read_h5(path)
    assert values["frames_saved"] == 123 and values["frames_dropped"] == 2 and values["finished"]
    assert "acquisition_end" in values

    # Never replaces a file that exists.
    with pytest.raises(OSError):
        files.write_config_h5(path, "S1-T7", 50, "", {}, "x")


def test_config_h5_accepts_a_settings_dictionary_and_no_rois(tmp_path):
    path = tmp_path / "config.h5"
    files.write_config_h5(path, "S1-T1", 50, "", {"exposure_ms": 5.0, "odd": None}, "some camera")
    values = files.read_h5(path)
    assert values["camera"]["exposure_ms"] == 5.0
    assert files.rois_from_config(values) == []


def test_aux_h5_signals_are_described(tmp_path):
    rois = [Roi("a", 1, 1, 1, number=1), Roi("b", 2, 2, 1, number=2)]
    path = tmp_path / "S1-T7_aux.h5"
    writer = files.AuxWriter(path, "S1-T7", 50, "2026-12-21T14:43:40.123", rois)
    writer.write(100.0, {"camera_frame_number": 1, "camera_time_s": 0.5}, [1.5, 2.0])
    writer.write(100.02, {}, [3.0, float("nan")])
    writer.close()
    writer.close()  # closing twice is fine
    assert writer.n_rows == 2

    with h5py.File(path, "r") as f:
        assert f.attrs["stack_name"] == "S1-T7"
        assert f.attrs["config_file"] == "S1-T7_config.h5"
        for name in [
            "frames/computer_time_s", "frames/camera_frame_number", "frames/camera_time_s",
            "roi_traces/values",
        ]:
            signal = f[name]
            assert signal.shape[0] == 2
            assert signal.attrs["description"] and signal.attrs["unit"]
            assert signal.attrs["sampling_rate_hz"] == 50.0
        assert np.allclose(f["frames/computer_time_s"][()], [0.0, 0.02])
        assert f["frames/camera_frame_number"][()].tolist() == [1, -1]
        assert f["frames/camera_time_s"][0] == 0.5 and np.isnan(f["frames/camera_time_s"][1])
        values = f["roi_traces/values"]
        assert values.shape == (2, 2) and values[0].tolist() == [1.5, 2.0]
        assert list(values.attrs["roi_names"]) == ["a", "b"]
        assert values.attrs["roi_numbers"].tolist() == [1, 2]


def test_aux_h5_writes_while_recording(tmp_path, monkeypatch):
    monkeypatch.setattr(files.AuxWriter, "WRITE_EVERY_S", 0.0)  # write every row at once
    writer = files.AuxWriter(tmp_path / "S1-T1_aux.h5", "S1-T1", 50, "", [])
    writer.write(1.0, {}, [])
    writer.write(1.1, {}, [])
    assert writer.n_rows == 2  # on disk before the file is closed
    writer.close()
    saved = files.read_h5(tmp_path / "S1-T1_aux.h5")
    assert saved["frames"]["computer_time_s"].shape == (2,)
    assert "roi_traces" not in saved  # no ROIs, no traces


def test_rois_round_trip(tmp_path):
    rois = [
        Roi("fiber 1", 10.5, 20.25, 8.0, color="#4dd0e1", number=3),
        Roi("background, far", 100.0, 5.0, 12.5, is_background=True, number=1),
    ]
    path = tmp_path / "rois.csv"
    fiber_sets.save_rois(path, rois)
    assert fiber_sets.load_rois(path) == rois
    assert path.read_text().splitlines()[0] == "name,x,y,radius,is_background,color,number"


def test_roi_file_without_color_column_still_loads(tmp_path):
    path = tmp_path / "old_rois.csv"
    path.write_text("name,x,y,radius,is_background\nfiber1,10,20,8,0\n")
    # No number column either: numbered in file order.
    assert fiber_sets.load_rois(path) == [Roi("fiber1", 10.0, 20.0, 8.0, number=1)]


def test_config_h5_is_finished_even_if_someone_reads_it(tmp_path):
    import threading

    path = tmp_path / "S1-T1_config.h5"
    files.write_config_h5(path, "S1-T1", 50, "", {}, "some camera")
    reader = h5py.File(path, "r")  # for example a viewer that has the file open
    threading.Timer(0.5, reader.close).start()
    files.finish_config_h5(path, 10)
    assert files.read_h5(path)["frames_saved"] == 10


ROIS = [
    Roi("fiber1", 10, 20, 5, color="#ff0000", number=1),
    Roi("background", 50, 60, 8, is_background=True, number=2),
]


def test_save_list_and_load(tmp_path):
    assert fiber_sets.list_fiber_sets(tmp_path / "missing") == []
    fiber_sets.save_fiber_set(tmp_path, "two fiber test", ROIS)
    fiber_sets.save_fiber_set(tmp_path, "Standard cable", ROIS[:1])
    assert fiber_sets.list_fiber_sets(tmp_path) == ["Standard cable", "two fiber test"]
    assert fiber_sets.load_fiber_set(tmp_path, "two fiber test") == ROIS


def test_saving_again_replaces_the_set(tmp_path):
    fiber_sets.save_fiber_set(tmp_path, "cable", ROIS)
    fiber_sets.save_fiber_set(tmp_path, "cable", ROIS[:1])
    assert fiber_sets.load_fiber_set(tmp_path, "cable") == ROIS[:1]
    assert [path.name for path in tmp_path.iterdir()] == ["cable.csv"]  # no old versions kept


def test_delete(tmp_path):
    fiber_sets.save_fiber_set(tmp_path, "a", ROIS)
    fiber_sets.save_fiber_set(tmp_path, "b", ROIS)
    fiber_sets.delete_fiber_set(tmp_path, "b")
    assert fiber_sets.list_fiber_sets(tmp_path) == ["a"]
    fiber_sets.delete_fiber_set(tmp_path, "b")  # deleting twice is not an error


def test_bad_names_are_refused(tmp_path):
    for name in ["", "  ", "a/b", "..\\x", ".hidden", "what?"]:
        with pytest.raises(ValueError):
            fiber_sets.save_fiber_set(tmp_path, name, ROIS)


def test_sets_are_kept_in_sensor_pixels(tmp_path):
    # Drawn on the 160 x 400 region in the middle of a 1200 x 1200 sensor.
    recorded = (400, 520, 1)
    fiber_sets.save_fiber_set(tmp_path, "cable", ROIS, region=recorded)
    in_file = fiber_sets.load_fiber_set(tmp_path, "cable")
    assert (in_file[0].x, in_file[0].y, in_file[0].radius) == (410, 540, 5)
    # The same set on the same region, and on the full frame.
    assert fiber_sets.load_fiber_set(tmp_path, "cable", region=recorded) == ROIS
    full = fiber_sets.load_fiber_set(tmp_path, "cable", region=(0, 0, 1))
    assert (full[0].x, full[0].y) == (410, 540)
    # With 2 x 2 binning everything is half as large.
    binned = fiber_sets.load_fiber_set(tmp_path, "cable", region=(400, 520, 2))
    assert (binned[0].x, binned[0].y, binned[0].radius) == (5, 10, 2.5)


def test_older_sets_without_the_note_load_as_they_are(tmp_path):
    fiber_sets.save_fiber_set(tmp_path, "old", ROIS)
    assert fiber_sets.load_fiber_set(tmp_path, "old", region=(400, 520, 1)) == ROIS


def test_roi_means_on_known_frame():
    frame = np.zeros((50, 60), dtype=np.uint16)
    frame[:, 30:] = 100  # right half bright
    rois = [
        Roi("left", x=10, y=25, radius=5),
        Roi("right", x=45, y=25, radius=5),
        Roi("outside", x=500, y=500, radius=5),
        Roi("on the edge", x=29.5, y=25, radius=4),  # half dark, half bright
    ]
    means = roi_means(frame, rois)
    assert means.shape == (4,)
    assert means[0] == 0
    assert means[1] == 100
    assert np.isnan(means[2])
    assert means[3] == 50


def test_roi_uses_pixels_inside_the_circle_only():
    frame = np.zeros((21, 21), dtype=np.uint16)
    frame[10, 10] = 90
    # radius 1 around (10, 10): the centre pixel and its 4 neighbours
    assert roi_means(frame, [Roi("r", 10, 10, 1)])[0] == 90 / 5


def test_roi_partly_outside_the_frame():
    frame = np.full((20, 20), 7, dtype=np.uint16)
    assert roi_means(frame, [Roi("corner", 0, 0, 5)])[0] == 7


def test_no_rois():
    assert roi_means(np.zeros((5, 5), dtype=np.uint16), []).shape == (0,)


def make_store():
    store = TrialStore(n_before=5, n_after=10, max_trials=2)
    store.reset(2)
    return store


def samples(first, last):
    frames = np.arange(first, last + 1)
    values = np.column_stack([frames * 1.0, frames * 2.0])
    return frames, values


def test_trial_is_cut_around_the_trigger_once_all_samples_are_here():
    store = make_store()
    assert store.add_samples(*samples(1, 25)) == 0
    assert store.add_trigger(20, 2.0) == 0  # frames after the trigger are still missing
    assert store.add_samples(*samples(26, 30)) == 1
    trials = store.trials(2.0)
    assert trials.shape == (1, 16, 2)
    assert trials[0, 0, 0] == 15 and trials[0, 5, 0] == 20 and trials[0, -1, 0] == 30
    assert list(store.time_axis()[[0, 5, -1]]) == [-5, 0, 10]
    assert store.powers() == [2.0]


def test_trials_are_grouped_by_power_and_the_oldest_are_forgotten():
    store = make_store()
    store.add_samples(*samples(1, 200))
    for frame, power in [(20, 1.0), (40, 2.0), (60, 1.0), (80, 1.0)]:
        store.add_trigger(frame, power)
    assert store.powers() == [1.0, 2.0]
    assert store.trials(2.0).shape[0] == 1
    kept = store.trials(1.0)
    assert kept.shape[0] == 2  # max_trials
    assert list(kept[:, 5, 0]) == [60, 80]


def test_trial_with_missing_samples_is_not_used():
    store = make_store()
    store.add_samples(*samples(1, 18))
    store.add_samples(*samples(22, 40))  # frames 19 to 21 never arrived
    assert store.add_trigger(20, 1.0) == 0
    assert store.add_trigger(3, 1.0) == 0  # starts before the first sample
    assert store.powers() == []


def test_camera_restart_forgets_everything():
    store = make_store()
    store.add_samples(*samples(1, 50))
    store.add_trigger(20, 1.0)
    store.add_samples(*samples(1, 5))
    assert store.powers() == []


def test_trial_dff_subtracts_the_offset_and_uses_the_time_before_the_trigger():
    trials = np.full((1, 6, 1), 300.0)
    trials[0, 3:, 0] = 400.0
    result = trial_dff(trials, n_before=3, offset=100)
    assert np.allclose(result[0, :3, 0], 0.0)
    assert np.allclose(result[0, 3:, 0], 0.5)  # (300 - 200) / 200


FIBERS = {1: "V1 left", 2: "V1 right", 3: "empty"}


def example():
    conditions = p.fill_combinations([(1, "V1 left"), (2, "V1 right")], [1, 5])
    return p.Protocol(name="test", blocks=5, conditions=conditions)


def test_fill_combinations_gives_one_row_per_combination():
    rows = p.fill_combinations([(1, "a"), (2, "b"), (3, "c")], [1, 5])
    assert len(rows) == 6
    assert rows[0] == p.Condition(1, "a", 1.0)


def test_save_and_load_give_the_same_protocol(tmp_path):
    protocol = example()
    p.save_protocol(tmp_path, protocol)
    assert p.list_protocols(tmp_path) == ["test"]
    assert p.load_protocol(tmp_path, "test") == protocol
    p.delete_protocol(tmp_path, "test")
    assert p.list_protocols(tmp_path) == []


def test_unreadable_file_is_refused():
    with pytest.raises(ValueError):
        p.protocol_from_dict({"conditions": [{"fiber": 1}]})
    with pytest.raises(ValueError):
        p.protocol_from_dict({"blocks": "many"})


def test_good_protocol_has_no_problems():
    assert p.check_protocol(example(), FIBERS, max_power_mw=75) == []


def test_checks_find_the_problems():
    protocol = example()
    protocol.conditions.append(p.Condition(9, "gone", 1))
    protocol.conditions.append(p.Condition(1, "V1 left", 100))
    protocol.stim_ms = 5
    protocol.post_max_ms = 10
    texts = " ".join(x.text for x in p.check_protocol(protocol, FIBERS, max_power_mw=75))
    assert "fiber 9 is not in the fiber set" in texts
    assert "above the laser limit" in texts
    assert "shorter than one frame" in texts
    assert "longest post time" in texts


def test_changed_fiber_name_is_a_warning_only():
    protocol = example()
    problems = p.check_protocol(protocol, {1: "renamed", 2: "V1 right"}, max_power_mw=75)
    assert problems and not p.has_errors(problems)


def test_fiber_not_found_by_the_scan_is_an_error():
    problems = p.check_protocol(example(), FIBERS, max_power_mw=75, found_fibers={1})
    assert p.has_errors(problems)


def test_every_block_has_each_condition_once():
    protocol = example()
    schedule = p.make_schedule(protocol, seed=1)
    assert len(schedule.trials) == 20
    for block in range(1, 6):
        in_block = [t.condition for t in schedule.trials if t.block == block]
        assert sorted(in_block, key=repr) == sorted(protocol.conditions, key=repr)


def test_same_seed_gives_the_same_schedule():
    protocol = example()
    assert p.make_schedule(protocol, seed=7) == p.make_schedule(protocol, seed=7)
    assert p.make_schedule(protocol, seed=7) != p.make_schedule(protocol, seed=8)


def test_times_are_laid_out_in_frames():
    protocol = example()
    schedule = p.make_schedule(protocol, seed=3)
    first = schedule.trials[0]
    assert first.start_frame == 1500  # 30 s baseline at 20 ms per frame
    assert first.stim_frame == 1600  # 2 s pre
    assert first.stim_frames == 50  # 1 s of one pulse per frame
    frame = first.start_frame
    for trial in schedule.trials:
        assert trial.start_frame == frame
        assert 150 <= trial.post_frames <= 300
        frame += 100 + trial.stim_frames + trial.post_frames
    assert schedule.total_frames == frame + 1500
    posts = {t.post_frames for t in schedule.trials}
    assert len(posts) > 5  # really random


def test_never_the_same_fiber_twice_in_a_row():
    protocol = example()
    protocol.never_same_fiber_twice = True
    protocol.blocks = 30
    fibers = [t.condition.fiber for t in p.make_schedule(protocol, seed=5).trials]
    assert all(a != b for a, b in zip(fibers, fibers[1:]))


def test_never_twice_with_one_fiber_is_refused():
    protocol = p.Protocol(
        blocks=2,
        never_same_fiber_twice=True,
        conditions=p.fill_combinations([(1, "a")], [1, 5]),
    )
    assert p.has_errors(p.check_protocol(protocol, {1: "a"}, max_power_mw=75))
    with pytest.raises(ValueError):
        p.make_schedule(protocol, seed=1)


def test_schedule_table():
    schedule = p.make_schedule(example(), seed=2)
    table = p.schedule_table(schedule)
    assert list(table) == [
        "trial", "block", "fiber", "name", "power_mw", "start_frame", "stim_frame",
        "stim_frames", "post_frames",
    ]
    assert all(len(column) == 20 for column in table.values())
    assert table["trial"] == list(range(1, 21))


def test_find_peak_gives_the_centre_of_a_flat_blob():
    x_values = np.linspace(-1, 1, 21)
    y_values = np.linspace(-1, 1, 21)
    grid_x, grid_y = np.meshgrid(x_values, y_values)
    rng = np.random.default_rng(1)
    fiber_map = 100 + rng.normal(0, 1, grid_x.shape)
    fiber_map[np.hypot(grid_x - 0.3, grid_y + 0.4) < 0.25] += 200
    peak = find_peak(x_values, y_values, fiber_map)
    assert peak["found"]
    assert abs(peak["x_v"] - 0.3) < 0.03 and abs(peak["y_v"] + 0.4) < 0.03
    assert 0.15 < peak["half_width_v"] < 0.35
    # A map with noise only has no fiber.
    assert not find_peak(x_values, y_values, 100 + rng.normal(0, 1, grid_x.shape))["found"]
    assert not find_peak(x_values, y_values, np.full(grid_x.shape, np.nan))["found"]


def test_fit_affine():
    volts = np.array([[0, 0], [1, 0], [0, 1], [1, 1]])
    true_matrix = np.array([[300.0, -15.0, 600.0], [15.0, 300.0, 590.0]])
    pixels = apply_affine(true_matrix, volts)
    matrix, error = fit_affine(volts, pixels)
    assert np.allclose(matrix, true_matrix) and error < 1e-6
    assert fit_affine(volts[:2], pixels[:2]) == (None, None)  # too few
    assert fit_affine([[0, 0], [1, 1], [2, 2]], [[0, 0], [1, 1], [2, 2]]) == (None, None)  # one line


def test_a_scan_that_is_stopped_keeps_what_it_has_seen():
    scan = FiberScan([Roi("a", 0, 0, 5, number=1)], (0, 0, 1), {"centre_v": [0, 0], "half_width_v": 1, "points": 10, "fine_points": 9}, 5)
    volts = scan.next_volts()
    assert len(volts) == 100 and np.abs(np.diff(volts, axis=0)).sum(axis=1).max() < 0.3  # small steps only
    near = np.hypot(volts[:, 0] + 0.5, volts[:, 1] + 0.5) < 0.3
    scan.add(-1, [[999]])  # the background frame
    scan.add(0, np.where(near, 300, 100)[:80, None])
    result = scan.finish("Stop was pressed")
    assert result["fibers"][0]["found"] and abs(result["fibers"][0]["x_v"] + 0.5) < 0.1 and not result["finished"]
    with pytest.raises(ValueError, match="limits"):
        FiberScan([], (0, 0, 1), {"centre_v": [4.5, 0], "half_width_v": 1, "points": 10, "fine_points": 9}, 5)


@pytest.mark.parametrize("laser, label", [
    ({"name": "OBIS 594"}, "OBIS 594 nm"),
    ({"name": "Coherent OBIS 473", "wavelength_nm": 473}, "Coherent OBIS 473 nm"),
    ({"name": "Coherent OBIS 473 nm"}, "Coherent OBIS 473 nm"),
    ({"name": "Blue laser", "wavelength_nm": 473}, "Blue laser 473 nm"),
    ({"name": "Blue laser"}, "Blue laser"),
    ({}, "Laser"),
])
def test_the_laser_is_shown_with_its_wavelength(laser, label):
    from pyris.engine.optics import laser_label
    assert laser_label({"laser": laser}) == label


def test_the_times_of_a_shutter_are_kept():
    from types import SimpleNamespace

    from pyris.engine.fiber import stimulation
    sched = SimpleNamespace(sample_rate_hz=100_000, exposure_ticks=1100, exposing_ticks=1100 + 329, cycle_ticks=2500)  # 11 ms at 40 Hz
    cfg = {"fiber": {"margin_ms": 0.5, "pulse_ms": 5.0}, "laser": {"min_pulse_us": 20}}
    start, pulse, spare = stimulation.gap(sched, cfg)
    assert (start, pulse, spare) == (1454, 500, 521) and not stimulation.problems(sched, cfg)
    for times in ({}, {"shutter_open_ms": 3.0}, {"shutter_open_ms": 0, "shutter_close_ms": 4.0}):  # not all measured
        problem, = stimulation.problems(sched, {**cfg, "laser": {"min_pulse_us": 20, "switched_by": "shutter", **times}})
        assert "measure and enter" in problem
    cfg["laser"].update(switched_by="shutter", shutter_open_ms=3.0, shutter_close_ms=4.0)
    assert stimulation.gap(sched, cfg) == (start, pulse, spare - 400) and not stimulation.problems(sched, cfg)
    cfg["laser"]["shutter_open_ms"] = 6.0  # longer than the pulse: it would never be fully open
    problem, = stimulation.problems(sched, cfg)
    assert "(6 ms)" in problem and "open fully" in problem
    cfg["laser"].update(shutter_open_ms=3.0, shutter_close_ms=6.0)
    assert "shutter closing 6 ms" in stimulation.problems(sched, cfg)[0]


def test_each_trial_is_in_the_movie_where_its_stimulation_starts():
    """A recording of several movies: every trial once, with frames that count from the start of its movie."""
    schedule = p.make_schedule(example(), seed=2)
    whole = p.schedule_table(schedule)
    first_stim = whole["stim_frame"][3]  # so one movie begins with the first pulse of a trial, whose pre time is in the movie before
    bounds = [0, first_stim, first_stim + 1, first_stim + 1500, schedule.total_frames]
    movies = [p.schedule_table(schedule, a, b - a) for a, b in zip(bounds, bounds[1:])]
    assert [n for m in movies for n in m["trial"]] == whole["trial"] and [len(m["trial"]) for m in movies[:2]] == [3, 1]
    for a, m in zip(bounds, movies):
        for i, n in enumerate(m["trial"]):
            assert (m["stim_frame"][i] + a, m["start_frame"][i] + a) == (whole["stim_frame"][n - 1], whole["start_frame"][n - 1])
            assert (m["fiber"][i], m["power_mw"][i]) == (whole["fiber"][n - 1], whole["power_mw"][n - 1])
    assert movies[1]["stim_frame"] == [0] and movies[1]["start_frame"][0] < 0


@pytest.mark.parametrize("name", ["baseline_before_ms", "baseline_after_ms", "pre_ms", "post_min_ms"])
def test_no_time_at_all_is_allowed_but_not_less(name):
    protocol = example()
    setattr(protocol, name, 0)
    assert not p.has_errors(p.check_protocol(protocol, FIBERS, max_power_mw=75))
    setattr(protocol, name, -1)
    assert p.has_errors(p.check_protocol(protocol, FIBERS, max_power_mw=75))
