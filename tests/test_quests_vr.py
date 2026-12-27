"""Spine by me in a VR headset: all marks at once, in any order; longer dendrites; and the page while somebody plays there. What the headset itself does (headset.html) was tried in
an emulated one only."""

import http.client
import json
import os
import ssl
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from test_quests import MISSED, spines
from test_quests_making import desk, recorded, source, until  # noqa: F401
from test_quests_page import MAKE, answers, app, opened, sided  # noqa: F401
from test_twophoton_stack3d import NETWORK as SPINES

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.quests import files, making, vr
from pyris.engine.quests.files import NO, NOT_ASKED, UNSURE, YES
from pyris.engine.quests.play import CLICKED, DONE, MARK, MISSING, Play
from pyris.engine.quests.shapes import SPINE_SHAPES
from pyris.engine.twophoton import headset
from pyris.engine.twophoton.hologram import Look


def longer(name="S1__1000", setup="rig-a"):
    """Two images side by side, with a dendrite from left to right."""
    q = spines(name, setup)
    image = np.concatenate([q.image, q.image[:, :, ::-1]], 2)
    return replace(q, image=image, marks=np.pad(q.marks, ((0, 0), (0, 0), (0, 128))), way=np.array([(2, 13, x) for x in range(4, 252, 4)], np.float32))


# ---------------------------------------------------------------------- answers
def test_marks_are_answered_in_any_order():
    p = Play(spines(), ask_shape=True)
    p.mark(2, YES)
    p.mark(0, NO)
    assert p.said == [NO, NOT_ASKED, YES] and p.stage == MARK and p.asked == (1,)
    p.mark(0, UNSURE)
    p.click(*MISSED)
    p.move(3, *MISSED)
    p.mark(3, YES)  # one that was added is one
    assert len(p.added) == 1 and p.said[0] == UNSURE
    p.mark(3, NO)
    assert not p.added and p.back() and len(p.added) == 1
    p.mark(9, YES)
    p.finish(True)
    a = p.answer("Anna")
    assert p.stage == DONE and a.said.tolist() == [UNSURE, NOT_ASKED, YES] and len(a.added) == 1 and a.whole
    assert a.left_out[p.q.marks == 2].all() and (a.marks[p.q.marks == 3] == 3).all()  # nothing is learned from what stayed open
    assert a.spine_shapes.tolist() == [NOT_ASKED, NOT_ASKED, UNSURE, NOT_ASKED]
    p.mark(1, YES)  # it is over
    assert p.said[1] == NOT_ASKED


def test_a_mark_that_is_put_somewhere_is_a_spine_and_one_step_takes_it_back():
    p = Play(spines())
    before = p.place_of(1)
    p.move(1, 2, 90, 90)
    assert p.said[1] == YES and np.allclose(p.place_of(1), (2, 90, 90), atol=3) and p.answer("Anna").how[1] & CLICKED
    p.back()
    assert p.said[1] == NOT_ASKED and p.place_of(1) == before


def test_on_the_screen_it_goes_on_with_what_is_left():
    p = Play(spines())
    p.mark(1, NO)
    p.say(YES)
    assert p.asked == (2,)  # not the second one again
    p.say(YES)
    assert p.stage == MISSING and p.said == [YES, NO, YES]


def test_an_answer_from_a_headset_says_so(tmp_path):
    q = longer()
    p, shown = Play(q), vr.piece(q)
    assert not p.in_vr and vr.counts(p) == "0 spines, 0 not, 0 not clear, 3 open"
    first, second, third = [at for _, at, *_ in vr.ones(p, shown)]
    assert vr.do(p, shown, {"what": "said", "mark": 0, "answer": YES}) == "" and vr.do(p, shown, {"what": "add", "at": shown.part(MISSED)}) == ""
    assert np.allclose(p.added[0][0][1:], MISSED[1:], atol=0.51) and vr.ones(p, shown)[3][2:] == (YES, True, NOT_ASKED)
    vr.do(p, shown, {"what": "move", "mark": 1, "at": third})
    vr.do(p, shown, {"what": "back"})
    vr.do(p, shown, {"what": "add", "at": (0.5, 0.5, 5.0)})  # far above the image
    assert vr.counts(p) == "2 spines, 0 not, 0 not clear, 2 open"
    assert vr.do(p, shown, {"what": "done", "whole": False}) == "done" and vr.do(p, shown, {"what": "said", "mark": 1, "answer": YES}) == ""
    a = files.read_answer(files.write_answer(tmp_path, q, p.answer(files.name_in_vr("Anna"))))
    assert (a.by, a.seen, a.whole) == ("Anna-vr", "vr", False) and Play(q).answer("Anna").seen == ""
    assert vr.do(Play(q), shown, {"what": "skip"}) == "skip"
    far = np.abs(np.arange(128) - 13) * q.um[0] > vr.AROUND_UM + 0.5
    assert (a.left_out[:, far] | (a.marks[:, far] > 0)).all() and not a.left_out[2, 13:20].all()  # what is not shown is not learned


