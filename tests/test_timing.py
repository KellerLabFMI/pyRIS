from wfacq.engine.timing import AcqParams, Roi, SensorModel, solve, snap_roi

SENSOR = SensorModel()
ROI = Roi(424, 470, 1200, 1108)  # like the existing 1200 x 1107 recordings, made symmetric


def test_user_example_minimal_crosstalk_50hz():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, guard_s=1e-3, roi=ROI), SENSOR)
    assert s.ok, s.errors
    assert abs(s.fps - 50.0) < 1e-9
    assert s.cameras[1]["trigger"] == s.cycle_ticks // 2


def test_enforce_fps_gives_max_exposure():
    s = solve(AcqParams(mode="minimal_crosstalk", enforce="fps", fps=50, guard_s=1e-3, roi=ROI), SENSOR)
    assert s.ok and abs(s.exposure_s - 9e-3) < 1e-9


def test_minimal_crosstalk_leds_never_overlap_other_camera():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, guard_s=1e-3, roi=ROI), SENSOR)
    for cam in s.cameras:
        start = cam["trigger"]
        busy = (start, start + s.exposure_ticks + s.readout_ticks)  # any row of this camera exposing
        for led, wins in s.led_windows.items():
            if led == cam["led"]:
                continue
            for a, b in wins:
                assert b <= busy[0] or a >= busy[1], (cam, led, (a, b), busy)


def test_full_frame_minimal_crosstalk_refused_when_exposure_below_readout():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3), SENSOR)
    assert not s.ok


def test_simultaneous_matches_existing_100hz_data():
    s = solve(AcqParams(mode="simultaneous", enforce="fps", fps=100, roi=ROI), SENSOR)
    assert s.ok and s.exposure_s >= 9e-3


def test_led_rate_limit():
    tiny = Roi(0, 1000, 2048, 48)
    s = solve(AcqParams(mode="simultaneous", simultaneous_led="global", exposure_s=0.3e-3, roi=tiny), SENSOR)
    assert s.fps <= 1000 + 1e-9


def test_snap_roi_contains_drawing_and_is_symmetric():
    r = snap_roi(431, 300, 1195, 900, SENSOR, 2)
    assert r.x0 <= 431 and r.x0 + r.width >= 431 + 1195
    assert r.y0 + r.height / 2 == SENSOR.height / 2
    assert r.width % 8 == 0 and r.height % 4 == 0
