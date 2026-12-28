"""Quests that a lab has described itself: the file with the description, its own code and who has to allow it, the questions that are made of its images, how
they are played, saved and trained."""

import hashlib
import importlib.util
import json
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import tifffile

from pyris.engine.quests import choice, desk, files, making, networks, own, own_making, own_template
from pyris.engine.quests.desk import Desk
from pyris.engine.quests.files import UNSURE, YES
from pyris.engine.quests.own import Quest
from pyris.engine.quests.play import DONE, Play
from pyris.engine.quests.training import Training

ROOT = Path(__file__).resolve().parents[1]


def picture(k: int, size=(120, 160)) -> np.ndarray:
    """A bright disc, left if k is even and right if not."""
    yy, xx = np.mgrid[:size[0], :size[1]]
    rng = np.random.default_rng(k)
    x = size[1] * (0.25 if k % 2 == 0 else 0.75)
    return (rng.normal(40, 5, size) + 150 * (np.hypot(yy - size[0] / 2, xx - x) < 15)).clip(0, 255).astype(np.uint8)


@pytest.fixture
def images(tmp_path):
    """Folders of three animals, with ten images each, and one image beside them."""
    top = tmp_path / "images"
    for animal in range(3):
        (top / f"animal {animal}").mkdir(parents=True)
        for k in range(10):
            tifffile.imwrite(top / f"animal {animal}" / f"day_{k}.tif", picture(10 * animal + k))
    tifffile.imwrite(top / "alone.tiff", np.stack([picture(100), picture(101)]))
    return top


def side(images, **more) -> Quest:
    return Quest("choice-side", "Which side?", "Where is the disc?", choices=("left", "right"), images=str(images), **more)


def until(what, seconds=60):
    end = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < end
        time.sleep(0.02)
    return got


# ------------------------------------------------------------------ the description
def test_games():
    assert [files.like(g) for g in (*files.GAMES, "choice-a", "pose-paw_2", "cells-nuclei")] == ["spines", "cells", "pose", "choice", "pose", "cells"]
    for bad in ("choice", "spines-more", "pose-", "pose-../x", "own", ""):
        with pytest.raises(ValueError):
            files.like(bad)


@pytest.mark.parametrize("q", [
    Quest("choice-a", "Yes: or no?", 'Is "it" asleep? # really', "Look at\nthe eyes", choices=("yes", "no", "1"), images="C:\\path\\new"),
    Quest("pose-paw", "Paws", points=("left_paw", "right_paw"), images=own.CAMERAS),
    Quest("cells-nuclei", "Kerne für alle", object="nucleus", size_px=22.5, images="/x", files="*.npy")])
def test_what_is_written_is_read(tmp_path, q):
    own.write(tmp_path, q, new=True)
    assert own.read(tmp_path, q.game) == q
    with pytest.raises(ValueError, match="already"):
        own.write(tmp_path, q, new=True)
    assert own.all_of(tmp_path) == ({q.game: q}, {})


def test_yes_and_no_by_hand():
    q = own.from_text("choice-a", "title: Awake?\nchoices: [yes, no]\nimages: /x")
    assert q.choices == ("yes", "no")


@pytest.mark.parametrize("game, text, words", [
    ("choice-a", "title: A\nchoices: [a]\nimages: x", "Between 2"), ("choice-a", "title: A\nchoices: [a, A]\nimages: x", "the same"),
    ("choice-a", "choices: [a, b]\nimages: x", "a name"), ("choice-a", "title: A\nchoices: [a, b]", "images"), ("choice-a", "title: [", "cannot be read"),
    ("choice-a", "title: A\ncolour: red", "colour"), ("pose-a", "title: A\nimages: x\npoints: []", "points"), ("pose-a", "title: A\npoints: nose", "lists"),
    ("cells-a", "title: A\nimages: x\nsize_px: large", "pixels"), ("cells-a", "", "empty"), ("spines", "title: A\nimages: x", "begin with")])
def test_what_is_wrong_is_said(game, text, words):
    with pytest.raises(ValueError, match=words):
        own.from_text(game, text)


