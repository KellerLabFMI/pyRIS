"""Places, ROIs and reference images of a mouse: from one day to the next, and from one setup to another (simulated devices)."""

import json
import os
import time

import numpy as np
import pytest
import yaml
from test_mousefolder import iris_list
from test_twophoton_engine import about, light, make

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.playback import Region
from pyris.engine.twophoton.devices import LOCKED
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.mouse import between, rescaled
from pyris.engine.twophoton.rois import load_rois
from pyris.engine.twophoton.stage import depth
from pyris.gui.image_panel import view_flip
from pyris.gui.twophoton import find_panel, locations_panel
from pyris.gui.twophoton.find_panel import direction
from pyris.gui.twophoton.mouse_field import MouseId, OwnerDialog
from pyris.gui.twophoton.window import TwoPhotonWindow

MOUSE, USER = "ME_261224_020", "marieque"


@pytest.fixture
def start(tmp_path):
    engines = []

    def begin(name, rig="rig2-2p", um=None, **simulation):
        (tmp_path / name).mkdir()
        cfg = make(tmp_path / name, rig, **simulation)
        cfg["test_mouse_folder"] = str(tmp_path / f"pc {rig}")
        cfg["acquisition"].update(roi=None, average=20)
        cfg["digitizer"]["buffer_s"] = 20.0  # a computer that stands still for a moment
        if um:
            cfg["scan"]["um_per_px"] = um
        e = TwoPhotonEngine(cfg)
        engines.append(e)
        e.mouse.folders.server = tmp_path / "nas"  # the same for all setups
        e.wait_ready()
        light(e)
        return e
    yield begin
    for e in engines:
        e.shutdown()


def until(e, done, seconds=90):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, e.log
        e.poll()
        time.sleep(0.005)


def searched(e):
    """The images are compared on all cores: on a busy computer it takes minutes, and the result is right all the same."""
    until(e, lambda: not e.finder.busy, 400)


def calibrated(e):
    e.finder.calibrate()
    searched(e)
    assert not e.finder.error and e.finder.px_per_um is not None, e.finder.error


def to(e, **at):
    e.go(at)
    until(e, lambda: all(abs(e.position()[a] - v) < 0.01 for a, v in at.items()))


def screen(e):
    """Images of this place, as the window saves them."""
    if e.state != "live":
        e.start_live()
        until(e, lambda: e.state == "live")
    until(e, lambda: not e.on_the_way)
    e.place_image.take()
    until(e, lambda: not e.place_image.busy)
    assert e.place_image.images, e.place_image.error
    return e.place_image.images


def choose(e, mouse=MOUSE, user=USER, keep=False):
    found = e.mouse.look(mouse)
    if not found.owners:
        e.mouse.folders.make(found, user)
    e.mouse.use(e.mouse.read(found, found.owners[0]), keep)


def show(e, place):
    found = e.mouse.shown(place)
    e.reference = {"images": found["images"], "roi": found["roi"], "name": place.name}
    e.finder.set_file(place.name, found)


def find(e, um):
    e.finder.measure(um)
    searched(e)
    r = e.finder.result
    assert r is not None and r.sure, (e.finder.error, r)
    return r


def agree(e):
    """The user says yes to what the window asks."""
    assert e.finder.proposed and e.finder.result.asked
    e.finder.change_places(e.finder.proposed)
    assert e.finder.proposed is None


def first_day(e):
    """An origin and a place B."""
    calibrated(e)
    choose(e)
    to(e, x=100.0, y=50.0, z_fine=150.0)
    e.set_origin(screen(e))
    to(e, x=250.0, y=-60.0, z_fine=165.0)
    e.set_regions([Region("R1", "circle", 250, 130, radius=8)])  # only for the screen: never saved
    b = e.save_location("B", screen(e))
    e.keep_z()
    return b


def files(tmp_path):
    return sorted((tmp_path / "nas" / USER / MOUSE / "pyRIS").glob("*_rois.json"))


def turned(x, y, degrees, by):
    a = np.deg2rad(degrees)
    return np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]) @ [x, y] + by


