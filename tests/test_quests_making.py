"""Quests: new questions from recordings, and the desk that makes them, saves the answers, and gives way as soon as something is recorded. The recordings are
made up, and the networks for spines and cells know such drawings only."""

import os
import re
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from test_twophoton_cells import NETWORK as CELLS
from test_twophoton_cells import drawn
from test_twophoton_cells import recording as time_series
from test_twophoton_cells import score
from test_twophoton_stack3d import NETWORK as SPINES
from test_twophoton_stack3d import neuron
from test_twophoton_stack3d import recording as z_series

from pyris.engine import helpers
from pyris.engine.behaviour.eyefile import EyeWriter
from pyris.engine.quests import files, making, networks, sources, upright
from pyris.engine.quests.desk import READY, START, Desk
from pyris.engine.quests.files import UNSURE, YES
from pyris.engine.quests.play import DONE, Play
from pyris.engine.quests.sources import Source
from pyris.engine.twophoton.secondlook import LOW

def nothing(*_):
    pass


def eye(k: int) -> np.ndarray:
    """A drawn eye with a dark pupil at another place each time."""
    yy, xx = np.mgrid[:360, :400].astype(float)
    image, rng = np.full(xx.shape, 110.0), np.random.default_rng(k)
    x, y = 200 + rng.uniform(-30, 30), 180 + rng.uniform(-20, 20)
    for (cx, cy, a, b, soft), grey in (((200, 180, 120, 95, 0.03), 50), ((x, y, 32, 32, 0.05), 15)):
        inside = np.clip((1 - np.hypot((xx - cx) / a, (yy - cy) / b)) / (2 * soft) + 0.5, 0, 1)
        image += (grey - image) * inside
    return (image + rng.normal(0, 2, image.shape)).clip(0, 255).round().astype(np.uint8)


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """A folder with one recording of each kind, as two setups have made them."""
    top = tmp_path_factory.mktemp("recorded")
    z_series(top / "rig-a", "S1-T1", frames=3, shake=2)
    time_series(top / "rig-b", frames=600, name="S2-T1")
    (top / "rig-a-eye").mkdir()
    w = EyeWriter(top / "rig-a-eye" / "S1_x.eye")
    for k in range(10):
        w.write(eye(k), 33.3 * k, 33.3 * k, k)
    w.close()
    return top


def source(recorded, game) -> Source:
    (s,) = sources.in_folder(recorded, game)
    return s


def contents(folder) -> dict:
    return {f: (f.stat().st_mtime_ns, f.read_bytes()) for f in Path(folder).rglob("*") if f.is_file()}


# ---------------------------------------------------------------------- what is asked
def test_spines_are_asked_about_where_a_network_sees_them(recorded):
    before = contents(recorded)
    made = list(making.spines(source(recorded, "spines"), (str(SPINES),), set(), nothing))
    dendrite, _, places = neuron()
    asked = set()
    for q in made:
        assert q.image.shape == (5, 128, 128) == q.marks.shape and q.image.dtype == np.int16 and np.allclose(q.um, 0.135, rtol=0.01) and np.allclose(np.diff(q.z_um), 1)
        assert (q.setup, q.recording, q.made) == ("rig-a", "S1-T1_ch525", SPINES.name)
        assert len(q.sides) == 2 and q.sides_made.startswith("PSF found in the images") and q.sides.dtype == np.int16 and np.allclose(q.sides_um, (1, 0.2, 0.2), rtol=0.01)
        for k, (d, y, x) in enumerate(q.places):
            here = np.argwhere(q.marks == k + 1)
            shown = q.sides[0][tuple(int((v + 0.5) * d / n + f / n) for v, d, f, n in zip((d, y, x), (1, *q.um), q.sides_from, q.sides_um))]
            assert shown > np.percentile(q.sides[0], 90)  # the same place in what is around it
            assert np.abs(here.mean(0)[1:] - (y, x)).max() < 4 and 1 <= d <= 3 and min(y, x) >= making.AT_EDGE and max(y, x) <= 123 and q.sure[k] >= LOW
        asked |= {(q.name, k) for k in range(len(q.places))}
    assert len(asked) >= len(places) - 3 and len({q.name for q in made}) == len(made)
    known = {int(q.name.rpartition("__")[2]) for q in made[:-1]}
    (last,) = making.spines(source(recorded, "spines"), (str(SPINES),), known, nothing)  # the same recording gives the same images
    assert last.name == made[-1].name and np.array_equal(last.image, made[-1].image) and np.array_equal(last.marks, made[-1].marks)
    assert contents(recorded) == before


