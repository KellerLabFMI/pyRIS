"""Several kinds of recording in one setup: chosen in the start window, added to a setup that exists, and only one at a time on a shared optical path."""

import time

import pytest
import yaml
from test_rig_dialog import app, folder, pick  # noqa: F401 - fixtures

from pyris import rigs
from pyris.drivers import catalogue, devices
from pyris.engine import computer, config, lightpath, newrig, streams
from pyris.engine.config import load_config
from pyris.gui.profile_dialog import ProfileDialog
from pyris.gui.rig_dialog import RigDialog


def make(kinds: dict, main="widefield", name="rig9-mix") -> RigDialog:
    """kinds: the further ones -> optical path, or None where it is not asked."""
    d = RigDialog()
    d.engine_box.setCurrentIndex(d.engine_box.findData(main))
    d.name_edit.setText(name)
    d.title_edit.setText("Mixed")
    tick(d, kinds)
    return d


def tick(d, kinds: dict) -> None:
    for kind, path in kinds.items():
        box, choice = d.more[kind]
        box.setChecked(True)
        assert choice.isHidden() == (path is None), kind
        if path:
            choice.setCurrentIndex(choice.findData(path))


def through(d) -> list[tuple]:
    """Next until it is saved: the pages and kinds that were shown."""
    seen = []
    while d.result() == 0 and len(seen) < 40:
        seen.append((d.page, d.kind))
        assert d.next_btn.isEnabled(), d.msg.text()
        d.next_btn.click()
    return seen


def with_light(d) -> None:
    led = next(x for x in devices("led").values() if not newrig.asks_wavelength(x))
    newrig.add(d.cfgs["widefield"], led)


def test_how_kinds_go_together():
    page, shared, separate = ("page", "imaging"), ("beside", "shared"), ("beside", "separate")
    assert newrig.placing("widefield", ["twophoton", "ephys", "auxrec", "photometry"]) == {
        "twophoton": shared, "ephys": page, "auxrec": page, "photometry": separate}
    assert newrig.placing("auxrec", ["ephys", "widefield"]) == {"ephys": ("page", "aux"), "widefield": separate}
    assert newrig.placing("ephys", ["behaviour"]) == {"behaviour": separate}
    assert newrig.placing("widefield", ["auxrec"], recorder=True) == {"auxrec": separate}


def test_widefield_two_photon_and_patch_clamp_in_one_setup(folder, app):  # noqa: F811
    d = make({"twophoton": "separate", "ephys": None})
    assert set(d.machine.modules()) == {"imaging", "ephys"}
    d.more["ephys"][0].setChecked(False)
    assert d.machine.modules() == ["imaging"]
    d.more["ephys"][0].setChecked(True)
    d.next_btn.click()
    assert d.kind_tabs[0].count() == 3 and not d.kind_tabs[0].isHidden()
    with_light(d)
    pick(d, "device camera", "pco-panda-42")
    alone = computer.wanted(d.cfgs["widefield"])
    whole = d._together()
    assert whole.rate > alone.rate + computer.wanted(d.cfgs["twophoton"]).rate - 1
    order = through(d)
    assert order == [(1, "widefield"), (1, "twophoton"), (1, "ephys"), (2, "widefield"), (2, "twophoton"), (2, "ephys"), (3, "widefield")]
    known = rigs.rigs()
    rig = known["rig9-mix"]
    assert list(rig.programs) == ["widefield", "twophoton"] and known["rig9-mix ephys"].is_part
    assert streams.places(load_config(rig.path), "ephys") == {"rig9-mix ephys": "imaging"}
    assert streams.lock_reasons(load_config(rig.path), "imaging")["ePhys"] == ""
    assert streams.places({**load_config(rig.path), "ephys": {"rig9-mix": None}}, "ephys") == {}  # Settings, Computers: not used
    assert "all devices of this computer together" in (rig.path.parent / "TODO.md").read_text(encoding="utf-8")
    again = RigDialog(path=rig.path)
    assert list(again.cfgs) == ["widefield", "twophoton", "ephys"] and again.more["twophoton"][1].currentData() == "separate"
    again.back_btn.click()
    assert again.page == 0 and again.next_btn.isEnabled()
    tick(again, {"behaviour": None})
    again.more["twophoton"][1].setCurrentIndex(0)
    through(again)
    assert rigs.rigs()["rig9-mix twophoton"].about["beside"] == "shared" and "rig9-mix behaviour" in rigs.rigs()