def test_the_places_of_a_mouse_from_one_day_to_the_next(start, tmp_path):
    e = start("one")
    own = e.map
    b = first_day(e)
    assert [x.name for x in e.map.locations] == ["Origin", "B"] and own.locations == [] and e.map is not own
    assert own.calibration == e.map.calibration  # that belongs to the setup
    with pytest.raises(ValueError, match="origin"):
        e.map.remove(0)
    with pytest.raises(ValueError, match="origin"):
        e.map.rename(0, "x")
    e.stop()
    e.wait_idle(10)
    e.start_recording()
    e.wait_idle(20)
    assert b.kept["site_id"] == 1  # the first stack ID that was recorded here
    assert load_rois(next(about(e).glob("*_rois.json")))["stage"]["mouse"] == MOUSE
    e.shutdown()
    [first] = files(tmp_path)  # all on the server, in one file for the session
    d = json.loads(first.read_text(encoding="utf-8"))
    o, p = d["places"]
    assert (d["mouse"], d["user"], d["rig"], o["name"], o["origin"]) == (MOUSE, USER, "rig2-2p", "Origin", True)
    assert [p[k] for k in ("x_um", "y_um", "z_um")] == pytest.approx([150, -110, 15], abs=0.05)
    assert "rois" not in p and p["site_id"] == 1 and set(p["reference"]) == {"ch525", "ch610"}
    assert all((first.parent / n[0]).is_file() for x in (o, p) for n in x["reference"].values())
    s = yaml.safe_load((first.parent / "stage_rig2-2p.yaml").read_text(encoding="utf-8"))
    assert s["origin"]["x"] == pytest.approx(100, abs=0.05) and s["kept_z_um"] == pytest.approx(15, abs=0.05) and s["calibration"]["px_per_um"]
    assert "x" not in p  # positions of the controller are only in the file of the setup
    before = first.read_bytes()

    # a later day: the mouse is mounted a little differently
    e = start("two", tissue_at=[21.4, -12.6, 5.3, 2.0])
    choose(e)
    assert e.map.calibration == s["calibration"] == e.mouse.own.calibration  # this computer had lost it
    origin, b = e.map.locations
    assert e.mouse.hold and b.at["x"] == pytest.approx(250, abs=0.05)
    for refused in (e.go_to_z, e.keep_z, e.save_location, e.set_origin, lambda: e.tour.start([b]), lambda: e.save_image(b, {})):
        with pytest.raises(RuntimeError, match="not known yet"):
            refused()
    assert len(files(tmp_path)) == 1  # looking changes nothing
    to(e, x=260.0, y=-50.0, z_fine=165.0)
    show(e, b)  # any place will do, it need not be the origin
    kept = [dict(x.at) for x in e.map.locations]
    deeper = find(e, 12).target["z_fine"] - 165
    off = e.finder.proposed
    assert e.mouse.hold and [x.at for x in e.map.locations] == kept and len(files(tmp_path)) == 1  # nothing without the user's word
    assert off.place is b and off.turn == pytest.approx(2, abs=0.1) and off.by["z"] == pytest.approx(deeper, abs=0.05) and off.score > 0.5
    agree(e)
    assert not e.mouse.hold and b.kept["turned"] == pytest.approx(2, abs=0.1) == origin.kept["turned"]
    assert [b.at["x"], b.at["y"]] == pytest.approx(turned(250, -60, 2, [21.4, -12.6]), abs=0.5)
    assert [origin.at["x"], origin.at["y"]] == pytest.approx(turned(100, 50, 2, [21.4, -12.6]), abs=0.8)
    assert deeper == pytest.approx(5.3, abs=4)  # how exactly a depth is found differs from place to place: see the specification
    assert [depth(b.at), depth(origin.at), e.map.kept_z] == pytest.approx([165 + deeper, 150 + deeper, 165 + deeper], abs=0.05)
    assert e.map.origin == origin.at
    e.finder.move()
    searched(e)
    assert b.kept["turned"] == pytest.approx(2, abs=0.1)  # not turned twice
    assert max(abs(v) for v in e.finder.result.move.values()) < 0.3
    e.go_to(origin.at)
    until(e, lambda: e._way is None and abs(e.position()["x"] - origin.at["x"]) < 0.1)
    show(e, origin)
    screen(e)
    r = find(e, 0)
    assert np.hypot(r.move["x"], r.move["y"]) < 1 and r.angle == pytest.approx(2, abs=0.1)  # the other one is where it should be
    # a new image for a place: it keeps its name, and its image is of today
    with pytest.raises(RuntimeError, match="not at B"):
        e.save_image(b, screen(e))
    e.save_image(origin, screen(e))
    assert origin.kept["turned"] == 0 and b.kept["turned"] == pytest.approx(2, abs=0.1)
    with pytest.raises(RuntimeError):
        e.mouse.take_iris([], "")
    e.shutdown()
    one, two = files(tmp_path)
    assert one.read_bytes() == before and json.loads(two.read_text(encoding="utf-8"))["before"] == one.name

    # the program was started again, the mouse is still there
    e = start("three", tissue_at=[21.4, -12.6, 5.3, 2.0])
    choose(e)
    assert e.mouse.hold
    e.mouse.not_moved()
    e.mouse.check()
    assert e.map.locations[1].at == pytest.approx(b.at, abs=0.01)
    e.mouse.leave()
    assert e.map is e.mouse.own and e.session["subject_id"] == "" and e.go_to  # as before a mouse was chosen


