"""Volumes with a tunable lens or a piezo on a setup with cameras, and an image splitter in front of a camera. Imitated devices only."""

import copy

import numpy as np
import pytest

from pyris.engine import focus, splitter
from pyris.engine.config import DEFAULTS, complete, load_config
from pyris.engine.engine import Engine
from pyris.engine.nwbmovie import Images, NwbWriter
from pyris.engine.playback import Movie, Recording, find_recordings, open_movie
from pyris.engine.timing import AcqParams, SensorModel, solve
from pyris.engine.waveforms import ExposureClocked, Generator, OutputLines
from pyris.engine.widfile import WidReader, read_wii, write_wii


def new():
    return complete(copy.deepcopy(DEFAULTS))


def volumes(cfg, **more):
    cfg["focus"].update(analog_line="ao2", um_per_v=50.0, min_v=0.0, max_v=5.0, settle_ms=4.0, planes=4, from_um=0.0, to_um=150.0, **more)
    return cfg


# ------------------------------------------------------------------ the planes
def test_planes_and_their_voltages():
    s = focus.steps(volumes(new()))
    assert s.um == (0, 50, 100, 150) and s.volts == (0, 1, 2, 3) and s.rest_v == 0
    cfg = volumes(new(), zero_v=2.0)
    cfg["focus"].update(um_per_v=-100.0)
    assert focus.steps(cfg).volts == (2.0, 1.5, 1.0, 0.5)


@pytest.mark.parametrize("change, words", [
    ({"to_um": 260.0}, "outside 0 to 5 V"), ({"from_um": -1.0}, "outside 0 to 5 V"), ({"zero_v": 6.0}, "outside"), ({"um_per_v": None}, "for 1 V"),
    ({"max_v": 12.0}, "no range"), ({"min_v": 5.0}, "no range"), ({"to_um": 0.0}, "same depth"), ({"settle_ms": 0.0}, "settle"), ({"planes": 0}, "planes")])
def test_what_does_not_fit_is_refused(change, words):
    cfg = volumes(new())
    cfg["focus"].update(change)
    errors, _ = focus.problems(cfg, True, [0])
    assert len(errors) == 1 and words in errors[0]


def test_a_setup_without_it_has_none():
    cfg = new()
    assert focus.steps(cfg) is None and focus.settle_s(cfg) == 0 and focus.problems(cfg, True, [0]) == ([], [])
    cfg["focus"]["planes"] = 9  # without an output it changes nothing
    assert AcqParams.from_config(cfg).focus_settle_s == 0


def test_refused_where_the_board_does_not_start_the_frames():
    cfg = volumes(new())
    assert "own clock" in focus.problems(cfg, False, [0])[0][0]
    cfg["board"]["frames_started_by"] = "camera"
    assert "own clock" in focus.problems(cfg, True, [0])[0][0]
    cfg["focus"].update(planes=1)  # it only stays at 0 µm
    assert focus.problems(cfg, False, [0])[0] == []


def test_its_output_is_not_that_of_a_galvo():
    cfg = volumes(new())
    cfg["focus"]["analog_line"] = "AO1"
    assert "galvo y" in focus.problems(cfg, True, [0])[0][0]
    cfg["hardware"]["opto"] = False
    assert focus.problems(cfg, True, [0])[0] == []


# ------------------------------------------------------------------ timing
MODES = [("separate", "minimal_crosstalk", "continuous"), ("separate", "sequential", "continuous"), ("separate", "simultaneous", "continuous"),
         ("separate", "simultaneous", "global"), ("single", "minimal_crosstalk", "continuous"), ("single", "simultaneous", "continuous"),
         ("multiplexed", "minimal_crosstalk", "continuous"), ("multiplexed", "sequential", "continuous")]


