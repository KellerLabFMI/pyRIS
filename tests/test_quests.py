"""Quests, without its window: the files, whose turn it is, one question while it is answered, how bright it is drawn, the networks and the list of
recordings. All images are made up."""

import json
import os
import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

from pyris.engine.quests import files, look, networks, sources, turns
from pyris.engine.quests.desk import Desk
from pyris.engine.quests.files import CLICKED, DRAWN, MOVED, NO, NOT_ASKED, RESIZED, UNSURE, YES, Answer, Entry, Question
from pyris.engine.quests.newest import Newest
from pyris.engine.quests.play import CLICK, DONE, MARK, MISSING, Play, on_ellipse
from pyris.engine.quests.shapes import SIZES, SPINE_SHAPES
from pyris.engine.quests.sources import Source

UM = 0.135  # of a pixel
SPOTS = ((2, 30, 40), (2, 60, 90), (3, 95, 30))  # depth, line, pixel of made-up spines
MISSED = (2, 100, 100)  # one that no network has found


def ball(shape, at, across, um=(1.0, UM, UM)):
    return sum(((g - c) * d) ** 2 for g, c, d in zip(np.ogrid[tuple(slice(0, n) for n in shape)], at, um)) < (across / 2) ** 2


def spines(name="S1__000", setup="rig-a", place="place 1") -> Question:
    """Three spines with a mark and one without, beside a dendrite that is ten times as bright."""
    shape = (5, 128, 128)
    image, marks = np.random.default_rng(0).normal(100, 4, shape), np.zeros(shape, np.uint16)
    image[:, 10:16] += 3000
    for k, at in enumerate((*SPOTS, MISSED)):
        here = ball(shape, at, 0.9, (0.4, UM, UM))
        image[here] += 300
        if k < len(SPOTS):
            marks[here] = k + 1
    return Question("spines", setup, name.partition("__")[0], image.astype(np.int16), um=(UM, UM), z_um=np.arange(5.0), marks=marks,
                    places=np.array(SPOTS, np.float32), sure=np.array([0.9, 0.5, 0.35], np.float32), place=place, name=name)


def cells(name="S2__000", setup="rig-a") -> Question:
    """Three pictures of the same two cells, one of them hardly brighter than what is around it. The third mark, at the edge, is not asked about."""
    yy, xx = np.mgrid[:100, :100]
    marks = np.zeros((100, 100), np.uint16)
    for k, (y, x) in enumerate(((30, 30), (60, 70), (95, 50))):
        marks[np.hypot(yy - y, xx - x) < 8] = k + 1
    light = np.array([0, 2000, 250, 900])[marks]
    noise = np.random.default_rng(1).normal(0, 5, (3, 100, 100))
    return Question("cells", setup, name.partition("__")[0], (np.stack([light * 1.5, light, light * 0.1]) + 100 + noise).astype(np.int16), ("max", "mean", "activity"),
                    (1.0, 1.0), marks=marks, places=np.array([(0, 30, 30), (0, 60, 70)], np.float32), traces=np.zeros((2, 50), np.float32), trace_hz=5.0, name=name)


EDGE = tuple(f"pupil_{k}" for k in range(1, 13))


def pose(name="S3__000", setup="rig-a-eye", known=True) -> Question:
    """An eye, and a snout that cannot be seen."""
    yy, xx = np.mgrid[:200, :300]
    image = np.where(np.hypot(yy - 90, xx - 160) < 25, 15, 90).astype(np.uint8)
    edge = on_ellipse(160, 90, 50, 50, 0, 12)[:, ::-1] if known else np.full((12, 2), np.nan)
    places = np.column_stack([np.zeros(13), np.concatenate([edge, [(np.nan, np.nan)]])])
    places[np.isnan(places[:, 1])] = np.nan
    return Question("pose", setup, name.partition("__")[0], image[None], parts=(*EDGE, "snout"), places=places.astype(np.float32), name=name)


def answered(play: Play, *said) -> Answer:
    for what in said:
        play.say(what)
    return play.answer("Anna")


# ---------------------------------------------------------------------- the files
@pytest.mark.parametrize("make, said", ((spines, (YES, NO, UNSURE, YES)), (cells, (YES, NO, UNSURE)), (pose, (YES, UNSURE))))
def test_questions_and_answers_come_back_from_their_files(tmp_path, make, said):
    q = make()
    a = answered(Play(q), *said)
    file = files.write_answer(tmp_path, q, a)
    assert file.name == f"{q.name}.Anna.npz" and file.parent == tmp_path / q.game / q.setup
    for before, after in ((q, files.read(file.with_name(q.name + ".npz"))), (a, files.read_answer(file))):
        for key in before.__dataclass_fields__:
            one, two = getattr(before, key), getattr(after, key)
            assert np.array_equal(one, two, equal_nan=True) if isinstance(one, np.ndarray) and one.dtype.kind == "f" else np.array_equal(one, two), key
    assert not list(tmp_path.rglob("*.tmp"))


def test_a_question_never_changes_and_an_answer_is_replaced(tmp_path):
    q = spines()
    file = files.write(tmp_path, q)
    before = file.read_bytes()
    files.write_answer(tmp_path, q, answered(Play(q), YES, YES, YES, YES))
    q.image = q.image + 1
    files.write_answer(tmp_path, q, answered(Play(q), NO, NO, NO, YES))
    assert file.read_bytes() == before and len(list(file.parent.iterdir())) == 2
    assert files.read_answer(file.with_name("S1__000.Anna.npz")).said.tolist() == [NO, NO, NO]