def test_any_place_is_checked_and_only_told(start):
    """The change from the present position to the best match, for every place and in every direction; the saved places stay."""
    e = start("one")
    b = first_day(e)
    origin = e.map.locations[0]
    before = [dict(x.at) for x in e.map.locations]
    for place, off in ((b, (12.0, -7.0, 4.0)), (origin, (-9.0, 15.0, -5.0))):
        here = {"x": place.at["x"] + off[0], "y": place.at["y"] + off[1], "z_fine": place.at["z_fine"] + off[2]}
        to(e, **here)
        show(e, place)
        assert e.finder.to_go() == {} and list(e.finder.away().values()) == pytest.approx([-v for v in off], abs=0.05)
        r = find(e, 12)
        until(e, lambda: all(abs(e.position()[a] - v) < 0.05 for a, v in here.items()))  # it goes back
        assert [r.move[a] for a in ("x", "y")] == pytest.approx([-off[0], -off[1]], abs=0.4) and r.move["z_fine"] == pytest.approx(-off[2], abs=1.5)
        assert not r.places_moved and e.finder.proposed is None and [x.at for x in e.map.locations] == before
        e.finder.move()
        searched(e)
        assert e.finder.result.remaining and [x.at for x in e.map.locations] == before
        assert [e.position()[a] for a in ("x", "y")] == pytest.approx([place.at["x"], place.at["y"]], abs=0.4)
    # the mouse has slipped: only if the user says so, all places follow
    to(e, x=origin.at["x"] + 6, y=origin.at["y"], z_fine=origin.at["z_fine"])
    off = e.finder.here()
    assert off.by == pytest.approx({"x": 6, "y": 0, "z": 0}, abs=0.1) and [x.at for x in e.map.locations] == before  # only told
    show(e, b)
    with pytest.raises(RuntimeError, match="Another location"):
        e.finder.change_places(off)
    show(e, origin)
    assert off.score is None  # the images were not compared here
    e.finder.change_places(off)
    assert [x.at["x"] - v["x"] for x, v in zip(e.map.locations, before)] == pytest.approx([6, 6], abs=0.1)


def test_a_place_that_has_drifted_is_updated_if_the_user_wants_it(start):
    """Clearly the same tissue, but not at the saved position any more."""
    e = start("one")
    b = first_day(e)
    at = [dict(x.at) for x in e.map.locations]
    for x in e.map.locations:  # as if the tissue had drifted by the opposite
        x.at.update(x=x.at["x"] + 8, z_fine=x.at["z_fine"] - 6)
    off = [dict(x.at) for x in e.map.locations]
    e.go_to(b.at)
    until(e, lambda: not e.on_the_way)
    show(e, b)
    find(e, 12)
    p = e.finder.proposed
    assert p.drifted and p.by["x"] == pytest.approx(-8, abs=0.5) and p.by["z"] == pytest.approx(6, abs=1.5)
    assert [x.at for x in e.map.locations] == off  # only asked
    e.finder.move()  # the answer was no: the stage moves, and it is not asked again
    searched(e)
    assert e.finder.proposed is None and [x.at for x in e.map.locations] == off
    find(e, 0)  # x and y alone: the depth is not measured, so it stays
    assert e.finder.proposed.by == pytest.approx({"x": -8, "y": 0, "z": 0}, abs=0.5)
    find(e, 12)
    agree(e)
    assert [x.at["x"] for x in e.map.locations] == pytest.approx([a["x"] for a in at], abs=0.5)
    assert [x.at["z_fine"] for x in e.map.locations] == pytest.approx([a["z_fine"] for a in at], abs=1.5)
    find(e, 12)
    assert e.finder.proposed is None  # it fits now


