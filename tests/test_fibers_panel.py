"""Fibers on the image, fiber sets, protocols and the laser power, worked by the user in the window of a fiber photometry setup."""

import pytest
from PySide6 import QtWidgets
from test_fiber_window import page, window  # noqa: F401

from pyris.engine.fiber import fiber_sets, protocol as protocols


@pytest.fixture
def answers(monkeypatch):
    """What the user answers, and what was asked. A question that no test expects fails instead of waiting for ever."""
    given = {"text": None, "yes": True, "asked": []}

    def text(_parent, title, *_a, **_k):
        given["asked"].append(title)
        return (given["text"] or "", given["text"] is not None)

    def warned(_parent, title, words, *_a):
        given["asked"].append(words)

    def go(_parent, title, words, *_a, **_k):
        given["asked"].append(words)
        return given["yes"]
    from pyris.gui.fiber import fibers_panel, protocol_page
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", text)
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", warned)
    for module in (fibers_panel, protocol_page):
        monkeypatch.setattr(module, "go_on", go)
    return given


def drag(w, circle, by):
    """As the mouse does it: begin, move, let go."""
    circle.sigRegionChangeStarted.emit(circle)
    circle.setPos(circle.pos().x() + by[0], circle.pos().y() + by[1])
    w.pump(0.1)


def places(w):
    return {r.name: (round(r.x, 3), round(r.y, 3), round(r.radius, 3)) for r in w.engine.fibers}


# ------------------------------------------------------------------ circles
def test_a_dragged_circle_moves_its_fiber(window):  # noqa: F811
    w, p = window, window.fibers_panel
    before = places(w)
    assert {n: (round(c.now().x, 3), round(c.now().y, 3)) for n, c in zip(before, p.circles)} == {n: v[:2] for n, v in before.items()}
    drag(w, p.circles[0], (12, -7))
    x, y, r = before["f0"]
    assert places(w) == {"f0": (x + 12, y - 7, r), "f4": before["f4"]} and p.chosen == 1 and p.modified
    assert w.engine.rois_version and not p.not_saved.isHidden()


def test_all_circles_move_together(window):  # noqa: F811
    w, p = window, window.fibers_panel
    before = places(w)
    p.together.setChecked(True)
    drag(w, p.circles[1], (-5, 9))
    assert places(w) == {n: (x - 5, y + 9, r) for n, (x, y, r) in before.items()}
    p.circles[0].sigRegionChangeStarted.emit(p.circles[0])
    p.circles[0].setSize((60, 60))  # only the one that is made larger
    w.pump(0.1)
    now = places(w)
    assert now["f0"][2] == 30 and now["f4"] == (before["f4"][0] - 5, before["f4"][1] + 9, before["f4"][2])


def test_add_and_remove(window):  # noqa: F811
    w, p = window, window.fibers_panel
    p.add()
    numbers = [r.number for r in w.engine.fibers]
    x, y, width, height = p.image.region or (0, 0, *p.image.sensor_size)
    new = w.engine.fibers[-1]
    assert numbers == [1, 5, 2] and new.name == "fiber2" and (new.x, new.y) == (x + width / 2, y + height / 2) and p.chosen == 2
    assert len({c.color for c in p.circles}) == 3  # each its own colour
    p.choose(5)
    p.remove()
    assert [r.number for r in w.engine.fibers] == [1, 2] and p.chosen is None and not p.remove_btn.isEnabled()
    p.remove()  # none is chosen: nothing happens
    assert len(w.engine.fibers) == len(p.circles) == 2


def test_names(window, answers):  # noqa: F811
    w, p = window, window.fibers_panel
    p.table.name_typed.emit(1, "striatum")
    w.pump(0.1)
    assert [r.name for r in w.engine.fibers] == ["f0", "striatum"] and answers["asked"] == []
    for wrong in ("", "f0"):
        p.table.name_typed.emit(1, wrong)
        w.pump(0.1)
        assert [r.name for r in w.engine.fibers] == ["f0", "striatum"]
    assert len(answers["asked"]) == 2