def test_equipment_is_added_to_a_setup_written_by_hand(folder, app):  # noqa: F811
    file = folder / "rig9-old" / "rig.yaml"
    file.parent.mkdir()
    file.write_text(yaml.safe_dump({"rig": {"title": "Old", "engine": "widefield"}}) + "# a comment\n", encoding="utf-8")
    before = file.read_bytes()
    start = ProfileDialog(file, rigs=list(rigs.rigs().values()), simulate=True)
    start.choose("rig9-old")
    assert start.change_rig_btn.isEnabled() and start.change_rig_btn.text() == "Add equipment"
    d = RigDialog(path=file)
    assert d.page == 0 and not d.next_btn.isEnabled() and not d.title_edit.isEnabled()
    tick(d, {"twophoton": "shared", "ephys": None})
    assert [k for _, k in through(d)][1:3] == ["twophoton", "ephys"]
    assert file.read_bytes() == before and not (file.parent / "TODO.md").exists()
    assert list(rigs.rigs()["rig9-old"].beside) == ["twophoton"]
    assert streams.places(load_config(file), "ephys") == {"rig9-old ephys": "imaging"}
    more = RigDialog(path=file)  # and once more, later
    assert not more.more["ephys"][0].isEnabled() and more.more["ephys"][0].isChecked()


def test_the_same_line_in_two_kinds_is_refused(folder, app):  # noqa: F811
    cfgs = {}
    for name, engine in (("One", "auxrec"), ("Two", "ephys")):
        cfg = cfgs[name] = newrig.empty(engine)
        cfg["hardware"].update({k: next(iter(catalogue.for_engine(engine)[k])).id for k in catalogue.engine_kinds(engine) if catalogue.for_engine(engine)[k]})
        for p in catalogue.places(cfg):
            if p.wire.kind == "board":
                newrig.enter(cfg, p, "Dev1")
            elif p.wire.kind == "ai" or "trigger" in p.label.lower():
                try:
                    newrig.enter(cfg, p, "/Dev1/PFI0" if p.wire.full else "ai1" if p.wire.kind == "ai" else "PFI0")
                except ValueError:
                    pass
    assert "Dev1" in catalogue.same_boards(cfgs)[0]
    assert catalogue.clashes({"One": cfgs["One"], "Again": cfgs["One"]}), "the same settings twice have every line twice"
    assert not catalogue.clashes({"One": cfgs["One"]})


def test_numbers_and_folders_are_those_of_the_setup(folder, app, monkeypatch, tmp_path):  # noqa: F811
    through_ = make({"twophoton": "separate"})
    through(through_)
    file = folder / "rig9-mix" / "rig.yaml"
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    file.write_text(yaml.safe_dump({**data, "stack_id_folder": "N:/numbers", "current_stack_id_file": "N:/now.json", "save_folder": "E:/data"}), encoding="utf-8")
    part = file.parent / "twophoton" / "rig.yaml"
    cfg = load_config(part)
    assert (cfg["stack_id_folder"], cfg["save_folder"], cfg["current_stack_id_file"]) == ("N:/numbers", "E:/data", "N:/now-twophoton.json")
    said = yaml.safe_load(part.read_text(encoding="utf-8"))
    said["rig"]["beside"] = "shared"  # one at a time: whoever listens follows both
    part.write_text(yaml.safe_dump(said), encoding="utf-8")
    assert load_config(part)["current_stack_id_file"] == "N:/now.json"
    assert lightpath.guarded(part) and not lightpath.guarded(file)
    assert config.around_part(part) == file


def test_what_is_not_said_is_shared():
    assert [lightpath.path_of(w) for w in ("separate", "shared", None, True, "sepparate")] == ["separate"] + 4 * ["shared"]