def test_a_wrong_one_does_not_hide_the_others(tmp_path):
    own.write(tmp_path, side("/x"), new=True)
    (tmp_path / "own" / "pose-empty").mkdir()
    (tmp_path / "own" / "My quest").mkdir()
    (tmp_path / "own" / "My quest" / "quest.yaml").write_text("title: A\nimages: x")
    good, bad = own.all_of(tmp_path)
    assert list(good) == ["choice-side"] and set(bad) == {"pose-empty", "My quest"}


def test_names_of_new_ones():
    assert own.new_game("choice", "Which side?") == "choice-which-side"
    assert own.new_game("choice", "Which side?", ["Choice-Which-Side"]) == "choice-which-side-2"
    assert own.new_game("pose", "爪") == "pose-quest"
    assert files.like(own.new_game("cells", "-- a" * 40)) == "cells"


# ------------------------------------------------------------------ code
@pytest.mark.parametrize("kind", own.KINDS)
def test_templates_run(kind, tmp_path):
    q = Quest(f"{kind}-a", 'My "own"\\ quest', choices=("a", "b"), points=("nose",), images="/x")
    q = own.write(tmp_path, q, new=True, code=own.MAY_DO)
    assert q.does == {"images", "propose", "train"}
    with pytest.raises(PermissionError):
        own.load(q)
    own.allow(q)
    code = own.load(q)
    np.save(tmp_path / "a.npy", np.stack([picture(0), picture(1)]))
    assert len(list(code.images(tmp_path / "a.npy"))) == 2
    got = code.propose(picture(0), None)
    assert {"choice": lambda: got is None, "pose": lambda: len(got["nose"]) == 3, "cells": lambda: got.max() == 1}[kind]()


@pytest.mark.parametrize("kind", own.KINDS)
@pytest.mark.parametrize("parts, does", [(("images",), {"images"}), (("propose",), {"propose"}), (("train",), {"propose", "train"})])
def test_only_what_is_wanted_is_in_the_template(kind, parts, does):
    assert own.functions(own_template.code_template(kind, "A", parts).encode()) == does


def test_changed_code_asks_again(tmp_path):
    q = own.write(tmp_path, side("/x"), new=True, code=own.MAY_DO)
    assert not own.is_allowed(q)
    own.allow(q)
    assert own.is_allowed(q) and own.is_allowed(replace(q, title="Other"))
    file = own.folder_of(tmp_path, q.game) / own.CODE
    file.write_bytes(q.code + b"\nX = 1\n")
    changed = own.read(tmp_path, q.game)
    assert not own.is_allowed(changed)
    assert hashlib.sha256(q.code).hexdigest() in json.loads(own.ALLOWED.read_text())


def test_to_read_a_quest_runs_nothing(tmp_path):
    q = own.write(tmp_path, side("/x"), new=True)
    (own.folder_of(tmp_path, q.game) / own.CODE).write_text(f"open({str(tmp_path / 'ran')!r}, 'w')\ndef propose(image, network): pass\n")
    assert own.read(tmp_path, q.game).does == {"propose"}
    assert not (tmp_path / "ran").exists()


# ------------------------------------------------------------------ questions
def made(q, networks_=(), known=frozenset(), code=None, most=1000):
    out = []
    for s in own_making.recordings(q.images, q):
        for one, _ in zip(own_making.questions(s, networks_, set(known), lambda words: None, q, code), range(most)):
            out.append(one)
    return out


def test_choice_of_images_in_folders(images):
    got = made(side(images))
    assert len(got) == 32 and len({q.name for q in got}) == 32
    assert {q.place for q in got} == {"", "images/alone"}  # those in a folder belong together: making.run gives them the name of the folder
    assert {files.recording_of(q.name) for q in got} == {"images", "animal-0", "animal-1", "animal-2"}
    assert all(q.image.dtype == np.uint8 and q.image.shape == (1, 120, 160) for q in got)
    known = {int(q.name.rpartition("__")[2]) for q in got}
    assert not made(side(images), known=known)
    tifffile.imwrite(images / "animal 1" / "new.tif", picture(3))
    assert len(made(side(images), known=known)) == 1


