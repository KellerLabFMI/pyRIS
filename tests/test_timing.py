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


def test_full_frame_global_illumination_refused_when_exposure_below_readout():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, illumination="global"), SENSOR)
    assert not s.ok


def test_full_frame_auto_lights_first_row_start_to_last_row_end():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3), SENSOR)
    assert s.ok, s.errors
    assert s.illumination == "full"
    assert s.lit_ticks[0] == s.exposure_ticks


def _row_light(s, sensor, rows, jitter_s):
    """Seconds of each LED seen by each row of each channel's frame, from the real row timing:
    row k (from the sensor middle outwards) exposes [trigger + jitter + k * line, + exposure]."""
    rate = s.sample_rate_hz
    out = {}
    half_rows = rows // 2
    for cam in s.cameras:
        for k in (0, 1, half_rows // 2, half_rows - 2, half_rows - 1):
            t0 = cam["trigger"] / rate + jitter_s + k * sensor.line_time_s
            t1 = t0 + s.exposure_ticks / rate
            for led, wins in s.led_windows.items():
                tot = 0.0
                for n in (-1, 0, 1):  # neighbouring cycles too
                    for a, b in wins:
                        a_s, b_s = (a + n * s.cycle_ticks) / rate, (b + n * s.cycle_ticks) / rate
                        tot += max(0.0, min(t1, b_s) - max(t0, a_s))
                out[(cam["channel"], k, led)] = tot
    return out


def _check_rows(params, rows):
    s = solve(params, SENSOR)
    assert s.ok, s.errors
    for jitter in (0.0, 0.5 * SENSOR.line_time_s, SENSOR.line_time_s):
        light = _row_light(s, SENSOR, rows, jitter)
        for cam in s.cameras:
            own = [v for (ch, k, led), v in light.items() if ch == cam["channel"] and led == cam["led"]]
            other = [v for (ch, k, led), v in light.items() if ch == cam["channel"] and led != cam["led"]]
            assert max(own) - min(own) < 1e-9, (params.illumination, jitter, own)  # every row the same light
            assert abs(own[0] - s.lit_ticks[cam["channel"]] / s.sample_rate_hz) < 1e-9
            assert own[0] > 0
            assert all(v == 0 for v in other), (params.illumination, jitter, other)  # never the other LED
    return s


def test_minimal_crosstalk_every_row_same_light_and_no_other_led():
    for roi, rows in ((ROI, ROI.height), (None, SENSOR.height), (Roi(0, 1000, 2048, 48), 48)):
        for channels in ((), ((0, 0), (0, 1))):  # two cameras; one camera multiplexed
            for exposure in (2e-3, 9e-3, 15e-3):
                for illum in ("auto", "global", "full"):
                    p = AcqParams(mode="minimal_crosstalk", exposure_s=exposure, guard_s=1e-3, roi=roi,
                                  channels=channels, illumination=illum)
                    if illum == "global" and not solve(p, SENSOR).ok:
                        continue  # exposure not longer than the readout: refused, tested above
                    _check_rows(p, rows)
            for fps in (20, 40):
                p = AcqParams(mode="minimal_crosstalk", enforce="fps", fps=fps, guard_s=1e-3, roi=roi,
                              channels=channels)
                if solve(p, SENSOR).ok:
                    _check_rows(p, rows)


def test_same_light_per_row_gives_same_rate_either_way():
    g = solve(AcqParams(mode="minimal_crosstalk", exposure_s=12e-3, roi=ROI, illumination="global"), SENSOR)
    lit = g.lit_ticks[0] / g.sample_rate_hz
    f = solve(AcqParams(mode="minimal_crosstalk", exposure_s=lit, roi=ROI, illumination="full"), SENSOR)
    assert g.ok and f.ok and f.lit_ticks[0] == g.lit_ticks[0]
    assert g.cycle_ticks == f.cycle_ticks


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