@pytest.mark.parametrize("make", (spines, longer))
def test_places_in_the_headset_are_places_in_the_image(make):
    q = make()
    shown = vr.piece(q)
    for place in ((0, 0, 0), (2, 60, 61.5), *q.places):
        assert np.allclose(shown.place(shown.part(place)), place, atol=1e-4)
    low, high = vr.bounds(q, shown)
    assert all(0 <= a < b <= 1 for a, b in zip(low, high)) and all(a <= v <= b for at in q.places for a, v, b in zip(low, shown.part(at), high))
    (points,), _ = headset.points(headset.Shown((headset.Channel("light", "light", shown.scene, (0, 255, 0), (0, 1)),), Look(), None, vr.seen_from(q)))
    x, y, z = (int(v * n) for v, n in zip(shown.part((2, 13, 60)), points.shape[2::-1]))
    assert points[z, y, x, 0] > 4 * max(1, np.median(points[..., 0]))  # the dendrite is where its place says
    assert vr.can_show(q) and not vr.can_show(replace(q, um=(0.0, 0.0)))


# ---------------------------------------------------------------------- longer dendrites
def test_a_longer_dendrite_is_cut_out_with_all_its_marks(recorded, desk, tmp_path):  # noqa: F811
    q = next(making.spines(source(recorded, "spines"), (str(SPINES),), set(), lambda *_: None, long=True))
    assert int(q.name.rpartition("__")[2]) >= files.LONG and len(q.places) >= 5 and not np.array(q.image.shape[1:]) @ np.array([1, 1]) % making.TILE and max(q.image.shape[1:]) > making.TILE
    assert making.LEAST_LONG_UM <= np.linalg.norm(np.diff(q.way * vr.voxel_um(q), axis=0), axis=1).sum() <= 1.5 * making.LONG_UM
    near = vr.around_way(q)
    assert all(near[tuple(np.rint(at).astype(int))] == 1 for at in q.places) and 0.05 < near.mean() < 0.95
    assert len(q.sides) and q.look_from_the_side() is not None and vr.piece(q).scene.extent_um[2] >= making.LEAST_LONG_UM
    # they are asked in the headset only
    files.write(desk.folder, q)
    files.write(desk.folder, spines())
    d = desk()
    d.use("spines", "Anna")
    assert until(d.next).name == "S1__000"
    d.use("spines", "Anna-vr", long=True)
    assert until(d.next).name == q.name


def test_a_longer_dendrite_is_learned_in_parts_of_the_usual_size(tmp_path):
    sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "quests"))
    train_spines = pytest.importorskip("train_spines")
    q = longer()
    p = Play(q)
    for k in range(3):
        p.mark(k, YES)
    p.click(MISSED[0], MISSED[1], 255 - MISSED[2])
    p.finish(True)
    files.write_answer(tmp_path, q, p.answer("Anna-vr"))
    files.write(tmp_path, q)
    left, right = train_spines.read(tmp_path / "spines")
    assert left.image.shape == right.image.shape == (5, 128, 128) and len(left.spots) == 3 and len(right.spots) == 1
    (at, what), = right.spots
    assert what == train_spines.YES and np.allclose(at[1:], (MISSED[1], 127 - MISSED[2]), atol=2)