def test_what_a_program_says_counts_until_a_person_has_answered(tmp_path):
    q = spines()
    by_program = answered(Play(q), YES, YES, YES, YES)
    by_program.by = files.PROGRAM
    files.write_answer(tmp_path, q, by_program)
    (entry,) = files.look(tmp_path, "spines").values()
    assert entry.started and not entry.by  # so it is still asked
    assert [[a.by for a in answers] for _, answers in files.answered(tmp_path, "spines")] == [["program"]]
    first, second = answered(Play(q), NO, NO, NO, YES), answered(Play(q), YES, NO, NO, YES)
    first.at, second.at, second.by = "2026-01-02 10:00:00", "2026-01-01 10:00:00", "Program"  # a person with this name is somebody
    for a in (first, second):
        files.write_answer(tmp_path, q, a)
    (entry,) = files.look(tmp_path, "spines").values()
    assert entry.by == {"Anna", "somebody"} and entry.recording == "S1"
    ((_, answers),) = files.answered(tmp_path, "spines")
    assert [a.at[:10] for a in answers] == ["2026-01-02", "2026-01-01"]


def test_a_file_that_was_cut_off_is_said_and_left_out(tmp_path):
    for k in range(2):
        files.write_answer(tmp_path, q := spines(f"S1__{k:03d}"), answered(Play(q), YES, YES, YES, YES))
    file = tmp_path / "spines" / "rig-a" / "S1__000.npz"
    file.write_bytes(file.read_bytes()[:-400])
    with pytest.raises(ValueError, match="S1__000.npz cannot be read"):
        files.read(file)
    assert [q.name for q, _ in files.answered(tmp_path, "spines")] == ["S1__001"]
    assert files.look(tmp_path / "nowhere", "spines") == {}


def test_names_can_be_names_of_files():
    assert files.person_name(" Anna / Bea: C ") == "Anna-Bea-C" and files.person_name("??") == "somebody"
    name = files.name_for("M1 day.2/x", 7)
    assert name == "M1-day-2-x__007" and files.recording_of(name) == "M1-day-2-x"


# ---------------------------------------------------------------------- whose turn it is
def entries(**many):
    """{setup: (recordings, images of each)}"""
    return [Entry(setup, f"{setup}{r}__{k:03d}", "") for setup, (recordings, images) in many.items() for r in range(recordings) for k in range(images)]


def test_all_setups_and_recordings_come_in_turn():
    chosen = turns.choose(entries(a=(5, 40), b=(1, 8), c=(2, 30)), "Anna", 18, seed=1)
    assert turns.shares(e._replace(by=frozenset({"Anna"})) for e in chosen) == {"a": (6, 6), "b": (6, 6), "c": (6, 6)}
    assert {sum(e.recording == f"c{r}" for e in chosen) for r in range(2)} == {3}
    assert max(sum(e.recording == f"a{r}" for e in chosen) for r in range(5)) == 2
    assert len({(e.setup, e.name) for e in chosen}) == 18


def test_every_eighth_image_was_answered_by_others():
    some = entries(a=(4, 10))
    some = [e._replace(by=frozenset({"Bea"})) if k % 4 == 0 else e for k, e in enumerate(some)]
    chosen = turns.choose(some, "Anna", 16, seed=2)
    assert [bool(e.by) for e in chosen] == ([False] * 7 + [True]) * 2
    assert not any(e.by for e in turns.choose(some, "Bea", 30))  # nobody gets an image again
    assert len(turns.choose(some, "Bea", 50)) == 30 and len(turns.choose(some, "Anna", 50)) == 40  # at the end only those of others are left
    without = {(e.setup, e.name) for e in chosen}
    assert not without & {(e.setup, e.name) for e in turns.choose(some, "Anna", 50, without=without)}


# ---------------------------------------------------------------------- one question
def test_marks_are_confirmed_turned_down_or_left_out():
    p = Play(q := spines(), clock=iter((10.0, 17.5)).__next__)
    assert (p.stage, p.at, p.progress()) == (MARK, 0, (0, 4))
    for what in (YES, NO, UNSURE):
        p.say(what)
    assert (p.stage, p.at, p.progress()) == (MISSING, -1, (3, 4))
    p.say(NO)  # is no answer to whether one is missing
    assert p.stage == MISSING
    p.click(*MISSED)
    p.say(YES)
    assert p.stage == DONE and p.progress() == (4, 4)
    a = p.answer("Anna")
    assert a.said.tolist() == [YES, NO, UNSURE] and a.whole and a.seconds == 7.5
    assert np.array_equal(a.marks == 1, q.marks == 1) and not (a.marks[q.marks == 2]).any()
    assert np.array_equal(a.left_out, q.marks == 3)  # not to be learned
    assert np.allclose(a.added, [MISSED]) and a.marks[MISSED] == 4


def test_what_was_not_asked_about_is_not_learned():
    q = cells()
    a = answered(Play(q), YES, YES, UNSURE)
    assert not a.whole and np.array_equal(a.left_out, q.marks == 3) and np.array_equal(a.marks, np.where(q.marks < 3, q.marks, 0))


@pytest.mark.parametrize("make, at, true", ((spines, MISSED, lambda q: ball(q.image.shape, MISSED, 0.9, (0.4, UM, UM))), (cells, (0, 58, 72), lambda q: q.marks == 2)))
def test_a_click_takes_what_is_bright_and_connected(make, at, true):
    q = make()
    found, wanted = Play(q).grown(*at), true(q)
    assert (found & wanted).sum() / (found | wanted).sum() > 0.5, (found.sum(), wanted.sum())


def test_a_click_on_a_mark_that_was_not_asked_about_takes_it():
    p = Play(q := cells())
    p.say(YES), p.say(NO)
    y, x = np.argwhere(q.marks == 3)[0]
    p.click(1, y, x)
    p.say(YES)
    a = p.answer("Anna")
    assert np.array_equal(a.marks == 3, q.marks == 3) and not a.left_out.any() and a.whole


def test_a_click_where_nothing_is_gives_a_round_one():
    q = cells()
    q.image = np.full_like(q.image, 100)
    found = Play(q).grown(1, 50, 50)
    y, x = np.nonzero(found)
    assert found.sum() == pytest.approx((q.marks == 1).sum(), rel=0.15) and abs(y.mean() - 50) < 1 and abs(x.mean() - 50) < 1  # as large as the others
    q.marks[:], q.places, q.um, q.aspect = 0, q.places[:0], (2.0, 1.0), 0.5
    y, x = np.nonzero(Play(q).grown(1, 50, 50))
    assert abs(np.ptp(x) - 14) <= 2 and abs(np.ptp(y) - 7) <= 1  # or as large as cells mostly are: 14 µm


