"""Record with no channel ticked: start trigger, stack ID, ephys and stimulation as always, no images."""

import json
import time

import numpy as np
import pytest

from pyris.engine.config import load_config
from pyris.engine.engine import Engine
from pyris.engine.ephys import oefile


def _cfg(tmp_path, **display):
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg.update(save_folder=str(tmp_path / "rec"), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"),
               records_folder=str(tmp_path / "records"), min_free_disk_gb=0, _path=str(tmp_path / "widefield.yaml"), optics_file=str(tmp_path / "optics.yaml"))
    cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    cfg["acquisition"].update(roi=[800, 800, 256, 256])
    cfg["storage"].update(online_compression=False, save_details=True, max_file_min=1 / 60)  # images would be in a new file each second
    cfg["display"].update(display)
    return cfg


@pytest.mark.parametrize("shown", [True, False])
@pytest.mark.parametrize("own_rate", [False, True])
def test_everything_but_the_images(tmp_path, shown, own_rate):
    """shown: with the live view. own_rate: a camera without a trigger input, whose exposure output would time the LEDs."""
    cfg = _cfg(tmp_path, live_during_recording=shown)
    if own_rate:
        cfg["board"].update(frames_started_by="camera", camera_exposure_in=["PFI0", ""])
        cfg["acquisition"].update(channel_mode="multiplexed", multiplexed={"camera": 0, "leds": [0, 1]})
    cfg["board"]["recording_trigger_line"] = "port0/line6"
    e = Engine(cfg)
    try:
        e.wait_ready()
        e.unsaved = {c["suffix"] for c in e.channel_list(e.plan())}
        began = time.time()
        info = e.start_recording(duration_s=2.0)
        assert info["files"] == 1 and e.job["cams"] == [] and bool(e.job["shown"]) == shown
        lines = e.job["gen"].lines
        if e.job["gen"].follows is None:  # on the board's own clock
            do, _ = e.job["gen"].chunk(0, e.job["gen"].total_ticks)
            up = (do >> 6) & 1
            assert up.sum() / e.job["schedule"].sample_rate_hz == pytest.approx(2.0, abs=0.1) and np.count_nonzero(np.diff(up)) == 2  # one start trigger, without a gap
        if not shown:  # only the start trigger: no camera, no LED
            assert set(np.unique(do)) == {0, 1 << 6} and not any(b is not None for b in (*lines.led, *lines.camera_trigger))
        seen = set()
        while e.state != "idle":
            e.poll()
            seen |= {i for i in range(e.n_slots) if e.latest_frame(i) is not None}
            assert time.time() - began < 20
            time.sleep(0.01)
        assert time.time() - began > 2.0 and len(seen) == 2 * shown
        r = e.last_result
        assert r["files"] == ["S1-T1"] and not r["problems"] and not r["channels"]
        assert [p.name for p in (tmp_path / "rec").iterdir()] == ["S1-T1_acq.json"]
        about = json.loads((tmp_path / "rec" / "S1-T1_acq.json").read_text(encoding="utf-8"))
        assert about["files"] == {} and len(about["channels_not_recorded"]) == 2 and about["duration_s"] == 2.0
        assert e.recordings[-1]["status"] == "No images"
        e.unsaved = set()  # and the next one has images again
        e.start_recording(duration_s=0.5)
        r = e.wait_idle(30)
        assert not r["problems"] and len(r["channels"]) == 2
    finally:
        e.shutdown()


def test_stop_ends_it(tmp_path):
    e = Engine(_cfg(tmp_path, live_during_recording=False))
    try:
        e.wait_ready()
        e.unsaved = {c["suffix"] for c in e.channel_list(e.plan())}
        e.start_recording(duration_s=60)
        while not e.job.get("running_since"):
            e.poll()
            time.sleep(0.01)
        e.stop()
        e.wait_idle(10)
        assert e.last_result["files"] == ["S1-T1"]
    finally:
        e.shutdown()


@pytest.mark.parametrize("two_photon", [False, True])
def test_ephys_without_images(tmp_path, monkeypatch, copied_ephys_setups, two_photon):
    """As a user does it: untick the channels, press Record."""
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.engine.ephys.engine import EphysEngine
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    monkeypatch.setattr(EphysEngine, "PROCESS", False)
    if two_photon:
        from pyris.engine.twophoton.engine import TwoPhotonEngine as E
        from pyris.gui.twophoton.window import TwoPhotonWindow as W
        (tmp_path / "none.yaml").write_text("rig: {engine: twophoton}\n", encoding="utf-8")
        cfg = load_config(str(tmp_path / "none.yaml"))
        cfg.update(save_folder=str(tmp_path / "rec"), test_stack_id_folder=str(tmp_path / "ids"), records_folder=str(tmp_path / "records"),
                   lost_frames_folder=str(tmp_path / "lost"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"), optics_file=str(tmp_path / "optics.yaml"),
                   test_mouse_folder=str(tmp_path / "mice"))
    else:
        from pyris.engine.engine import Engine as E
        from pyris.gui.main_window import MainWindow as W
        cfg = _cfg(tmp_path, live_during_recording=False)
    cfg.update(_simulate=True, ephys={"rig2-wf-1c eeg": "imaging"})
    w = W(E(cfg))
    guest, = w.guests

    def until(done, seconds=12):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, (w.engine.log[-3:], guest.engine.log[-3:])
            app.processEvents()
            time.sleep(0.003)
    try:
        w.show()
        until(lambda: w.engine.state == "idle" and guest.engine.listening and w.rec_btn.isEnabled())
        until(lambda: guest.engine.now.get("pos", 0) > 1.1 * 30000)  # long enough for the time before the start
        assert w.rec_btn.text() == "Record"
        for box in w.save_boxes.values():
            box.setChecked(False)
        assert w.rec_btn.text() == "Record without images" and w.rec_btn.isEnabled() and "No images are saved" in w.size_label.text()
        if two_photon:
            w.acq.duration.setValue(1.5)
            w.engine.session["subject_id"] = "M1"
            w._record()
        else:
            w.duration.setValue(1.5)
            w._record(asked=True)
        until(lambda: guest.engine.state == "recording")
        until(lambda: w.engine.state == "idle" and guest.engine.recordings)
        assert w.problem_text() == "" and "no images" in w.state_shown()[1] and "no images" in w.counter.text()
        names = {p.name for p in (tmp_path / "rec").iterdir()}
        assert {"S1-T1_EEG.dat", "S1-T1_EEG.npy", "S1-T1_EEG.oebin"} <= names and not [n for n in names if n.endswith((".wid", ".wii", ".bin", ".ini"))]
        assert len(oefile.read(tmp_path / "rec" / "S1-T1_EEG")["times"]) / 30000 >= 1.5
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()
        app.processEvents()