def test_a_damaged_image_does_not_hold_up_the_others(images):
    (images / "animal 0" / "bad.tif").write_bytes(b"nothing")
    assert len(made(side(images))) == 32


def test_an_image_that_is_none_does_not_hold_up_the_others(images, tmp_path):
    tifffile.imwrite(images / "animal 0" / "tiny.tif", np.zeros((4, 4), np.uint8))  # it can be read, but asks nothing
    q, told = side(images), []
    for s in own_making.recordings(images, q):
        list(own_making.questions(s, (), set(), lambda words: None, q, warn=told.append))
    assert len(told) == 1 and "tiny.tif" in told[0]
    (images / "animal 1" / "bad.png").write_bytes(b"nothing")
    told.clear()
    assert len(list(own_making.everything_in(images, say=told.append))) == 32  # for the table of a network
    assert sorted(words.partition(" ")[0] for words in told) == ["bad.png", "tiny.tif"]


def test_two_folders_of_the_same_name_are_not_mixed_up(tmp_path):
    names = set()
    for animal in ("a", "b"):
        folder = tmp_path / animal / "images"
        folder.mkdir(parents=True)
        tifffile.imwrite(folder / "1.tif", picture(0))
        names |= {s.setup for s in own_making.recordings(folder, side(folder))}
    assert len(names) == 2


def test_colours_one_after_the_other(tmp_path):
    a = np.zeros((3, 100, 120), np.uint8)
    a[1, :, 60:] = 200
    assert own_making.grey(a).shape == (100, 120) and own_making.grey(a)[0, -1] > 100


def test_large_and_coloured_images(tmp_path):
    a = np.zeros((1500, 3000, 3), np.uint16)
    a[:, 1500:] = 4000
    tifffile.imwrite(tmp_path / "a.tif", a)
    (q,) = made(side(tmp_path))
    assert q.image.shape == (1, 500, 1000) and q.image[0, 0, 0] == 0 and q.image[0, 0, -1] == 255


def test_points_and_outlines(images):
    (q, *_) = made(Quest("pose-disc", "Disc", points=("middle", "edge"), images=str(images)))
    assert q.parts == ("middle", "edge") and np.isnan(q.places).all()
    (q, *_) = made(Quest("cells-disc", "Disc", object="disc", size_px=30, images=str(images)))
    assert q.kinds == ("mean",) and q.across_px == 30 and not q.marks.any()


def test_code_of_the_lab_reads_and_proposes(tmp_path):
    np.save(tmp_path / "S1.npy", np.stack([picture(k) for k in range(5)]))
    (tmp_path / "notes.txt").write_text("no image")
    q = replace(side(tmp_path), files="*.npy", code=own_template.code_template("choice", "Side").replace("yield from data if data.ndim == 3 else [data]",
                "yield {'image': data[0], 'question': 'Another?', 'choices': ['a', 'b']}\n    yield data[1]").encode())
    own.allow(q)
    first, second = made(q, code=own.load(q))
    assert (first.title, first.choices) == ("Another?", ("a", "b")) and (second.title, second.choices) == ("", ())
    cells = Quest("cells-disc", "Disc", images=str(tmp_path), files="*.npy", code=own_template.code_template("cells", "Disc").encode())
    own.allow(cells)
    (one, *_) = made(cells, code=own.load(cells))
    assert len(one.places) == 1 and abs(one.places[0][2] - 40) < 2 and one.made == "quest.py"
    pose = Quest("pose-disc", "Disc", points=("middle", "point"), images=str(tmp_path), files="*.npy", code=own_template.code_template("pose", "Disc").encode())
    own.allow(pose)
    (one, *_) = made(pose, code=own.load(pose))
    assert np.isnan(one.places[0]).all() and picture(0)[tuple(one.places[1][1:].astype(int))] > 150