def test_the_outline_after_a_click_goes_to_the_edge_of_the_cell():
    """Whether the images show it, or only the network has seen it. Its neighbours stay as they are."""
    from pyris.engine.quests.outline import around
    from pyris.engine.twophoton import cells as finder
    yy, xx = np.mgrid[:80, :140]  # a line is twice as high as a pixel is wide
    egg = np.hypot((yy - 40) * 2 / 15, (xx - 70) / 11) < 1
    noise = np.random.default_rng(3).normal(0, 1, (2, 80, 140))
    ring = egg & ~(np.hypot((yy - 40) * 2 / 9, (xx - 70) / 6) < 1)  # dark in the middle, as many cells are
    images, hints = 100 + noise * 4 + [40 * ring, 60 * egg], np.concatenate([finder.directions(egg.astype(int)), egg[None]]).astype(np.float32)

    def like(mask, true):
        return (mask & true).sum() / (mask | true).sum()
    for off in ((0, 0), (3, -4), (-3, 3)):
        at = 40 + off[0], 70 + off[1]
        assert like(around(images, None, at, 26, 2.0), egg) > 0.8  # only seen
        assert like(around(100 + noise, hints, at, 26, 2.0), egg) > 0.8  # only known from the network
        usual = around(100 + noise * 0, None, at, 26, 2.0)  # neither: a round one around the click
        y, x = np.nonzero(usual)
        assert usual.sum() == pytest.approx(np.pi * 13 ** 2 / 2, rel=0.1) and abs(y.mean() - at[0]) < 1 and abs(x.mean() - at[1]) < 1
    corner = around(images, hints, (0, 0), 26, 2.0)
    assert corner[0, 0] and 0 < corner.sum() < egg.sum()


def test_what_is_marked_already_is_not_missing():
    p = Play(spines())
    for what in (YES, NO, YES):
        p.say(what)
    p.click(*SPOTS[0]), p.click(*SPOTS[2])
    assert not p.added
    p.click(*SPOTS[1])  # one that was turned down a moment ago
    p.click(*MISSED), p.click(MISSED[0], MISSED[1] + 1, MISSED[2])
    assert [at for at, _ in p.added] == [SPOTS[1], MISSED]
    p = Play(cells())
    p.draw(np.roll(cells().marks == 1, 20, 1))
    p.say(YES), p.say(UNSURE)
    p.click(0, 30, 50), p.click(2, 30, 30)
    assert [at for at, _ in p.added] == [(2, 30, 30)]


# ---------------------------------------------------------------------- putting it right
def block(lines=(20, 40), pixels=(20, 50)):
    mask = np.zeros((100, 100), bool)
    mask[slice(*lines), slice(*pixels)] = True
    return mask


def test_an_outline_by_hand_takes_the_place_of_the_mark():
    p = Play(cells())
    p.draw(mask := block())
    assert p.said[0] == NOT_ASKED and p.at == 0 and np.array_equal(p.outline_of(0), mask)  # this is no answer yet
    p.say(YES), p.say(NO)
    p.draw(other := block(pixels=(65, 95)))
    p.draw(np.zeros((100, 100), bool))  # nothing was drawn
    p.draw(better := block((22, 40), (66, 95)))  # of the same cell
    a = answered(p, YES)
    assert np.array_equal(a.marks == 1, mask) and np.array_equal(a.marks == 3, better) and len(a.added) == 1 and (other & ~better).any()
    assert a.how.tolist() == [DRAWN, 0, DRAWN] and np.isnan(a.clicks).all()
    p = Play(q := spines())
    p.draw(flat := q.marks[2] == 1, 2)  # in one depth, and it is there in the others in which it is bright
    p.say(YES)
    a = p.answer("Anna")
    deep = (q.marks == 1).any((1, 2))
    assert all(np.array_equal(a.marks[d] == 1, flat & deep[d]) for d in range(5)) and 1 < deep.sum() < 5


def test_an_outline_is_drawn_from_a_click_moved_and_resized_before_it_is_confirmed():
    p = Play(q := cells())
    first = p.outline_of(0).copy()
    p.put(0, 31, 32)
    clicked = p.outline_of(0).copy()
    assert p.corrected == p.at == 0 and p.is_changed(0) and 0.8 < (clicked & first).sum() / (clicked | first).sum() < 1
    p.shift(-3, 4)
    assert np.array_equal(p.outline_of(0), np.roll(clicked, (-3, 4), (0, 1))) and p.place_of(0) == (0, 28, 36)
    for by in (1, 1, 1, -1, -1):
        p.resize(by)
    larger = p.outline_of(0).copy()
    assert clicked.sum() < larger.sum() < 1.6 * clicked.sum()
    p.resize(-1)
    assert np.array_equal(p.outline_of(0), np.roll(clicked, (-3, 4), (0, 1)))  # larger and smaller again: nothing is lost
    p.resize(-30)
    assert p.outline_of(0).sum() >= 12
    p.say(YES)
    p.say(YES)
    a = answered(p, YES)
    assert a.how.tolist() == [CLICKED | MOVED | RESIZED, 0] and np.allclose(a.clicks[0], (0, 28, 36)) and np.isnan(a.clicks[1]).all()
    assert np.array_equal(a.marks == 2, q.marks == 2)


def test_only_what_is_confirmed_counts_as_put_right():
    p = Play(q := cells())
    p.draw(block())
    p.say(NO)
    p.draw(block((50, 66), (70, 86)))
    p.say(UNSURE)
    a = answered(p, YES)
    assert not a.marks[q.marks < 3].any() and a.how.tolist() == [0, 0] and a.left_out[block((50, 66), (70, 86)) | (q.marks == 2)].all()


