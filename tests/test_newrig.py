"""New setups made in the start window (engine/newrig.py), without the window."""

import copy
import time

import pytest
import yaml

from pyris import drivers, rigs
from pyris.drivers import catalogue
from pyris.engine import config, newrig, profiles
from pyris.engine.config import load_config, read_rig
from pyris.engine.engine import Engine
from pyris.engine.waveforms import OutputLines
from test_catalogue import digitizer_for

ENGINES = [e for e, made in rigs.ENGINES.items() if made is not None]


@pytest.fixture
def folder(tmp_path, monkeypatch, private_settings):
    """The folder rigs/ of a pyRIS of its own."""
    (tmp_path / "rigs").mkdir()
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    monkeypatch.setattr(newrig, "host", lambda: "KELLER-TEST")
    return tmp_path / "rigs"


def first_of_each(engine):
    cfg = newrig.empty(engine)
    for kind, known in catalogue.for_engine(engine).items():
        if kind in cfg["hardware"]:
            newrig.choose(cfg, kind, digitizer_for(cfg["hardware"]["scanner"]) if kind == "digitizer" else known[0].id)
    if "leds" in cfg:
        newrig.add(cfg, drivers.devices()["led-470"])
    return cfg


def fill(cfg):
    """Something of the right form for everything that is needed."""
    k = 0
    while todo := [p for p in catalogue.places(cfg) if p.needed and p.value(cfg) is None]:
        p, k = todo[0], k + 1
        w = p.wire
        text = {"number": "1", "text": "PXI1Slot4", "file": "C:/x.lvbitx", "serial": f"{k}", "com": f"COM{k}"}.get(w.kind) or \
            (w.options[-1][0] if w.kind == "choice" else w.example[:-1] + str(k))
        newrig.enter(cfg, p, text)


def simulated(path, tmp_path):
    cfg = load_config(path)
    cfg.update(_simulate=True, save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"))
    return cfg


def record(cfg):
    cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
    cfg["simulation"]["prerendered"] = True
    e = Engine(cfg)
    try:
        e.wait_ready()
        e.start_recording(duration_s=0.5)
        t = time.time()
        while e.state != "idle" and time.time() - t < 30:
            e.poll()
            time.sleep(0.02)
        assert e.recordings[-1]["status"] == "Saved", e.messages
        return e.recordings[-1]
    finally:
        e.shutdown()


@pytest.mark.parametrize("engine", ENGINES)
def test_setup_is_saved_read_again_and_stays_off_the_hardware(engine, folder):
    cfg = first_of_each(engine)
    cfg["rig"]["title"] = "Test"
    path = folder / "rig9-test" / "rig.yaml"
    newrig.write(path, cfg)
    rig = rigs.rigs()["rig9-test"]
    assert rig.made and not rig.ready and rig.engine == engine
    again = load_config(path)
    assert [(p.path, p.value(again)) for p in catalogue.places(again)] == [(p.path, p.value(cfg)) for p in catalogue.places(cfg)]
    assert {k: again["hardware"][k] for k in cfg["hardware"]} == cfg["hardware"]
    todo = (path.parent / "TODO.md").read_text(encoding="utf-8")
    assert all(f"- [ ] {text}" in todo for text in newrig.not_ready(cfg)) and newrig.not_ready(cfg)

    # somebody writes `ready` by hand, but the lines are not there
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("ready: false", "ready: true"), encoding="utf-8")
    assert "ready: true" in path.read_text(encoding="utf-8") and not rigs.rigs()["rig9-test"].ready

    fill(cfg)
    assert newrig.not_ready(cfg) == []
    cfg["rig"]["ready"] = True
    newrig.write(path, cfg)
    assert rigs.rigs()["rig9-test"].ready
    assert "- nothing" in (path.parent / "TODO.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("cameras, lights, by, mode", [
    (1, 1, "board", "single"), (1, 1, "camera", "single"), (1, 2, "board", "multiplexed"), (1, 2, "camera", "multiplexed"),
    (2, 2, "board", "separate"), (2, 1, "board", "separate"),
    (3, 3, "board", "separate"), (4, 1, "board", "separate"), (1, 3, "board", "multiplexed")])