@pytest.mark.parametrize("channels, mode, led", MODES)
@pytest.mark.parametrize("delay_us", [0, 70])
def test_the_focus_stands_while_any_row_exposes(channels, mode, led, delay_us):
    """From the settling before the first row until the last row has ended: the voltage of one plane, in every frame."""
    cfg = volumes(new())
    cfg["acquisition"].update(channel_mode=channels, mode=mode, simultaneous_led=led, exposure_ms=3.0, roi=[0, 768, 2048, 512])
    cfg["sensor"]["trigger_delay_us"] = delay_us
    sensor = SensorModel.from_config(cfg)
    s = solve(AcqParams.from_config(cfg), sensor)
    assert s.ok, s.errors
    steps, n = focus.steps(cfg), 12
    gen = Generator(s, OutputLines.from_config(cfg), n, focus=steps)
    v = np.concatenate([gen.focus_v(a, min(777, gen.total_ticks - a)) for a in range(0, gen.total_ticks, 777)])  # in pieces, as the board asks for it
    settle, delay = 400, delay_us // 10
    line = 1  # the exposure begins up to one line later
    for k in range(n):
        for c in s.cameras:
            start = gen.preroll + k * s.cycle_ticks + c["trigger"]
            during = v[start - settle:start + delay + s.exposure_ticks + s.readout_ticks + line]
            assert (during == steps.volts[k % 4]).all(), (k, c)
    assert v[-1] == steps.rest_v and len(np.flatnonzero(np.diff(v))) == n


def test_it_is_as_fast_as_the_settling_allows():
    cfg = volumes(new())
    cfg["acquisition"].update(channel_mode="single", mode="simultaneous", exposure_ms=5.0)
    sensor = SensorModel.from_config(cfg)
    s = solve(AcqParams.from_config(cfg), sensor)
    assert s.cycle_s == pytest.approx(0.005 + sensor.readout_s(2048) + 0.004, abs=5e-5)
    cfg["acquisition"].update(enforce="fps", fps=200.0)
    assert not solve(AcqParams.from_config(cfg), sensor).ok


def test_one_depth_is_kept_until_the_last_row_has_ended():
    cfg = volumes(new())
    cfg["focus"].update(planes=1, from_um=100.0)
    s = solve(AcqParams.from_config(cfg), SensorModel.from_config(cfg))
    gen = Generator(s, OutputLines.from_config(cfg), 3, focus=focus.steps(cfg))
    v = gen.focus_v(0, gen.total_ticks)
    assert (v[:gen.preroll + gen.active_end] == 2).all() and v[-1] == 0


# ------------------------------------------------------------------ the board
def test_ni_board_has_it_as_its_last_output():
    from pyris.drivers.board.ni import NiBoard
    cfg = volumes(new())
    cfg["focus"]["zero_v"] = 0.5
    board = NiBoard(cfg)
    assert board._ao_names() == ["Dev1/ao0", "Dev1/ao1", "Dev1/ao2"]
    assert (board.focus_row(None, 0, 3) == 0.5).all()
    cfg["hardware"]["opto"] = False
    assert NiBoard(cfg)._ao_names() == ["Dev1/ao2"]


@pytest.mark.parametrize("opto", [True, False])
def test_what_the_ni_board_writes(monkeypatch, opto):
    """The analog task gets one row for each output, on the clock of the triggers; at rest the focus has the voltage of 0 µm."""
    from nidaqmx_checked import install

    from pyris.drivers.board.ni import NiBoard
    from test_ni_drivers import a_run, played, room, settings
    cfg = volumes(settings(opto=opto), zero_v=0.25)
    cfg["focus"].update(analog_line="ao3", to_um=100.0)
    cfg["board"]["camera_exposure_in"] = ["", ""]
    ni = install(monkeypatch, out_stream__total_samp_per_chan_generated=played(), out_stream__space_avail=room)
    b = NiBoard(cfg)
    b.open()
    still = [t for t in ni.made if t.channels[-1] == "Dev1/ao3"][-1]
    assert np.ravel(still.written[-1]).tolist() == ([*b.park, 0, 0.25] if opto else [0.25])
    gen = a_run(b, cfg, n_cycles=40, opto=opto)
    gen.focus, gen.exposure_log = focus.steps(cfg), ()
    ni.made.clear()
    b.run(gen)
    b._thread.join(30)
    assert not b.running and b.error is None
    ao = next(t for t in ni.made if t.name == "pyris_ao")
    out = np.concatenate(ao.written, axis=1)[:, :gen.total_ticks]
    assert ao.channels == ([f"Dev1/ao{k}" for k in range(4)] if opto else ["Dev1/ao3"])
    assert np.array_equal(out[-1], gen.focus_v(0, gen.total_ticks)) and set(out[-1].round(3)) == {0.25, 0.25 + 0.667, 0.25 + 1.333, 2.25} and out[-1][-1] == 0.25
    if opto:
        assert np.array_equal(out[:3], gen.chunk(0, gen.total_ticks)[1]) and out[2].max() == 1.0
    b.close()