def test_without_a_network_bright_places_and_active_cells_are_shown(recorded):
    q = next(making.spines(source(recorded, "spines"), (), set(), nothing))
    assert not len(q.places) and q.made == "without a network" and Play(q).stage == "missing"
    (q,) = making.cells(source(recorded, "cells"), (), set(), nothing)
    assert q.kinds == ("max", "mean", "activity", "sum") and len(q.places) >= 5 and q.made == "without a network" and Play(q).stage == "mark"


def test_cells_are_asked_about_with_their_brightness_over_time(recorded, monkeypatch):
    before = contents(recorded)
    monkeypatch.setattr(making, "CLEAREST", 99)
    path, truth = Path(source(recorded, "cells").path), drawn()[14:]  # the file does not say in how many lines the mirror goes back
    (q,) = making.cells(source(recorded, "cells"), (str(CELLS),), set(), nothing)
    assert q.image.shape == (4, *truth.shape) and q.image.dtype == np.int16 and np.allclose(q.um, (0.8, 0.5)) and q.traces.shape[0] == len(q.places) > 5
    assert q.trace_hz == pytest.approx(40) and q.name.startswith(path.stem) and q.made == CELLS.name
    whole = [k for k in np.unique(truth) if k and (truth == k).sum() > 0.8 * (drawn() == k).sum()]
    right, wrong = score(np.where(q.marks <= len(q.places), q.marks, 0).astype(int), truth)  # what is cut by the edge is not asked about
    assert right >= len(whole) - 4 and wrong <= 2, (right, wrong, len(whole))
    assert 0 < q.sure.min() and q.sure.max() == 1 and (q.picture("max") >= 0).mean() > 0.9 and contents(recorded) == before