def test_widefield_records_simulated_although_no_line_is_entered(cameras, lights, by, mode, folder, tmp_path):
    cfg = newrig.empty("widefield")
    newrig.choose(cfg, "camera", "pco-panda-42")
    newrig.choose(cfg, "board", "ni-board")
    for d in ("led-470", "led-565-dc22", "led-405")[:lights]:
        newrig.add(cfg, drivers.devices()[d])
    newrig.set_cameras(cfg, cameras)
    cfg["board"]["frames_started_by"] = by
    newrig.arrange(cfg)
    assert cfg["acquisition"]["channel_mode"] == mode and len({c["suffix"] for c in cfg["cameras"]}) == len(cfg["cameras"]) == max(2, cameras)
    path = folder / "a" / "rig.yaml"
    newrig.write(path, cfg)
    cfg = simulated(path, tmp_path)
    before = copy.deepcopy(cfg["leds"]), copy.deepcopy(cfg["board"])
    record(cfg)
    assert (cfg["leds"], cfg["board"]) == before  # the lines that stand in are nowhere in the settings
    cfg["_simulate"] = False
    lines = OutputLines.from_config(cfg)
    assert not [b for b in (*lines.camera_trigger, *lines.led, lines.laser, lines.active, lines.recording, lines.marker) if b is not None]


def test_other_engines_open_simulated_without_lines(folder, tmp_path):
    for engine in ENGINES:
        if engine == "widefield":
            continue
        cfg = first_of_each(engine)
        newrig.write(folder / engine / "rig.yaml", cfg)
        e = rigs.load_class(engine)(simulated(folder / engine / "rig.yaml", tmp_path))
        try:
            e.wait_ready()
        finally:
            e.shutdown()


@pytest.mark.parametrize("scanner, digitizer, stage, detector", [
    ("mini2p-mems-l", "ni-analog-pmts", "focus-lens", "pmt-h7422"), ("mini2p-mems-f", "ni-analog-pmts", "focus-lens", "pmt-h7422"),
    ("mini2p-mems-f", "ni-pxie-6386-pmts", "focus-lens", "pmt-h7422"), ("ucla-mems", "ni-analog-pmts", "varioptic-lens", "sipm-c11204"),
    ("ni-mems", "ni-analog-pmts", "focus-lens", "pmt-h7422")])
def test_a_miniscope_opens_simulated_before_the_values_of_its_mirror_are_entered(scanner, digitizer, stage, detector, folder, tmp_path):
    cfg = newrig.empty("twophoton")
    for kind, device in (("scanner", scanner), ("digitizer", digitizer), ("stage", stage), ("detector", detector)):
        newrig.choose(cfg, kind, device)
    fast = digitizer == "ni-pxie-6386-pmts"
    assert any("Samples of each input" in p.label for p in catalogue.places(cfg)) != fast
    newrig.write(folder / "a" / "rig.yaml", cfg)
    e = rigs.load_class("twophoton")(simulated(folder / "a" / "rig.yaml", tmp_path))
    try:
        e.wait_ready()
        assert e.state == "idle" and (e.cfg["scan"]["pixels"] == 256) == fast and e.distortion.there
        e.start_live()
        end = time.time() + 30
        while e.latest_frame(0) is None:
            assert time.time() < end, e.messages
            e.poll()
            time.sleep(0.02)
    finally:
        e.shutdown()
    newrig.choose(cfg, "scanner", "ni-galvos")
    assert cfg["scan"]["pixels"] == 750


def test_line_that_a_later_version_adds_is_empty_too(folder, monkeypatch):
    path = folder / "a" / "rig.yaml"
    newrig.write(path, first_of_each("widefield"))
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    del data["board"]["recording_trigger_line"]  # as if the file were from before this line
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert config.DEFAULTS["board"]["recording_trigger_line"] and read_rig(path)["board"]["recording_trigger_line"] == ""


