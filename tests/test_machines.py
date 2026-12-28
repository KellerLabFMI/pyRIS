"""Rooms, setups, Main and Listeners, and which modules each has (engine/machines.py)."""

import pytest

from pyris import rigs
from pyris.engine import machines
from pyris.gui.page_list import MODULES


def rig(room="rig5", **more):
    return {"room": room, "setup": "Widefield", **more}


def test_every_page_of_the_fixed_order_is_a_module_or_on_every_machine():
    assert set(MODULES) == {page for page, _ in machines.DEVICES.values()} | set(machines.EVERYWHERE)
    assert [p for p in MODULES if p not in machines.EVERYWHERE] == [page for page, _ in machines.DEVICES.values()]


def test_the_setups_of_the_lab_have_a_room_and_no_module_twice():
    found = rigs.setups()
    assert {s.room for s in found.values()} <= set(machines.rooms())
    known = rigs.rigs()
    for s in found.values():
        assert s.machines[0].words == "Main" and s.machines[0].opens == s.id and "imaging" in s.machines[0].modules, s
        assert [m.number for m in s.machines] == list(range(len(s.machines)))
        assert machines.clash(s) == "" and s.id in known
    assert len({(s.room, s.title) for s in found.values()}) == len(found)


def test_a_module_is_locked_on_all_machines_but_one():
    setups = machines.combine({"a": rig(machines={"main": ["imaging"], 1: {"opens": "a-aux", "modules": ["vr", "stim"]}, 2: {"opens": "a-ephys", "modules": "ephys"}})})
    why = machines.lock_reasons(setups, "a", lambda opens: ("bench",) if opens == "a-aux" else ())
    assert why["VR"] == "It is on Listener 1 (BENCH) of Widefield. You are on Main." and "Acquire" not in why
    assert why["Ephys"] == "It is on Listener 2 of Widefield. You are on Main."
    assert why["Training"] == "No machine of Widefield has Training. You are on Main."
    assert machines.lock_reasons(setups, "a-ephys")["Acquire"] == "It is on Main of Widefield. You are on Listener 2."
    assert machines.lock_reasons(setups, "somebody") == {} and setups["a"].free == ["behaviour", "training", "auxrec"]


def test_a_machine_can_say_itself_where_it_belongs():
    main = rig(machines={"main": ["imaging"]})
    setups = machines.combine({"a": main, "a-2": {"machine": {"of": "a", "number": 1, "modules": ["auxrec"]}}})
    assert [(m.words, m.opens, m.modules) for m in setups["a"].machines] == [("Main", "a", ("imaging",)), ("Listener 1", "a-2", ("auxrec",))]
    alone = machines.combine({"a-2": {"machine": {"of": "a", "number": 1, "modules": ["auxrec"], "room": "rig5"}}})  # the Main is on another computer
    assert alone["a"].room == "rig5" and machines.find(alone, "a-2")[1].number == 1


@pytest.mark.parametrize("files, told", [
    ({"a": rig(machines={"main": ["imaging", "vr"], 1: {"opens": "b", "modules": ["vr"]}})}, "VR controller is on Main and on Listener 1"),
    ({"a": rig(machines={"main": ["imaging"]}), "b": {"machine": {"of": "a", "number": 0, "modules": []}}}, "two machines Main"),
    ({"a": rig(machines={"main": ["pictures"]})}, "no module pictures"),
    ({"a": rig(machines={"first": ["imaging"]})}, "not 'first'")])
def test_what_cannot_be_is_refused(files, told):
    with pytest.raises(ValueError, match=told):
        machines.combine(files)