def test_shift_is_measured_in_x_and_y_while_the_stage_is_locked(start):
    """Somebody then moves it with the control box: the values say how far."""
    e = start("one")
    b = first_day(e)
    to(e, x=b.at["x"] + 12, y=b.at["y"] - 7, z_fine=b.at["z_fine"])
    show(e, b)
    e.lock_stage()
    until(e, lambda: e.stage_released == LOCKED)
    at = e.position()
    with pytest.raises(RuntimeError, match="physical controller"):
        e.finder.measure(10)
    e.finder.measure(0)
    searched(e)
    assert not e.finder.error and e.finder.result.clear and e.position() == at
    assert [e.finder.to_go()[a] for a in ("x", "y")] == pytest.approx([-12, 7], abs=0.4)
    with pytest.raises(RuntimeError, match="physical controller"):
        e.finder.move()


def test_window_compares_and_lays_the_reference_over(start, app):
    e = start("one")
    w = TwoPhotonWindow(e)
    w.resize(1920, 1080)
    w.show()
    e.poll()

    def wait(done, seconds=60):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, (e.log, w.problem_text())
            app.processEvents()
            time.sleep(0.005)
    try:
        wait(lambda: e.state == "idle")
        first_day(e)
        e.map.add({**e.position(), "x": 0.0}, "bare")
        w.locations.show_own()
        origin, b, _ = e.map.locations
        e.set_regions([Region("mine", "circle", 300, 130, radius=8)])
        w.locations.table.selectRow(2)
        assert "without an image" in w.find.title.text() and not w.find.over.isEnabled() and not w.find.measure.isEnabled()
        at = e.position()
        w.locations.table.selectRow(0)
        assert e.finder.file["place"] is origin and w.find.title.text() == "Find reference: Origin" and [r.name for r in e.regions] == ["mine"]
        assert e.position() == at and w.locations.selected() == 0
        w.place.more.setChecked(True)
        wait(lambda: w.find.isVisible())
        bottom = w.locations.mapTo(w.right_scroll.viewport(), w.locations.rect().bottomLeft()).y()
        assert 0 < bottom <= w.right_scroll.viewport().height() and w.right_scroll.verticalScrollBar().value() == 0  # in view without scrolling
        assert "from here" in w.find.status.text()
        # over the live image
        wait(lambda: all(p.live is not None for p in w.panels))
        w.overlay_btn.setChecked(True)
        colors = [p.color for p in w.panels]
        w.find.over.click()
        assert all(p._over is not None for p in w.panels) and not w.overlay_btn.isEnabled()
        assert [p.color for p in w.panels] == colors == ["green", "red"]  # every channel keeps its own; the reference has the opposite one
        assert [tuple(p._over.getColorMap().map(1.0)[:3]) for p in w.panels] == [(255, 0, 255), (0, 255, 255)]
        assert w.panels[1]._shown_in is w.panels[1].vb
        shown = w.panels[0]._over.image
        w.locations.table.selectRow(1)
        wait(lambda: w.panels[0]._over.image is not shown)  # that of the other place
        w.find.alone.click()  # the reference alone, and back
        assert not w.find.over.isChecked() and all(p._over is None for p in w.panels) and [p.color for p in w.panels] == colors
        w.find.alone.click()
        # the word beside each value is the arrow button that makes it smaller, in every view
        for flip in ((False, False), (True, False), (False, True)):
            e.cfg["display"]["flip_x"], e.cfg["display"]["flip_y"] = flip
            for axis, words in (("x", {"right": 1, "left": -1}), ("y", {"down": 1, "up": -1}), ("z_fine", {"deeper": 1, "higher": -1})):
                for by in (30.0, -30.0):
                    before, pressed = e.position()[axis], words[direction(axis, by, view_flip(e.cfg))]
                    w.stage._step(axis, pressed)
                    wait(lambda: abs(abs(e.position()[axis] - before) - 10) < 0.1)
                    assert np.sign(e.position()[axis] - before) == np.sign(by)
        e.cfg["display"]["flip_x"] = e.cfg["display"]["flip_y"] = False
        # after a go-to
        w.find.range.setValue(0)
        w.locations.check.click()
        assert e.cfg["display"]["check_after_go_to"]
        w.locations.table.selectRow(0)
        w.locations.update_state()
        w.locations.go.click()
        wait(lambda: e.finder.result is not None and not e.finder.busy)
        r = e.finder.result
        assert e.finder.file["place"] is origin and r.sure and np.hypot(r.move["x"], r.move["y"]) < 0.5
        w.find.update_state()
        assert "similarity" in w.find.status.text()
        w.locations.go.click()  # stopped on the way: nothing is compared
        e.finder.result = None
        to(e, x=60.0)
        w.locations.table.selectRow(1)
        w.locations.go.click()
        e.stop_stage()
        wait(lambda: not e.on_the_way)
        w.locations.update_state()
        assert not e.finder.busy and w.locations._going is None
    finally:
        w.close()


