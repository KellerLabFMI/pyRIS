"""tools/quests/: the program that trains the networks of Quests on another computer. PyTorch and DeepLabCut are not there in these tests: a small program
says and writes what a training does. What the answers mean for a training, and how two networks are compared, is tested as it is."""

import importlib.util
import json
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from test_quests import MISSED, SPOTS, UM, answered, pose, spines

from pyris.engine.quests import files, networks
from pyris.engine.quests.files import NO, UNSURE, YES, Question
from pyris.engine.quests.play import Play
from pyris.engine.twophoton import spines as spines3d

TOOLS = Path(__file__).parents[1] / "tools"
FAKE = """import json, sys, time
from pathlib import Path
how, game, place = sys.argv[1], sys.argv[2], Path(sys.argv[3])
for k in range(1, 5 if how != "slow" else 5000):
    print(f"Epoch {k}/4 error 0.1", flush=True)
    time.sleep(0.05)
if how == "fails":
    raise MemoryError("the graphics card has not enough memory")
if how == "too few":
    (place / "result.json").write_text(json.dumps({"problem": "At least 5 spines are needed"}))
    sys.exit()
labels = sorted(f.name for f in (place / "labels" / game).rglob("*.npz"))
old = {f.name: f.read_text() for f in (place / "old").iterdir()}
(place / "new").mkdir()
(place / "new" / "network.onnx").write_text(json.dumps([labels, old]))
(place / "new" / "network.pt").write_text("new weights")
found = lambda n: {"right": n, "missed": 100 - n, "wrong": 10, "f1": n / 100}
(place / "result.json").write_text(json.dumps({"network": "network.onnx", "old": found(60), "new": found({"worse": 50, "a bit": 62}.get(how, 80)), "better": True, "images": 16}))
"""


def tool(folder, name):
    for f in ("quests", "deepd3", "deeplabcut"):
        if str(TOOLS / f) not in sys.path:
            sys.path.append(str(TOOLS / f))
    spec = importlib.util.spec_from_file_location(name, TOOLS / folder / f"{name}.py")
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------- when it trains, and what becomes of it
@pytest.fixture
def computer(tmp_path, monkeypatch):
    """look(how): one look into the shared folder and what follows; its records[0]: this computer records; said: what it has said."""
    program = tool("quests", "trainer")
    for name, seconds in (("SAY_S", 0.05), ("STOP_S", 0.05), ("BOTH_S", 0.0), ("AGAIN_S", 0.05)):
        monkeypatch.setattr(program, name, seconds)
    monkeypatch.setattr(program.socket, "gethostname", lambda: "GPU")
    (tmp_path / "fake.py").write_text(FAKE)
    records, said, made = [False], [], {}

    def look(how="works", games=("spines",)):
        if games not in made:
            made[games] = program.Trainer(tmp_path / "nas", tmp_path / "work", games, None, lambda: records[0], said.append)
        made[games].command = [sys.executable, str(tmp_path / "fake.py"), how]
        return made[games].look()
    look.program, look.records, look.said, look.folder, look.work = program, records, said, tmp_path / "nas", tmp_path / "work"
    first = tmp_path / "first.onnx"
    first.write_text("the first one")
    first.with_suffix(".pt").write_text("its weights")
    monkeypatch.setattr(program, "tell", said.append)
    program.begin(look.folder, "spines", first)
    networks.set_enough(look.folder, 20)
    return look


def answer(folder, first, last, game="spines", who="Anna"):
    """So many images, each with one small answer."""
    for k in range(first, last):
        q = Question(game, "rig-a", f"S{k}", np.zeros((3, 9, 9), np.int16), name=files.name_for(f"S{k}", 0), um=(1.0, 1.0))
        a = Play(q).answer(who)
        a.by = who
        files.write_answer(folder, q, a)