def test_what_the_code_proposes_is_checked(tmp_path):
    np.save(tmp_path / "S1.npy", picture(0))
    told = []

    def proposed(kind, does, **more):
        q = Quest(f"{kind}-a", "A", images=str(tmp_path), files="*.npy", code=f"import numpy as np\ndef propose(image, network):\n    {does}\n".encode(), **more)
        own.allow(q)
        q_ = replace(q, code=b"def images(file): pass")  # so that recordings() gives the file
        code = own.load(q)
        code.images = lambda file: [np.load(file)]
        (s,) = own_making.recordings(tmp_path, q_)
        return next(own_making.questions(s, (), set(), lambda words: None, q, code, told.append))
    one = proposed("pose", "return {'left paw': (10, 20, 1), 'tail': (1, 2, 1)}", points=("left_paw",))
    assert one.places[0].tolist() == [0, 10, 20] and len(told) == 1 and "tail" in told[0]
    one = proposed("choice", "return 'other', 1.0", choices=("a", "b"))
    assert not one.proposed and "'other'" in told[-1]
    one = proposed("cells", "a = np.full(image.shape, -1)\n    a[40:60, 40:60] = 70000\n    a[80:100, 80:100] = 70001\n    image[:] = 0\n    return a")
    assert len(one.places) == 2 and one.image.max() > 0  # numbers that do not fit into 16 bits; and the image stays as it was
    one = proposed("cells", "a = np.ones(image.shape, int)\n    a[40:60, 40:60] = 2\n    return a")
    assert one.marks.max() == 2


def test_missing_folder(tmp_path):
    with pytest.raises(FileNotFoundError, match="cannot be reached"):
        own_making.recordings(tmp_path / "away", side(tmp_path / "away"))


# ------------------------------------------------------------------ play
def question(**more):
    return files.Question("choice-side", "images", "a", picture(0)[None], name="a__001", **more)


def test_an_answer_ends_the_image(tmp_path):
    p = Play(question())
    p.say(YES)  # nothing is proposed: there is nothing to say yes to
    p.say(files.NO)
    p.click(0, 5, 5)
    assert p.stage != DONE
    p.choose("left")
    assert p.stage == DONE and p.answer("me").chosen == "left"
    p.back()
    assert p.stage != DONE
    p.say(UNSURE)
    a = p.answer("me")
    assert p.stage == DONE and a.chosen == "" and a.said.tolist() == [UNSURE]
    p = Play(question(proposed="right", sure=np.array([0.8], np.float32)))
    p.say(YES)
    a = p.answer("me")
    files.write(tmp_path, p.q)
    files.write_answer(tmp_path, p.q, a)
    ((q, answers),) = files.answered(tmp_path, "choice-side")
    assert answers[0].chosen == "right" and q.proposed == "right"


# ------------------------------------------------------------------ the desk
def test_desk_makes_questions(tmp_path, images):
    own.write(tmp_path / "shared", side(images), new=True)
    d = Desk(tmp_path / "shared", start=tmp_path / "none", rests=lambda: False)
    try:
        d.shelf.look()
        until(lambda: d.shelf.quests)
        d.use("choice-side", "me")
        q = until(d.next)
        assert q.like == "choice"
        p = Play(q)
        p.choose("left")
        d.give(q, p.answer("me"))
        until(lambda: not d.unsaved)
    finally:
        d.close()
    assert len(files.answered(tmp_path / "shared", "choice-side").__iter__().__next__()[1]) == 1


def test_desk_finds_images_that_come_later(tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "LOOK_S", 0.2)
    (tmp_path / "images").mkdir()
    tifffile.imwrite(tmp_path / "images" / "1.tif", picture(0))
    (tmp_path / "images" / "bad.tif").write_bytes(b"nothing")
    own.write(tmp_path / "shared", side(tmp_path / "images"), new=True)
    said = []
    d = Desk(tmp_path / "shared", start=tmp_path / "none", rests=lambda: False, say=lambda words, *_: said.append(words))
    try:
        d.shelf.look()
        until(lambda: d.shelf.quests)
        d.use("choice-side", "me")
        until(lambda: d.made == 1)
        until(lambda: d._no_more)  # nothing more is in the folder
        tifffile.imwrite(tmp_path / "images" / "2.tif", picture(1))
        until(lambda: d.made == 2)
    finally:
        d.close()
    assert sum("bad.tif" in words for words in said) == 1