def test_on_another_setup(start, tmp_path):
    e = start("one")
    first_day(e)
    e.shutdown()
    e = start("other", "rig4-2p", um=[0.6, 0.8], tissue_at=[300.0, 40.0, -8.0, 0.0])
    choose(e)
    assert "Calibrate" in e.mouse.hold and e.mouse._convert_first
    with pytest.raises(RuntimeError):
        e.mouse.not_moved()
    calibrated(e)
    origin, b = e.map.locations
    assert "Calibrate" not in e.mouse.hold and not e.mouse._convert_first
    assert b.record == {} and b.kept["rig"] == "rig2-2p"  # power and gain are those of the other setup
    to(e, x=395.0, y=95.0, z_fine=140.0)
    show(e, origin)
    assert e.reference["roi"][2] == pytest.approx(750 * 0.5 / 0.6, abs=5)  # the size of a pixel is measured in the images, to about 0.5 %
    z = find(e, 12).target["z_fine"]
    agree(e)
    assert not e.mouse.hold and z == pytest.approx(142, abs=4)
    assert [b.at["x"], b.at["y"]] == pytest.approx([550, -20], abs=1.0) and depth(b.at) == pytest.approx(z + 15, abs=0.05)
    e.shutdown()
    folder = files(tmp_path)[0].parent
    assert {p.name for p in folder.glob("stage_*.yaml")} == {"stage_rig2-2p.yaml", "stage_rig4-2p.yaml"}
    assert files(tmp_path)[-1].name.endswith("_rig4-2p_rois.json") and len(files(tmp_path)) == 2


def test_an_image_from_before_the_setup_was_calibrated(start):
    """Another setup cannot know the size of its pixels: it says so, and compares nothing. Calibrated later, the image gets it."""
    e = start("one")
    choose(e)
    to(e, x=100.0, y=50.0, z_fine=150.0)
    e.set_origin(screen(e))
    origin = e.map.locations[0]
    assert origin.kept["px_per_um"] is None and "not_comparable" not in e.mouse.shown(origin)
    e.shutdown()  # with all files on the server
    other = start("other", "rig4-2p", um=[0.6, 0.8])
    choose(other)
    other.map.set_calibration([[1 / 0.6, 0.0], [0.0, 1 / 0.8]], 0.0)
    assert "not calibrated" in other.mouse.hold
    show(other, other.map.locations[0])
    with pytest.raises(RuntimeError, match="saved on rig2-2p before that was calibrated.*Here it is"):
        other.finder.measure(12)
    other.mouse.leave()
    e = start("later")
    choose(e)
    e.mouse.not_moved()
    e.map.set_calibration([[2.0, 0.0], [0.0, 4 / 3]], 0.0)
    e.shutdown()
    choose(other)
    show(other, other.map.locations[0])
    assert "not_comparable" not in other.finder.file and other.reference["roi"][2] == pytest.approx(750 * 0.5 / 0.6, abs=2)