def test_twenty_new_images_begin_a_training_and_a_better_network_is_used(computer):
    answer(computer.folder, 0, 19)
    assert computer() is None
    answer(computer.folder, 19, 20)
    answer(computer.folder, 20, 25, who=files.PROGRAM)  # labels to start with are used, but do not count as answered
    before = networks.newest(computer.folder, "spines")[0]
    assert computer() is True
    after, about = networks.newest(computer.folder, "spines")
    labels, old = json.loads(after.read_text())
    assert len(labels) == 2 * 25 and old == {"network.onnx": "the first one", "network.pt": "its weights"}
    assert after != before and after.with_suffix(".pt").read_text() == "new weights" and (about["answers"], about["from"]) == (20, before.name)
    told = networks.state(computer.folder, "spines")
    assert (told["state"], told["better"], told["answers"]) == ("done", True, 20)
    assert told["words"] == ("The new network finds 80 of 100, and 10 where there are none, in recordings that it never saw. The one before: 60 of 100, and 10 "
                             "where there are none. It is used from now on")
    assert computer() is None and not any(computer.work.iterdir())
    answer(computer.folder, 20, 39)  # five of them have the answer of a program already
    assert computer() is None
    answer(computer.folder, 39, 40)
    assert computer() is True


def test_without_another_number_a_training_waits_for_a_hundred_images(computer):
    (computer.folder / networks.SETTINGS).unlink()
    answer(computer.folder, 0, 99)
    assert computer() is None
    answer(computer.folder, 99, 100)
    assert computer() is True and networks.newest(computer.folder, "spines")[1]["answers"] == 100
    networks.set_enough(computer.folder, 10)  # it counts at once, also for a program that runs
    answer(computer.folder, 100, 125)
    assert computer() is True


@pytest.mark.parametrize("how, words", (("worse", "So the one before stays"), ("a bit", "That can be chance, so the one before stays until there are more answers")))
def test_a_network_that_is_not_clearly_better_is_not_used(computer, how, words):
    answer(computer.folder, 0, 20)
    assert computer(how) is True
    told = networks.state(computer.folder, "spines")
    assert len(networks.all_of(computer.folder, "spines")) == 1 and told["words"].endswith(words) and told["better"] is False
    assert computer() is None  # the same images would give the same


def test_a_server_that_is_away_for_a_moment_does_not_end_a_training(computer, monkeypatch):
    answer(computer.folder, 0, 20)
    copy, away = computer.program.shutil.copy2, [3]

    def copies(*a):
        if away[0]:
            away[0] -= 1
            raise OSError("the server is away")
        return copy(*a)
    monkeypatch.setattr(computer.program.shutil, "copy2", copies)
    assert computer() is True and away == [0]
    assert networks.state(computer.folder, "spines")["state"] == "done" and sum("the server is away" in words for words in computer.said) == 1


def test_a_difference_has_to_be_larger_than_chance():
    def found(right, missed, wrong, **more):
        return {"right": right, "missed": missed, "wrong": wrong, "f1": 2 * right / (2 * right + missed + wrong), **more}
    assert networks.clearly_better(found(60, 40, 10), found(80, 20, 10)) and not networks.clearly_better(found(80, 20, 10), found(60, 40, 10))
    assert "chance" in networks.against(found(20, 10, 4), found(23, 7, 4)) and networks.clearly_better(found(200, 100, 40), found(230, 70, 40))
    assert not networks.clearly_better(found(50, 50, 300), found(0, 100, 0))  # fewer errors, because it finds nothing
    assert "finds less" in networks.against(found(170, 30, 670), found(70, 130, 50))  # f1 0.44 instead of 0.33
    assert "finds less" not in networks.against(found(80, 20, 60), found(72, 28, 10)) and networks.clearly_better(found(80, 20, 60), found(72, 28, 10))
    assert "fewer than 30" in networks.against(found(7, 7, 4), found(14, 0, 0)) and networks.clearly_better(found(15, 15, 9), found(30, 0, 0))
    assert networks.clearly_better({**found(200, 0, 0, close=100), "f1": 0.67}, {**found(200, 0, 0, close=150), "f1": 0.86})  # points: all found, and now much closer
    rng, wins = np.random.default_rng(0), 0
    for _ in range(400):  # two networks that are equally good
        a, b = (found(int(n), 100 - int(n), int(w)) for n, w in zip(rng.binomial(100, 0.8, 2), rng.poisson(10, 2)))
        wins += networks.clearly_better(a, b)
    assert wins < 0.2 * 400


@pytest.mark.parametrize("how, words", (("fails", "MemoryError: the graphics card has not enough memory"), ("too few", "At least 5 spines are needed")))
def test_a_training_that_fails_says_why_and_waits_for_more_images(computer, how, words):
    answer(computer.folder, 0, 20)
    assert computer(how) is False
    told = networks.state(computer.folder, "spines")
    assert told["state"] == "failed" and words in told["words"] and words in computer.said[-1]
    assert len(list(computer.work.iterdir())) == 1  # to have a look at it
    assert computer() is None and networks.in_words(told, 20, networks.enough(computer.folder)).endswith("The next network learns after 20 more images")