# ------------------------------------------------------------------ the engine
@pytest.fixture
def make(tmp_path):
    engines = []

    def start(change):
        cfg = load_config(str(tmp_path / "none.yaml"))
        cfg.update(min_free_disk_gb=0, **{k: str(tmp_path / k) for k in ("save_folder", "test_stack_id_folder", "lost_frames_folder", "records_folder")})
        cfg["calibration"]["file"] = str(tmp_path / "calibration.yaml")
        cfg["acquisition"].update(roi=[0, 896, 2048, 256], binning=4, exposure_ms=5.0)
        cfg["storage"].update(online_compression=False, save_details=False)
        change(cfg)
        e = Engine(cfg)
        engines.append(e)
        e.wait_ready()
        return e
    yield start
    for e in engines:
        e.shutdown()


@pytest.mark.parametrize("nwb", [False, True])
def test_a_recording_has_whole_volumes_and_opens_plane_by_plane(make, nwb):
    def change(cfg):
        volumes(cfg)
        cfg["storage"]["record_nwb"] = nwb
        cfg["board"]["camera_exposure_in"] = ["PFI0", "PFI1"]
    e = make(change)
    assert not [w for w in e.plan().warnings if "exposure output" in w]
    fps = e.plan().fps
    info = e.start_recording(duration_s=22.7 / fps)
    e.show_plane(3)
    result = e.wait_idle(60)
    assert not result["problems"], result
    assert info["frames"] == 20
    if nwb:
        raw = Images(info["names"]["wid0"])
        wii, raw.frame = raw.info, lambda i: next(raw.rows([i], 0, raw.shape[0]))
    else:
        raw, wii = WidReader(info["names"]["wid0"]), read_wii(info["names"]["wii0"])
    assert (wii["Focus_planes"], wii["Focus_um"], wii["Focus_V"]) == ("4", "0;50;100;150", "0.0000;1.0000;2.0000;3.0000")
    assert len(raw) == 20
    entry = find_recordings([e.cfg["save_folder"]])[0]
    light = []
    for k in range(4):
        r = Recording({**entry, "layer": k})
        m = r.movies[0]
        assert (r.layers, m.layer, m.n, r.n) == (4, k, 5, 5) and m.fps == pytest.approx(fps / 4, rel=1e-3)
        assert (m.frame(2) == raw.frame(8 + k)).all()
        assert all((a == raw.frame(4 * i + k)[10:20]).all() for i, a in zip((1, 3), m.rows((1, 3), 10, 20)))
        light.append(m.frame(2).astype(float).mean())
    assert light == sorted(light, reverse=True) and light[0] > light[3] + 20  # the simulated sample is dimmer away from 0 µm


def test_files_begin_with_the_first_plane(make):
    def change(cfg):
        volumes(cfg)
        cfg["storage"].update(limit_file=True, max_file_min=9 / 60 / 20)
    e = make(change)
    e.start_recording(duration_s=1.5)
    job = e.job
    assert job["per_file"] % 4 == 0 and job["n_frames"] % 4 == 0 and job["n_files"] > 1
    assert not e.wait_idle(60)["problems"]


def test_shorter_than_a_volume_is_refused(make):
    e = make(volumes)
    assert [w for w in e.plan().warnings if "exposure output" in w]
    with pytest.raises(ValueError, match="one volume of 4 planes"):
        e.start_recording(duration_s=2 / e.plan().fps)
    e.cfg["focus"]["to_um"] = 1000.0
    with pytest.raises(ValueError, match="outside 0 to 5 V"):
        e.start_live()
    assert e.state == "idle"