def test_conversion_between_setups():
    a, b = [[2.0, 0.0], [0.0, 1.0]], [[0.0, 1.0], [-1.0, 0.0]]  # another pixel size, and the axes the other way
    move = np.array([10.0, 4.0])
    assert np.allclose(np.array(b) @ between(a, b) @ move, [10.0, 4.0])  # the image moves by as many µm
    image = np.zeros((40, 60), np.uint16)
    image[10:20, 20:40] = 1000
    found = {"images": {"c": [image]}, "roi": (0, 0, 60, 40), "full": (60, 40)}
    out = rescaled(found, [0.5, 0.5], (60, 40))
    x, y, w, h = out["roi"]
    assert out["images"]["c"][0].shape == (h, w)
    ys, xs = np.nonzero(out["images"]["c"][0] > 500)
    assert abs(xs.mean() + x - 29.5) < 1 and abs(ys.mean() + y - 17) < 1 and np.ptp(xs) in (9, 10) and np.ptp(ys) in (4, 5)


def test_new_origin_and_another_setup_meanwhile(start, tmp_path):
    e = start("one")
    first_day(e)
    images = screen(e)
    to(e, x=0.0)
    for refused in (e.set_origin, lambda im: e.save_location("X", im), e.mouse.start_again):
        with pytest.raises(RuntimeError, match="has moved"):  # they are of the place before
            refused(images)
    with pytest.raises(ValueError, match="not known where"):
        e.set_origin(dict(images))
    assert [x.name for x in e.map.locations] == ["Origin", "B"]
    e.set_origin(screen(e))
    b = e.map.locations[1]
    assert b.at["x"] == pytest.approx(250, abs=0.05) and e.map.relative(b.at)["x"] == pytest.approx(250, abs=0.05)  # it stays where it is
    assert e.mouse.folders.send()
    file = files(tmp_path)[0]
    newer = file.with_name("29991231_235959_rig4-2p_rois.json")
    newer.write_bytes(file.read_bytes())
    e.mouse.look_for_newer()
    assert "another setup" in e.mouse.note
    e.map.rename(1, "C")
    assert e.mouse._file.name > newer.name and newer.read_bytes() == file.read_bytes()  # both are kept, the last change counts
    # a new origin while nothing was found: the list begins again, the old one stays in its file
    choose(e)
    assert e.mouse.hold and len(e.map.locations) == 2
    e.mouse.start_again(screen(e))
    assert [x.name for x in e.map.locations] == ["Origin"] and not e.mouse.hold and len(files(tmp_path)) >= 2
    # a damaged file is passed over
    assert e.mouse.folders.send()
    bad = file.with_name("30001231_000000_x_rois.json")
    bad.write_text("{", encoding="utf-8")
    choose(e)
    assert [x.name for x in e.map.locations] == ["Origin"] and any("cannot be read" in m for _, _, m in e.log)


def test_places_saved_before_the_mouse_and_lists_of_iris(start, tmp_path):
    e = start("one")
    to(e, x=10.0, y=20.0)
    e.set_origin()
    e.save_location("V1")
    choose(e, keep=True)
    assert [x.name for x in e.map.locations] == ["Origin", "V1"] and not e.mouse.hold and e.mouse.own.locations == []
    found = e.mouse.shown(e.map.locations[1])
    assert found["images"] == {}
    # a mouse that Iris knows
    folder = tmp_path / "nas" / "tomasnow" / "TS_261020_007"
    folder.mkdir(parents=True)
    path = iris_list(folder)
    opened = e.mouse.read(e.mouse.look("TS_261020_007"), "tomasnow")
    assert opened.data is None and [p.name for p in opened.iris] == [path.name]
    e.mouse.use(opened)
    with pytest.raises(RuntimeError, match="Program settings"):
        e.mouse.read_iris(path)
    e.cfg["iris"].update(x="same", y="same", z="same")
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    e.mouse.take_iris(e.mouse.read_iris(path), path.name)
    origin, a, _ = e.map.locations
    assert e.mouse.hold and origin.kept["origin"] and origin.kept["reference"].keys() == {"ch525"} and a.kept["from_iris"] == "261113"
    to(e, x=70.0, y=0.0)
    show(e, origin)
    assert len(e.finder.reference.images) == 1  # a list of Iris has only one channel
    e.finder.here_it_is()
    assert not e.mouse.hold and a.at["x"] == pytest.approx(29.5) and origin.at["x"] == pytest.approx(70)
    e.mouse.folders.send()
    assert all(p.read_bytes() == d for p, d in before.items()) and list((folder / "pyRIS").glob("*_rois.json"))