# ---------------------------------------------------------------------- the connection
def test_edits_are_looked_at_before_they_are_taken():
    good = [{"id": 1, "of": "a", "what": "said", "mark": 2, "answer": -1}, {"id": 2, "of": "a", "what": "add", "at": [0, 0.5, 1]}, {"id": 3, "of": "a", "what": "move", "mark": 0, "at": [1, 1, 1]},
            {"id": 4, "of": "a", "what": "back", "more": "x"}, {"id": 5, "of": "a", "what": "done", "whole": True}, {"id": 6, "of": "a", "what": "skip"},
            {"id": 7, "of": "a", "what": "kind", "mark": 1, "kind": 2}, {"id": 8, "of": "a", "what": "choice", "key": "flat", "on": False}]
    got = headset.edits_in(json.dumps(good).encode())
    assert [e["id"] for e in got] == [1, 2, 3, 4, 5, 6, 7, 8] and got[6]["kind"] == 2 and got[7]["on"] is False and got[1]["at"] == (0, 0.5, 1) and "more" not in got[3]
    for change in ({"id": "1"}, {"of": 1}, {"what": "other"}, {"mark": True}, {"mark": -1}, {"answer": 2}, {"what": "add"}, {"what": "add", "at": [0, 1, 2]}, {"what": "move", "at": [0, 0, float("nan")]}, {"what": "done"}, {"what": "kind"}, {"what": "kind", "kind": 99},
                   {"what": "choice", "key": "flat"}, {"what": "choice", "key": 1, "on": True}):
        with pytest.raises(ValueError):
            headset.edits_in(json.dumps([{**good[0], **change}]).encode())
    for bad in (b"{}", b"[1]", b"", json.dumps(good * 7).encode()):
        with pytest.raises(ValueError):
            headset.edits_in(bad)


def ask(o, path, body=None):
    c = http.client.HTTPSConnection("127.0.0.1", o.port, timeout=20, context=ssl._create_unverified_context())
    c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers={"X-Code": o.code})
    r = c.getresponse()
    try:
        return r.status, json.loads(r.read() or b"null")
    finally:
        c.close()


def test_nothing_done_to_a_mark_is_lost_or_done_twice(tmp_path):
    o = headset.Offer({}, tmp_path, "127.0.0.1", 0)
    try:
        def back(*ids):
            return ask(o, "/edits", [{"id": k, "of": "a", "what": "back"} for k in ids])[0]
        assert back(1, 2) == 200 and back(2, 3) == 200  # the page did not hear that 2 was taken
        assert [e["id"] for e in o.take_edits()] == [1, 2, 3] and not o.take_edits()
        assert back(3) == 200 and not o.take_edits() and ask(o, "/edits", {"id": 4})[0] == 400
        o.waits = True
        assert back(4) == 503 and not o.take_edits()  # it is recorded: the page keeps it
        o.waits = False
        assert back(4) == 200 and [e["id"] for e in o.take_edits()] == [4]
    finally:
        o.close()


# ---------------------------------------------------------------------- the page
@pytest.fixture
def in_vr(opened, monkeypatch):  # noqa: F811
    """open(images): Spine by me, and VR is chosen. said(page, ...): something is done in the headset."""
    monkeypatch.setattr(headset, "PORT", 0)
    number = [0]

    def open_(images=2, **more):
        page = opened("spines", images, **more)
        page.board.switches.vr.setChecked(True)
        assert page.vr.window.offer is not None, page.vr.window.error
        page.wait(lambda: state(page).get("marks", {}).get("open"))
        return page

    def said(page, **what):
        number[0] += 1
        assert ask(page.vr.window.offer, "/edits", [{"id": number[0], "of": state(page)["marks"]["key"], **what}])[0] == 200
        page.wait(lambda: state(page)["marks"]["done"] == number[0])
    open_.said, open_.records, open_.folder = said, opened.records, opened.folder
    return open_


def state(page) -> dict:
    offer = page.vr.window.offer
    return headset.about(offer._shown) if offer is not None and offer._shown is not None else {}