def test_only_the_chosen_plane_is_on_the_screen():
    from pyris.engine.workers import PreviewFeeder

    class Shown:
        got = []

        def put(self, frame, counter, frame_no, at):
            self.got.append(frame_no)
    f = PreviewFeeder([Shown()], max_rate_hz=1e9)
    f.planes = (3, 1)
    import time
    for n in range(1, 13):
        f.offer(0, None, n, n)
        time.sleep(0.01)
    f.close()
    assert Shown.got == [2, 5, 8, 11]


# ------------------------------------------------------------------ image splitter
def test_halves_show_the_same_part():
    assert splitter.halves("left_right", 1024, [0, 0, 2048, 2048]) == ((0, 0, 2048, 1024), (0, 1024, 2048, 1024))
    assert splitter.halves("top_bottom", 1024, [0, 0, 2048, 2048], 2) == ((0, 0, 512, 1024), (512, 0, 512, 1024))
    # from column 200 to 1800: the second image has the columns 0 to 776 of the sample, the first one from 200 on
    (_, x0, _, w0), (_, x1, _, w1) = splitter.halves("left_right", 1024, [200, 0, 1600, 100])
    assert (x0, w0, w1) == (0, 576, 576) and 200 + x1 == 1024 + 200
    with pytest.raises(ValueError, match="same part"):
        splitter.halves("left_right", 1024, [896, 0, 256, 256])