def test_a_training_ends_at_once_when_this_computer_records(computer):
    answer(computer.folder, 0, 20)
    done = []
    worker = threading.Thread(target=lambda: done.append(computer("slow")))
    worker.start()
    until(lambda: networks.state(computer.folder, "spines").get("done"))
    assert networks.in_words(networks.state(computer.folder, "spines"), 20).startswith("A network learns from 20 images now")
    computer.records[0] = True
    start = time.monotonic()
    worker.join(20)
    assert done == [True] and time.monotonic() - start < 5
    assert networks.state(computer.folder, "spines")["state"] == "waiting" and not any(computer.work.iterdir())
    assert computer() is None  # still recording
    computer.records[0] = False
    assert computer() is True and networks.newest(computer.folder, "spines")[1]["answers"] == 20


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def test_what_another_computer_trains_is_left_to_it(computer, monkeypatch):
    answer(computer.folder, 0, 20)
    networks.say(computer.folder, "spines", state="training", answers=20, before=0, done=0.1, computer="other")
    assert computer() is None and computer() is None
    monkeypatch.setattr(computer.program, "SILENT_S", 0.0)  # it has said nothing for a long time
    assert computer() is True


def test_a_game_without_a_first_network_says_so(computer):
    answer(computer.folder, 0, 20, "cells")
    assert computer(games=("cells",)) is None and computer(games=("cells",)) is None
    assert [w for w in computer.said if "cells" in w] == ["There are 20 images with cells, but no network to begin with: --begin cells FILE"]


def test_the_first_network_needs_its_weights(computer, tmp_path):
    (tmp_path / "cells.onnx").write_text("a network")
    with pytest.raises(SystemExit, match="cells.pth is missing beside cells.onnx"):
        computer.program.begin(computer.folder, "cells", tmp_path / "cells.onnx")
    (tmp_path / "cells.pth").write_text("weights")
    computer.program.begin(computer.folder, "cells", tmp_path / "cells.onnx")
    file, about = networks.newest(computer.folder, "cells")
    assert file.with_suffix(".pth").read_text() == "weights" and about["trained_as"] == "cells"
    with pytest.raises(SystemExit, match="need no network"):
        computer.program.begin(computer.folder, "pose", tmp_path / "cells.onnx")


# ---------------------------------------------------------------------- spines: what the answers mean for a training
def judged(folder, q, *said, click=None):
    p = Play(q)
    for what in said:
        p.say(what)
    if click:
        p.click(*click)
    p.say(YES)
    files.write_answer(folder, q, p.answer("Anna"))


def test_what_is_learned_from_the_answers_about_spines(tmp_path):
    t = tool("quests", "train_spines")
    q = spines("S1__000")
    judged(tmp_path, q, YES, NO, UNSURE, click=MISSED)
    other = spines("S2__000", place="place 2")
    p = Play(other)
    p.say(YES), p.say(NO), p.say(YES), p.say(UNSURE)  # perhaps one is missing
    files.write_answer(tmp_path, other, p.answer("Anna"))
    (e, f) = t.read(tmp_path / "spines")
    assert e.image.min() == 0 and e.image.max() == 1 and np.allclose(e.size_um, (1, UM, UM)) and (e.place, f.place) == ("place 1", "place 2")
    assert (e.kind[q.marks == 1] == t.YES).all() and (e.kind[q.marks == 2] == t.NO).all() and (e.kind[q.marks == 3] == t.UNKNOWN).all()
    assert e.kind[MISSED] == t.YES and e.kind[2, 110, 60] == t.NO  # nothing is missing, so there is none
    assert f.kind[2, 110, 60] == t.UNKNOWN and (f.kind[q.marks == 2] == t.NO).all()
    assert sorted(what for _, what in e.spots) == [t.NO, t.YES, t.YES]
    assert any(np.allclose(at, MISSED, atol=1) for at, what in e.spots if what == t.YES)