def test_an_image_is_answered_in_the_headset(in_vr, sided):  # noqa: F811
    page = in_vr(2)
    first = page.play
    assert page.vr.panel.isVisible() and not page.board.isVisible() and not page.shortcuts[next(iter(page.shortcuts))].isEnabled()
    marks = state(page)["marks"]
    assert [m[2] for m in marks["ones"]] == [NOT_ASKED] * 3 and marks["title"] == "Spine by me, image 1 of 20"
    for k in range(3):
        in_vr.said(page, what="said", mark=k, answer=YES if k else NO)
    assert page.play is first and page.vr.counts.text() == "2 spines, 1 not, 0 not clear, 0 open"
    in_vr.said(page, what="done", whole=True)
    page.wait(lambda: page.play is not None and page.play is not first and state(page)["marks"]["open"])
    assert page.done == 1 and state(page)["marks"]["key"] != marks["key"]
    page.wait(lambda: list(in_vr.folder.rglob("*.Anna-vr.npz")))
    a, = (files.read_answer(f) for f in in_vr.folder.rglob("*.Anna-vr.npz"))
    assert a.seen == "vr" and a.said.tolist() == [NO, YES, YES] and a.whole


def test_a_spine_gets_its_shape_in_the_headset(in_vr, sided):  # noqa: F811
    page = in_vr(1)
    marks = state(page)["marks"]
    assert [name for name, _ in marks["kinds"]] == [s.name for s in SPINE_SHAPES] and all(path.startswith("M") for _, path in marks["kinds"])
    in_vr.said(page, what="said", mark=0, answer=YES)
    in_vr.said(page, what="kind", mark=0, kind=2)
    in_vr.said(page, what="kind", mark=1, kind=0)  # who says its shape says that it is a spine
    in_vr.said(page, what="move", mark=0, at=marks["ones"][0][1])  # it keeps it
    in_vr.said(page, what="kind", mark=2, kind=7)  # there is none
    assert [m[2:] for m in state(page)["marks"]["ones"]] == [[YES, False, 2], [YES, False, 0], [NOT_ASKED, False, NOT_ASKED]]
    in_vr.said(page, what="back")
    in_vr.said(page, what="back")
    assert page.play.said == [YES, NOT_ASKED, NOT_ASKED] and page.play.answer("Anna").spine_shapes.tolist() == [2, NOT_ASKED, NOT_ASKED]


def test_how_the_image_is_made_is_chosen_in_the_headset_too(in_vr, sided):  # noqa: F811
    page = in_vr(1)
    shown, s = page.vr._piece, page.board.switches
    assert [c[0] for c in state(page)["marks"]["choices"]] == ["long", "solid", "sharp", "flat", "short"]
    in_vr.said(page, what="choice", key="sharp", on=False)
    in_vr.said(page, what="choice", key="none", on=False)
    assert not s.sharp.isChecked() and s.flat.isChecked() and page.play.said == [NOT_ASKED] * 3
    page.wait(lambda: page.vr._piece is not None and page.vr._piece is not shown and headset.about(page.vr.window.offer._shown)["channels"][0]["name"] == "Averaged")
    assert not dict((k, on) for k, _, on in state(page)["marks"]["choices"])["sharp"]


def test_solid_shapes_in_place_of_the_images(in_vr, sided):  # noqa: F811
    page = in_vr(1)
    images = state(page)
    in_vr.said(page, what="choice", key="solid", on=True)
    page.wait(lambda: len(state(page)["channels"]) == 3)
    now = state(page)
    assert [(c["name"], c.get("hidden", False)) for c in now["channels"]] == [("Dendrites", False), ("Spines", False), ("Deconvolved", True)] and now["way"] == "solid"
    assert now["box"] == images["box"] and [m[1] for m in now["marks"]["ones"]] == [m[1] for m in images["marks"]["ones"]]
    assert [c[0] for c in now["marks"]["choices"]] == ["long", "solid", "short"]
    before = page.vr._solid
    in_vr.said(page, what="said", mark=0, answer=YES)  # it was there already
    page.wait(lambda: not page.vr._making)
    assert page.vr._solid is before
    in_vr.said(page, what="said", mark=0, answer=NO)
    page.wait(lambda: page.vr._solid is not before)
    assert len(page.vr._solid[1].points) < len(before[1].points) and page.vr._solid[0].points.shape == before[0].points.shape
    in_vr.said(page, what="choice", key="solid", on=False)
    page.wait(lambda: len(state(page)["channels"]) == 1)
    assert state(page)["way"] == images["way"]