def _file(tmp_path, roi, binning, layout="left_right", planes=1):
    from pyris.engine.widfile import WidWriter
    w, h = roi[2] // binning, roi[3] // binning
    # a pixel says where on the sensor it is
    x, y = np.meshgrid(np.arange(w) + roi[0] // binning, np.arange(h) + roi[1] // binning)
    path = tmp_path / "S1-T1_ch525.wid"
    out = WidWriter(path)
    for k in range(6):
        out.write(((x if layout == "left_right" else y) + 5000 * k).astype(np.uint16))
    out.close()
    write_wii(path.with_suffix(".wii"), 20, 5, roi, (h, w), {"Binning": binning, "Splitter": layout, "Splitter_border_px": 1024, "Splitter_names": "green;red",
                                                            **({"Focus_planes": planes} if planes > 1 else {})})
    return path


@pytest.mark.parametrize("layout", ["left_right", "top_bottom"])
def test_the_viewer_shows_two_channels_of_one_file(tmp_path, layout):
    roi = [100, 100, 1848, 1848]
    path = _file(tmp_path, roi, 4, layout)
    rec = Recording(find_recordings([tmp_path])[0])
    a, b = rec.movies
    assert [m.suffix for m in rec.movies] == ["ch525 green", "ch525 red"] and (a.height, a.width) == (b.height, b.width) and not rec.problems
    assert (b.frame(1).astype(int) - a.frame(1) == 256).all()  # the same place in the sample
    strip = [next(m.rows([2], 5, 9)) for m in rec.movies]
    assert all((s == m.frame(2)[5:9]).all() for s, m in zip(strip, rec.movies))
    assert (a.stamp, b.stamp) == (14, 0)
    again = open_movie(b.source)
    assert again.source == b.source and (again.frame(3) == b.frame(3)).all()
    assert b.sensor_region()[layout == "top_bottom"] == 1124 and Movie(path).width == 462


def test_two_images_of_every_plane(tmp_path):
    _file(tmp_path, [0, 0, 2048, 64], 4, planes=3)
    rec = Recording({**find_recordings([tmp_path])[0], "layer": 2})
    assert rec.layers == 3 and rec.n == 2 and len(rec.movies) == 2
    assert rec.movies[1].frame(1)[0, 0] == 256 + 5000 * 5


def test_both_in_one_nwb_file_as_in_a_wid(tmp_path):
    (tmp_path / "wid").mkdir()
    (tmp_path / "nwb").mkdir()
    wid = _file(tmp_path / "wid", [0, 0, 2048, 64], 4, planes=3)
    raw = WidReader(wid)
    info = read_wii(wid.with_suffix(".wii"))
    w = NwbWriter(tmp_path / "nwb" / "S1-T1_ch525.nwb", "ch525", raw.shape, len(raw), 20.0, info)
    for i in range(len(raw)):
        w.write(raw.frame(i))
    w.close()
    w.finish({"FrameRate": info["FrameRate"]})
    for k in range(3):
        a, b = (Recording({**find_recordings([tmp_path / kind])[0], "layer": k}).movies for kind in ("wid", "nwb"))
        assert len(a) == len(b) == 2
        for x, y in zip(a, b):
            assert (x.suffix, x.n, x.layers, x.layer, x.height, x.width) == (y.suffix, y.n, y.layers, y.layer, y.height, y.width)
            assert all((x.frame(i) == y.frame(i)).all() for i in range(x.n)) and (next(x.rows([1], 3, 9)) == next(y.rows([1], 3, 9))).all()
            assert (open_movie(y.source, k).frame(1) == x.frame(1)).all() and y.sensor_region() == x.sensor_region()


def test_a_region_that_cuts_one_image_off_is_refused(make):
    def change(cfg):
        cfg["splitter"]["layout"] = "left_right"
    e = make(change)
    assert e.plan().ok
    info = e.start_recording(duration_s=0.3)
    assert not e.wait_idle(60)["problems"]
    assert read_wii(info["names"]["wii0"])["Splitter_border_px"] == "1024"
    e.cfg["acquisition"]["roi"] = [896, 960, 256, 128]
    assert "same part" in e.plan().errors[0]


# ------------------------------------------------------------------ the window
def test_panel(make):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pyris.gui.focus_panel import FocusPanel
    e = make(volumes)
    p = FocusPanel(e)
    seen = []
    p.changed.connect(lambda: seen.append(copy.deepcopy(e.cfg["focus"])))
    p.update_state(e.plan())
    assert "volumes per second, 50.0 µm" in p.words.text() and p.shown.maximum() == 4
    p.shown.setValue(4)
    assert e.cfg["focus"]["shown"] == 4
    p.planes.setValue(2)
    p.last.setValue(20)
    p.update_state(e.plan())
    assert (seen[-1]["planes"], seen[-1]["to_um"], e.cfg["focus"]["shown"]) == (2, 20, 2) and len(p.fixed()) == 3
    p.planes.setValue(1)
    p.update_state(e.plan())
    assert "one depth" in p.words.text() and not p.last.isEnabled() and not p.shown.isEnabled()


def test_the_window_has_the_panel_only_with_an_output(make):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pyris.gui.main_window import MainWindow
    e = make(volumes)
    w = MainWindow(e)
    try:
        w.focus_steps.planes.setValue(3)
        assert w._sched.focus_ticks and "volumes per second" in w.focus_steps.words.text()
        w.focus_steps.last.setValue(900)
        assert "outside" in " ".join(w._sched.errors)
    finally:
        w.close()
    assert ExposureClocked.focus is None


def test_no_rig_of_the_lab_has_it():
    from pyris import drivers
    from pyris.engine.config import read_rig, rig_files
    for path in rig_files(drivers.REPO_ROOT / "rigs"):
        rig = read_rig(path)
        assert not (rig.get("focus") or {}).get("analog_line") and (rig.get("splitter") or {}).get("layout", "none") == "none", path


def test_settings_show_it_for_new_setups_only():
    from pyris import rigs
    from pyris.engine import config, newrig
    from pyris.gui.settings_page import default_sections
    ours = {"Focus steps", "Image splitter"}

    def shown(cfg):
        return ours & {s[0] for s in default_sections(cfg)}

    seen = 0
    for path in config.rig_files(rigs.RIG_FOLDER, "**/rig.yaml"):
        cfg = load_config(path)
        if cfg["rig"].get("engine", "widefield") == "widefield":
            seen += 1
            assert not shown(cfg), path
            cfg["focus"]["analog_line"] = "ao2"
            assert shown(cfg) == ours
    assert seen and shown(newrig.empty("widefield")) == ours