def test_two_networks_are_compared_by_the_spines_that_they_find(tmp_path):
    t = tool("quests", "train_spines")
    judged(tmp_path, spines(), YES, NO, YES, click=MISSED)
    (e,) = t.read(tmp_path / "spines")
    nothing = {"right": 0, "missed": 3, "wrong": 0}
    assert t.compared([], e) == nothing
    near = [(at[0], at[1] + 2, at[2] - 1) for at in (*SPOTS, MISSED)]
    assert t.compared(near, e) == {"right": 3, "missed": 0, "wrong": 1}  # the second one is none
    assert t.compared([near[0], near[0]], e) == {"right": 1, "missed": 2, "wrong": 1}  # two marks on one spine
    assert t.compared([(2, 110, 60)], e) == {**nothing, "wrong": 1} and t.compared([(2, 1, 60), (0, 110, 60)], e) == nothing  # at the edge: not counted


def test_a_network_that_sees_several_depths_is_trained_with_them(tmp_path):
    t = tool("quests", "train_spines")
    for k in range(3):
        judged(tmp_path, spines(f"S{k}__000", place=f"place {k}"), YES, NO, YES)
    examples = t.read(tmp_path / "spines")
    examples[0].image[:] = np.arange(5)[:, None, None] / 10
    b = t.Batches(examples[:1], 3, 1.0)
    images, kind = b.next(40)
    assert images.shape == (40, 3, 128, 128) and kind.shape == (40, 128, 128) and images.dtype == np.float32
    before, itself, after = images[:, :, 0, 0].T
    assert np.allclose(itself - before, after - itself, atol=1e-6) and (after > itself).all()  # the depth before, the one in question, the one after
    assert np.array_equal(t.Batches(examples[:1], 3, 2.0).beside[0], (-2, 0, 2)) and t.Batches(examples).next(2)[0].shape == (2, 1, 128, 128)


def test_spines_are_found_as_pyris_finds_them(tmp_path):
    pytest.importorskip("onnxruntime")
    from test_twophoton_stack3d import NETWORK, neuron
    t = tool("quests", "train_spines")
    from scipy import ndimage
    dendrite, heads, places = neuron((16, 128, 128), (1.0, UM, UM))
    image = ndimage.gaussian_filter(dendrite * 400.0 + heads * 330.0, (0.6, 1.1, 1.1)) + np.random.default_rng(0).normal(100, 8, dendrite.shape)
    spots = [((z - 0.5, y / UM - 0.5, x / UM - 0.5), t.YES) for z, y, x in places if 2 <= z <= 13 and x < 16]
    e = t.Example("a", "b", (image - image.min()) / np.ptp(image), np.where(heads, t.YES, t.NO).astype(np.int8), spots, (1.0, UM, UM), np.arange(16.0))
    got = t.measured(spines3d.Network(NETWORK), [e])
    assert got["right"] >= len(spots) - 1 >= 3 and got["wrong"] <= 1 and got["f1"] > 0.7, got


def test_a_second_look_is_learned_from_the_answers(tmp_path):
    """People turn down what is seen in one depth only. The network cannot tell them apart; with the second look that it gets from their answers it can."""
    pytest.importorskip("onnxruntime")
    from scipy import ndimage
    from test_twophoton_stack3d import NETWORK

    from pyris.engine.twophoton import secondlook
    t, rng, examples = tool("quests", "train_spines"), np.random.default_rng(0), []
    line, pixel = np.mgrid[:128, :128]
    for k in range(10):
        a, kind, spots = np.zeros((5, 128, 128)), np.full((5, 128, 128), t.NO, np.int8), []
        a[1:4, 60:68] = 300
        for n, x in enumerate(range(14, 120, 20)):
            real, y = (n + k) % 2 == 0, 52 if n % 2 else 75
            head = np.hypot(line - y, pixel - x) < 3
            neck = (abs(pixel - x) < 1.5) & (line > min(y, 64)) & (line < max(y, 64))
            for d in (1, 2, 3) if real else (2,):
                a[d][head], a[d][neck & (a[d] == 0)] = 330, 200
                kind[d][head] = t.YES if real else t.NO
            spots.append(((2.0, float(y), float(x)), t.YES if real else t.NO))
        image = ndimage.gaussian_filter(a, (0, 1.1, 1.1)) + rng.normal(100, 8, a.shape)
        examples.append(t.Example(f"S{k}", f"place {k}", ((image - image.min()) / np.ptp(image)).astype(np.float32), kind, spots, (1.0, UM, UM), np.arange(5.0)))
    net = spines3d.Network(NETWORK)
    before = t.measured(net, examples[7:])
    assert before["right"] >= 7 and before["wrong"] >= 7, before
    look = t.look_again(net, examples[:7])
    assert 38 <= look.answers <= 42 and look.weights[1] == max(look.weights) > 0.5, look
    file = tmp_path / "again.onnx"
    file.write_bytes(NETWORK.read_bytes())
    secondlook.put(file, look)
    after = t.measured(spines3d.Network(file), examples[7:])
    assert after["right"] >= before["right"] - 1 and after["wrong"] <= 1 and after["f1"] > before["f1"] + 0.2, (before, after)
    assert t.look_again(net, examples[:1]) is None  # too few answers


