"""Several kinds of recording in one setup: chosen in the start window, added to a setup that exists, and only one at a time on a shared optical path."""

import threading
import time
from pathlib import Path

import pytest
import yaml
from test_rig_dialog import app, folder, pick  # noqa: F401 - fixtures

from pyris import rigs
from pyris.drivers import catalogue, devices
from pyris.engine import computer, config, lightpath, newrig, shared, streams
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
    assert streams.lock_reasons(load_config(rig.path), "imaging")["Ephys"] == ""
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


def test_each_imaging_has_its_own_number_in_the_shared_folder(folder, app):  # noqa: F811
    """Nobody entered a path: the files are in the folder that the Main shares with its Listeners."""
    through(make({"twophoton": "separate"}))
    file = folder / "rig9-mix" / "rig.yaml"
    part = file.parent / "twophoton" / "rig.yaml"
    own = shared.here() / "rig9-mix"
    assert Path(load_config(file)["current_stack_id_file"]) == own / "current_stackid.json"
    assert Path(load_config(part)["current_stack_id_file"]) == own / "current_stackid-twophoton.json"
    said = yaml.safe_load(part.read_text(encoding="utf-8"))
    said["rig"]["beside"] = "shared"
    part.write_text(yaml.safe_dump(said), encoding="utf-8")
    assert load_config(part)["current_stack_id_file"] == load_config(file)["current_stack_id_file"]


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
        x.engine.session["subject_id"] = "M1"
    until(app, lambda: len(w._ready_for("rec_btn")) == 2)  # the buttons follow a moment later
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


def record(app, win, until_known=()):  # noqa: F811
    """One recording of this imaging: its stack ID, and what the pages called theirs meanwhile."""
    win.engine.session["subject_id"] = "M1"
    win._record(asked=True)
    until(app, lambda: win.engine.state == "recording")
    first = win.engine.job["parts"][0]
    stack = first["stack"] if "stack" in first else first["names"]["stack"]
    until(app, lambda: all(g.engine.current_stack_id() == stack for g in until_known))
    return stack


def end(app, *wins):  # noqa: F811
    for x in wins:
        x.engine.stop()
    until(app, lambda: all(x.engine.state == "idle" for x in wins), 60)


def over(app, *guests):  # noqa: F811
    """The pages have seen that the start signal fell. It is looked at in blocks, and a person is not so fast."""
    until(app, lambda: all(g.engine.current_stack_id() is None for g in guests))


def boards(w, app):  # noqa: F811
    """The pages patch clamp and auxiliary recorder, listening."""
    patch, aux = w._followers()["rig9-mix ephys"], w._followers()["rig9-mix auxrec"]
    for g in (patch, aux):
        until(app, lambda g=g: g.engine.listening or not getattr(g.engine, "starting", False) and g.engine.device is not None if g is aux
              else not g.engine.starting and not g.engine.device_error)
        g.engine.listen()
    until(app, lambda: patch.engine.listening and aux.engine.listening)
    until(app, lambda: patch.engine.follower.known and aux.engine.follower.known)
    return patch, aux


def test_the_pages_record_along_with_either_imaging_or_the_chosen_one(window, app):  # noqa: F811
    w, wide, two = window("shared", ("ephys", "auxrec"))
    patch, aux = boards(w, app)
    assert len(w.follow_boxes) == 2 and {b.currentData() for b in w.follow_boxes} == {"either"}
    for x in (two, wide, two):
        record(app, x, (patch, aux))
        w._tick()
        assert patch.engine.host.engine is x.engine and not any(b.isEnabled() for b in w.follow_boxes)
        end(app, x)
        over(app, patch, aux)
    box = next(b for b in w.follow_boxes if b.guest is patch)
    box.setCurrentIndex(box.findData("twophoton"))
    box.activated.emit(box.currentIndex())
    assert wide.cfg["follows"] == {"rig9-mix ephys": "twophoton"}
    until(app, lambda: len(patch.engine.recordings) == 3)  # its file is finished a little after the recording
    record(app, wide, (aux,))
    assert patch.engine.current_stack_id() is None and not patch.engine.host.running()
    end(app, wide)
    over(app, aux)
    assert len(patch.engine.recordings) == 3
    record(app, two, (patch, aux))
    end(app, two)


def test_a_page_stays_with_the_imaging_that_began_first(window, app):  # noqa: F811
    w, wide, two = window("separate", ("ephys", "auxrec"))
    patch, aux = boards(w, app)
    first = record(app, two, (patch, aux))
    second = record(app, wide)
    assert first != second and patch.engine.current_stack_id() == aux.engine.current_stack_id() == first
    end(app, two)
    over(app, patch, aux)
    assert wide.engine.state == "recording"  # not joined in the middle
    end(app, wide)
    record(app, wide, (patch, aux))
    end(app, wide)