def test_many_small_steps_are_taken_back_as_one():
    p = Play(cells())
    first = p.outline_of(0).copy()
    for _ in range(4):
        p.resize(1)
    for _ in range(3):
        p.shift(0, 1, go_on=True)
    p.shift(0, 5), p.shift(0, 5)  # with the mouse
    x = [p.place_of(0)[2]]
    while p.back():
        x.append(p.place_of(0)[2])
    assert np.subtract(x, x[-1]).tolist() == [13, 8, 3, 0, 0] and np.array_equal(p.outline_of(0), first)
    p.resize(2)
    p.as_proposed()
    assert not p.is_changed(0) and np.array_equal(p.outline_of(0), first)
    p.as_proposed()  # nothing to do
    assert p.back() and p.is_changed(0) and p.back() and not p.back()


def test_one_that_was_confirmed_can_be_put_right_at_the_end():
    p = Play(q := cells())
    p.say(YES), p.say(NO)
    assert p.stage == MISSING and p.corrected == -1
    p.resize(1), p.shift(1, 1)
    assert not any(map(p.is_changed, range(3)))  # none is chosen
    p.put(0, 30, 30)  # this one now
    assert p.corrected == 0 and not p.is_changed(0)
    p.shift(2, 0)
    p.put(1, 60, 70)  # it was turned down: so one is missing there
    assert p.corrected == 2 and len(p.added) == 1 and p.near(0, 32, 30) == 0 and p.near(0, 5, 5) == -1
    p.shift(0, -1, 0)  # by its number: with the mouse
    p.resize(1)
    a = answered(p, YES)
    assert a.how.tolist() == [MOVED | RESIZED, 0, CLICKED] and len(a.added) == 1


def test_an_outline_does_not_go_over_another_cell():
    p = Play(cells())
    p.draw(left := block((20, 40), (20, 40)))
    p.say(YES)
    p.draw(block((20, 40), (42, 60)))
    p.resize(6)
    assert not (p.outline_of(1) & left).any() and p.outline_of(1)[30, 41] and p.outline_of(1)[30, 64]
    p.say(YES)
    a = answered(p, YES)
    assert np.array_equal(a.marks == 1, left)


def test_the_place_of_a_spine_is_put_right():
    p = Play(q := spines())
    d, y, x = map(float, q.places[0])
    p.put(int(d) + 1, y + 1, x)  # in the next depth
    assert p.place_of(0) == (d + 1, y + 1, x) and p.outline_of(0)[int(d) + 1, round(y) + 1, round(x)]
    p.shift(0, 2)
    assert p.place_of(0) == (d + 1, y + 1, x + 2) and p.near(d + 1, y, x) == -1
    p.say(YES)
    assert p.near(d + 1, y + 2, x + 3) == 0
    for _ in range(2):
        p.say(NO)
    p.put(*MISSED)
    a = answered(p, YES)
    assert a.how.tolist() == [CLICKED | MOVED, 0, 0, CLICKED] and np.allclose(a.clicks[3], MISSED)


def test_a_spine_is_drawn_from_a_click_enlarged_shrunk_moved_and_removed():
    p = Play(q := spines())
    p.put(*q.places[0])
    first = p.outline_of(0)
    assert (first & (q.marks == 1)).sum() / (first | (q.marks == 1)).sum() > 0.6
    p.resize(1)
    larger = p.outline_of(0)
    assert (larger & first).sum() == first.sum() < larger.sum() and np.array_equal(larger.any((1, 2)), first.any((1, 2)))  # in its own depths only
    p.shift(0, 3)
    assert np.array_equal(p.outline_of(0)[:, :, 3:], larger[:, :, :-3])  # it keeps its size
    p.back(), p.resize(-1)
    assert np.array_equal(p.outline_of(0), first)
    p.resize(-30)
    assert np.array_equal(p.outline_of(0), first)  # something is always left
    p.resize(1)
    p.say(YES)
    p.remove()  # while it is asked about: no
    p.say(YES)
    assert p.stage == MISSING and p.said == [YES, NO, YES]
    p.remove()  # nothing is chosen
    p.put(*MISSED), p.put(2, 100, 30), p.put(2, 100, 60)
    p.put(*MISSED), p.remove()  # one that was added
    assert [at for at, _ in p.added] == [(2, 100, 30), (2, 100, 60)] and p.numbers == [0, 1, 2, 3, 4] and p.corrected == -1
    p.put(2, 60, 100)
    assert len(p.added) == 3
    p.put(*p.place_of(2)), p.remove()  # one that was confirmed
    assert p.said == [YES, NO, NO]
    p.back()
    assert p.said == [YES, NO, YES]
    p.remove()
    a = answered(p, YES)
    assert a.said.tolist() == [YES, NO, NO] and len(a.added) == 3 and set(np.unique(a.marks)) == {0, 1, 4, 5, 6} and a.how[0] & RESIZED


def test_a_click_on_a_spine_does_not_run_into_the_dendrite_beside_it():
    y, x = np.mgrid[:80, :80]
    rng, share = np.random.default_rng(5), []
    for gap in (5.0, 6.0, 7.0):  # pixels from the middle of the spine to the edge of a dendrite that is brighter
        head = np.hypot(y - 40, x - 40) < 2.5
        light = ndimage.gaussian_filter(np.where(y > 40 + gap, 420.0, 0) * (y < 48 + gap) + 500.0 * head, 1.2)
        q = replace(spines(), image=np.clip(light * np.array([0.2, 0.7, 1, 0.7, 0.2])[:, None, None] + 100 + rng.normal(0, 6, (5, 80, 80)), 0, None).astype(np.int16), marks=np.zeros((5, 80, 80), np.uint16),
                    places=np.zeros((0, 3), np.float32), sure=np.zeros(0, np.float32))
        found = Play(q).grown(2, 40, 41)[2]
        assert not (found & (y > 40 + gap)).any()
        share.append((found & head).sum() / (found | head).sum())
    assert min(share) > 0.5, share