def test_a_colour_measures_nothing_anew(window):  # noqa: F811
    w, p = window, window.fibers_panel
    version = w.engine.rois_version
    p.set_color(5, "#123456")
    assert [r.color for r in w.engine.fibers][1] == "#123456" and w.engine.rois_version == version and p.circles[1].color == "#123456"


def test_nothing_moves_after_the_scan_until_it_is_unlocked(window):  # noqa: F811
    p = window.fibers_panel
    p.lock_for_scan()
    assert p.locked and not any(c.translatable or c.resizable for c in p.circles) and not p.add_btn.isEnabled() and not p.unlock_btn.isHidden()
    p.set_running(True)
    p.unlock_btn.click()
    assert p.scan_locked  # not while it records
    p.set_running(False)
    p.unlock_btn.click()
    assert not p.locked and all(c.translatable for c in p.circles) and p.add_btn.isEnabled()


# ------------------------------------------------------------------ fiber sets
def pick(box, data):
    box.setCurrentIndex(box.findData(data))
    box.activated.emit(box.currentIndex())


def test_sets_are_saved_loaded_and_deleted(window, answers):  # noqa: F811
    w, p = window, window.fibers_panel
    e, folder, first = w.engine, window.fibers_panel._folder(), places(window)
    p.save()  # it has no name yet: asked, and taken back
    assert answers["asked"] == ["New fiber set"] and fiber_sets.list_fiber_sets(folder) == []
    answers["text"] = "a/b"
    p.save()
    assert "cannot be used as a name" in answers["asked"][-1] and fiber_sets.list_fiber_sets(folder) == []
    answers["text"] = " cable A "
    p.save()
    assert p.set_name == e.fiber_set == e.cfg["fiber"]["set"] == "cable A" and not p.modified and p.sets.currentData() == "cable A"
    p.add()
    assert e.fiber_set == "cable A (changed, not saved)"  # that is what a recording would say
    p.save_as()
    assert "already" in answers["asked"][-1] and len(fiber_sets.load_fiber_set(folder, "cable A", region=(0, 0, 1))) == 2
    answers["text"] = "cable B"
    p.save_as()
    assert fiber_sets.list_fiber_sets(folder) == ["cable A", "cable B"] and e.fiber_set == "cable B"
    pick(p.sets, "cable A")
    assert places(w) == first and e.fiber_set == "cable A" and len(p.circles) == 2
    drag(w, p.circles[0], (3, 3))
    p.save()
    assert fiber_sets.load_fiber_set(folder, "cable A", region=(0, 0, 1))[0].x == pytest.approx(first["f0"][0] + 3)
    answers["yes"] = False
    p.delete_set()
    assert len(fiber_sets.list_fiber_sets(folder)) == 2
    answers["yes"] = True
    p.delete_set()
    assert fiber_sets.list_fiber_sets(folder) == ["cable B"] and e.fiber_set == e.cfg["fiber"]["set"] == "" and len(e.fibers) == 2


def test_changes_are_dropped_only_if_the_user_says_so(window, answers):  # noqa: F811
    w, p = window, window.fibers_panel
    for answers["text"] in ("one", "two"):
        p.save_as()
    drag(w, p.circles[0], (4, 0))
    changed = places(w)
    answers["yes"] = False
    pick(p.sets, "one")
    assert places(w) == changed and p.set_name == p.sets.currentData() == "two"
    answers["yes"] = True
    pick(p.sets, "one")
    assert places(w) != changed and p.set_name == "one" and not p.modified


def test_a_set_that_cannot_be_read_changes_nothing(window, answers):  # noqa: F811
    w, p = window, window.fibers_panel
    folder, before = p._folder(), places(w)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "broken.csv").write_text("no fibers\n1,2\n", encoding="utf-8")
    p.folder_changed()
    p._show_sets()
    pick(p.sets, "broken")
    assert "could not be loaded" in answers["asked"][-1] and places(w) == before and p.set_name == "" and p.sets.currentData() == ""