# ---------------------------------------------------------------------- body parts
def test_what_is_learned_from_the_answers_about_body_parts(tmp_path):
    t = tool("quests", "train_body_parts")
    for k in range(3):
        q = pose(f"S{k}__000", "a")
        files.write_answer(tmp_path, q, answered(Play(q), YES, UNSURE))
    old = pose("S9__000", "a")
    files.write_answer(tmp_path, old, answered(Play(old, without=("snout",)), YES))
    found = t.read(tmp_path / "pose")
    assert len(found) == 4 and set(found[0].points) == {f"pupil_{k}" for k in range(1, 13)} and found[0].hidden == {"snout"}
    assert np.allclose(np.mean(list(found[0].points.values()), 0), (160, 90), atol=0.5)  # x, y
    p = Play(q := pose("S8__000", "a"))
    p.say(YES), p.click(0, 20, 30)
    files.write_answer(tmp_path, q, p.answer("Anna"))
    found = t.read(tmp_path / "pose")  # now this camera shows a snout: the image in which nobody was asked for it cannot be learned from
    assert sorted(e.name for e in found) == ["S0__000", "S1__000", "S2__000", "S8__000"] and found[-1].points["snout"] == (30, 20)


def test_points_that_are_near_enough_are_right():
    t = tool("quests", "train_body_parts")
    e = t.Example("a", "rig", "S1", np.zeros((300, 400), np.uint8), {"snout": (100, 50), "pupil_1": (10, 10), "pupil_2": (20, 10)}, {"tail"})
    none = t.compared({}, e)
    assert none == {"right": 0, "missed": 2, "wrong": 0, "close": 0}  # the edge of the pupil is one body part
    exact = {"snout": (100, 50, 0.9), "pupil_1": (10, 10, 0.9), "pupil_2": (20, 10, 0.9), "tail": (5, 5, 0.1)}
    assert t.compared(exact, e) == {"right": 2, "missed": 0, "wrong": 0, "close": 2}
    got = t.compared({**exact, "snout": (112, 50, 0.9), "pupil_2": (60, 10, 0.9), "tail": (5, 5, 0.9)}, e)
    assert (got["right"], got["missed"], got["wrong"]) == (1.5, 0.5, 1.5) and got["close"] == pytest.approx(0.5 + 1 - 12 / 15)
    assert t.compared({**exact, "snout": (100, 50, 0.3)}, e)["missed"] == 1  # pyRIS does not show it


def test_every_camera_is_trained_with(tmp_path):
    t = tool("quests", "train_body_parts")
    image = np.zeros((10, 10), np.uint8)
    some = [t.Example(f"{s}{r}", s, f"{s}{r}", image, {}, set()) for s in ("a", "b", "c") for r in range(8)]
    apart = t.kept_apart(some)
    assert apart and all({e.recording for e in some if e.setup == s} - apart for s in "abc")
    one = [t.Example(s, s, s, image, {}, set()) for s in ("a", "b", "c", "d")]
    with pytest.raises(ValueError, match="only one recording"):
        t.kept_apart(one)