# ---------------------------------------------------------------------- window
@pytest.fixture
def app():
    from PySide6 import QtWidgets

    from labstyle import apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    return app


def test_the_image_of_a_place_is_taken_after_the_stage_came_to_rest(start):
    """Saved while the stage still moves, and with a long average: the image on screen is of the way there."""
    e = start("one")
    e.cfg["acquisition"]["average"] = 60
    calibrated(e)
    choose(e)
    to(e, x=0.0, y=0.0, z_fine=150.0)
    until(e, lambda: e.latest_frame(0) is not None)
    e.go({"x": 100.0, "y": 50.0})
    e.place_image.take()  # at once
    with pytest.raises(RuntimeError, match="wait"):
        e.step_stage("x", 10)  # nothing moves meanwhile
    until(e, lambda: not e.place_image.busy)
    images = e.place_image.images
    assert images.at["x"] == pytest.approx(100, abs=0.1) and images["ch525"][0].shape == (e.job["scan"].shown[3], e.job["scan"].shown[2])
    e.set_origin(images)
    show(e, e.map.locations[0])
    r = find(e, 0)
    assert np.hypot(r.move["x"], r.move["y"]) < 0.5 and r.score > 0.8
    e.go_to({"x": 200.0, "y": 50.0})
    with pytest.raises(RuntimeError, match="on its way"):
        e.place_image.take()
    until(e, lambda: not e.on_the_way)
    e.links["stage"].do(lambda d: d.release("the box")).result(timeout=5)  # it has the stage: this image can still be taken
    until(e, lambda: e.stage_released)
    assert screen(e).at["x"] == pytest.approx(200, abs=0.1)
    e.place_image.take()
    e.stop()
    until(e, lambda: not e.place_image.busy)
    assert e.place_image.images is None and e.place_image.error == "Stopped."
    with pytest.raises(RuntimeError, match="Start Live"):
        e.place_image.take()


