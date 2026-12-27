"""The computers of a setup where the line of a stimulation can be (engine/stim/places.py)."""

import types

import pytest

from pyris import rigs
from pyris.engine import machines
from pyris.engine.config import load_config
from pyris.engine.stim import places
from pyris.engine.stim.places import Places


@pytest.fixture
def setup(monkeypatch):
    """setup(machines of a widefield setup, as in its rig.yaml) -> Places as each of its machines sees them."""
    def make(theirs, computers=()):
        found = machines.combine({"a": {"room": "rig5", "setup": "Widefield", "machines": theirs}})
        monkeypatch.setattr(rigs, "setups", lambda: found)
        monkeypatch.setattr(rigs, "rigs", lambda: {m.opens: types.SimpleNamespace(computers=computers) for m in found["a"].machines})
        monkeypatch.setattr(places, "rig_name", lambda cfg: "a")
        monkeypatch.setattr(places, "whole_setup", lambda path: None)
        monkeypatch.setattr(places, "setup_id", lambda path: str(path))
        return lambda opens, here: Places({"_path": opens}, here)
    return make


def test_every_computer_of_a_setup_is_listed_by_its_name():
    found = rigs.rigs()
    main = Places(load_config(found["rig4-2p"].path), "imaging")
    assert [(words, value) for words, value, _ in main.choices("aux")][:2] == [("Main (this one)", "imaging"), ("Listener 1", "aux")]
    assert len(main.all) == len(rigs.setups()["rig4-2p"].machines)
    listener = Places(load_config(found["rig4-2p-aux"].path), "aux")
    assert [(words, value) for words, value, _ in listener.choices("aux")][:2] == [("Main", "imaging"), ("Listener 1 (this one)", "aux")]


def test_a_second_listener_is_chosen_by_its_number(setup):
    of = setup({"main": ["imaging"], 1: {"opens": "a-aux", "modules": ["auxrec", "stim"]}, 2: {"opens": "a-ephys", "modules": ["ephys"]}}, ("bench",))
    main = of("a", "imaging")
    assert [(words, value) for words, value, _ in main.choices("aux")] == [("Main (this one)", "imaging"), ("Listener 1", "aux"), ("Listener 2", 2)]
    assert "BENCH" in main.find("aux").about and "Electrophysiology" in main.find(2).about
    assert main.said(2) == "Listener 2" and main.computer("aux") == "Listener 1"


def test_one_computer_with_both_boards_is_in_the_list_twice(setup):
    only = setup({"main": ["imaging", "auxrec", "stim"]})("a", "imaging")
    assert [words for words, *_ in only.choices("imaging")] == ["Main, board of the imaging (this one)", "Main, board of the auxiliary recorder"]
    assert only.computer("aux") == only.computer("imaging") == "Main"


def test_a_setup_without_a_room_or_without_a_listener(setup):
    alone = Places({}, "imaging")
    assert [words for words, *_ in alone.choices("aux")] == ["Main (this one)", "Listener"] and alone.said("aux") == "the Listener"
    main = setup({"main": ["imaging"]})("a", "imaging")
    assert [words for words, *_ in main.choices("imaging")] == ["Main (this one)"]
    assert main.choices("aux")[-1] == ("Listener", "aux", "This setup has no Listener yet")  # chosen on another setup


def test_the_name_that_somebody_gave_a_computer(setup, monkeypatch):
    of = setup({"main": ["imaging"], 1: {"opens": "a-aux", "modules": ["auxrec"]}})
    named = {k: machines.Setup(s.id, s.room, s.title, tuple(machines.Machine(**{**vars(m), "alias": "Left bench" if m.number else ""}) for m in s.machines))
             for k, s in rigs.setups().items()}
    monkeypatch.setattr(rigs, "setups", lambda: named)
    listener = of("a", "imaging").find("aux")
    assert listener.words == "Left bench" and listener.about.startswith("Left bench (Listener 1")


@pytest.mark.parametrize("value, good", [("imaging", True), ("aux", True), (2, True), (0, True), (-1, False), (True, False), ("main", False), (None, False)])
def test_what_the_settings_may_say(value, good):
    assert places.valid(value) is good
