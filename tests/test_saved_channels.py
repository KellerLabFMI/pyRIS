"""Widefield: the ticks above the images choose which channels a recording saves."""

import json
import os
import time

import pytest

from pyris.engine.config import load_config
from pyris.engine.engine import Engine
from pyris.engine.widfile import WidReader, decode_pco_timestamp


def _cfg(tmp_path, mode):
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg.update(save_folder=str(tmp_path / "rec"), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0,
               _path=str(tmp_path / "widefield.yaml"), optics_file=str(tmp_path / "optics.yaml"))
    cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    cfg["acquisition"].update(channel_mode=mode, multiplexed={"camera": 0, "leds": [0, 1]}, roi=[800, 800, 256, 256])
    cfg["storage"].update(online_compression=False, save_details=True, max_file_min=1 / 60)  # a new file each second
    return cfg


@pytest.mark.parametrize("mode, off, wired", [("separate", 0, False), ("separate", 1, True), ("multiplexed", 0, True),
                                              ("multiplexed", 1, False)])
def test_only_the_ticked_channel_gets_files(tmp_path, mode, off, wired):
    """wired: with the exposure log, which gives each frame to the channel of its trigger."""
    cfg = _cfg(tmp_path, mode)
    if wired:
        cfg["board"]["camera_exposure_in"] = ["PFI0", "PFI1"]
    e = Engine(cfg)
    try:
        e.wait_ready()
        names = [c["suffix"] for c in e.channel_list(e.plan())]
        e.unsaved = set(names)
        with pytest.raises(ValueError, match="No channel is ticked"):
            e.start_recording(duration_s=2.5)
        assert e.state == "idle"
        e.unsaved = {names[off]}
        n = e.start_recording(duration_s=2.5)["frames"]
        e.unsaved = set()  # the running recording keeps what it was started with
        shown = set()
        while e.state != "idle":
            e.poll()
            shown |= {i for i in range(e.n_slots) if e.latest_frame(i) is not None}
            time.sleep(0.01)
        assert len(shown) == 2  # both are on screen all the same
        r = e.last_result
        assert not r["problems"] and list(r["channels"]) == [names[1 - off]] and r["channels"][names[1 - off]]["written"] == n
        assert all(bool(c.get("exposure_log")) == wired for c in r["cameras"].values())
        folder, about = tmp_path / "rec", tmp_path / "records" / "0"
        assert len(r["files"]) == 3 and not list(folder.glob(f"*{names[off]}*"))
        counters = []
        for base in r["files"]:
            meta = json.loads((folder / f"{base}_acq.json").read_text(encoding="utf-8"))
            assert list(meta["files"]) == [names[1 - off]] and meta["channels_not_recorded"] == [names[off]]
            movie = WidReader(folder / f"{base}_{names[1 - off]}.wid")
            assert len(movie) == meta["frames_per_channel"] and not list(about.glob("*_frames.csv"))  # nothing was lost
            counters += [decode_pco_timestamp(movie.frame(j))["counter"] for j in range(len(movie))]
        assert {p.suffix for p in folder.iterdir()} == {".wid", ".wii", ".json"}  # nothing else at the save path
        step = 2 if mode == "multiplexed" else 1  # every second frame of a camera with two channels, always the same ones
        assert counters == list(range(counters[0], counters[0] + step * n, step))
        # the camera that was only shown has stopped, and everything is saved again
        r2 = e.start_recording(duration_s=0.5)
        r = e.wait_idle(30)
        assert not r["problems"] and [c["written"] for c in r["channels"].values()] == [r2["frames"]] * 2
    finally:
        e.shutdown()


def test_an_unticked_channel_in_the_window(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = _cfg(tmp_path, "separate")
    w = MainWindow(Engine(cfg))
    w.show()

    def until(done, timeout_s=30):
        end = time.time() + timeout_s
        while not done():
            assert time.time() < end
            app.processEvents()
            time.sleep(0.003)

    def traced():
        return [bool(c.xData is not None and len(c.xData)) for _, c in sorted(w._trace_curves.items())]
    try:
        until(lambda: w.engine.state == "idle")
        w.engine.session["mouse_id"] = "test"
        a, b = w.panels
        size = w._loads
        assert [cb.text() for cb in w.save_boxes.values()] == ["Record ch525", "Record ch610"] and a.mark is None
        w._live()
        until(lambda: a._frame is not None and b._frame is not None and traced() == [True, True])
        w.save_boxes[1].click()
        assert w._loads == {0: size[0]} and not b.isHidden()
        assert b.mark.text == "Not saving: ch610" and "Not saving" not in a.mark.text
        first = b._frame
        until(lambda: b._frame is not first)  # new images while they come
        w.engine.stop()
        until(lambda: w.engine.state == "idle" and b.img.image is None and traced() == [True, False])
        assert a.img.image is not None and not len(b.hist.plot.getData()[0])
        levels, start = b.levels(), time.time()
        until(lambda: time.time() - start > 1)
        assert b.levels() == levels and b.img.image is None  # contrast and colours stay as they were
        w.duration.setValue(1.0)
        w._record()
        until(lambda: w.engine.state == "recording")
        until(lambda: b.img.image is not None)
        assert not w.save_boxes[0].isEnabled()
        until(lambda: w.engine.state == "idle")
        assert list(w.engine.last_result["channels"]) == ["ch525"] and not w.engine.last_result["problems"]
        until(lambda: b.img.image is None and w.save_boxes[1].isEnabled())
        w.save_boxes[1].click()
        assert set(w._loads) == {0, 1} and a.mark is None and b.mark is None and not w.engine.unsaved
    finally:
        w._may_close = True
        w.close()


def test_only_the_movies_and_their_settings_are_saved_unless_the_details_are_wanted(tmp_path):
    from pyris.engine.files import recordings_today
    cfg = _cfg(tmp_path, "separate")
    cfg["storage"].update(save_details=False, max_file_min=5)
    e = Engine(cfg)
    try:
        e.wait_ready()
        for details in (False, True):
            e.cfg["storage"]["save_details"] = details
            e.start_recording(duration_s=0.5)
            while e.state != "idle":
                e.poll()
                time.sleep(0.01)
            assert {p.suffix for p in (tmp_path / "rec").iterdir()} == {".wid", ".wii"} | ({".json"} if details else set())
        today = recordings_today(e.cfg)  # one from its movies, one from its _acq.json
        assert [r["base"] for r in today] == [r["base"] for r in e.recordings] and len(today) == 2
        for a, b in zip(today, e.recordings):
            assert {k: a[k] for k in ("frames", "frames_planned", "status")} == {k: b[k] for k in ("frames", "frames_planned", "status")}
    finally:
        e.shutdown()