@pytest.fixture
def window(folder, app, tmp_path):  # noqa: F811
    opened = []

    def open_(path: str, more=()):
        d = make({"twophoton": path, **{k: None for k in more}})
        d.next_btn.click()
        with_light(d)
        d.cfgs["widefield"]["save_folder"] = d.cfgs["widefield"]["records_folder"] = str(tmp_path / "data")
        for cfg in (d.cfgs["widefield"], d.cfgs["twophoton"]):
            cfg["min_free_disk_gb"] = 1
            cfg["acquisition"]["duration_s"] = 10
        d.cfgs["twophoton"]["records_folder"] = str(tmp_path / "data")
        through(d)
        from pyris.gui.units_window import window_of
        rig = rigs.rigs()["rig9-mix"]
        w = window_of(rig)(rig, True, "")
        opened.append(w)
        until(app, lambda: all(x.engine.state == "idle" for x in w.wins.values()), 60)
        return w, w.wins["widefield"], w.wins["twophoton"]
    yield open_
    for w in opened:
        w.timer.stop()
        for x in w.wins.values():
            for g in reversed(x.windows):
                g.timer.stop()
                g.engine.shutdown()
        w.deleteLater()


def until(app, true, seconds=20):  # noqa: F811
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "too late"
        app.processEvents()
        time.sleep(0.01)


def test_only_one_is_active_on_a_shared_path(window, app):  # noqa: F811
    w, wide, two = window("shared")
    assert [w.tiles[n].box.isChecked() for n in w.tiles] == [True, False]
    w.tiles["twophoton"].box.setChecked(True)
    assert not w.tiles["widefield"].box.isChecked()
    wide.engine.start_live()
    for start in (two.engine.start_live, two.engine.start_recording, lambda: two.engine.set_pmt(0, True), two.engine.psf.show):
        with pytest.raises(RuntimeError, match="Widefield uses the shared optical path"):
            start()
    two._record(asked=True)  # as after a trigger: the window does not ask the button
    assert two.engine.state == "idle" and "shared optical path" in two.problem_text()
    assert w._ready_for("rec_btn") == w._ready_for("live_btn") == []
    two.engine.set_pmt(0, False)  # switching off is never refused
    wide.engine.stop()
    until(app, lambda: wide.engine.state == "idle")
    two.engine.set_pmt(0, True)
    with pytest.raises(RuntimeError, match="PMTs are on"):  # at once, before the PMT has answered
        wide.engine.start_live()
    until(app, lambda: any(two.engine.light_state()["pmts"]))
    time.sleep(lightpath.ANSWER_S)
    for start in (wide.engine.start_live, wide.engine.start_recording, lambda: wide.engine.set_static(leds={0: True})):
        with pytest.raises(RuntimeError, match="PMTs are on"):
            start()
    wide.engine.set_static(leds={0: False})
    two.engine.set_pmt(0, False)
    until(app, lambda: not two.engine.light_in_use)
    wide.engine.set_static(leds={0: True})
    with pytest.raises(RuntimeError, match="switched on by hand"):
        two.engine.start_live()


def test_both_record_at_once_on_separate_paths_beside_the_patch_clamp(window, app):  # noqa: F811
    w, wide, two = window("separate", ("ephys", "behaviour", "auxrec", "vrcontrol"))
    assert wide.ephys.names == ["rig9-mix ephys"] and wide.auxrec.name and wide.behaviour.name and not two.ephys.names
    for x in (wide, two):
        x.engine.session["mouse_id"] = "M1"
    assert len(w._ready_for("rec_btn")) == 2
    w._press("rec_btn")
    until(app, lambda: wide.engine.state == two.engine.state == "recording")
    assert two.engine.still_needs() and wide.engine.other_needs()
    numbers = [x.engine.job["parts"][0] for x in (wide, two)]
    assert numbers[0]["stack"] != numbers[1]["names"]["stack"]
    until(app, lambda: two.frames_saved() > 5 and wide.frames_saved() > 5)
    assert w.ask_before_closing()
    for x in (wide, two):
        x.engine.stop()
    until(app, lambda: wide.engine.state == two.engine.state == "idle", 60)
    assert not two.engine.last_result.get("error")