def test_a_board_that_is_main_starts_with_the_imaging_that_it_follows(window, app):  # noqa: F811
    w, wide, two = window("shared", ("ephys", "auxrec"))
    patch, _ = boards(w, app)
    wide.cfg["started_by"] = "rig9-mix ephys"
    began, first = [], patch.engine.start_first
    patch.engine.start_first = lambda: (first(), began.append(patch.engine.host.engine))
    record(app, two, (patch,))
    end(app, two)
    over(app, patch)
    w.follow("rig9-mix ephys", "twophoton")
    record(app, wide)
    end(app, wide)
    assert began == [two.engine]


def test_a_number_that_was_not_written_is_not_taken_from_the_recording_before(window, app):  # noqa: F811
    w, wide, two = window("shared", ("ephys", "auxrec"))
    patch, _ = boards(w, app)
    w.follow("rig9-mix ephys", "widefield")
    record(app, two)
    end(app, two)
    w.follow("rig9-mix ephys", "either")
    two.engine._tell_auxiliary = lambda *a, **k: False
    record(app, two)
    assert patch.engine.host.engine is two.engine and patch.engine.host.leader() is None
    end(app, two)


def test_the_same_kind_twice(folder, app, tmp_path):  # noqa: F811
    d = make({"ephys": None})
    second, third = d.add_again("widefield"), d.add_again("ephys")
    assert (second, third) == ("widefield-2", "ephys-2") and d.more[second][0].isChecked()
    d.names[second].setText("Widefield")
    assert not d.next_btn.isEnabled() and "Two are called Widefield" in d.msg.text()
    d.names[second].setText("Left microscope")
    choice = d.more[second][1]
    assert not choice.isHidden() and d.more[third][1].isHidden()
    choice.setCurrentIndex(choice.findData("separate"))
    d.next_btn.click()
    assert [d.kind_tabs[0].tabText(i) for i in range(4)] == [d._called(k) for k in d.cfgs]
    assert set(d.cfgs) == {"widefield", "ephys", second, third}
    with_light(d)
    led = next(x for x in devices("led").values() if not newrig.asks_wavelength(x))
    newrig.add(d.cfgs[second], led)
    for cfg in d.cfgs.values():
        if "records_folder" in cfg:
            cfg["records_folder"] = str(tmp_path / "data")
        if "save_folder" in cfg:
            cfg["save_folder"] = str(tmp_path / "data")
    for k in ("widefield", second):
        d.cfgs[k]["min_free_disk_gb"], d.cfgs[k]["acquisition"]["duration_s"] = 1, 10
    through(d)
    rig = rigs.rigs()["rig9-mix"]
    assert list(rig.programs) == ["widefield", "widefield-2"]
    assert set(streams.places(load_config(rig.path), "ephys")) == {"rig9-mix ephys", "rig9-mix ephys-2"}
    assert "widefield-2" in load_config(rig.programs[second])["current_stack_id_file"]
    again = RigDialog(path=rig.path)
    assert set(again.cfgs) == {"widefield", "ephys", second, third} and again._called(second) == "Left microscope"
    assert again.add_again("widefield") == "widefield-3"
    start = ProfileDialog(rig.path, rigs=[rig], simulate=True)
    assert start.info.text().startswith("Widefield, Left microscope open in one window")
    from pyris.gui.units_window import window_of
    w = window_of(rig)(rig, True, "")
    try:
        assert [w.tabs.tabText(i) for i in range(3)] == ["Overview", "Widefield", "Left microscope"]
        until(app, lambda: all(x.engine.state == "idle" for x in w.wins.values()), 60)
        one, two = w.wins.values()
        assert len(one.ephys.guests) == 2 and len(w.follow_boxes) == 2
        numbers = {record(app, one), record(app, two)}
        assert len(numbers) == 2 and one.engine.state == two.engine.state == "recording"
        end(app, one, two)
    finally:
        w.timer.stop()
        for x in w.wins.values():
            for g in reversed(x.windows):
                g.timer.stop()
                g.engine.shutdown()
        w.deleteLater()