def test_a_solid_shape_lies_where_its_mark_is(sided):  # noqa: F811
    q = MAKE["spines"]("S1__000", "rig-a")
    play, shown = Play(q), vr.piece(q)
    dendrites, marks = vr.Rebuilt(q).scenes(shown, vr.spines_of(play))
    box = shown.scene.extent_um[::-1] / shown.scene.cube_um
    assert len(dendrites.points) and marks.values.max() > 200
    solid = marks.points[marks.values > 128] / box + 0.5
    for k in play.numbers:
        off = (solid - shown.part(play.place_of(k))) * box * shown.scene.cube_um
        assert np.hypot(*off[:, :2].T).min() < 0.3


def test_between_two_depths_it_goes_on_smoothly():
    z = np.arange(12.0)
    box = np.exp(-0.5 * ((z - 5.3) / 1.6) ** 2)[:, None, None] * np.ones((1, 3, 3))
    finer, size = vr._finer(box, np.array([1.0, 0.2, 0.2]), 0.108)
    n = len(finer) // 12
    at = (np.arange(len(finer)) + 0.5) / n - 0.5
    inside = (at > 1) & (at < 10)
    assert n >= 2 and np.isclose(size[0] * n, 1) and np.abs(finer[:, 1, 1] - np.exp(-0.5 * ((at - 5.3) / 1.6) ** 2))[inside].max() < 0.02


def test_back_on_the_screen_it_goes_on_with_the_rest(in_vr, sided):  # noqa: F811
    page = in_vr(1)
    play = page.play
    in_vr.said(page, what="said", mark=0, answer=NO)
    page.vr.leave()
    assert page.play is play and page.board.isVisible() and not page.vr.panel.isVisible() and page.vr.window.offer is None and play.asked == (1,)
    for _ in range(3):  # two marks, and that none is missing
        page.say(YES)
    page.wait(lambda: list(in_vr.folder.rglob("*.Anna-vr.npz")))  # some of it was said there
    assert not answers(in_vr.folder)
    a, = (files.read_answer(f) for f in in_vr.folder.rglob("*.Anna-vr.npz"))
    assert a.said.tolist() == [NO, YES, YES] and a.seen == "vr"


def test_closing_its_window_or_leaving_the_quest_ends_it(in_vr, sided):  # noqa: F811
    page = in_vr(1)
    page.vr.window.reject()
    assert not page.vr.on and page.board.switches.three.isChecked() and page.board.isVisible()
    page.board.switches.vr.setChecked(True)
    page.go_to_start()
    assert not page.vr.on and page.vr.window.offer is None and not page.vr.panel.isVisible()


def test_it_waits_while_something_is_recorded(in_vr, sided, monkeypatch):  # noqa: F811
    page = in_vr(1)
    offer = page.vr.window.offer
    in_vr.records[0] = True
    page.wait(lambda: offer.waits)
    made = []
    monkeypatch.setattr(vr, "piece", lambda *a: made.append(a))
    page.vr._piece, page.vr._how = None, ()  # another image would have to be prepared
    assert ask(offer, "/edits", [{"id": 1, "of": "x", "what": "back"}])[0] == 503 and ask(offer, "/state?-1")[1] == {"waits": True}
    for _ in range(20):
        page.vr.follow()
    assert not made
    monkeypatch.undo()
    in_vr.records[0] = False
    page.wait(lambda: not offer.waits and page.vr._piece is not None)


def test_longer_dendrites_are_chosen_and_left_again(in_vr, sided):  # noqa: F811
    files.write(in_vr.folder, longer())
    page = in_vr(1)
    page.vr.longer.setChecked(True)
    page.wait(lambda: page.play is not None and len(page.play.q.way) and state(page)["marks"]["open"])
    assert state(page)["marks"]["title"] == "Spine by me, dendrite 1 of 20"
    page.vr.leave()
    page.wait(lambda: page.play is not None)
    assert not len(page.play.q.way) and page.board.isVisible()  # it is put back


def test_an_image_that_cannot_be_shown_says_so(in_vr, sided, monkeypatch):  # noqa: F811
    page = in_vr(2)
    monkeypatch.setattr(vr, "can_show", lambda q: False)
    in_vr.said(page, what="skip")
    page.wait(lambda: "cannot be shown" in page.vr.status._label.text())
    assert "cannot be shown" in state(page)["marks"]["words"] and not state(page)["marks"]["open"]
