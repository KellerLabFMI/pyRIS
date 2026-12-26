"""The page Training of the auxiliary recorder, with simulated devices."""

import copy

import pytest
from test_auxrec_window import window  # noqa: F401

from pyris.engine.licks.settings import KIND

pytestmark = pytest.mark.parametrize("window", [1e5], indirect=True, ids=["no recording"])


@pytest.fixture
def page(window):  # noqa: F811
    window.until(lambda: window.engine.state == "live")
    cfg = window.engine.cfg
    window.engine.use_channels([*cfg["channels"][:1], {"name": "Lick", "input": "ai1"}, {"name": "Code", "input": "ai2"}], cfg["trigger"])
    window._channels_changed(None)
    window.until(lambda: window.engine.state == "live")
    window.show_page("Training")
    p = window.training
    p.w = window
    return p


def choose(box, value):
    box.setCurrentIndex(box.findData(value))
    box.activated.emit(box.currentIndex())


def ready(page):
    s = page.training.settings
    s["licks"]["a"].update(channel="Lick", threshold_v=2.0)
    s["outputs"]["water_a"]["ms"] = 20.0
    s.update(starts="time", pause_s=[0.2, 0.2], window_s=0.5, kinds=[{**KIND, "name": "go", "a": "water_a"}, {**KIND, "name": "no go", "none": "water_a", "share": 0.0}])
    page.engine.cfg["valves"]["water_a"]["line"] = "Dev1/ctr0"
    page.refresh()


def test_it_says_what_is_missing_until_all_is_entered(page):
    until = page.w.until
    until(lambda: page._told)
    assert not page.start_btn.isEnabled() and "Spout A: choose the input of its lick detector." in page._told
    choose(page.channels[1], "Lick")
    page.spouts["a"][1].findChildren(type(page.times).__mro__[1])[0].setValue(2.0)
    choose(page.fields["starts"][1], "none")
    choose(next(w for w, path, _ in page._boxes if path == ("outside", "a")), "water_a")
    assert page._told == ["Water A: its line is not entered."]
    page.lines["water_a"].setText("Dev1/ao0")
    page.lines["water_a"].editingFinished.emit()
    assert "is not a line such as" in page.status.text()
    page.lines["water_a"].setText("Dev1/ctr0")
    page.lines["water_a"].editingFinished.emit()
    assert page._told == ["Water A: enter how long it is open."]
    next(w for w, path, _ in page._boxes if path == ("outputs", "water_a", "ms")).setValue(20.0)
    until(page.start_btn.isEnabled)
    assert page._told == [] and page.kinds_panel.isHidden()


def test_start_counts_stop(page):
    ready(page)
    until = page.w.until
    until(page.start_btn.isEnabled)
    page.start_btn.click()
    until(lambda: page.status.text() == "Training runs" and page.table.rowCount() == 2)
    assert not any(p.isEnabled() for p in page.locked) and page.stop_btn.isEnabled()
    until(lambda: page.training.running)
    until(lambda: page.training.run.water > 0 and page.table.item(0, 1).text() == str(page.training.run.trials))
    page.give_btn.click()  # counted as well
    page.stop_btn.click()
    until(lambda: "Over: stopped" in page.totals.text())
    last = page.training.last
    assert page.table.item(0, 2).text() == str(last.kinds["go"].get("lick A", 0)) and f"Water A: {last.water}" in page.totals.text()
    assert all(p.isEnabled() for p in page.locked) and page.w.problem_text() == ""


def test_kinds_are_added_changed_and_deleted(page):
    ready(page)
    page.add_btn.click()
    assert page.at == 2 and page.kinds.rowCount() == 3 and page.name.text() == "Kind 3"
    page.name.setText("other")
    page.name.editingFinished.emit()
    assert [k["name"] for k in page.training.settings["kinds"]] == ["go", "no go", "other"]
    page.kinds.selectRow(1)
    assert page.name.text() == "no go"
    page.delete_btn.click()
    page.delete_btn.click()
    assert [k["name"] for k in page.training.settings["kinds"]] == ["other"] and not page.delete_btn.isEnabled()


def test_a_probability_is_kept_as_a_part_of_one(page):
    ready(page)
    next(w for w, path, _ in page._boxes if path == ("kind", "a_chance")).setValue(25.0)
    assert page.training.settings["kinds"][0]["a_chance"] == 0.25
    assert page.kinds.item(0, 2).text() == "Water A, 25 %"


def test_a_channel_that_is_gone_is_shown_as_missing(page):
    ready(page)
    page.engine.cfg["channels"] = copy.deepcopy(page.engine.cfg["channels"][:1])
    page.refresh()
    assert page.channels[1].currentText() == "Lick (missing)" and "Spout A: choose the input of its lick detector." in page._told


def test_flush_and_close(page):
    ready(page)
    page.flush_btn.click()
    until, valves = page.w.until, page.training.valves
    until(lambda: valves.high("Dev1/ctr0") and page.close_btn.isEnabled())
    assert not page.start_btn.isEnabled()
    page.close_btn.click()
    assert not valves.high("Dev1/ctr0")
    until(lambda: page.start_btn.isEnabled())
