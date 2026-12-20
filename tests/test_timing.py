from wfacq.engine.timing import AcqParams, Roi, SensorModel, solve, snap_roi

SENSOR = SensorModel()
ROI = Roi(424, 470, 1200, 1108)  # like the existing 1200 x 1107 recordings, made symmetric


def test_exposure_setting_is_led_on_time_and_light_per_row():
    """9 ms exposure: the LED is on for exactly 9 ms and every row integrates exactly those 9 ms."""
    for roi in (ROI, None):
        for channels in ((), ((0, 0), (0, 1)), ((0, 0),)):
            s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, guard_s=1e-3, roi=roi, channels=channels), SENSOR)
            assert s.ok, s.errors
            assert s.illumination == "global"
            for c in s.cameras:
                (a, b), = s.led_windows[c["led"]]
                assert b - a == 900  # LED on 9.00 ms per frame
                assert s.lit_ticks[c["channel"]] == 900  # each row integrates 9.00 ms
            assert s.light_s == 9e-3
            assert s.exposure_ticks == 900 + s.readout_ticks + 1  # camera exposure makes room for it
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, guard_s=1e-3, roi=ROI), SENSOR)
    assert s.cameras[1]["trigger"] == s.cycle_ticks // 2
    assert s.cycle_ticks == 2 * (900 + 541 + 1 + 100)


def test_full_illumination_camera_exposure_is_the_setting():
    s = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI, illumination="full"), SENSOR)
    assert s.ok and s.exposure_ticks == 900 and s.lit_ticks[0] == 900


def test_enforce_fps_gives_max_exposure():
    s = solve(AcqParams(mode="minimal_crosstalk", enforce="fps", fps=25, guard_s=1e-3, roi=ROI), SENSOR)
    assert s.ok and s.cycle_ticks == 4000
    assert s.lit_ticks[0] == 2000 - 100 - 541 - 1  # half a cycle minus guard, readout and one line
    assert not solve(AcqParams(mode="minimal_crosstalk", enforce="fps", fps=200, roi=ROI), SENSOR).ok


def test_sequential_is_gone_and_old_configs_map_to_minimal_crosstalk():
    from wfacq.engine.config import load_config
    from wfacq.engine.timing import MODES
    assert MODES == ("simultaneous", "minimal_crosstalk")
    cfg = load_config("does-not-exist.yaml")
    cfg["acquisition"]["mode"] = "sequential"
    assert AcqParams.from_config(cfg).mode == "minimal_crosstalk"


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
                    s = _check_rows(p, rows)
                    assert s.lit_ticks[0] == round(exposure * 1e5)
            for fps in (20, 40):
                p = AcqParams(mode="minimal_crosstalk", enforce="fps", fps=fps, guard_s=1e-3, roi=roi,
                              channels=channels)
                if solve(p, SENSOR).ok:
                    _check_rows(p, rows)


def test_same_light_per_row_gives_same_rate_either_way():
    g = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI, illumination="global"), SENSOR)
    f = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI, illumination="full"), SENSOR)
    assert g.ok and f.ok and f.lit_ticks[0] == g.lit_ticks[0]
    assert f.cycle_ticks == g.cycle_ticks + 2 * f.led_lead_ticks  # only the LED settle time differs


def test_no_led_edge_inside_any_row_exposure():
    """global: the whole LED pulse is inside every row's exposure (checked by equal light per row);
    full and sequential: no edge of the row's own LED while any row exposes."""
    from wfacq.engine.timing import led_edges_inside_rows
    for mode, illum in (("minimal_crosstalk", "full"),):
        for channels in ((), ((0, 0), (0, 1)), ((0, 0),)):
            s = solve(AcqParams(mode=mode, exposure_s=9e-3, roi=ROI, channels=channels, illumination=illum), SENSOR)
            assert s.ok, s.errors
            assert s.led_lead_ticks == 10
            for c in s.cameras:
                assert led_edges_inside_rows(s, c["channel"], 0, s.readout_ticks + 1) == 0
    g = solve(AcqParams(mode="minimal_crosstalk", exposure_s=9e-3, roi=ROI, illumination="global"), SENSOR)
    for c in g.cameras:  # global: both edges are inside the time ALL rows expose
        (a, b), = [w for w in g.led_windows[c["led"]]]
        assert a >= c["trigger"] + g.readout_ticks + 1 and b <= c["trigger"] + g.exposure_ticks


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