def test_the_shape_of_a_spine_is_said_with_the_yes(tmp_path):
    p = Play(q := spines(), ask_shape=True)
    p.say(YES, 3)
    assert p.stage == MARK and p.at == 1 and p.progress()[0] == 1
    assert p.answer("Anna").spine_shapes[0] == 3
    p.back()
    assert p.at == 0 and p.said[0] == NOT_ASKED and p.answer("Anna").spine_shapes[0] == NOT_ASKED
    p.say(YES, 1), p.say(NO, 2), p.say(YES)
    assert p.stage == MISSING
    p.click(2, *MISSED[1:]), p.say(YES, 1)
    a = files.read_answer(files.write_answer(tmp_path, q, p.answer("Anna")))
    assert a.said.tolist() == [YES, NO, YES] and len(a.added) == 1
    assert a.spine_shapes.tolist() == [1, NOT_ASKED, UNSURE, NOT_ASKED]


def test_only_spines_are_asked_for_a_shape_and_older_answers_have_none(tmp_path):
    p = Play(cells(), ask_shape=True)
    p.say(YES, 2)
    assert p.stage == MARK and p.at == 1 and not len(p.answer("Anna").spine_shapes)
    q = spines()
    file = files.write_answer(tmp_path, q, answered(Play(q), YES, YES, YES, YES))
    with np.load(file) as z:
        older = {k: z[k] for k in z.files if k != "spine_shapes"}
    np.savez(file, **older)
    assert files.read_answer(file).spine_shapes.shape == (0,)


def test_each_shape_has_a_drawing_a_key_and_usual_sizes():
    keys = [s.key for s in SPINE_SHAPES]
    assert [s.name for s in SPINE_SHAPES] == ["Stubby", "Thin", "Mushroom", "Filopodium"]  # the numbers in the answers
    assert "".join(keys) == "QWER"
    for s in SPINE_SHAPES:
        assert len(s.usual) == len(s.more) == len(SIZES)
        assert (Path(files.__file__).parents[2] / "gui" / "icons" / f"spine-{s.name.lower()}.svg").exists()


def test_everything_can_be_taken_back():
    p = Play(spines())
    assert not p.back()
    first = p.answer("Anna")
    for what in (YES, NO, YES):
        p.say(what)
    p.click(*MISSED)
    p.say(YES)
    assert p.stage == DONE
    for _ in range(5):
        assert p.back()
    last = p.answer("Anna")
    assert (p.stage, p.at) == (MARK, 0) and not p.back()
    assert first.said.tolist() == last.said.tolist() == [NOT_ASKED] * 3 and np.array_equal(first.marks, last.marks) and not len(last.added)


def test_the_edge_of_a_pupil_is_one_question():
    p = Play(q := pose())
    assert p.pupil and p.asked == tuple(range(12)) and p.progress() == (0, 2)
    p.say(YES)
    assert (p.stage, p.q.parts[p.at]) == (CLICK, "snout")  # no place is proposed for it
    p.say(YES)  # so there is nothing to confirm
    assert p.at == 12
    p.say(UNSURE)
    a = p.answer("Anna")
    assert p.stage == DONE and a.said.tolist() == [YES] * 12 + [UNSURE]
    assert np.allclose(a.places[:12], q.places[:12, 1:]) and np.isnan(a.places[12]).all() and a.parts == q.parts


def test_clicks_on_the_edge_of_a_pupil_make_an_ellipse():
    p = Play(pose())
    p.say(NO)
    assert p.stage == CLICK and p.pupil
    for k, to in enumerate(np.radians((10, 80, 150, 220, 300, 340))):
        assert (p.ellipse() is None) == (k < 5)
        if k < 5:
            p.say(YES)  # too early
        assert p.pupil
        p.click(0, 100 + 20 * np.sin(to), 140 + 30 * np.cos(to))
    x, y, long, short, _ = p.ellipse()
    assert np.allclose((x, y, long, short), (140, 100, 60, 40), atol=0.5)
    p.say(YES)
    p.click(0, 50, 60)  # the snout can be seen after all
    a = p.answer("Anna")
    assert np.allclose(a.places[0], (100, 170), atol=0.5) and np.allclose(a.places[3], (120, 140), atol=0.5)  # to the right, then clockwise
    assert np.allclose(a.places[12], (50, 60)) and a.said.tolist() == [YES] * 13


def test_body_parts_that_a_camera_never_shows_are_not_asked_about():
    p = Play(pose(), without=("snout",))
    p.say(YES)
    assert p.stage == DONE and p.answer("Anna").said[12] == NOT_ASKED


# ---------------------------------------------------------------------- how bright it is drawn
def drawn_as(q, play) -> np.ndarray:
    """From 0, black, to 1, white."""
    ends, gamma = look.limits(play)
    return np.clip(look.on_scale(q.image, ends) / look.WHITE, 0, 1) ** gamma


def test_a_dim_spine_beside_a_bright_dendrite_is_grey():
    p = Play(q := spines())
    for d, y, x in SPOTS:
        drawn = drawn_as(q, p)
        assert 0.3 < drawn[d, y, x] < 0.8 and drawn[2, 12, 64] == 1 and np.median(drawn) < 0.6 * drawn[d, y, x]
        p.say(YES)
    ends, gamma = look.limits(p)  # is one missing? The whole image
    assert gamma < 1 and ends[0, 1] > 2500


def test_a_dendrite_beside_a_weaker_spine_is_no_white_block():
    q = spines()
    q.image[:, 10:16] = 100 + np.linspace(500, 1000, 128).astype(np.int16)  # up to three times as bright as the spine
    drawn = drawn_as(q, Play(q))
    assert (drawn[:, 10:16] == 1).mean() < 0.05 and 0.4 < drawn[SPOTS[0]] < 0.7
    q.image[3][q.marks[2] == 1] = 700  # the spine is brighter in the next depth
    assert drawn_as(q, Play(q))[3][q.marks[2] == 1].max() < 1


