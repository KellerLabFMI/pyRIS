"""tools/deeplabcut/: the program that trains networks for pyRIS on another computer. DeepLabCut itself is not there in these tests: a small program
says and writes what train_clicked.py does."""

import importlib.util
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from test_behaviour import film

from pyris.engine.behaviour.labels import Labels
from pyris.engine.behaviour.small import in_the_image, in_the_small_image, small
from pyris.engine.behaviour.training import STATUS, Shared, Training

FAKE = """import json, sys, time
from pathlib import Path
what, images, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[sys.argv.index("--out") + 1])
for k in range(1, 5 if what != "slow" else 5000):
    print(f"Epoch {k}/4 (lr=0.0005), train loss 0.01", file=sys.stderr)
    time.sleep(0.05)
if what == "fails":
    raise ValueError("the graphics card has not enough memory")
out.write_bytes(" ".join([str(len(list(images.glob("*.png")))), *sys.argv[sys.argv.index("--binning"):sys.argv.index("--work")]]).encode())
out.with_suffix(".json").write_text(json.dumps({"off_px": 1.5, "off_px_of": {"snout": 1.5}, "kept_back": 1, "minutes": 0.1, "network": "cspnext_s"}))
"""
HOW = {"binning": 2, "region": [10, 20, 200, 100], "size": [320, 240]}