def test_profiles_and_settings_follow_the_setup_but_keep_what_the_user_changed(folder):
    path = folder / "a" / "rig.yaml"
    cfg = first_of_each("widefield")
    newrig.write(path, cfg)
    profiles.save("Same", load_config(path), None)
    own = load_config(path)
    own["board"]["recording_trigger_line"] = "port0/line9"
    own["acquisition"]["exposure_ms"] = 3.0
    profiles.save("Own", own, None)
    path.with_name("settings.yaml").write_text(yaml.safe_dump({"board": load_config(path)["board"]}), encoding="utf-8")
    by_path = {".".join(map(str, p.path)): p for p in catalogue.places(cfg)}
    for where, text in (("leds.0.do_line", "port0/line1"), ("board.recording_trigger_line", "port0/line2"), ("board.device", "Dev3")):
        newrig.enter(cfg, by_path[where], text)
    newrig.write(path, cfg)
    for name, trigger in (("Same", "port0/line2"), ("Own", "port0/line9"), ("", "port0/line2")):
        now = profiles.load(name, path) if name else load_config(path)
        assert now["leds"][0]["do_line"] == "port0/line1" and now["board"]["device"] == "Dev3"
        assert now["board"]["recording_trigger_line"] == trigger
    assert profiles.load("Own", path)["acquisition"]["exposure_ms"] == 3.0
    newrig.add(cfg, drivers.devices()["led-405"])
    newrig.write(path, cfg)
    assert len(profiles.load("Own", path)["leds"]) == 2


def test_todo_keeps_what_was_written_by_hand(folder):
    path = folder / "a" / "rig.yaml"
    cfg = first_of_each("widefield")
    newrig.write(path, cfg)
    todo = path.with_name("TODO.md")
    todo.write_text(todo.read_text(encoding="utf-8") + "- [x] my own line\n", encoding="utf-8")
    fill(cfg)
    newrig.write(path, cfg)
    text = todo.read_text(encoding="utf-8")
    assert "my own line" in text and text.count(newrig.BEGIN) == 1 and "Name in NI MAX" not in text


def test_names(folder):
    (folder / "rig1").mkdir()
    for bad in ("", "Rig 5", "rig_5", "-a", "con", "rig1", "x" * 41, "rig-keller-test", "../a"):
        assert newrig.check_name(bad, folder), bad
    assert not newrig.check_name("rig5-wf-1c", folder)


def test_computer_name_goes_only_into_the_private_settings(folder, private_settings):
    path = folder / "a" / "rig.yaml"
    cfg = first_of_each("widefield")
    cfg["rig"]["computers"] = ["KELLER-TEST"]
    newrig.write(path, cfg)
    file = newrig.write_private(path, this_computer=True)
    assert file.is_relative_to(private_settings)
    assert [r.id for r in rigs.for_computer(rigs.rigs(), "keller-test")] == ["a"]
    for p in folder.rglob("*"):
        assert not p.is_file() or "keller-test" not in p.read_text(encoding="utf-8").lower()
    file.write_text(file.read_text(encoding="utf-8") + "stack_id_folder: x\n", encoding="utf-8")
    newrig.write_private(path, this_computer=True)
    assert "stack_id_folder: x" in file.read_text(encoding="utf-8")


def test_without_the_private_settings_nothing_is_written_there(folder, private_settings, monkeypatch):
    monkeypatch.setenv("LAB_CONFIG", str(private_settings / "none"))
    file, problem = newrig.private_place(folder / "a" / "rig.yaml")
    assert "simulated devices only" in problem and newrig.write_private(folder / "a" / "rig.yaml", True) is None and not file.exists()


def test_names_of_their_own_for_the_same_light_and_a_limit():
    cfg = newrig.empty("widefield")
    led = drivers.devices()["led-470"]
    newrig.add(cfg, led)
    newrig.add(cfg, led)
    assert len({e["name"] for e in cfg["leds"]}) == len({e["suffix"] for e in cfg["leds"]}) == 2
    with pytest.raises(ValueError, match="8 light sources"):
        for _ in range(7):
            newrig.add(cfg, led)
    assert led.entry["leds"]["name"] == "LED 470"  # the definition itself does not change
