"""Three and more cameras on one optical path of a widefield setup."""

import copy
import os
import time

import pytest
from test_newrig import simulated
from test_rig_dialog import add_led, app, field, folder, widefield  # noqa: F401 - fixtures

from pyris.drivers import devices
from pyris.engine import newrig, optics, profiles
from pyris.engine.config import light_places, load_config
from pyris.engine.engine import Engine
from pyris.engine.playback import open_movie
from pyris.engine.timing import channels_from_config
from pyris.gui.main_window import MainWindow
from pyris.gui.optics_tab import OpticsTab

LIGHTS = ("led-405", "led-470", "led-565-dc22", "led-530", "led-595")


def setup(folder, n, lights=None):  # noqa: F811
    cfg = newrig.empty("widefield")
    newrig.choose(cfg, "camera", "pco-panda-42")
    newrig.choose(cfg, "board", "ni-board")
    for d in LIGHTS[:n if lights is None else lights]:
        newrig.add(cfg, devices()[d])
    newrig.set_cameras(cfg, n)
    path = folder / "rig9-cams" / "rig.yaml"
    newrig.write(path, cfg)
    return path


def until(e, true, seconds=60):
    t = time.time()
    while not true():
        e.poll()
        assert time.time() - t < seconds, e.messages
        time.sleep(0.01)


@pytest.mark.parametrize("mode", ["simultaneous", "minimal_crosstalk", "sequential"])
def test_three_cameras_record_together(mode, folder, tmp_path):  # noqa: F811
    cfg = simulated(setup(folder, 3), tmp_path)
    cfg["acquisition"].update(mode=mode, roi=[896, 960, 256, 128], exposure_ms=10.0)
    e = Engine(cfg)
    try:
        e.wait_ready()
        e.start_recording(duration_s=0.5)
        until(e, lambda: e.state == "idle")
        r = e.recordings[-1]
        assert r["status"] == "Saved" and r["channels"] == ["ch405", "ch525", "ch610"], e.messages
    finally:
        e.shutdown()
    files = sorted((tmp_path / "data").glob("S*_ch*.nwb"))
    assert [p.stem.split("_")[-1] for p in files] == ["ch405", "ch525", "ch610"] and len({p.stem.split("_")[0] for p in files}) == 1
    movies = [open_movie(p) for p in files]
    assert len({m.n for m in movies}) == 1 and movies[0].n > 5
    assert all(m.frame(3).mean() > 150 for m in movies)  # each had its own light, the background is 100


def test_every_light_has_its_place_beside_what_the_cameras_tell(folder, tmp_path):  # noqa: F811
    cfg = load_config(setup(folder, 3, lights=5))
    places = light_places(cfg)
    n = len(cfg["cameras"])
    others = {2, 3, 4, *range(5, 5 + 2 * n)}  # laser, galvos, start and period of each camera
    assert places[:2] == [0, 1] and len(set(places)) == 5 and not others & set(places) and max(places) == 5 + 2 * n + 3 - 1


def test_more_wired_exposure_outputs_than_counters_are_refused(folder, tmp_path, monkeypatch):  # noqa: F811
    from pyris import drivers
    cfg = simulated(setup(folder, 5), tmp_path)
    cfg["board"]["camera_exposure_in"] = [f"PFI{i}" for i in range(5)]
    e = Engine(cfg)
    try:
        e.wait_ready()
        assert not [p for p in e._line_problems() if "counters" in p]
        monkeypatch.setattr(drivers, "is_simulated", lambda cfg, kind: kind != "board")
        assert [p for p in e._line_problems() if "only 4 counters" in p]
        cfg["board"]["camera_exposure_in"][4] = ""
        assert not [p for p in e._line_problems() if "counters" in p]
    finally:
        monkeypatch.undo()
        e.shutdown()