def test_cameras_of_the_same_kind_need_their_serial_numbers(folder, app, monkeypatch):  # noqa: F811
    d = make({})
    second = d.add_again("widefield")
    d.next_btn.click()
    with_light(d)
    pick(d, "device camera", "pco-panda-42")
    d.cfgs[second]["hardware"]["camera"] = d.cfgs["widefield"]["hardware"]["camera"]
    through(d)
    rig = rigs.rigs()["rig9-mix"]
    assert any("cannot tell them apart" in p for p in rigs.beside_problems(rig))
    from pyris.gui import units_window
    said = []
    monkeypatch.setattr(units_window.QtWidgets.QMessageBox, "critical", lambda _parent, _title, words: said.append(words))
    assert units_window.start(app, rig, False, lambda words: None) == 1  # with real devices nothing is opened
    assert "cannot tell them apart" in said[0]


def test_what_only_listens_beside_reads_the_file_of_the_setup():
    assert newrig.placing("widefield", ["behaviour", "behaviour-2", "auxrec", "auxrec-2", "twophoton-2"]) == {
        "behaviour": ("page", "imaging"), "behaviour-2": ("page", "imaging"), "auxrec": ("page", "imaging"), "auxrec-2": ("beside", "separate"),
        "twophoton-2": ("beside", "shared")}
    assert [config.kind_of(n) for n in ("widefield-2", "fiber", "A", "widefield-x", "widefield-")] == ["widefield", "fiber", "", "", ""]


@pytest.fixture
def electrophysiology(folder, app, tmp_path):  # noqa: F811
    """Boards without imaging, open in one window. kinds: the further ones; systems: what the electrodes are recorded with."""
    opened = []

    def open_(main: str, more, systems: dict):
        d = make({k: None for k in more if not k[-1].isdigit()}, main=main)
        for k in more:
            if k[-1].isdigit():
                assert d.add_again(k[:-2]) == k
        d.next_btn.click()
        for k, system in systems.items():
            newrig.choose(d.cfgs[k], "electrodes", system)
        for cfg in d.cfgs.values():
            cfg["save_folder"], cfg["min_free_disk_gb"] = str(tmp_path / "data"), 1
            if "records_folder" in cfg:
                cfg["records_folder"] = str(tmp_path / "data")
        through(d)
        from pyris.gui.units_window import window_of
        rig = rigs.rigs()["rig9-mix"]
        w = window_of(rig)(rig, True, "")
        opened.append(w)
        until(app, lambda: all(not x.engine.starting for x in w.wins.values()), 60)
        for x in w.wins.values():
            x.engine.listen()
        until(app, lambda: all(x.engine.state == "live" for x in w.wins.values()), 60)
        return w
    yield open_
    for w in opened:
        w.timer.stop()
        for x in w.wins.values():
            x.timer.stop()
            x.engine.shutdown()
        w.deleteLater()


@pytest.mark.parametrize("main, more, systems, endings", [
    ("electrodes", ["ephys"], {"electrodes": "openephys-board"}, {"EEG", "patch"}),
    ("ephys", ["electrodes"], {"electrodes": "xdaq-core2"}, {"patch", "LFP"}),
    ("electrodes", ["electrodes-2"], {"electrodes": "openephys-board", "electrodes-2": "xdaq-core2"}, {"EEG", "LFP"}),
    ("electrodes", ["electrodes-2"], {"electrodes": "xdaq-core2", "electrodes-2": "xdaq-core2"}, {"LFP", "LFP2"}),
])
def test_boards_without_imaging_record_the_same_stack_id(electrophysiology, app, tmp_path, main, more, systems, endings):  # noqa: F811
    w = electrophysiology(main, more, systems)
    first, other = w.wins[main], w.wins[more[0]]
    assert first.cfg["started_by"] == "here" and other.cfg["started_by"] == "trigger"
    assert {x.cfg["file_ending"] for x in w.wins.values()} == endings
    assert "Imaging" not in first.who.currentText() + other.who.currentText()
    until(app, lambda: w._ready_for("rec_btn") == [first])
    names = []
    for _ in range(2):  # the second must not get the number of the first
        first.engine.record()
        until(app, lambda: all(x.engine.state == "recording" and x.engine.current_stack_id() for x in w.wins.values()))
        numbers = {x.engine.current_stack_id() for x in w.wins.values()}
        assert len(numbers) == 1
        time.sleep(0.5)
        first.engine.end_recording()
        until(app, lambda: all(x.engine.state == "live" for x in w.wins.values()), 60)
        names.append(numbers.pop())
    assert names[0] != names[1]
    files = [p.name for p in (tmp_path / "data").rglob("*.dat")]
    for n in names:
        assert {f.rsplit("_", 1)[1][:-4] for f in files if str(n) in f} == endings, files