def test_desk_runs_no_code_that_was_not_allowed(tmp_path):
    (tmp_path / "images").mkdir()
    np.save(tmp_path / "images" / "a.npy", picture(0))
    q = own.write(tmp_path / "shared", replace(side(tmp_path / "images"), files="*.npy"), new=True, code=own.MAY_DO)
    d = Desk(tmp_path / "shared", start=tmp_path / "none", rests=lambda: False)
    try:
        d.shelf.look()
        until(lambda: d.shelf.quests)
        d.use(q.game, "me")
        until(lambda: "not allowed" in d.state()[1])
        assert d.made == 0 and d.next() is None
        own.allow(q)
        assert until(d.next).game == q.game
    finally:
        d.close()


def test_desk_says_that_the_images_are_away(tmp_path):
    own.write(tmp_path / "shared", side(tmp_path / "away"), new=True)
    d = Desk(tmp_path / "shared", start=tmp_path / "none", rests=lambda: False)
    try:
        d.shelf.look()
        until(lambda: d.shelf.quests)
        d.use("choice-side", "me")
        until(lambda: "cannot be reached" in d.state()[1])
    finally:
        d.close()


def test_shelf_waits_while_something_is_recorded(tmp_path):
    shelf = own.Shelf(tmp_path, lambda: True)
    shelf.look()
    assert not shelf.busy and not shelf.save(side("/x"), new=True)


def test_shelf_looks_once_more_if_it_was_asked_meanwhile(tmp_path, monkeypatch):
    begun, goes_on, times, real = threading.Event(), threading.Event(), [], own.all_of

    def slow(folder):
        found = real(folder)
        times.append(1)
        begun.set()
        assert goes_on.wait(20)
        return found
    monkeypatch.setattr(own, "all_of", slow)
    shelf = own.Shelf(tmp_path, lambda: False)
    shelf.look()
    assert begun.wait(20)
    own.write(tmp_path, side("/x"), new=True)
    shelf.look()
    goes_on.set()
    until(lambda: shelf.quests)
    assert len(times) == 2