# ---------------------------------------------------------------------- with PyTorch, where it is installed
def test_what_nobody_has_judged_stays_as_it_was():
    torch = pytest.importorskip("torch")
    t = tool("quests", "train_spines")
    before = torch.full((1, 2, 8, 8), 0.3)
    kind = torch.full((1, 8, 8), t.UNKNOWN)
    none = float(t.error(before.clone(), before, kind))
    for channel in (0, 1):  # dendrites and spines
        other = before.clone()
        other[0, channel, 2, 2] = 0.9
        assert float(t.error(other, before, kind)) > none + 1e-3
    kind[0, 2, 2] = t.YES
    more, fewer = before.clone(), before.clone()
    more[0, 1, 2, 2], fewer[0, 1, 2, 2] = 0.9, 0.1
    assert float(t.error(more, before, kind)) < float(t.error(before, before, kind)) < float(t.error(fewer, before, kind))  # what was judged counts, not what was there before


@pytest.mark.parametrize("joined", (False, True))
def test_a_network_for_spines_is_trained_further(tmp_path, joined):
    pytest.importorskip("torch")
    pytest.importorskip("onnx")
    t = tool("quests", "train_spines")
    network = tool("deepd3", "network")
    net = network.Joined(network.Network(4, 1), network.Network(4, 3)) if joined else network.Network(4, 3)
    network.save(net, tmp_path / "old" / "network", {"um_per_px": UM, "um_per_z": 1.0})
    for k in range(4):
        judged(tmp_path, spines(f"S{k}__000", place=f"place {k}"), YES, NO, YES)
        judged(tmp_path, spines(f"S{k}__001", place=f"place {k}"), YES, NO, YES, click=MISSED)
    t.STEPS = 3
    said = []
    got = t.train(tmp_path / "spines", tmp_path / "old" / "network.onnx", tmp_path / "new", lambda k, n, words: said.append((k, n)), 4)
    assert said == [(k, 4) for k in range(5)] and got["better"] == networks.clearly_better(got["old"], got["new"]) and got["spines"] >= 9 and got["apart"]
    assert (tmp_path / "new" / got["network"]).is_file() and (tmp_path / "new" / got["network"]).with_suffix(".pt").is_file()
    new = spines3d.Network(tmp_path / "new" / "network.onnx")
    assert (new.depths, new.um_per_z, new.um_per_px) == (3, 1.0, (UM, UM)) and (tmp_path / "new" / "network.pt").is_file()
    assert t.train(tmp_path / "spines", tmp_path / "old" / "network.onnx", tmp_path / "none", lambda *a: False) is None


# ---------------------------------------------------------------------- started from the page Training
def test_now_trains_once_with_few_answers(computer):
    program = computer.program
    answer(computer.folder, 0, 3)
    trainer = program.Trainer(computer.folder, computer.work, ("spines",), [sys.executable, str(computer.work.parent / "fake.py"), "works"], lambda: False,
                              computer.said.append, now=True)
    assert trainer.look() is True and networks.state(computer.folder, "spines")["answers"] == 3
    assert trainer.look() is None  # only once


def test_a_closed_input_ends_the_training_as_ctrl_c_does(computer, monkeypatch):
    program = computer.program
    answer(computer.folder, 0, 20)
    read, write = program.os.pipe()
    monkeypatch.setattr(program.os, "read", lambda _, n, real=program.os.read: real(read, n))
    rests = program.until_the_window_closes()
    trainer = program.Trainer(computer.folder, computer.work, ("spines",), [sys.executable, str(computer.work.parent / "fake.py"), "slow"], rests, computer.said.append)
    threading.Timer(0.5, program.os.close, (write,)).start()
    with pytest.raises(KeyboardInterrupt):
        trainer.look()
    assert networks.state(computer.folder, "spines")["state"] == "waiting" and not any(computer.work.iterdir())


def test_check_says_what_is_installed(computer, monkeypatch, capsys):
    program = computer.program
    monkeypatch.setattr(sys, "argv", ["trainer.py", "--check"])
    program.main()
    got = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert set(got["missing"]) == {*files.GAMES, "choice", "place"} and "deeplabcut" in got["missing"]["pose"]
    assert bool(got["card"]) != bool(got["no_card"])  # one of them, on a PC with a card and on one without


def test_an_interrupted_training_keeps_the_words_about_the_one_before(computer):
    answer(computer.folder, 0, 20)
    assert computer("a bit") is True
    words = networks.state(computer.folder, "spines")["words"]
    answer(computer.folder, 20, 40)
    threading.Timer(0.5, lambda: computer.records.__setitem__(0, True)).start()
    computer("slow")
    told = networks.state(computer.folder, "spines")
    assert (told["state"], told["answers"], told["words"], told["better"]) == ("waiting", 20, words, False)