def test_a_listener_knows_the_last_stack_id_when_it_listens(electrophysiology, app, monkeypatch):  # noqa: F811
    from pyris.engine.ephys.engine import EphysEngine
    monkeypatch.setattr(EphysEngine, "_look_before", lambda self, halt: None)  # the thread that looks for it is late
    w = electrophysiology("electrodes", ["ephys"], {})
    first, other = w.wins["electrodes"], w.wins["ephys"]
    until(app, lambda: w._ready_for("rec_btn") == [first] and other.engine.state == "live")
    first.engine.record()
    until(app, lambda: other.engine.current_stack_id())
    assert other.engine.current_stack_id() == first.engine.current_stack_id()


def test_a_listener_sees_the_start_although_its_first_samples_come_late(electrophysiology, app, monkeypatch):  # noqa: F811
    from pyris.engine.ephys import core, engine
    listen, go = core.Core.listen, threading.Event()

    def busy(self, *args):  # its program has told that it listens, and then the computer has something else to do
        about, tell = listen(self, *args), self.tell

        def told(kind, content=None):
            tell(kind, content)
            if kind == "done":
                self.tell = tell
                go.wait(30)
        if not self.here:
            self.tell = told
        return about
    monkeypatch.setattr(core.Core, "listen", busy)
    monkeypatch.setattr(engine.EphysEngine, "PROCESS", False)
    w = electrophysiology("ephys", ["electrodes"], {"electrodes": "xdaq-core2"})
    first, other = w.wins["ephys"], w.wins["electrodes"]
    first.engine.record()
    until(app, lambda: first.engine.runs)
    time.sleep(0.1)  # within this time the listener is told
    go.set()
    until(app, lambda: other.engine.current_stack_id())
    assert other.engine.current_stack_id() == first.engine.current_stack_id()


def test_boards_that_wait_for_another_computer_share_its_stack_id(electrophysiology, app):  # noqa: F811
    w = electrophysiology("ephys", ["electrodes"], {"electrodes": "xdaq-core2"})
    first, other = w.wins["ephys"], w.wins["electrodes"]
    first.who.setCurrentIndex(first.who.findData("trigger"))
    first.who.activated.emit(first.who.currentIndex())
    assert first.cfg["started_by"] == "trigger" and "another computer" in first.who.currentText()
    until(app, lambda: first.engine.state == "live")
    until(app, lambda: first.engine.state == other.engine.state == "recording" and first.engine.current_stack_id(), 60)
    until(app, lambda: other.engine.current_stack_id() == first.engine.current_stack_id())


def test_a_recorder_and_a_camera_go_along_with_the_eeg_of_a_person(folder, app, tmp_path):  # noqa: F811
    from pyris.gui.units_window import window_of
    d = make({"auxrec": None, "behaviour": None}, main="electrodes")
    d.next_btn.click()
    newrig.choose(d.cfgs["electrodes"], "electrodes", "openbci-cyton")
    d.cfgs["electrodes"]["hardware"].update(person_screen="screen-for-a-person", person_sound="sound-card")
    for cfg in d.cfgs.values():
        cfg["save_folder"], cfg["min_free_disk_gb"] = str(tmp_path / "data"), 1
    d.cfgs["electrodes"]["records_folder"] = str(tmp_path / "data")
    through(d)
    files = {load_config(p)["current_stack_id_file"] for p in tmp_path.rglob("rig.yaml")}
    assert len(files) == 1 and Path(files.pop()).name == "current_stackid.json"  # with real devices they read there what the EEG writes
    rig = rigs.rigs()["rig9-mix"]
    w = window_of(rig)(rig, True, "")
    try:
        eeg = w.wins["electrodes"].engine
        until(app, lambda: not eeg.person.starting and all(not x.engine.starting for x in w.wins.values()), 60)
        until(app, lambda: all(x.engine.state == "live" for x in w.wins.values()), 60)
        eeg.apply({"person_stimuli": {**eeg.cfg["person_stimuli"], "trials": 4, "trial_s": [0.5, 0.5], "first_after_s": 1.0}})
        eeg.record()
        until(app, lambda: all(x.engine.state == "recording" for x in w.wins.values()))
        until(app, lambda: eeg.recordings and all(x.engine.state == "live" for x in w.wins.values()), 60)
        assert len(eeg.person.shown) == 4
        names = lambda: {p.name for p in (tmp_path / "data").rglob("S1-T1*")}  # noqa: E731
        until(app, lambda: {"S1-T1_EEG.dat", "S1-T1.lvd", "S1-T1_eye.avi"} <= names())
    finally:
        w.timer.stop()
        for x in w.wins.values():
            x.timer.stop()
            x.engine.shutdown()
        w.deleteLater()