def test_window(start, app, monkeypatch, tmp_path):
    e = start("one")
    e.cfg["session_info"]["subject_id"] = "ME_250101_001"  # of the last time: never taken over
    w = TwoPhotonWindow(e)
    w.show()
    asked, said = [], []

    def exec_(dialog):
        asked.append(dialog)
        if dialog.user.count() > 1:
            assert not dialog.ok.isEnabled()  # nobody is chosen for the user
            dialog.user.setCurrentIndex(1)
        elif not dialog.user.count():
            dialog.user.setCurrentText(USER)
        assert dialog.ok.isEnabled()
        return dialog.DialogCode.Accepted
    monkeypatch.setattr(OwnerDialog, "exec", exec_)
    monkeypatch.setattr(MouseId, "_ask", lambda self, *words: said.append(words) or True)

    def wait(done, seconds=25):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, (e.log, w.problem_text())
            app.processEvents()
            time.sleep(0.005)

    def saved():
        """With the image that is taken for it."""
        wait(lambda: w.locations._then is None and not e.place_image.busy)

    def enter(mouse):
        w.mouse.id.setText(mouse)
        w.mouse.enter()
        wait(lambda: w.mouse._work is None)
    try:
        wait(lambda: e.state == "idle")
        assert e.session["subject_id"] == "" and w.mouse.id.text() == ""
        assert not w.mouse.status.isVisible() and not w.mouse.held.isVisible()  # only the field
        w.mouse.id.setText("x")
        w.locations.update_state()
        assert "Press Enter" in w.mouse.status.text()
        w.locations.save.click()
        enter("me_261224_020")
        assert len(asked) == len(said) == 1 and e.session["subject_id"] == MOUSE == w.mouse.id.text() and e.mouse.user == USER
        assert e.map.locations[0].name == "L1"
        w.find.update_state()
        assert "without an image" in w.find.title.text() and not w.find.over.isEnabled()
        w.locations.save.click()
        assert "Start Live first" in w.problem_text() and len(e.map.locations) == 1
        w.live_btn.click()
        wait(lambda: e.state == "live" and all(p.live is not None for p in w.panels))
        w.stage.origin.click()
        saved()
        assert [x.name for x in e.map.locations] == ["Origin", "L1"] and w.locations.table.item(0, 0).text() == "Origin"
        w.locations.table.selectRow(0)
        w.locations.update_state()
        assert not w.locations.delete.isEnabled() and w.locations.save.text() == "Replace reference"
        before = dict(e.map.locations[0].kept["reference"])
        w.rois._drawn("rect", 210, 110, 230, 130)
        time.sleep(1.1)  # its file name has the time
        said_first = []
        monkeypatch.setattr(locations_panel, "go_on", lambda parent, title, words, yes: said_first.append(words) or len(said_first) > 1)
        w.locations.save.click()
        assert e.map.locations[0].kept["reference"] == before and w.locations._then is None  # the answer was no
        assert said_first[0].startswith("Recommended: keep the original reference image of Origin")
        w.locations.save.click()
        saved()
        assert e.map.locations[0].kept["reference"] != before and len(e.map.locations) == 2 and "rois" not in e.map.locations[0].kept
        w.stage._step("x", 1)
        w.stage._step("x", 1)
        wait(lambda: abs(e.position()["x"] - e.map.origin["x"] - 20) < 0.1)
        w.locations.update_state()
        assert w.locations.save.text() == "Save here"
        w.locations.save.click()
        assert not w.locations.save.isEnabled() and len(e.map.locations) == 2
        saved()
        assert w.locations.selected() == 2 and len(e.map.locations) == 3 and w.locations.table.rowCount() == 3
        # opened again: held back until something was found
        enter(MOUSE)
        assert len(asked) == 1 and e.mouse.hold and w.mouse.same.isVisible() and w.locations.selected() == 0
        w.locations.table.selectRow(2)
        w.locations.update_state()
        assert not w.locations.go.isEnabled() and not w.locations.go_z.isEnabled()
        assert e.finder.file["place"] is e.map.locations[2] and e.reference["images"] and [r.name for r in e.regions] == ["R1"]
        w.mouse.same.click()
        assert not e.mouse.hold and not w.mouse.same.isVisible()
        w.locations.table.selectRow(2)
        w.locations.update_state()
        assert w.locations.go.isEnabled()
        # mounted again: it asks before it changes the list, once
        asks, answers = [], [False, True]
        monkeypatch.setattr(find_panel, "go_on", lambda parent, title, words, yes: asks.append(words) or answers.pop(0))
        enter(MOUSE)
        place = e.map.locations[2]
        w.locations.table.selectRow(2)
        kept = [dict(x.at) for x in e.map.locations]

        def measured():
            e.finder.proposed = e.finder._shift_to({**place.at, "x": place.at["x"] + 30}, None)
            e.finder.proposed.score = 0.86
            w.find.update_state()
            w.find.update_state()
            wait(lambda: e.finder.proposed is None and not w.find._asking)
        measured()
        assert len(asks) == 1 and "x +30.0 µm" in asks[0] and "original reference images are kept" in asks[0]
        assert asks[0].startswith("Recommended: update all 3 saved locations.") and "mounted again" in asks[0] and "86 %" in asks[0]
        assert e.mouse.hold and [x.at for x in e.map.locations] == kept
        measured()
        assert len(asks) == 2 and not e.mouse.hold and [x.at["x"] - k["x"] for x, k in zip(e.map.locations, kept)] == pytest.approx([30] * 3)
        # two users with the same initials
        for user in ("mariexyz", "marieque"):
            (tmp_path / "nas" / user).mkdir(exist_ok=True)
        enter("ME_261224_021")
        assert len(asked) == 2 and e.mouse.user == "mariexyz" and e.map.locations == [] and e.regions
        assert (tmp_path / "nas" / "mariexyz" / "ME_261224_021").is_dir()
        enter("")
        assert e.map is e.mouse.own and e.session["subject_id"] == ""
        enter("a/b")
        assert "only letters" in w.problem_text()
    finally:
        w.close()
