"""Several behaviour cameras on one computer: what they know of each other (engine/behaviour/several.py). The page that shows them: test_behaviour_page.py."""

from types import SimpleNamespace

import pytest
from test_behaviour import make  # noqa: F401  a fixture

from pyris.engine.behaviour import model, several
from pyris.engine.behaviour.settings import check


def camera(word: str) -> dict:
    return {"rig": {"engine": "behaviour"}, "save": {"ending": word}}


def words(cfgs: dict) -> list[str]:
    return [c["save"]["ending"] for c in cfgs.values() if "save" in c]


def test_each_camera_gets_a_word_of_its_own():
    cfgs = {"a": camera("eye"), "recorder": {"rig": {"engine": "auxrec"}}, "b": camera("Eye"), "c": camera("eye2"), "d": camera("body")}
    assert several.tell_apart(cfgs) == ["b", "c"] and words(cfgs) == ["eye", "Eye2", "eye3", "body"]
    assert several.tell_apart(cfgs) == []


def test_a_camera_that_is_added_leaves_the_words_of_the_others():
    cfgs = {"new": camera("eye"), "old": camera("eye")}
    assert several.tell_apart(cfgs, ["new"]) == ["new"] and words(cfgs) == ["eye2", "eye"]


def test_the_cores_are_shared(monkeypatch):
    monkeypatch.setattr(model.os, "cpu_count", lambda: model.KEPT + 8)
    assert [model.cores_for(0, n) for n in (1, 2, 3, 20)] == [8, 4, 2, 1]
    assert model.cores_for(5, 2) == 5  # chosen by the user


def test_one_camera_makes_room_for_the_images_of_another():
    def engine(state, late):
        return SimpleNamespace(state=state, now={"late": late}, cfg=camera("body"))
    assert several.waits([engine("idle", 9.0), engine("recording", 0.0)]) == ""
    assert "another behaviour camera (body)" in several.waits([engine("recording", 0.0), engine("recording", 9.0)])


def test_the_engine_refuses_the_word_of_another_camera(make):  # noqa: F811
    e = make()
    e.others = (SimpleNamespace(cfg=camera("body"), state="idle", now={"late": 0.0}),)
    with pytest.raises(ValueError, match="Another behaviour camera"):
        e.set_saving(ending="Body")
    e.set_saving(ending="face")
    assert e.cfg["save"]["ending"] == "face"


@pytest.mark.parametrize("word", ["", "two words", "a_b", "2nd", "times"])
def test_words_that_do_not_fit_into_the_names_of_files(make, word):  # noqa: F811
    cfg = make().cfg
    cfg["save"]["ending"] = word
    with pytest.raises(ValueError):
        check(cfg)