# ------------------------------------------------------------------ protocols
def test_protocols_by_hand(window, answers):  # noqa: F811
    w = window
    page(w, "Stim")
    p, folder = w.protocol_page, w.protocol_page._folder()
    p.new()
    p._add_row()
    p.table.item(p.table.rowCount() - 1, 1).setText("2,5")  # a comma is a decimal point
    p._every_fiber()
    got = p.read().conditions
    powers = sorted({c.power_mw for c in got})
    assert 2.5 in powers and {(c.fiber, c.name) for c in got} == {(1, "f0"), (5, "f4")} and len(got) == 2 * len(powers)
    p.table.selectRow(0)
    p._remove_rows()
    assert p.read().conditions == got[1:] and p.modified
    p.table.item(0, 1).setText("much")
    assert p.read().conditions[0].power_mw == 0 and p.errors  # and the checks refuse it
    p.table.item(0, 1).setText("1")
    answers["text"] = "flash"
    p.save()
    assert protocols.list_protocols(folder) == ["flash"] and not p.modified and p.name == w.engine.cfg["fiber"]["protocol"] == "flash"
    p.blocks.setValue(p.blocks.value() + 3)
    blocks = p.blocks.value()
    answers["yes"] = False
    pick(p.choice, None)
    assert p.stimulates and p.blocks.value() == blocks and p.choice.currentData() == "flash"
    p.save()
    pick(p.choice, None)
    assert not p.stimulates and w.engine.cfg["fiber"]["protocol"] == ""
    pick(p.choice, "flash")
    assert p.stimulates and p.read().blocks == blocks and p.read().conditions[0].power_mw == 1
    p.delete()
    assert protocols.list_protocols(folder) == ["flash"]
    answers["yes"] = True
    p.delete()
    assert protocols.list_protocols(folder) == [] and not p.stimulates


def test_a_renamed_fiber_keeps_its_name_in_the_protocol_until_the_user_decides(window):  # noqa: F811
    w = window
    page(w, "Stim")
    p = w.protocol_page
    p.new()
    p._every_fiber()
    w.fibers_panel.table.name_typed.emit(0, "cortex")
    w.pump(0.2)
    assert {c.name for c in p.read().conditions if c.fiber == 1} == {"f0"} and p.warnings
    p._use_names()
    assert {c.name for c in p.read().conditions if c.fiber == 1} == {"cortex"} and not p.warnings


# ------------------------------------------------------------------ laser power
def test_the_power_is_what_is_shown_and_never_above_the_maximum(window):  # noqa: F811
    w = window
    p, e = w.laser_panel, w.engine
    told = []
    p.problem.connect(told.append)
    top = e.laser.max_mw
    p.box.setValue(1.25)
    assert e.cfg["fiber"]["power_mw"] == e.laser.power_mw == 1.25 and p.slider.value() == round(p.slider.maximum() * 1.25 / top)
    p.slider.setValue(p.slider.maximum() // 2)
    assert e.laser.power_mw == pytest.approx(top / 2, abs=0.01) and p.box.value() == e.laser.power_mw
    set_to = e.laser.power_mw
    e.cfg["fiber"]["presets_mw"][:2] = [0.5, top + 1]
    p.show_power()
    p.presets[1].click()
    assert e.laser.power_mw == set_to and told and "outside" in told[-1].lower()  # refused, not cut to the maximum
    p.presets[0].click()
    assert e.laser.power_mw == 0.5 and p.presets[0].isChecked() and not p.presets[1].isChecked()


def test_a_button_held_keeps_the_present_power(window):  # noqa: F811
    p, e = window.laser_panel, window.engine
    p.box.setValue(1.75)
    p.presets[2].pressed.emit()
    p._hold.stop()
    p._keep()  # after 1 s
    p.presets[2].clicked.emit()  # let go: no other power is set
    assert e.cfg["fiber"]["presets_mw"][2] == 1.75 == e.laser.power_mw