def test_the_number_is_chosen_in_the_start_window_and_reaches_a_profile(folder, app):  # noqa: F811
    d = widefield()
    from PySide6 import QtWidgets
    number = d.findChild(QtWidgets.QComboBox, "number of cameras")
    assert number.count() == newrig.MOST_CAMERAS
    path = setup(folder, 2)
    cfg = load_config(path)
    cfg["board"]["camera_trigger_lines"] = ["port0/line6", "port0/line7"]  # the user's own
    profiles.save("Anna", cfg, None)
    now = newrig.read(path)
    newrig.set_cameras(now, 3)
    now["board"]["camera_trigger_lines"] = ["port0/line1", "port0/line2", "port0/line3"]
    newrig.write(path, now)
    own = profiles.read("Anna", path)["config"]
    assert len(own["cameras"]) == 3
    assert (own.get("board") or now["board"])["camera_trigger_lines"][2] == "port0/line3"
    newrig.set_cameras(now, 1)
    assert [c["installed"] for c in now["cameras"]] == [True, False] and len(now["board"]["camera_exposure_in"]) == 2


def one_after_the_other(cfg) -> dict:
    """Blue, green and red: the first splitter sends the blue to the side, the second one the green."""
    o = copy.deepcopy(optics.example_optics(cfg))
    m = optics.microscope(o)
    m["components"] += [{"name": "A", "type": "dichroic", "edge": 490}, {"name": "B", "type": "dichroic", "edge": 565}]
    m["main_dichroic"] = ""
    m["camera_paths"] = {"0": {"splitter": "A", "splitter_use": "reflect"},
                         "1": {"splitter": "A", "splitter_use": "transmit", "more": [{"splitter": "B", "splitter_use": "reflect"}]},
                         "2": {"splitter": "A", "splitter_use": "transmit", "more": [{"splitter": "B", "splitter_use": "transmit"}]}}
    return o


def test_the_light_meets_one_splitter_after_the_other(folder):  # noqa: F811
    cfg = load_config(setup(folder, 3))
    assert optics.evaluate(cfg, optics.example_optics(cfg), channels_from_config(cfg))["channels"]  # nothing entered yet
    m = optics.microscope(one_after_the_other(cfg))
    assert optics.splitter_order(m["camera_paths"]) == ["A", "B"]
    seen = optics.light_paths(cfg, m).detection
    at = {nm: [seen[i][optics.WL == nm][0] > 0.5 for i in range(3)] for nm in (450, 525, 620)}
    assert at == {450: [True, False, False], 525: [False, True, False], 620: [False, False, True]}


@pytest.mark.parametrize("n", [3, 5])
def test_the_window_shows_all_of_them(n, folder, app, tmp_path):  # noqa: F811
    cfg = simulated(setup(folder, n), tmp_path)
    w = MainWindow(Engine(cfg))
    try:
        w.show()
        until(w.engine, lambda: app.processEvents() or w.engine.state == "idle")
        app.processEvents()
        assert len(w.panels) == n and all(p.isVisible() for p in w.panels) and len(w.save_boxes) == n
        rows = {p.mapTo(w, p.rect().topLeft()).y() for p in w.panels}
        assert len(rows) == (1 if n == 3 else 2)
        optics.save_optics(cfg, one_after_the_other(cfg))
        tab = OpticsTab(w.engine)
        tab.resize(1500, 950)
        tab.show()
        assert len(tab.cam_boxes[0][3]) == n - 2
        tab.cam_boxes[1][3][0][1].setCurrentText("transmit")
        path = tab.scope["camera_paths"]["1"]
        assert path["splitter"] == "A" and path["more"][0] == {"splitter": "B", "splitter_use": "transmit"}
        tab.cam_boxes[1][3][0][1].setCurrentText("reflect")
        tab._rename_refs("B", "C")
        assert path["splitter"] == "A" and tab.scope["camera_paths"]["1"]["more"][0]["splitter"] == "C"
        tab._rename_refs("C", "B")
        if os.environ.get("SHOT"):
            tab.refresh()
            app.processEvents()
            tab.grab().save(f"/tmp/optics{n}.png")
            w.grab().save(f"/tmp/w{n}.png")
        tab.close()
    finally:
        w.timer.stop()
        w.engine.shutdown()
        w.deleteLater()