def test_what_is_itself_the_brightest_shows_its_shape():
    """A large bright spine: only its brightest pixels are white. Before, all that is among the brightest 0.2 % of the image was."""
    q = spines()
    q.image = np.random.default_rng(0).normal(100, 5, q.image.shape).astype(np.int16)
    d, y, x = SPOTS[0]
    grid = [(np.arange(n) - v)[s] for n, v, s in zip(q.image.shape[1:], (y, x), ((slice(None), None), (None, slice(None))))]
    for k, high in ((d - 1, 2000), (d, 4000), (d + 1, 2000)):
        q.image[k] += (high * np.exp(-0.5 * (grid[0] ** 2 + grid[1] ** 2) / 5 ** 2)).astype(np.int16)
    drawn = drawn_as(q, Play(q))
    assert drawn[d, y, x] > 0.95 and (drawn == 1).sum() <= 3 and 0.4 < drawn[d, y + 6, x] < 0.75
    q = cells()
    q.image[:] = 100
    yy, xx = np.nonzero(q.marks == 1)
    q.image[:, yy, xx] = (1000 + 100 * (xx - xx.min())).astype(q.image.dtype)
    drawn = drawn_as(q, Play(q))
    assert len(np.unique(drawn[0][q.marks == 1].round(2))) > 5 and (drawn[0][q.marks == 1] == 1).mean() < 0.25


def test_every_picture_of_a_cell_has_its_own_brightness():
    p = Play(q := cells())
    for _ in range(2):  # the second one is dim
        drawn = drawn_as(q, p)
        here = q.marks == p.at + 1
        for k in range(3):
            assert 0.45 < np.median(drawn[k][here]) <= 1 and np.median(drawn[k][q.marks == 0]) < 0.4, (p.at, k)
        p.say(YES)