def test_of_many_cells_only_some_are_asked_about(recorded, monkeypatch):
    """The three clearest, and one of the others: but all of them have a mark, except those that only the search over time has found."""
    from pyris.engine.twophoton import celljob
    labels = np.zeros(drawn().shape, np.int32)
    for k in range(20):
        labels[20 + 30 * (k // 5):30 + 30 * (k // 5), 10 + 35 * (k % 5):20 + 35 * (k % 5)] = k + 1
    labels[np.isin(labels, (15, 16)) & (np.arange(labels.shape[1]) % 35 > 12)] = 0  # the network is sure of these two, but they are smaller than cells
    images = {k: np.random.default_rng(0).normal(100, 9, labels.shape) for k in ("mean", "activity", "highest")}
    images |= {"shifts": np.zeros((600, 2)), "across": np.array([10.0, 10.0]), "hints": np.stack([0 * labels, 0 * labels, labels / 20])}
    by = np.zeros((20, 4), bool)  # mean, activity, maximum, over time
    by[:3, 0], by[3:6, 1:3], by[6:12, 1], by[12:16, 2], by[16:, 3] = [True] * 5
    monkeypatch.setattr(celljob, "at_once", lambda plan, step: (images, labels, np.arange(1, 21) / 20, by))
    monkeypatch.setattr(making, "CLEAREST", 3), monkeypatch.setattr(making, "OTHERS", 1)
    monkeypatch.setattr(making, "CELLS_UM", 1e4)
    q, again = (next(making.cells(source(recorded, "cells"), (str(CELLS),), set(), nothing)) for _ in range(2))
    assert sorted(np.rint(20 * q.sure))[1:] == [12, 13, 14] and len(q.traces) == 4 and len(np.unique(q.marks)) == 17
    first = labels.shape[0] - q.marks.shape[0]  # line of the recording: the mirror goes back in those before
    assert np.array_equal(q.marks, again.marks) and np.all(np.diff([(y + first) // 40 * 1000 + x for _, y, x in q.places]) > 0)
    for k, (_, y, x) in enumerate(q.places):
        assert q.marks[round(float(y)), round(float(x))] == k + 1


def test_body_parts_get_the_places_that_the_networks_propose(recorded, private_settings):
    before = contents(recorded)
    made = list(making.pose(source(recorded, "pose"), networks.with_those_of_pyris(None, "pose"), {3}, nothing, 3))
    assert len(made) == 3 and not any(q.name.endswith("__003") for q in made)
    for q in made:
        assert q.image.shape == (1, 180, 200) and q.setup == "rig-a-eye"
        edge = [k for k, part in enumerate(q.parts) if part.startswith("pupil_")]
        assert len(edge) == 12 and set(sources.body_parts()) <= set(q.parts) and "pupil" not in q.parts
        y, x = q.places[edge, 1:].mean(0)
        dark = np.argwhere(q.image[0] < 30).mean(0)
        assert np.abs(dark - (y, x)).max() < 5
        p = Play(q)
        assert p.pupil and p.stage == "mark"
    assert contents(recorded) == before


def test_what_cannot_be_used_is_said(tmp_path, recorded, monkeypatch):
    said = []

    class News:
        put = staticmethod(said.append)
    file = Path(source(recorded, "cells").path)
    making.run(Source("spines", "rig-b", file.stem, str(file), str(file.parent)), str(tmp_path), (), News)
    assert said[-1] == ("failed", "it is no z series") and not list(tmp_path.rglob("*.npz"))
    # a z series that does not say the size of a pixel: it is taken from the settings
    asked = []
    monkeypatch.setitem(making.MAKE, "spines", lambda s, *_: asked.append(s.um) or iter(()))
    for scales in (None, {"um_per_px": [0.2, 0.4]}):
        making.run(Source("spines", "rig-b", file.stem, str(file), str(file.parent)), str(tmp_path), (), News, None, scales)
    assert asked == [(0.0, 0.0), (0.4, 0.2)]


def test_recordings_of_the_same_place_are_known_by_the_stage(tmp_path, monkeypatch):
    at = {"S1": (100.0, 50.0), "S2": (900.0, 50.0), "S3": (110.0, 40.0), "S4": ()}
    monkeypatch.setattr(sources, "stage_of", lambda s: at[s.base])
    for base in at:
        s = Source("cells", "rig-b", base, "")
        place, stage = making._place(tmp_path, s)
        files.write(tmp_path, files.Question("cells", "rig-b", base, np.zeros((1, 9, 9), np.int16), place=place, stage_um=stage, name=files.name_for(base, 0)))
    assert [files.read(e.file).place for _, e in sorted(files.look(tmp_path, "cells").items())] == ["S1", "S2", "S1", "S4"]


def on_a_dendrite(*spots, um=0.135):
    """Seven depths, 1 µm apart, of a dendrite from left to right, and other bright things: (depth, line, pixel, brightness)."""
    z, y, x = np.ogrid[:7, :220, :220]

    def light(dz, dy, dx=0):
        return np.exp(-(dz ** 2 / 8 + ((dy * um) ** 2 + (dx * um) ** 2) / 0.32))
    images = 10 * light(z - 3, y - 100, 0 * x)
    for d, line, pixel, bright in spots:
        images = images + bright * light(z - d, y - line, x - pixel)
    return (100 + images + np.random.default_rng(3).normal(0, 0.15, images.shape)).astype(np.float32)


@pytest.mark.parametrize("depth", (2, 4))
def test_places_where_a_spine_may_point_straight_up_or_down_are_found(depth):
    um = 0.135
    images = on_a_dendrite((depth, 100, 120, 9), (3, 111, 70, 9))  # one on the dendrite, above or below it; and a spine at its side
    found = upright.places(images[2:5], images, um, np.zeros((0, 2)))
    assert len(found) == 1 and np.abs(found[0] - (100, 120)).max() <= 2
    assert not len(upright.places(images[2:5], images, um, np.array([(101.0, 122.0)])))  # a network has marked it already
    crossed = images + on_a_dendrite().transpose(0, 2, 1)[:, :, ::-1] - 100  # the same dendrite, across it
    assert all(np.hypot(*(p - (100, 119))) > 10 for p in upright.places(crossed[2:5], crossed, um, np.zeros((0, 2))))
    assert not len(upright.places(on_a_dendrite()[2:5], on_a_dendrite(), um, np.zeros((0, 2))))  # nothing on it


def test_such_a_place_is_asked_about_as_the_last_mark():
    images, size = on_a_dendrite((4, 100, 120, 9)), (1.0, 0.135, 0.135)
    spot = making._upright(images, (3, 40, 50), size, np.zeros((0, 2)))
    assert spot[0] in (2, 3) and np.abs(spot[1:] - (60, 70)).max() <= 2
    ball = making._ball(spot, size, (5, making.TILE, making.TILE))
    assert ball[tuple(spot.astype(int))] and ball.any((1, 2)).sum() == 1 and 20 < ball.sum() < 60
    assert making._upright(on_a_dendrite(), (3, 40, 50), size, np.zeros((0, 2))) is None


# ---------------------------------------------------------------------- the desk
@pytest.fixture
def desk(tmp_path):
    """make(): a desk with a shared folder of its own. records[0]: this computer records."""
    records, made = [False], []

    def make(**more):
        made.append(Desk(tmp_path / "nas", start=tmp_path / "start", rests=lambda: records[0], networks_here=tmp_path / "networks",
                         **{"say": lambda text, level="INFO": records.append(text), **more}))
        return made[-1]
    make.records, make.folder = records, tmp_path / "nas"
    yield make
    records[0] = False
    for d in made:
        d.close()


def until(done, seconds=60, why="took too long"):
    end = time.monotonic() + seconds
    while not (got := done()):
        assert time.monotonic() < end, why
        time.sleep(0.01)
    return got


def all_answered(q, who="Anna"):
    p = Play(q)
    while p.stage != DONE:
        p.say(YES if p.stage != "click" else UNSURE)
    return p.answer(who)


def given(folder, game="cells", setups=("rig-a", "rig-b"), images=4):
    """Questions that are there already."""
    for setup in setups:
        for k in range(images):
            files.write(folder, files.Question(game, setup, "S1", np.zeros((1, 9, 9), np.int16), name=files.name_for("S1", k)))


def test_questions_are_made_and_answers_saved(desk, recorded):
    d = desk()
    d.use("spines", "Anna", str(recorded))
    q = until(d.next)
    d.give(q, all_answered(q))
    until(lambda: not d.unsaved)
    assert (desk.folder / "spines" / "rig-a" / f"{q.name}.Anna.npz").is_file() and d.people() == {"Anna": 1}
    assert d.made and desk.records == [False] and d.error == ""
    d.close()  # while more are made
    assert not list(desk.folder.rglob("*.tmp"))


def test_a_recording_that_gives_nothing_is_not_tried_again(desk, tmp_path):
    (tmp_path / "dark").mkdir()
    w = EyeWriter(tmp_path / "dark" / "S1_x.eye")
    for k in range(5):  # the lamp was off
        w.write(np.random.default_rng(k).integers(8, 13, (60, 80)).astype(np.uint8), 0, 0, k)
    w.close()
    d = desk()
    d.use("pose", "Anna", str(tmp_path / "dark"))
    until(lambda: d._no_more)
    d._looked = 0.0  # it looks through the folder again
    until(lambda: d._looked)
    assert desk.records[1:] == ["No questions from S1_x: its images are dark"] and d._process is None
    assert d.next() is None and d.state() == ("ok", "0 images are waiting for you")


def test_the_recordings_are_looked_up_once_a_minute_at_most(desk, monkeypatch):
    """Also if nothing is left that images could be made of."""
    looks = []
    monkeypatch.setattr("pyris.engine.quests.desk.sources.shared", lambda folder, game, rests: looks.append(game) or [])
    d = desk()
    d.use("cells", "Anna")
    until(lambda: looks)
    for _ in range(5):
        d.next()
        time.sleep(0.05)
    assert looks == ["cells"]
    d.use("pose", "Anna")
    until(lambda: len(looks) == 2)
    assert looks == ["cells", "pose"]


def test_nothing_runs_while_something_is_recorded(desk, recorded):
    d = desk()
    given(desk.folder, images=2)
    d.use("cells", "Anna", str(recorded))
    q = until(d.next)
    process = until(lambda: d._process)
    scratch = Path(d._scratch[-1])
    (scratch / "images.npz").write_bytes(b"half of it")
    desk.records[0] = True
    until(lambda: d._process is None and not process.is_alive(), 5)
    assert d.state() == ("idle", "This computer records: Quests waits until it has ended.")
    d.give(q, all_answered(q))
    for _ in range(READY):
        d.next()
    before = sorted(desk.folder.rglob("*"))
    time.sleep(0.5)
    assert d.unsaved == 1 and sorted(desk.folder.rglob("*")) == before and d._process is None and not d._ready
    desk.records[0] = False
    until(lambda: not d.unsaved, 10)
    assert len(list(desk.folder.rglob("*.Anna.npz"))) == 1 and not scratch.exists()  # nothing is left of what it was at


def test_a_recording_in_this_program_ends_the_process_at_once(desk, recorded, monkeypatch):
    """The desk is woken up: it does not only look now and then."""
    monkeypatch.setattr("pyris.engine.quests.desk.LOOKS_S", 60)
    d = desk()
    d.rests = helpers.recording
    given(desk.folder, images=2)
    d.use("cells", "Anna", str(recorded))
    process = until(lambda: d._process)
    helpers.tell(desk, True)
    until(lambda: d._process is None and not process.is_alive(), 10)
    helpers.tell(desk, False)
    d.close()
    assert d._wake not in helpers._begins


def never_ready(*_):
    time.sleep(120)


def test_a_recording_ends_the_process_also_while_a_server_does_not_answer(desk, recorded, monkeypatch):
    given(desk.folder, images=2)
    monkeypatch.setattr("pyris.engine.quests.desk.making.run", never_ready)
    d = desk()
    d.use("cells", "Anna", str(recorded))
    process = until(lambda: d._process)
    look, hangs, answers = files.look, threading.Event(), threading.Event()

    def looks(*a):
        hangs.set()
        answers.wait(30)
        return look(*a)
    monkeypatch.setattr(files, "look", looks)
    d._looked = 0.0
    until(hangs.is_set)
    assert process.is_alive()
    desk.records[0] = True
    until(lambda: not process.is_alive(), 5)
    desk.records[0] = False  # over before the server answers
    answers.set()
    again = until(lambda: d._process if d._process is not process else None)  # these images are made anew, and it is no error
    assert again.is_alive() and not d._no_more and len(desk.records) == 1


def test_behind_another_page_only_answers_are_saved(desk, recorded, monkeypatch):
    looks, look = [], files.look
    monkeypatch.setattr("pyris.engine.quests.desk.making.run", never_ready)
    monkeypatch.setattr("pyris.engine.quests.desk.LOOK_S", 0.1)
    monkeypatch.setattr(files, "look", lambda *a: looks.append(a) or look(*a))
    monkeypatch.setattr(sources, "shared", lambda folder, game, rests: sources.in_folder(recorded, game))
    given(desk.folder, images=2)
    d = desk()
    d.use("cells", "Anna")
    q, process = until(d.next), until(lambda: d._process)
    until(lambda: len(looks) > 10)
    d.pause()
    until(lambda: d._process is None, 5)
    assert not process.is_alive()
    n = len(looks)
    d.give(q, all_answered(q))
    until(lambda: not d.unsaved, 5)
    time.sleep(0.5)
    assert len(looks) == n and d._process is None and len(list(desk.folder.rglob("*.Anna.npz"))) == 1
    d.use("cells", "Anna")
    until(lambda: d._process and len(looks) > n)


def test_who_chooses_another_game_does_not_wait_for_the_images_of_the_first(desk, recorded, monkeypatch):
    monkeypatch.setattr("pyris.engine.quests.desk.making.run", never_ready)
    d = desk()
    d.use("cells", "Anna", str(recorded))
    process = until(lambda: d._process)
    d.use("spines", "Anna", str(recorded))
    until(lambda: d._process is not None and d._process is not process, 20)
    assert not process.is_alive() and d._source.game == "spines" and not d._no_more


def test_at_the_end_answers_are_saved_even_during_a_recording(desk):
    given(desk.folder)
    d = desk()
    d.use("cells", "Anna")
    q = until(d.next)
    desk.records[0] = True
    until(lambda: d.resting)
    d.give(q, all_answered(q))
    d.close()
    assert len(list(desk.folder.rglob("*.Anna.npz"))) == 1 and not d._thread.is_alive()


def test_a_folder_that_is_away_keeps_the_answers(desk, monkeypatch):
    given(desk.folder)
    d = desk()
    d.use("cells", "Anna")
    q = until(d.next)
    write, away = files.write_answer, [True]

    def writes(*a):
        if away[0]:
            raise OSError("the server is away")
        return write(*a)
    monkeypatch.setattr(files, "write_answer", writes)
    d.give(q, all_answered(q))
    until(lambda: d.error)
    assert d.state() == ("error", "The folder for Quests cannot be used: the server is away") and d.unsaved == 1
    away[0] = False
    until(lambda: not d.unsaved, 10)
    until(lambda: not d.error, 10)


def test_the_first_images_are_there_while_the_folder_is_away(desk, recorded, tmp_path, monkeypatch):
    monkeypatch.setattr("pyris.engine.quests.desk.AGAIN_S", 0.2)
    given(tmp_path / "start", setups=("first-images",))
    desk.folder.write_text("this is no folder")
    d = desk()
    d.use("cells", "Anna")
    assert until(d.next).setup == "first-images"
    until(lambda: d.error)
    d.use("cells", "Anna", str(recorded))
    until(lambda: d.looked and d.error)
    time.sleep(1.5)
    assert d.state()[0] == "error" and d.state()[1].startswith("The folder for Quests cannot be used") and len(desk.records) == 2  # said once in the log
    assert d._process is None and not d._no_more  # where should they go?
    desk.folder.unlink()
    until(lambda: d._process and not d.error, 10)  # it is said a moment later that all is well again
    assert desk.folder.is_dir()


@pytest.mark.parametrize("hangs", (False, True))
def test_answers_wait_on_this_computer_if_the_folder_is_away_at_the_end(desk, monkeypatch, tmp_path, hangs):
    given(desk.folder)
    d = desk(kept=tmp_path / "kept")
    d.use("cells", "Anna")
    q, other = until(d.next), until(d.next)
    write, held = files.write_answer, threading.Event()

    def writes(folder, *a):
        if folder == desk.folder:
            if hangs:
                held.wait(20)
            raise OSError("the server is away")
        return write(folder, *a)
    monkeypatch.setattr(files, "write_answer", writes)
    for asked in (q, other):
        d.give(asked, all_answered(asked))
    d.close()
    held.set()
    assert {f.name for f in (tmp_path / "kept").rglob("*.Anna.npz")} == {f"{name}.Anna.npz" for name in (q.name, other.name)}
    assert any("until the page is open again: 2" in str(words) for words in desk.records)
    monkeypatch.setattr(files, "write_answer", write)
    again = desk(kept=tmp_path / "kept")
    again.use("cells", "Anna")
    until(lambda: len(list(desk.folder.rglob("*.Anna.npz"))) == 2)
    until(lambda: not list((tmp_path / "kept").rglob("*.npz")))
    assert {(e.setup, e.name) for e in files.look(desk.folder, "cells").values() if "Anna" in e.by} == {(asked.setup, asked.name) for asked in (q, other)}


def test_all_setups_come_in_turn_and_nobody_gets_an_image_twice(desk):
    given(desk.folder, images=6)
    d = desk()
    d.use("cells", "Anna")
    got = []
    d.leave(until(d.next))  # not answered: it comes again
    while len(got) < 12:
        q = until(d.next)
        got.append((q.setup, q.name))
        d.give(q, all_answered(q))
    assert len(set(got)) == 12
    share = [sum(setup == "rig-a" for setup, _ in got[:n]) - n / 2 for n in range(1, 13)]
    assert max(map(abs, share)) <= 1.5  # some were read ahead when one came back
    until(lambda: not d.unsaved)
    assert d.next() is None and d.open_for_me() == 0 and d.state() == ("ok", "0 images are waiting for you")
    assert d.shares() == {"rig-a": (6, 6), "rig-b": (6, 6)}


def test_the_first_images_come_with_pyris(desk, tmp_path):
    given(tmp_path / "start", "pose", ("first-images",), 2)
    for e in files.look(tmp_path / "start", "pose").values():
        before = e.file.read_bytes()
    d = desk()
    d.use("pose", "Anna")
    q = until(d.next)
    d.give(q, all_answered(q))
    until(lambda: not d.unsaved)
    assert e.file.read_bytes() == before and not list((tmp_path / "start").rglob("*.Anna.npz"))
    assert len(list(desk.folder.rglob(f"{q.name}*.npz"))) == 2  # the question goes with the answer


def test_the_first_images_tell_nothing_about_a_recording():
    """They come from recordings of the lab, and everybody can see them: no name, no date, no place of a stage, no answer. Images of cells stay in the lab."""
    words = {"spines": (r"spines-\d\d", r"spines-place-\d\d"), "pose": (r"side-\d\d", r"side-\d")}  # names of recordings and of places
    entries = {game: files.look(START, game).values() for game in files.GAMES}
    assert {game for game, found in entries.items() if found} == set(words)
    assert {e.file for found in entries.values() for e in found} == {f for f in START.rglob("*") if f.is_file()}
    for game, (recording, place) in words.items():
        for e in entries[game]:
            q = files.read(e.file)
            assert (q.game, q.setup, e.setup) == (game, "first-images", "first-images")
            assert re.fullmatch(recording, q.recording) and re.fullmatch(place, q.place) and re.fullmatch(recording + r"__\d{3}", q.name)
            assert q.stage_um == () and not q.traces.size and re.fullmatch(r"[a-z_]+\.onnx", q.made)
            assert q.places.size and np.ptp(q.image) > 0


def test_body_parts_that_a_camera_never_shows_are_left_out(desk, monkeypatch):
    parts = ("snout", "tail")
    for k in range(8):
        files.write(desk.folder, q := files.Question("pose", "rig-a-eye", "S1", np.zeros((1, 9, 9), np.uint8), parts=parts,
                                                     places=np.array([(0, 4, 4), (np.nan,) * 3], np.float32), name=files.name_for("S1", k)))
        if k < 5:
            p = Play(q)
            p.say(YES), p.say(UNSURE)
            files.write_answer(desk.folder, q, p.answer("Bea"))
    d = desk()
    d.use("pose", "Anna")
    q = until(d.next)
    monkeypatch.setattr("pyris.engine.quests.desk.random.random", lambda: 0.5)
    assert d.needless(q) == ("tail",)
    monkeypatch.setattr("pyris.engine.quests.desk.random.random", lambda: 0.05)
    assert d.needless(q) == ()  # now and then it is asked all the same: the camera may have been moved


def test_the_newest_network_proposes(desk, recorded, tmp_path):
    there = networks.put(desk.folder, "cells", CELLS, {"at": "2026-01-01"})
    d = desk()
    d.use("cells", "Anna", str(recorded))
    q = until(d.next)
    assert q.made == there.name and len(q.places) > 5 and d.proposed_by() == "Proposals by the network of 2026-01-01"
    assert networks.here(tmp_path / "networks", "cells").read_bytes() == CELLS.read_bytes()


def test_the_page_never_waits(desk, monkeypatch):
    """A server that does not answer holds the thread of the desk, not the window."""
    given(desk.folder)
    held, look = threading.Event(), files.look
    monkeypatch.setattr(files, "look", lambda *a: held.wait(20) and look(*a))
    d = desk()
    start = time.perf_counter()
    d.use("cells", "Anna")
    assert d.next() is None and d.state() == ("busy", "Looking for images") and d.shares() == {} and d.open_for_me() == 0
    d.use("pose", "Anna")
    d.use("cells", "Anna")
    assert time.perf_counter() - start < 1
    held.set()
    assert until(d.next, 20)


@pytest.mark.skipif(os.name != "nt" and not Path("/proc").exists(), reason="needs the list of processes")
def test_the_process_ends_with_the_program(desk, recorded):
    d = desk()
    d.use("cells", "Anna", str(recorded))
    process = until(lambda: d._process)
    d.close()
    until(lambda: not process.is_alive(), 5)