# ------------------------------------------------------------------ training
@pytest.fixture
def trainer(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools" / "quests"))
    monkeypatch.syspath_prepend(str(ROOT / "tools" / "deeplabcut"))
    import trainer
    return trainer


def answered(shared, images, code=()):
    """All 32 images, answered rightly."""
    q = own.write(shared, side(images), new=True, code=code)
    for one in made(replace(q, code=b"")):
        one.place = one.place or files.recording_of(one.name)
        p = Play(one)
        p.choose("left" if one.image[0, 60, 40] > one.image[0, 60, 120] else "right")
        files.write(shared, one)
        files.write_answer(shared, one, p.answer("me"))
    return q


def test_training_with_the_code_of_the_lab(tmp_path, images, trainer):
    shared, said = tmp_path / "shared", []
    q = answered(shared, images, code=own.MAY_DO)
    t = trainer.Trainer(shared, tmp_path / "work", [q.game], rests=lambda: False, say=said.append, now=True)
    assert not t.due(q.game) and "not allowed" in said[-1]
    own.allow(q)
    place = tmp_path / "place"
    place.mkdir()
    t._fetch(q.game, place, q)
    trainer.train_here(q.game, place)  # in this process: another one would not see what this test has allowed
    got = json.loads((place / "result.json").read_text())
    assert got["new"]["missed"] == 0 and got["new"]["right"] > 0 and got["new"]["f1"] == 1 and got["old"]["f1"] == 0
    assert "finds" not in trainer.in_words(q.game, got)
    net = networks.put(shared, q.game, place / "new" / got["network"], got)
    (one, *_) = [x for x in made(replace(q, code=b"")) if x.image[0, 60, 40] > 150]
    assert own.load(q).propose(one.image[0], net)[0] == "left"


@pytest.mark.parametrize("result", [None, {}, {"network": "../a.onnx", "old": {}, "new": {}}, {"network": "a.onnx", "old": {}, "new": {}}])
def test_what_the_code_gives_is_checked(result, trainer, tmp_path):
    with pytest.raises(ValueError, match="train"):
        trainer.checked(result, tmp_path)


def test_outlines_begin_with_the_network_for_cells(tmp_path, images, trainer):
    q = own.write(tmp_path / "shared", Quest("cells-disc", "Discs", images=str(images)), new=True)
    said = []
    t = trainer.Trainer(tmp_path / "shared", tmp_path / "work", [q.game], rests=lambda: False, say=said.append, now=True)
    one = made(q)[0]
    files.write(tmp_path / "shared", one)
    files.write_answer(tmp_path / "shared", one, Play(one).answer("me"))
    assert not t.due(q.game) and "no network" in said[-1]
    (tmp_path / "first.onnx").write_bytes(b"x")
    (tmp_path / "first.pth").write_bytes(b"y")
    networks.put(tmp_path / "shared", "cells", tmp_path / "first.onnx", {})
    assert t.due(q.game) == 1
    t._fetch(q.game, tmp_path / "place", q)
    assert (tmp_path / "place" / "old" / "network.pth").read_bytes() == b"y"


def test_page_training_knows_the_quests(tmp_path, images):
    q = answered(tmp_path / "shared", images, code=own.MAY_DO)
    t = Training(tmp_path / "shared", rests=lambda: False, kept=tmp_path / "kept.json", python=lambda: None)
    try:
        until(lambda: q.game in t.known)
        until(lambda: t.known[q.game].answered == 32)
        t.missing = {g: [] for g in (*files.GAMES, "choice")}
        assert "not allowed" in t.why_not(q.game)
        own.allow(q)
        assert not t.why_not(q.game)
    finally:
        t.close()


@pytest.mark.skipif(any(importlib.util.find_spec(n) is None for n in ("torch", "timm", "onnx")), reason="needs the environment for the training")
def test_training_of_a_choice(tmp_path, images, trainer, monkeypatch):
    import train_choice
    q = answered(tmp_path / "shared", images)
    monkeypatch.setattr(train_choice, "EPOCHS", 4)
    got = train_choice.train(tmp_path / "shared" / q.game, None, tmp_path / "new", epochs=4, choices=q.choices)
    net = choice.Network(tmp_path / "new" / got["network"])
    assert got["choices"] == ["left", "right"] and net.choices == ("left", "right")
    assert net.likely(picture(0)).sum() == pytest.approx(1, abs=1e-4)


# ------------------------------------------------------------------ the page
@pytest.fixture
def page(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.quests.page import QuestsPage
    from pyris.gui.theme import wear
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    wear(app, "")
    d = Desk(tmp_path / "shared", start=tmp_path / "none", rests=lambda: False)
    (tmp_path / "shared").mkdir()
    page = QuestsPage("Anna", d)
    page.resize(1300, 850)
    yield page
    page.hide()
    page.end()


def seen(page, what, seconds=60):
    from PySide6 import QtWidgets

    def look():
        QtWidgets.QApplication.processEvents()
        page._tick()
        return what()
    return until(look, seconds)


def opened(page, q):
    own.write(page.desk.folder, q, new=True)
    page.show()
    seen(page, lambda: q.game in page.start.buttons)
    page.start.buttons[q.game].click()
    seen(page, lambda: page.play is not None)


def test_page_proposes_no_answer_that_was_taken_out(page, images):
    opened(page, side(images))
    page.play.q.proposed = "both"  # by a network that has learned it before
    page._show()
    page._pressed(YES)
    assert page.play is not None and not page.done and "both" not in page.help.text()
    page.play.q.proposed = "left"
    page._pressed(YES)
    assert page.done == 1


def test_page_choose_an_answer(page, images):
    opened(page, side(images))
    assert page.title.text() == "<b>Where is the disc?</b>" and [b.text() for b in page.choices.buttons] == ["1  left", "2  right"]
    first = page.play.q
    page.shortcuts[page_key("2")].activated.emit()
    seen(page, lambda: page.play is not None and page.play.q is not first and not page.desk.unsaved)
    second = page.play.q
    page.back()  # the image before
    assert page.play.q is first and page.done == 0 and page.counted[YES] == 0
    page.choices.buttons[0].click()
    assert page.play.q is second and page.done == 1
    seen(page, lambda: not page.desk.unsaved)
    ((_, answers),) = files.answered(page.desk.folder, "choice-side")
    assert answers[0].chosen == "left" and answers[0].by == "Anna"
    page.shortcuts[page_key("D")].activated.emit()
    assert page.done == 2 and page.counted[UNSURE] == 1


def page_key(name):
    from PySide6 import QtCore
    return QtCore.Qt.Key[f"Key_{name}"]


def test_page_points_and_outlines(page, images):
    opened(page, Quest("pose-disc", "Disc", help="Its middle.", points=("the_disc",), images=str(images)))
    assert "Its middle." in page.help.text() and page.board.right.isVisible() and not page.board.left.isVisible()
    page.board.clicked.emit(0, 60.0, 40.0)
    seen(page, lambda: page.done == 1)
    page.go_to_start()
    own.write(page.desk.folder, Quest("cells-disc", "Discs", object="disc", size_px=30, images=str(images)), new=True)
    page.desk.shelf.look()
    seen(page, lambda: "cells-disc" in page.start.buttons)
    page.choose("cells-disc")
    seen(page, lambda: page.play is not None)
    assert "Is a disc missing?" in page.title.text()
    page.board.clicked.emit(0, 60.0, 40.0)
    assert page.play.corrected >= 0
    page.say(YES)
    assert page.done == 1


def test_form_makes_a_quest(page, images):
    from pyris.gui.quests.own_dialog import OwnDialog
    d = OwnDialog(page, page.desk.shelf)
    d._save()
    assert "a name" in d.state._label.text() and d.saved is None
    d.name.setText("Asleep?")
    d.answers.setPlainText("asleep\n\n awake ")
    d.folder.setText(str(images))
    d.parts["train"].setChecked(True)
    assert d.parts["propose"].isChecked()
    d._save()
    seen(page, lambda: d.saved)
    assert d.saved.choices == ("asleep", "awake") and d.saved.does == {"propose", "train"} and d.result() == 0  # it says where the code is
    d._save()
    assert d.result() == 1
    changed = OwnDialog(page, page.desk.shelf, d.saved)
    changed.question.setText("Does it sleep?")
    changed._save()
    seen(page, lambda: changed.saved)
    assert own.read(page.desk.folder, "choice-asleep").question == "Does it sleep?" and own.read(page.desk.folder, "choice-asleep").code == d.saved.code
    d.deleteLater()
    changed.deleteLater()


def test_code_is_asked_about(page, monkeypatch, tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.quests.own_dialog import code_may_run
    q = own.write(tmp_path / "shared", side("/x"), new=True, code=own.MAY_DO)
    monkeypatch.setattr(QtWidgets.QDialog, "exec", lambda self: 0)
    assert not code_may_run(page, q) and not own.is_allowed(q)
    monkeypatch.setattr(QtWidgets.QDialog, "exec", lambda self: 1)
    assert code_may_run(page, q) and own.is_allowed(q)


def test_page_training_shows_them(tmp_path, images):
    from PySide6 import QtWidgets

    from pyris.gui.quests.training_page import TrainingPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    t = Training(tmp_path / "shared", rests=lambda: False, kept=tmp_path / "kept.json", python=lambda: None)
    page = TrainingPage(t)
    try:
        until(lambda: t.looked)
        page.look()
        assert page.own.isHidden()
        answered(tmp_path / "shared", images)
        t.look_again()
        until(lambda: t.quests and t.known["choice-side"].answered == 32)
        page.look()
        app.processEvents()
        assert not page.own.isHidden() and page.own.which.currentText() == "Which side?" and "32 images" in page.own.answered.text()
    finally:
        page.timer.stop()
        t.close()