def test_a_dark_animal_beside_a_lit_plate_can_be_seen():
    q = pose()
    q.image = (q.image // 6).astype(np.uint8)
    q.image[0, 20:60, 200:290] = 250
    drawn = drawn_as(q, Play(q))[0]
    assert 0.3 < np.median(drawn) and drawn[90, 160] < 0.5 * np.median(drawn) and drawn[40, 250] == 1


def test_the_noise_of_a_dark_camera_image_is_not_blown_up():
    q = pose()
    q.image = np.random.default_rng(0).integers(8, 13, q.image.shape).astype(np.uint8)
    ends, _ = look.limits(Play(q))
    assert ends[0, 1] - ends[0, 0] == look.COUNTS


def test_what_is_brighter_is_drawn_brighter():
    ends = np.array([(100.0, 200.0)])
    drawn = look.on_scale(np.array([[[100.0, 150.0, 200.0, 300.0, 1000.0, 30000.0]]]), ends)[0, 0].astype(int)
    assert drawn[:3].tolist() == [0, look.WHITE // 2, look.WHITE] and (np.diff(drawn) > 0).all() and drawn[-1] <= look.TOP


def test_the_images_of_a_question_stay_as_they_are():
    for q in (spines(), cells(), pose()):
        before = q.image.copy()
        look.on_scale(q.image, look.limits(Play(q))[0])
        assert np.array_equal(q.image, before)


# ---------------------------------------------------------------------- the networks
def test_the_newest_network_is_copied_to_this_computer(tmp_path, monkeypatch):
    made = tmp_path / "made" / "network.onnx"
    made.parent.mkdir()
    written = time.strftime
    assert networks.fetch(tmp_path / "nas", "spines", tmp_path / "here") is None and networks.here(tmp_path / "here", "spines") is None
    for k in range(2):
        monkeypatch.setattr(networks.time, "strftime", lambda form, k=k: written(form, (2026, 1, 1 + k, 12, 0, 0, 0, 1, 0)))
        made.write_bytes(b"network %d" % k)
        made.with_suffix(".pt").write_bytes(b"weights %d" % k)
        there = networks.put(tmp_path / "nas", "spines", made, {"answers": 20 * k})
        assert there.with_suffix(".pt").read_bytes() == b"weights %d" % k
        own, about = networks.fetch(tmp_path / "nas", "spines", tmp_path / "here")
        assert own.read_bytes() == b"network %d" % k and about["answers"] == 20 * k and own == networks.here(tmp_path / "here", "spines")
    assert len(networks.all_of(tmp_path / "nas", "spines")) == 2 and networks.newest(tmp_path / "nas", "cells") is None
    there.with_suffix(".json").unlink()  # without it, it is not whole yet
    assert networks.newest(tmp_path / "nas", "spines")[1]["answers"] == 0
    assert networks.fetch(tmp_path / "away", "spines", tmp_path / "here") is None and networks.here(tmp_path / "here", "spines")  # a server that is away
    networks.newest(tmp_path / "nas", "spines")[0].with_suffix(".json").unlink()
    assert networks.fetch(tmp_path / "nas", "spines", tmp_path / "here") is None and not networks.here(tmp_path / "here", "spines")  # all were taken back


def test_the_last_network_counts_whatever_the_clock_says(tmp_path, monkeypatch):
    made = tmp_path / "network.onnx"
    monkeypatch.setattr(networks.time, "strftime", lambda form: "2026-01-01_120000")
    for k in range(3):
        made.write_bytes(b"network %d" % k)
        file = networks.put(tmp_path, "cells", made, {"k": k})
        assert networks.newest(tmp_path, "cells") == (file, {"at": "2026-01-01_120000", "k": k})


def test_a_network_in_the_folder_of_pyris_is_used_until_the_shared_folder_has_one(tmp_path, only_the_networks_of_pyris):
    own, nas, here = only_the_networks_of_pyris / "spines", tmp_path / "nas", tmp_path / "here"
    (own / "other").mkdir(parents=True)
    for name in ("2026-01-01_120000.onnx", "2026-01-02_120000.onnx", "2026-01-02_120000.pt", "other/2026-01-03_120000.onnx"):
        (own / name).write_bytes(name.encode())
    n = Newest("spines", lambda: False, nas, here)
    n.LOOK_S = 0.0

    def look():
        n.look()
        n._thread.join(10)
        return n.file
    assert n.file == own / "2026-01-02_120000.onnx" == look() and Newest("cells", folder=nas, here=here).file is None
    assert Desk(nas, networks_here=here, kept=tmp_path / "kept").proposed_by() == "Proposals by the network 2026-01-02_120000 on this computer"
    made = tmp_path / "made.onnx"
    made.write_bytes(b"of the lab")
    shared = networks.put(nas, "spines", made, {})
    assert look().read_bytes() == b"of the lab"
    shared.with_suffix(".json").unlink()  # it is taken back
    assert look() == own / "2026-01-02_120000.onnx" and len(list(own.iterdir())) == 4  # nothing is deleted there


def test_networks_in_the_old_folder_are_brought_over_and_never_lost(tmp_path, only_the_networks_of_pyris):
    old, now = networks.BEFORE / "cells", only_the_networks_of_pyris / "cells"
    old.mkdir(parents=True), now.mkdir()
    for name in ("a.onnx", "a.pth", "b.onnx", "b.onnx.tmp"):
        (old / name).write_bytes(b"old " + name.encode())
    (now / "a.onnx").write_bytes(b"another one")
    (tmp_path / "nas" / "cells" / "networks").mkdir(parents=True)  # a shared folder without a network: copies of it would be deleted
    n = Newest("cells", lambda: False, tmp_path / "nas")
    assert n.file == now / "b.onnx" and (now / "a.onnx").read_bytes() == b"another one" and (old / "a.onnx").read_bytes() == b"old a.onnx"
    n.look()
    n._thread.join(10)
    assert n.file == now / "b.onnx" and {f.name for f in now.iterdir()} == {"a.onnx", "a.pth", "b.onnx"}


def test_the_windows_have_the_newest_network_without_waiting(tmp_path):
    def there(k):
        made = tmp_path / f"{k}.onnx"
        made.write_bytes(b"network %d" % k)
        return networks.put(tmp_path / "nas", "spines", made, {})
    records, held = [False], threading.Event()
    n = Newest("spines", lambda: records[0], tmp_path / "nas", tmp_path / "here")
    n.LOOK_S = 0.0

    def look():
        n.look()
        n._thread.join(10)
        return n.file and n.file.read_bytes()
    assert n.file is None and look() is None
    first = there(1)
    records[0] = True
    n.look()
    assert not n.looks  # nothing is read while something is recorded
    records[0] = False
    assert look() == b"network 1" and Newest("spines", folder=tmp_path / "nas", here=tmp_path / "here").file == n.file
    there(2), there(3)
    assert look() == b"network 3"
    last = there(4)
    assert look() == b"network 4" and len(list((tmp_path / "here" / "spines").iterdir())) == 2  # the copies do not pile up
    last.with_suffix(".json").unlink()  # it was no good, and is taken back
    assert look() == b"network 3" and networks.here(tmp_path / "here", "spines").read_bytes() == b"network 3"
    n.LOOK_S, n._looked = 600.0, -600.0
    there(5)
    busy = iter((False, True))  # a recording begins while it is copied
    n.rests = lambda: next(busy, False)
    assert look() == b"network 3" and look() == b"network 5"  # it is tried again without waiting
    n.LOOK_S, n.rests = 0.0, lambda: False
    networks.newest(tmp_path / "nas", "spines")[0].with_suffix(".json").unlink()
    assert look() == b"network 3"
    fetch = networks.fetch
    networks_fetch = lambda *a: held.wait(20) and fetch(*a)  # noqa: E731
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(networks, "fetch", networks_fetch)
        start = time.monotonic()
        n.look()
        assert n.looks and time.monotonic() - start < 1 and n.file.read_bytes() == b"network 3"  # a server that does not answer holds nobody
        held.set()
        n._thread.join(10)
        patch.setattr(networks, "fetch", lambda *a: (_ for _ in ()).throw(OSError("away")))
        assert look() == b"network 3" and first.is_file()


def test_what_the_page_says_about_the_training(tmp_path):
    def words(answered):
        return networks.in_words(networks.state(tmp_path, "spines"), answered)
    assert words(0) == "The next network learns after 100 more images" and words(99) == "The next network learns after 1 more image"
    assert words(100) == "There are enough images for the next network"
    networks.say(tmp_path, "spines", state="training", answers=24, before=0, done=0.4)
    assert words(25) == "A network learns from 24 images now, 40 % done"
    networks.say(tmp_path, "spines", state="failed", answers=24, words="too few spines")
    assert words(25) == "The last training failed: too few spines\nThe next network learns after 99 more images"
    assert networks.next_at(0) == 100 and networks.next_at(100) == 200 and networks.next_at(1000) == 1250  # later a quarter of all


def test_the_lab_chooses_after_how_many_images_a_network_learns(tmp_path):
    assert networks.enough(tmp_path / "nothing yet") == 100
    networks.set_enough(tmp_path, 250)
    assert networks.enough(tmp_path) == 250 and networks.next_at(100, 250) == 350
    assert networks.in_words({}, 240, networks.enough(tmp_path)) == "The next network learns after 10 more images"
    for broken in ("{", '{"images": "many"}', '{"images": 0}', "[]"):
        (tmp_path / networks.SETTINGS).write_text(broken)
        assert networks.enough(tmp_path) == 100


def test_the_same_places_are_kept_apart_when_others_are_added():
    names = [f"place {k}" for k in range(60)]
    apart = networks.kept_apart(names)
    assert 5 <= len(apart) <= 20 and networks.kept_apart(names[::-1] * 3) == apart
    before = set()
    for n in range(12, 61):
        now = networks.kept_apart(names[:n])
        assert before <= now or len(before) == 1  # one that was kept apart is never trained with later
        before = now
    assert len(networks.kept_apart(names[:2])) == 1
    with pytest.raises(ValueError, match="at least two recordings"):
        networks.kept_apart(["one", "one"])


# ---------------------------------------------------------------------- the recordings
def movie(folder, name, **info):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"")
    if info:
        (folder / name).with_suffix(".ini").write_text("[main]\n" + "".join(f"{k} = {v}\n" for k, v in info.items()))


def test_which_recordings_are_good_for_which_game(tmp_path):
    z, time_series = {"pyris.scan.acquisition": "z"}, {"pyris.scan.acquisition": "time"}
    movie(tmp_path / "one" / "day 1", "S1-T1_ch525.bin", **z)
    movie(tmp_path / "two", "S2-T1_ch525.bin", **time_series)
    movie(tmp_path / "two", "S3-T1_ch525.bin", **{"FPGA.framesperzstep": "2.0E+1"})  # of Iris
    movie(tmp_path / "two", "S2_eye.avi")
    movie(tmp_path / "two", "S2.lvd")
    found = {game: sorted((s.setup, s.base) for s in sources.in_folder(tmp_path, game)) for game in files.GAMES}
    assert found == {"spines": [("one", "S1-T1_ch525"), ("two", "S3-T1_ch525")], "cells": [("two", "S2-T1_ch525")], "pose": [("two", "S2_eye")]}


def test_finished_recordings_come_into_the_shared_list(tmp_path, monkeypatch):
    monkeypatch.setattr(sources.Entries, "WAIT_S", 0.0)
    monkeypatch.setattr(sources.Entries, "AGAIN_S", 0.01)
    records = [True]
    movie(tmp_path / "data", "S1-T1_ch525.bin", **{"pyris.scan.acquisition": "time", "pyris.stage_x_um": 5.5, "pyris.stage_y_um": -7})
    movie(tmp_path / "data", "S1-T12_ch525.bin")  # another recording, whose name begins in the same way
    movie(tmp_path / "data", "S1-T1_eye.avi")
    entries = sources.Entries(tmp_path / "nas", lambda: records[0])
    entries.add("rig 1", str(tmp_path / "data"), "S1-T1")
    time.sleep(0.1)
    assert not (tmp_path / "nas").exists()  # nothing is written while something is recorded
    records[0] = False
    entries._thread.join(10)
    (cell,), (eye,) = (sources.shared(tmp_path / "nas", game) for game in ("cells", "pose"))
    assert (cell.setup, cell.base, cell.records) == ("rig-1", "S1-T1_ch525", str(tmp_path / "data")) and eye.path.endswith("S1-T1_eye.avi")
    assert sources.stage_of(cell) == (5.5, -7.0) and sources.stage_of(eye) == ()
    Path(cell.path).unlink()  # or a disk of another computer that cannot be reached from here
    assert sources.shared(tmp_path / "nas", "cells") == []


def test_a_shared_folder_that_is_away_is_tried_again(tmp_path, monkeypatch):
    monkeypatch.setattr(sources.Entries, "WAIT_S", 0.0)
    monkeypatch.setattr(sources.Entries, "AGAIN_S", 0.01)
    movie(tmp_path / "data", "S1-T1_eye.avi")
    write, tries = sources.write_bytes, []

    def away(file, data):
        tries.append(file)
        if len(tries) < 3:
            raise OSError("the server is away")
        return write(file, data)
    monkeypatch.setattr(sources, "write_bytes", away)
    entries = sources.Entries(tmp_path / "nas", lambda: False)
    entries.add("rig1", str(tmp_path / "data"), "S1-T1")
    entries._thread.join(10)
    assert len(tries) == 3 and len(sources.shared(tmp_path / "nas", "pose")) == 1


def test_a_recording_that_was_deleted_does_not_hold_up_the_others(tmp_path, monkeypatch):
    monkeypatch.setattr(sources.Entries, "WAIT_S", 0.0)
    monkeypatch.setattr(sources.Entries, "AGAIN_S", 0.01)
    movie(tmp_path / "data", "S2-T1_eye.avi")
    records = [True]
    entries = sources.Entries(tmp_path / "nas", lambda: records[0])
    entries.add("rig1", str(tmp_path / "gone"), "S1-T1")
    entries.add("rig1", str(tmp_path / "data"), "S2-T1")
    records[0] = False
    entries._thread.join(10)
    assert [s.base for s in sources.shared(tmp_path / "nas", "pose")] == ["S2-T1_eye"]


def test_only_the_newest_recordings_of_a_setup_are_read_and_never_twice(tmp_path, monkeypatch):
    movie(tmp_path, "S1_eye.avi")
    for setup in ("rig1", "rig2"):
        there = tmp_path / sources.FOLDER / setup
        there.mkdir(parents=True)
        for k in range(5):
            f = there / f"S{k}_pose.json"
            f.write_text(json.dumps({"game": "pose", "setup": setup, "base": f"S{k}", "path": str(tmp_path / "S1_eye.avi"), "at": f"{k}"}))
            os.utime(f, (1000 + k, 1000 + k))
    monkeypatch.setattr(sources, "MOST", 2)
    assert sorted((s.setup, s.base) for s in sources.shared(tmp_path, "pose")) == [("rig1", "S3"), ("rig1", "S4"), ("rig2", "S3"), ("rig2", "S4")]
    monkeypatch.setattr(sources.json, "loads", lambda text: pytest.fail("read again"))
    assert len(sources.shared(tmp_path, "pose")) == 4 and sources.shared(tmp_path, "cells") == []
    with pytest.raises(InterruptedError):
        sources.shared(tmp_path, "pose", lambda: True)
    with pytest.raises(InterruptedError):
        sources.in_folder(tmp_path, "pose", lambda: True)


def test_a_file_in_the_list_that_is_no_recording_is_left_out(tmp_path):
    there = tmp_path / sources.FOLDER / "rig1"
    movie(tmp_path, "S1_eye.avi")
    for name, text in (("a_pose.json", "{"), ("b_pose.json", "[1]"), ("c_pose.json", '{"game": "pose"}'),
                       ("d_pose.json", json.dumps({"game": "pose", "setup": "rig1", "base": "S1_eye", "path": str(tmp_path / "S1_eye.avi"), "um": [0, 0], "new": 1}))):
        there.mkdir(parents=True, exist_ok=True)
        (there / name).write_text(text)
    assert sources.shared(tmp_path, "pose") == [Source("pose", "rig1", "S1_eye", str(tmp_path / "S1_eye.avi"))]
