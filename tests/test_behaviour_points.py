"""Behaviour camera: body parts that are clicked in still images, followed without training, and the folder shared with a computer that trains."""

import json
import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from test_behaviour import film, lines, make, until  # noqa: F401 (make is a fixture)

from pyris.engine.behaviour import training
from pyris.engine.behaviour.choose import different, from_recording
from pyris.engine.behaviour.clicked import Clicked, binning_for
from pyris.engine.behaviour.eyefile import EyeWriter, PointsWriter, join_points, read_eye
from pyris.engine.behaviour.labels import TABLE, Labels, part_name
from pyris.engine.behaviour.trackers import WithClicked


def fur(seed=3, h=300, w=420):
    """A pattern that is nowhere the same."""
    v = np.random.default_rng(seed).normal(0, 1, (h, w))
    for axis in (0, 1):
        for _ in range(3):
            v = (np.roll(v, 1, axis) + v + np.roll(v, -1, axis)) / 3
    return np.clip(110 + 30 * v / v.std(), 0, 255).astype(np.uint8)


def moved(image, dx, dy, light=1.0, seed=0):
    noise = np.random.default_rng(seed).normal(0, 3, image.shape)
    return np.clip(light * np.roll(image, (dy, dx), (0, 1)) + noise, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------ the folder with the images
def test_clicked_places_are_kept_as_a_table_of_deeplabcut(tmp_path):
    images, folder = [film(k) for k in range(3)], Labels(tmp_path / "rig_eye")
    assert folder.read() == {} and folder.parts() == []
    folder.put("a.png", {"left ear": (10.25, 20), "snout": (30, 40.5)}, images[0])
    folder.put("b.png", {"snout": (31, 41)}, images[1])
    assert (tmp_path / "rig_eye" / TABLE).read_bytes().decode() == (
        "scorer,,,pyRIS,pyRIS,pyRIS,pyRIS\r\nbodyparts,,,left_ear,left_ear,snout,snout\r\ncoords,,,x,y,x,y\r\n"
        "labeled-data,rig_eye,a.png,10.25,20.00,30.00,40.50\r\nlabeled-data,rig_eye,b.png,,,31.00,41.00\r\n")
    assert folder.read() == {"a.png": {"left_ear": (10.25, 20), "snout": (30, 40.5)}, "b.png": {"snout": (31, 41)}}
    assert np.array_equal(folder.image("b.png"), images[1])
    folder.put("a.png", {"left_ear": (11, 21)})  # instead of those before
    assert folder.read()["a.png"] == {"left_ear": (11, 21)} and list(folder.read()) == ["a.png", "b.png"]
    with pytest.raises(ValueError, match="no image c.png"):
        folder.put("c.png", {"snout": (1, 1)})
    with pytest.raises(ValueError, match="snout already"):
        folder.rename("left_ear", "snout")
    folder.rename("left_ear", "right ear")
    assert folder.parts() == ["right_ear", "snout"]
    looks = folder.looks(["snout", "tail"], 5)
    assert list(looks) == ["snout"] and np.array_equal(looks["snout"][0][0], images[1]) and looks["snout"][0][1:] == (31, 41)
    folder.forget("snout")
    assert folder.read() == {"a.png": {"right_ear": (11, 21)}, "b.png": {}}
    folder.remove("a.png")
    assert list(folder.read()) == ["b.png"] and not (tmp_path / "rig_eye" / "a.png").exists()


def test_names_of_body_parts():
    assert part_name("  left front paw ") == "left_front_paw" and part_name("tail, tip") == "tail_tip" and len(part_name("x" * 99)) == 40
    for words in ("", "  ", ",;"):
        with pytest.raises(ValueError, match="Give the body part a name"):
            part_name(words)


def test_an_image_of_another_program_is_left_out(tmp_path):
    folder = Labels(tmp_path / "rig_eye")
    for n, image in enumerate(map(film, range(2))):
        folder.put(f"{n}.png", {"snout": (50, 60 + n)}, image)
    (folder.folder / "1.png").write_bytes(b"\x89PNG\r\n\x1a\nsomething else")
    with pytest.raises(ValueError, match="1.png is not an image that pyRIS has saved"):
        folder.image("1.png")
    assert [look[2] for look in folder.looks(["snout"], 5)["snout"]] == [60]


# ------------------------------------------------------------------ found again without training
def test_a_clicked_body_part_is_followed_through_light_and_movement():
    image = fur()
    parts = {"snout": (120.0, 90.0), "tail": (300.0, 200.0)}
    t = Clicked({p: [(image, x, y)] for p, (x, y) in parts.items()}, image.shape[1], image.shape[0])
    assert t.parts == ["snout", "tail"] and t.binning == binning_for(420, 300) == 1
    for n in range(20):
        dx, dy = round(30 * np.sin(n / 3)), round(12 * np.cos(n / 2)) - 12
        points, others = t.find(moved(image, dx, dy, light=1 - 0.02 * n, seed=n))
        assert others == () and points.shape == (2, 3) and points[:, 2].min() > 0.8
        assert np.abs(points[:, :2] - np.array(list(parts.values())) - (dx, dy)).max() < 0.6


def test_a_clicked_body_part_that_is_hidden_and_comes_back_elsewhere():
    image = fur()
    t = Clicked({"snout": [(image, 120.0, 90.0)]}, 420, 300)
    assert t.find(image)[0][0, 2] == 1
    for _ in range(3):
        (x, y, sure), = t.find(np.full_like(image, 100))[0]
        assert sure == 0 and abs(x - 120) < 1 and abs(y - 90) < 1  # where it was last
    for n in range(4):
        (x, y, sure), = t.find(moved(image, 150, 60, seed=n))[0]
    assert sure > 0.8 and abs(x - 270) < 0.6 and abs(y - 150) < 0.6


def test_a_large_image_and_a_click_at_its_edge():
    image = np.kron(fur(), np.ones((3, 3), np.uint8))  # 1260 x 900
    t = Clicked({"corner": [(image, 0.0, 899.0)], "tail": [(image, 700.0, 500.0)]}, 1260, 900)
    assert t.binning == 4
    for _ in range(2):
        points, _ = t.find(image)
    assert np.abs(points[:, :2] - [(0, 899), (700, 500)]).max() < 2 and points[:, 2].min() > 0.9


def test_only_images_of_the_present_size_count_and_the_network_goes_first(tmp_path):
    folder, image = Labels(tmp_path / "rig_eye"), fur()
    folder.put("a.png", {"snout": (120, 90), "tail": (300, 200)}, image)
    folder.put("b.png", {"paw": (30, 40)}, film(1))

    class Network:
        parts, others, about = ["snout"], (), {"name": "net", "network": "net.onnx", "trained_on": None, "pupil_points": []}
        at_a_time = 3

        def use(self, settings):
            pass

        def look(self, image):
            return np.array([(1.0, 2.0, 0.5)]), ()

        def place(self, image, seen):
            return seen
    s = {"clicked": ["snout", "tail", "paw"], "labels": (str(folder.folder), 1)}
    t = WithClicked(Network(), s, 420, 300)
    assert t.parts == ["snout", "tail"] and t.about["clicked"] == ["tail"] and t.about["missing"] == ["paw"]
    points, _ = t.find(image)
    assert points[0].tolist() == [1, 2, 0.5] and points[1, :2] == pytest.approx((300, 200), abs=0.5)
    clicked = t.clicked
    t.use({**s, "max_rate_hz": 5.0})
    assert t.clicked is clicked  # it knows where the body parts are
    t.use({**s, "clicked": []})
    assert t.parts == ["snout"] and len(t.find(image)[0]) == 1


def test_few_images_of_a_recording_that_differ():
    scenes = [fur(seed, 120, 160) for seed in (1, 2, 3)]
    images = np.stack([moved(scenes[0 if k < 60 else 1 if k < 80 else 2], 0, 0, seed=k) for k in range(90)])
    chosen = different(images, 3)
    assert [0 if k < 60 else 1 if k < 80 else 2 for k in chosen] == [0, 1, 2]  # one of each, although most are of the first
    assert different(images, 3) == chosen and len(different(images, 20)) == 20 and different(images[:2], 5) == [0, 1]
    assert not set(different(images, 5, without=chosen)) & set(chosen) and different(images[:0], 5) == []


@pytest.mark.parametrize("ending, about", [(".eye", "S1-T5_eye.json"), ("_eye.eye", "S1-T5_eye_eye.json")])
def test_images_of_a_recording_are_where_the_camera_saw_them(tmp_path, ending, about):
    """Only a part of the image was saved in it."""
    file = tmp_path / f"S1-T5{ending}"
    w = EyeWriter(file)
    for n in range(12):
        w.write(film(n)[20:100, 30:151], n, n)
    w.close()
    assert [i.shape for _, i in from_recording(file, 3)] == [(80, 121)] * 3  # nothing says where the part was
    (tmp_path / about).write_text(json.dumps({"saved": {"region": [30, 20, 121, 80]}, "camera": {"size": [160, 120]}}))
    got = from_recording(file, 5, known=[f"{file.stem}_000000.png"])
    assert len(got) == 5 and f"{file.stem}_000000.png" not in dict(got)
    for name, image in got:
        n = int(name.removesuffix(".png").rsplit("_", 1)[1])
        assert image.shape == (120, 160) and np.array_equal(image[20:100, 30:151], film(n)[20:100, 30:151]) and image[:20].max() == 0 == image[:, :30].max()


def test_a_points_file_with_body_parts_that_came_later(tmp_path):
    files = [tmp_path / "x_points.csv", tmp_path / "x_points_2.csv", tmp_path / "x_points_3.csv"]
    for n, (file, parts) in enumerate(zip(files, (["eye"], ["eye", "tail"], ["tail"]))):
        w = PointsWriter(file, parts, ["pupil_diameter"] if n == 0 else [])
        for k in range(2):
            w.write(10 * n + k, 10 * n + k, 1.0, 2.0, 3.0, np.full((len(parts), 3), n + 0.5), [7.0] if n == 0 else [])
        w.close()
    join_points(files)
    rows = lines(files[0])
    assert list(rows[0]) == ["image", "saved", "ms", "clock_ms", "delay_ms", "tail_x", "tail_y", "tail_likelihood", "eye_x", "eye_y", "eye_likelihood", "pupil_diameter"]
    assert [r["image"] for r in rows] == ["0", "1", "10", "11", "20", "21"] and [r["tail_x"] for r in rows] == ["", "", "1.50", "1.50", "2.50", "2.50"]
    assert [r["eye_x"] for r in rows] == ["0.50", "0.50", "1.50", "1.50", "", ""] and rows[1]["pupil_diameter"] == "7.000" and rows[2]["pupil_diameter"] == ""
    assert [f.exists() for f in files] == [True, False, False]


# ------------------------------------------------------------------ the engine
CORNER = 230.0, 226.0  # of the simulated eye, which does not move. Only its pupil does


def still(e):
    until(lambda: e.latest() is not None)
    return e.latest().image.copy()


def test_what_is_clicked_is_followed_at_once_also_during_a_recording(make, tmp_path):  # noqa: F811
    e = make(tracking={"model": "", "on": False}, first_s=60)
    assert e.tracking_status == "off"
    image = still(e)
    e.record_by_hand(True)
    e.label("one.png", {"eye corner": CORNER}, image)
    assert e.cfg["tracking"]["on"] and e.cfg["tracking"]["clicked"] == ["eye_corner"]
    until(lambda: e.tracker.get("parts") == ["eye_corner"] and e.latest().points is not None)
    assert np.abs(e.latest().points[0, :2] - CORNER).max() < 1
    until(lambda: e.state == "recording" and e.latest().file and e.latest().index > 20)
    e.label("one.png", {"eye_corner": CORNER, "fur": (150.0, 100.0)})
    until(lambda: e.tracker["parts"] == ["eye_corner", "fur"])
    until(lambda: np.isfinite(e.values(20)[1][-1]).all())
    (corner, _, _), fur = e.values(20)[1][0]
    assert abs(corner - CORNER[0]) < 1 and np.isnan(fur[:2]).all()  # the course of the first one goes back to before that
    e.record_by_hand(False)
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"] and e.shutdown().failed == []
    name = e.recordings[0]["base"]
    rows, about = lines(tmp_path / "data" / f"{name}_eye_points.csv"), json.loads((tmp_path / "data" / f"{name}_eye.json").read_text())
    assert about["images_lost"] == 0 and about["images"] == len(read_eye(tmp_path / "data" / f"{name}.eye")[1]) and about["tracking"]["clicked"] == ["eye_corner", "fur"]
    assert rows[0]["fur_x"] == "" and rows[-1]["fur_x"] != "" and all(abs(float(r["eye_corner_x"]) - CORNER[0]) < 1 for r in rows)
    assert abs(float(rows[-1]["fur_x"]) - 150) < 1.5 and abs(float(rows[-1]["fur_y"]) - 100) < 1.5
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == [f"{name}{end}" for end in (".eye", "_eye.json", "_eye_points.csv")]


def test_clicked_body_parts_come_and_go(make):  # noqa: F811
    e = make(tracking={"model": ""}, first_s=60)
    image = still(e)
    assert e.tracking_status == "off"  # nothing to follow
    e.label("one.png", {"corner": CORNER, "fur": (150.0, 100.0)}, image)
    until(lambda: e.tracker.get("parts") == ["corner", "fur"])
    e.follow_part("corner", False)
    until(lambda: e.tracker["parts"] == ["fur"])
    e.label("two.png", {"corner": CORNER}, image)  # another image of it is no reason to follow it again
    assert e.cfg["tracking"]["clicked"] == ["fur"] and e.labels.parts() == ["corner", "fur"]
    e.follow_part("corner", True)
    e.rename_part("fur", "left ear")
    until(lambda: e.tracker["parts"] == ["left_ear", "corner"])
    e.unlabel("one.png")
    until(lambda: e.tracker["parts"] == ["corner"])
    assert e.cfg["tracking"]["clicked"] == ["corner"]
    e.forget_part("corner")
    until(lambda: e.tracking_status == "off")
    assert e.labels.read() == {"two.png": {}} and e.cfg["tracking"]["on"]


# ------------------------------------------------------------------ the folder shared with the computer that trains
def clicked(folder, n=5):
    folder = Labels(folder)
    for k in range(n):
        folder.put(f"{k}.png", {"snout": (50.0 + k, 60.0), **({"tail": (20.0, 30.0 + k)} if k % 2 else {})}, film(k))
    return folder


def test_two_computers_and_one_folder(tmp_path, monkeypatch):
    nas = tmp_path / "nas"
    nas.mkdir()
    here, there = training.Shared(nas, "rig_eye"), training.Shared(nas, "rig_eye")
    assert training.sets(nas) == [] and there.request() == there.wanted("gpu", 60) == here.newest() == here.status() == {}
    labels = clicked(tmp_path / "labels" / "rig_eye")
    labels.put("empty.png", {}, film(9))
    request = here.send(labels, {"binning": 2, "region": None, "size": [160, 120]})
    assert training.sets(nas) == ["rig_eye"] and there.wanted("gpu", 60) == request
    assert request["images"] == 5 and request["parts"] == {"snout": 5, "tail": 2} and request["binning"] == 2
    assert {f: at for f, at in there.labels.read().items() if at} == {f: at for f, at in labels.read().items() if at}
    assert np.array_equal(there.labels.image("3.png"), film(3)) and not (there.labels.folder / "empty.png").exists()
    monkeypatch.setattr(training.socket, "gethostname", lambda: "GPU")
    there.say(request, "training", epoch=3, epochs=10)
    assert there.wanted("gpu", 60) == request and there.wanted("other", 60) == {}  # one is at it. After a new start it goes on
    old = time.time() - 100
    os.utime(there.folder / training.STATUS, (old, old))
    assert there.wanted("other", 60) == request  # that one has been silent for too long
    there.give(request, b"a network", {"off_px": 2.5})
    there.say(request, "done")
    assert there.wanted("gpu", 60) == {}
    new = here.newest()
    assert new["id"] == request["id"] and new["off_px"] == 2.5 and new["binning"] == 2 and open(new["file"], "rb").read() == b"a network"
    labels.put("0.png", {"snout": (1.0, 2.0)})
    monkeypatch.setattr(training.time, "strftime", lambda _: "2099-01-01_000000")
    again = here.send(labels, {})
    assert there.wanted("gpu", 60) == again and there.labels.read()["0.png"] == {"snout": (1, 2)}
    there.say(again, "failed", words="no graphics card")
    assert there.wanted("gpu", 60) == {} and here.newest()["id"] == request["id"]
    with pytest.raises(OSError, match="cannot be reached"):
        training.Shared(tmp_path / "nowhere", "rig_eye").send(labels, {})


def test_a_file_that_is_written_anew_is_read_a_moment_later(tmp_path, monkeypatch):
    shared, over = training.Shared(tmp_path, "rig_eye"), threading.Event()
    asked = {"id": "1", "images": list(range(300))}
    training._write(shared.folder / training.REQUEST, asked)

    def other_computer():
        while not over.is_set():
            training._write(shared.folder / training.REQUEST, asked)
    writes = threading.Thread(target=other_computer)
    writes.start()
    try:
        assert all(shared.request() == asked for _ in range(300))
    finally:
        over.set()
        writes.join()
    read, refused = Path.read_bytes, []

    def busy(self):  # Windows, at the moment when the new file takes the place of the old one
        if refused:
            raise refused.pop()
        return read(self)
    monkeypatch.setattr(Path, "read_bytes", busy)
    refused += [PermissionError(13, "Permission denied")] * 3
    assert shared.request() == asked and not refused
    refused += [PermissionError(13, "Permission denied")] * 1000  # it stays so, for example without the right to read it: that is told
    with pytest.raises(PermissionError):
        shared.request()


def test_the_window_hears_what_the_other_computer_does(tmp_path, monkeypatch):
    monkeypatch.setattr(training.Training, "LOOK_S", 0.02)
    said, t = [], None
    t = training.Training(lambda words, level: said.append((level, words)))
    try:
        assert t.state() == ("idle", "No shared folder is set")
        with pytest.raises(ValueError, match="shares with the one that trains"):
            t.send(Labels(tmp_path), {})
        t.use(str(tmp_path / "nas"), "rig_eye")
        until(lambda: t.state()[0] == "error" and "cannot be reached" in t.state()[1])
        time.sleep(0.1)
        assert len(said) == 1  # not again and again
        (tmp_path / "nas").mkdir()
        until(lambda: t.state() == ("idle", "Nothing was sent yet"))
        t.send(clicked(tmp_path / "labels" / "rig_eye"), {"binning": 2, "region": None})
        until(lambda: "5 images are waiting" in t.state()[1])
        there = training.Shared(tmp_path / "nas", "rig_eye")
        request = there.request()
        there.say(request, "training", epoch=50, epochs=200)
        until(lambda: t.state() == ("busy", "Training with 5 images, 25 % done"))
        monkeypatch.setattr(training.Training, "SILENT_S", 0.05)
        until(lambda: t.state()[0] == "warning" and "has said nothing" in t.state()[1])
        there.say(request, "failed", words="out of memory")
        until(lambda: t.state() == ("error", "The training failed: out of memory"))
        with pytest.raises(ValueError, match="no new network"):
            t.fetch(tmp_path / "networks")
        there.give(request, b"a network", {"off_px": 2.5})
        there.say(request, "done")
        until(lambda: t.state()[0] == "ok" and t.network)
        t.fetch(tmp_path / "networks")
        until(lambda: t.fetched)
        about, file = t.fetched
        assert about["off_px"] == 2.5 and file.read_bytes() == b"a network" and file.parent == tmp_path / "networks"
    finally:
        t.close()
    until(lambda: not t._thread.is_alive())


def test_a_folder_that_hangs_holds_nothing_up(tmp_path, monkeypatch):
    go_on = threading.Event()
    monkeypatch.setattr(training.Shared, "request", lambda self: go_on.wait(20) and {})
    monkeypatch.setattr(training.Training, "HANGS_S", 0.1)
    t = training.Training(lambda *_: None)
    began = time.monotonic()
    t.use(str(tmp_path), "rig_eye")
    until(lambda: t.state() == ("warning", "The shared folder does not answer"))
    t.close()
    assert time.monotonic() - began < 10  # and not the 20 s that the folder takes
    go_on.set()


def test_from_the_clicks_to_the_new_network(make, tmp_path, monkeypatch):  # noqa: F811
    import pupil_points
    monkeypatch.setattr(training.Training, "LOOK_S", 0.05)
    e = make(tracking={"model": ""}, first_s=60, listen=False)
    image = np.full((480, 744), 90, np.uint8)
    e.set_training(folder=str(tmp_path / "nas"))
    (tmp_path / "nas").mkdir()
    for k in range(e.LEAST_IMAGES):
        with pytest.raises(ValueError, match="in at least 4 images"):
            e.train()
        e.label(f"{k}.png", {"nose": (300.0 + k, 200.0), "tail": (600.0, 210.0)}, image)
    e.set_tracking(region=[250, 100, 200, 200])
    e.set_training(any_direction=True)
    e.train()
    there = training.Shared(tmp_path / "nas", training.set_name(e.cfg))
    until(there.request)
    request = there.request()
    assert request["binning"] == 2 and request["region"] is None and request["size"] == [744, 480] and request["any_direction"]  # the tail is outside the region
    there.give(request, pupil_points.FILE.read_bytes(), {"off_px": 1.5})
    until(lambda: e.training.network)
    e.fetch_network()
    until(lambda: e.training.fetched)
    e.use_network()
    until(lambda: e.tracker.get("name") and "tail" in e.tracker["parts"])
    t = e.cfg["tracking"]
    assert t["method"] == "network" and t["model"].endswith(f"{request['id']}.onnx") and t["region"] is None and t["binning"] == 2
    assert e.tracker["clicked"] == ["tail"] and e.tracker["parts"].count("nose") == 1  # the network knows the nose, the tail is still found by its look
    e.forget_part("tail")
    e.set_tracking(region=[250, 100, 200, 200])
    e.train()
    until(lambda: there.request().get("region") == [250, 100, 200, 200])