def tool(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / "tools" / "deeplabcut" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """(the program, do(what): one look into the shared folder and what follows, the shared folder of one camera, its images)"""
    program = tool("training_computer")
    for name, seconds in (("SAY_S", 0.05), ("AGAIN_S", 0.05), ("BOTH_S", 0.0)):
        monkeypatch.setattr(program, name, seconds)
    monkeypatch.setattr(program.socket, "gethostname", lambda: "GPU")
    (tmp_path / "fake.py").write_text(FAKE)
    (tmp_path / "nas").mkdir()
    labels = Labels(tmp_path / "here" / "rig_eye")
    for k in range(3):
        labels.put(f"a_{k}.png", {"snout": (30 + k, 40)}, film(k))

    def do(what="works"):
        found = program.waiting(tmp_path / "nas", "gpu")
        return found and program.do(*found, "gpu", tmp_path / "work", [sys.executable, str(tmp_path / "fake.py"), what])
    return program, do, Shared(tmp_path / "nas", "rig_eye"), labels


def test_images_are_trained_with_and_the_network_comes_back(computer, capsys):
    _, do, shared, labels = computer
    assert do() is None  # nothing is there yet
    request = shared.send(labels, HOW)
    assert do() is True
    about = shared.newest()
    assert (about["id"], about["off_px"], about["binning"], about["region"], about["network"]) == (request["id"], 1.5, 2, [10, 20, 200, 100], "cspnext_s")
    assert Path(about["file"]).read_bytes() == b"3 --binning 2 --region 10 20 200 100"
    assert shared.status()["state"] == "done" and do() is None
    said = capsys.readouterr().out
    assert "rig_eye: 3 images with snout" in said and "off by 1.5 px (median): snout 1.5" in said


def test_a_training_that_fails_says_why_and_is_not_tried_again(computer, capsys):
    _, do, shared, labels = computer
    shared.send(labels, HOW)
    assert do("fails") is False
    window = Training(lambda text, level: None)
    window.shared = shared
    window._look(shared)
    assert window.state() == ("error", "The training failed: ValueError: the graphics card has not enough memory")
    assert "Epoch 4/4" in capsys.readouterr().out  # the last lines
    assert do() is None


def test_newer_images_end_the_training_and_come_next(computer):
    _, do, shared, labels = computer
    first, done = shared.send(labels, HOW), []
    worker = threading.Thread(target=lambda: done.append(do("slow")))
    worker.start()
    end = time.monotonic() + 20
    while not shared.status().get("epoch"):
        assert time.monotonic() < end, "it says nothing"
        time.sleep(0.02)
    assert shared.status()["computer"] == "gpu"
    while (second := shared.send(labels, HOW))["id"] == first["id"]:
        time.sleep(0.2)
    worker.join(20)
    assert done == [True] and shared.newest() == {}
    assert do() is True and shared.newest()["id"] == second["id"]


def test_a_shared_folder_that_is_away_for_a_while_does_not_end_the_training(computer, monkeypatch, capsys):
    _, do, shared, labels = computer
    shared.send(labels, HOW)
    give, tries = Shared.give, []

    def later(self, *a):
        tries.append(time.monotonic())
        if len(tries) < 3:
            raise OSError("the server is away")
        give(self, *a)
    monkeypatch.setattr(Shared, "give", later)
    assert do() is True and len(tries) == 3 and shared.newest()
    said = capsys.readouterr().out
    assert said.count("does not answer: the server is away") == 1 and "answers again" in said


def test_who_takes_what_was_asked_for(computer):
    program, _, shared, labels = computer
    request = shared.send(labels, HOW)
    shared.say(request, "training")  # by "gpu"
    assert shared.wanted("gpu", 900) == request  # it was switched off in between
    assert shared.wanted("another", 900) == {}
    old = time.time() - 1000
    os.utime(shared.folder / STATUS, (old, old))
    assert shared.wanted("another", 900) == request  # it has said nothing for a long time
    shared.say(request, "stopped")
    assert shared.wanted("another", 900) == request
    for state in ("done", "failed"):
        shared.say(request, state)
        assert shared.wanted("another", 900) == shared.wanted("gpu", 900) == {}
    (shared.folder / "request.json").write_text(json.dumps({**request, "id": "../../somewhere"}))
    assert shared.request() == {}


def test_images_for_the_training_are_those_that_the_tracking_sees(tmp_path):
    program, labels, region = tool("train_clicked"), Labels(tmp_path / "rig_eye"), [20, 30, 101, 80]
    labels.put("b.png", {"snout": (40, 50.5), "tail_tip": (5, 50)}, film(1))  # the tail is outside of the region
    labels.put("a.png", {"snout": (41, 51)}, film(0))
    labels.put("c.png", {"tail_tip": (6, 51)}, film(2))
    labels.put("d.png", {}, film(3))
    images = program.images_of(labels, region, 3)
    assert [(file, list(points)) for file, _, points in images] == [("a.png", ["snout"]), ("b.png", ["snout"])]
    h, w = film(0).shape
    assert np.array_equal(images[0][1], small(film(0), region, 3))
    x, y = images[1][2]["snout"]
    assert in_the_image([(x, y, 1)], region, w, h, 3)[0].tolist() == pytest.approx([40, 50.5, 1])
    assert in_the_small_image([(20 + 1, 30 + 1)], region, w, h, 3).tolist() == [[0, 0]]  # the middle of the first 3 x 3 pixels


def test_an_animal_that_can_face_any_direction_is_told_to_the_training(computer):
    _, do, shared, labels = computer
    for on in (False, True):
        network = shared.folder / "networks"
        shared.send(labels, {**HOW, "any_direction": on, "id": f"2026-01-0{1 + on}_000000"})
        do()
        assert (b"--any-direction" in max(network.glob("*.onnx")).read_bytes()) == on


def test_images_are_turned_and_never_mirrored(tmp_path):
    program, config = tool("train_clicked"), tmp_path / "pytorch_config.yaml"
    config.write_text("data: {train: {crop_sampling: {}, affine: {p: 0.5, rotation: 30, scaling: [0.5, 1.25], translation: 0}, hflip: true}}\n"
                      "runner: {snapshots: {}, scheduler: {params: {}}}\ntrain_settings: {}\n")
    as_it_was = program.how_to_train(config, 100, 320, 240)["data"]["train"]
    assert as_it_was["affine"]["rotation"] == 30
    turned = program.how_to_train(config, 100, 320, 240, any_direction=True)["data"]["train"]
    assert turned["affine"]["rotation"] == 180 and turned["affine"]["scaling"] == [0.8, 1.25] and turned["hflip"] is False


def test_every_body_part_keeps_an_image_for_the_training():
    program = tool("train_clicked")
    images = [(f"{k}.png", None, {"snout": (1, 1), **({"tail_tip": (2, 2)} if k == 7 else {})}) for k in range(24)]
    back = program.kept_back(images)
    assert len(back) == 3 and 7 not in back
    assert program.kept_back(images[:2]) in ([0], [1])
    assert program.kept_back([("a", None, {"snout": (1, 1)}), ("b", None, {"eye": (1, 1)})]) == [1]


def test_the_network_sees_the_images_as_live_and_at_every_place_of_its_grid():
    program = tool("train_clicked")
    for side in range(33, 449):
        part = program.seen_at_a_time(side)
        assert part % program.GRID == 0 and 0 <= part - side < program.GRID, side
    assert program.seen_at_a_time(960) == program.LARGEST
    image = film(0)
    h, w = image.shape
    live, moved = program.as_live(image), program.as_live(image, program.GRID)
    assert live.shape == tuple(program.seen_at_a_time(s) for s in image.shape) == tuple(s - program.GRID for s in moved.shape)
    for padded in (live, moved):  # nothing is moved: the points stay where they are
        assert (padded[:h, :w] == image).all() and not padded[h:].any() and not padded[:, w:].any()
