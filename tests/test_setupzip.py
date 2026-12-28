"""Setups for another laboratory (engine/setupzip.py): nothing private leaves, and nothing that comes in can do harm."""

import copy
import shutil
import zipfile

import pytest
import yaml

from pyris import drivers, rigs
from pyris.drivers import catalogue
from pyris.engine import config, newrig, setupzip, users
from pyris.engine.config import defaults, load_config, read_yaml
from test_catalogue import digitizer_for

ENGINES = [e for e, made in rigs.ENGINES.items() if made is not None]
PC, SERVER, SERIAL, PERSON = "LAB-PC-77", "labserver9", "SN4711X", "marie.curie"
WORDS = (PC, SERVER, SERIAL, PERSON)
ADDRESSES = (rf"\\{SERVER}\share\ids", f"//{SERVER}/share", "D:\\data", "E:/data", "/" + "home/me/x", "~/x", "10.20.30.40", "tcp 192.168.1.5:80", "me@lab.org", "00:1b:44:11:3a:b7",
             "USB0::0x1313::0x8078::P001::INSTR", "camera.lab.local", "COM12", "fe80::1", "2001:db8:0:0:1:0:0:1", "nas.lab.org")


@pytest.fixture(autouse=True)
def the_defaults_stay():
    """The program has them once: a change by the code or by a test would count for every setup opened later."""
    before = {engine: copy.deepcopy(defaults(engine)) for engine in ENGINES}
    yield
    assert all(defaults(engine) == cfg for engine, cfg in before.items())


@pytest.fixture
def folder(tmp_path, monkeypatch, private_settings):
    """The folder rigs/ of a pyRIS of its own."""
    (tmp_path / "rigs").mkdir()
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(rigs, "RIG_FOLDER", tmp_path / "rigs")
    monkeypatch.setattr(newrig, "host", lambda: PC)
    return tmp_path / "rigs"


@pytest.fixture
def ours(folder):
    """With all setups of this repository."""
    shutil.copytree(config.Path(__file__).parents[1] / config.OWN_SETUPS, folder.parent / config.OWN_SETUPS)
    return folder


def a_setup(folder, name="rig9-wf", **more):
    cfg = newrig.empty("widefield")
    newrig.choose(cfg, "camera", "pco-panda-42")
    newrig.choose(cfg, "board", "ni-board")
    newrig.add(cfg, drivers.devices()["led-470"])
    cfg["rig"].update(title="Widefield, test", ready=True, computers=[], made_in_pyris=True)
    cfg["board"]["device"] = "Dev3"
    cfg["leds"][0]["do_line"] = "port0/line3"
    cfg = config._merge(cfg, more)
    newrig.write(folder / name / "rig.yaml", cfg)
    return folder / name / "rig.yaml"


def group(name):
    return next(g for g in setupzip.groups() if name in g.rigs)


def everything(file) -> str:
    with zipfile.ZipFile(file) as z:
        return "\n".join([*z.namelist(), z.comment.decode(), *(z.read(n).decode("utf-8") for n in z.namelist())])


def leaves(at, path=()):
    for k, v in at.items() if isinstance(at, dict) else enumerate(at):
        if isinstance(v, (dict, list)) and v:
            yield from leaves(v, (*path, k))
        else:
            yield (*path, k), v


def put(cfg, path, value):
    for key in path[:-1]:
        cfg = cfg[key]
    cfg[path[-1]] = value


def zipped(tmp_path, files, about=None):
    file = tmp_path / "x.zip"
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(setupzip.ABOUT, about or "pyris_setups: 1\n")
        for name, text in files.items():
            z.writestr(name, text if isinstance(text, (str, bytes)) else yaml.safe_dump(text, sort_keys=False))
    return file


# ------------------------------------------------------------------ what leaves
def test_every_section_of_the_settings_is_decided():
    """A new section of the settings stays out of the file until it is in one of the two lists: put it into SHARED only if nothing private can be in it."""
    names = {name for engine in rigs.ENGINES for name in defaults(engine)}
    assert not names - setupzip.SHARED - setupzip.STAYS and not setupzip.SHARED & setupzip.STAYS
    assert (setupzip.SHARED | setupzip.STAYS) - names <= {catalogue.EXTRA}


@pytest.mark.parametrize("engine", ENGINES)
def test_ports_serial_numbers_and_files_of_every_device_stay_here(engine):
    out = []
    for kind in (*catalogue.engine_kinds(engine), "led"):
        for driver in drivers.drivers(kind):
            for wire in catalogue._wiring(kind, driver):
                if wire.kind in ("com", "visa", "serial", "file"):
                    cfg = copy.deepcopy(defaults(engine))  # the program has only one
                    catalogue.blank(cfg)
                    for path in catalogue._expand(cfg, wire.path.split(".")):
                        newrig._put(cfg, path, "PLANTED9")
                    if "PLANTED9" in str(setupzip.clean(cfg)[0]):
                        out.append((kind, driver, wire.path))
    assert not out


@pytest.mark.parametrize("engine", ENGINES)
def test_an_address_in_any_setting_stays_here(engine):
    base = defaults(engine)
    for i, (path, value) in enumerate(leaves(base)):
        if value is None or isinstance(value, (str, list, dict)):
            cfg, planted = copy.deepcopy(base), ADDRESSES[i % len(ADDRESSES)]
            put(cfg, path, planted)
            shared = setupzip.clean(cfg)[0]
            assert planted not in [v for _, v in leaves(shared)], path


@pytest.mark.parametrize("address", ADDRESSES)
def test_what_an_address_looks_like(address):
    assert setupzip.clean({"leds": [{"name": address}], "board": {address: 1}})[0] == {"leds": [{"name": ""}]}


@pytest.mark.parametrize("line", ["Dev1/port0/line3", "PXI1Slot4", "/Dev1/PFI0", "ao0", "_ao0_vs_aognd", "450/50 nm", "1:2", "Widefield, 470 and 405 nm"])
def test_lines_are_no_addresses(line):
    assert setupzip.clean({"board": {"line": line}})[0] == {"board": {"line": line}}


def test_private_details_wherever_they_were_entered(ours, private_settings, tmp_path):
    """In lab-config, on the Settings page, in the file of a setup, in free texts, notes and names of folders."""
    lab = private_settings / "pyris/rigs"
    (users.LOCAL / PERSON).mkdir(parents=True)
    (users.LOCAL / PERSON / "user.yaml").write_text("theme: iris\n")
    for r in rigs.rigs().values():
        if r.is_part:
            continue
        (lab / r.id).mkdir(parents=True)
        (lab / r.id / "rig.yaml").write_text(yaml.safe_dump({"rig": {"computers": [PC]}, "save_folder": "D:\\data", "stack_id_folder": rf"\\{SERVER}\ids"}))
    (lab / "lab.yaml").write_text(yaml.safe_dump({"user_folder": rf"\\{SERVER}\users", "devices": ["pco-panda-42"], "file_prefix": "curie"}))
    a_setup(ours, camera={}, leds=[{"name": f"LED of {PERSON}", "driver_serial": SERIAL, "do_line": "port0/line3", "center_nm": 470, "width_nm": 20}])
    a_setup(ours, f"rig9-{PC.lower()}")
    (ours / "rig9-wf/settings.yaml").write_text(yaml.safe_dump({"board": {"camera_trigger_lines": ["port0/line7"]}, "session_info": {"experimenter": PERSON}, "save_folder": "D:\\data"}))
    (ours / "rig9-wf/optics.yaml").write_text(yaml.safe_dump({"microscopes": [{"name": "A", "notes": f"bought by {PERSON}", "components": [{"name": f"{PC} 525/50"}]}], "current": "A", "spectra": {"x": [1]}}))
    (ours / "rig9-wf/TODO.md").write_text(f"ask {PERSON}")
    file = tmp_path / "all.zip"
    bundle = setupzip.collect(setupzip.groups(), whole=True, more=["Iron Maiden", " "])
    setupzip.write_zip(bundle, file)
    text = everything(file)
    for word in (*WORDS, "D:\\", "curie", "Iron Maiden", "ask "):
        assert word.lower() not in text.lower(), word
    assert "LED of (private)" in text and "port0/line7" in text and bundle.lab == {"devices": ["pco-panda-42"]}
    assert set(setupzip.read(file).files) == set(bundle.files)
    said = str(bundle.left)
    assert not any(word in said for word in WORDS)  # the list on the screen says which setting, not what is in it


def test_a_single_setup_does_not_name_the_others(ours):
    bundle = setupzip.collect([group("rig2-2p")])
    assert set(bundle.setups) == {"rig2-2p", "rig2-2p-aux"} and not bundle.lab
    assert not any(other in str(bundle.files) for other in ("rig4-", "rig1-", "rig8-", "rig2-wf"))


def test_nothing_is_chosen_by_itself_that_came_with_the_program(ours, private_settings):
    assert not any(g.own for g in setupzip.groups())
    a_setup(ours)
    (private_settings / "pyris/rigs/rig2-2p").mkdir(parents=True)
    (private_settings / "pyris/rigs/rig2-2p/rig.yaml").write_text(f"rig: {{computers: [{PC}]}}\n")
    assert {n for g in setupzip.groups() if g.own for n in g.rigs} >= {"rig9-wf", "rig2-2p"}


# ------------------------------------------------------------------ and back
def test_all_setups_there_and_back(ours, tmp_path):
    before = {f: f.read_bytes() for f in ours.parent.rglob("*") if f.is_file()}
    file = tmp_path / "all.zip"
    setupzip.write_zip(setupzip.collect(setupzip.groups()), file)
    bundle = setupzip.read(file)
    assert not bundle.left, "what was cleaned here has nothing more to clean there"
    assert "stage com port" in bundle.missing["rig4-2p"] and any("COM port" in words for words in setupzip.to_enter(bundle, "rig4-2p"))
    names = setupzip.free_names(bundle)
    assert set(names) == {r.id for r in rigs.rigs().values() if not r.is_part} and all(new == f"{old}-2" for old, new in names.items())
    setupzip.bring(bundle, names)
    assert all(f.read_bytes() == data for f, data in before.items())  # nothing that was here is another now
    known = rigs.rigs()
    for old, new in names.items():
        assert not known[new].ready and known[new].made and not known[new].computers
        assert known[new].engine == known[old].engine and set(known[new].units or ()) == set(known[old].units or ())
        assert [n.removesuffix("-2") for n in known[new].linked if n in names.values()] == [n for n in known[old].linked if n in names]
        lost = []
        files = config.rig_files(ours / old, "rig.yaml", "**/rig.yaml")
        assert files
        for file in files:
            there = load_config(ours / new / file.relative_to(ours / old))
            for path, value in leaves(read_yaml(file)):  # every line that somebody wrote
                hidden = setupzip._is(path, (*setupzip.MEASURED, *setupzip._PRIVATE_AT)) or any(setupzip.PRIVATE.search(str(p)) for p in path)
                if path[0] in setupzip.SHARED - {"rig", "hardware", *rigs.LINKS, "follows", "started_by"} and not hidden and value != setupzip._at(there, path):
                    lost.append((file.parent.name, path, value, setupzip._at(there, path)))
        assert not lost
    old, new = (load_config(ours / n / "rig.yaml") for n in ("rig2-2p", "rig2-2p-2"))
    assert old["scanner"]["piezo"] == new["scanner"]["piezo"] == "ao3" and new["hardware"]["piezo"] == "voltage-piezo"
    assert new["stage"]["com_port"] == "" and new["power"]["com_port"] == ""


def test_a_setup_of_the_start_window_there_and_back(folder, tmp_path):
    path = a_setup(folder, laser={"limit_mw": 1e6}, acquisition={"exposure_ms": 33.0})
    file = tmp_path / "one.zip"
    setupzip.write_zip(setupzip.collect([group("rig9-wf")]), file)
    bundle = setupzip.read(file)
    assert setupzip.bring(bundle, {"rig9-wf": "their-wf"}) == ["their-wf"]
    a, b = load_config(path), load_config(folder / "their-wf/rig.yaml")
    assert b["hardware"] == a["hardware"] and b["board"] == a["board"] and b["leds"] == a["leds"]
    assert a["rig"]["ready"] and not b["rig"]["ready"] and rigs.rigs()["their-wf"].made
    assert "From another laboratory" in (folder / "their-wf/TODO.md").read_text(encoding="utf-8")
    assert newrig.read(folder / "their-wf/rig.yaml")["hardware"]["camera"] == "pco-panda-42"  # Change setup can open it


@pytest.mark.parametrize("engine", ENGINES)
def test_every_device_there_and_back(engine, folder, tmp_path):
    cfg = newrig.empty(engine)
    for kind, known in catalogue.for_engine(engine).items():
        if kind in cfg["hardware"]:
            newrig.choose(cfg, kind, digitizer_for(cfg["hardware"]["scanner"]) if kind == "digitizer" else known[0].id)
    cfg["rig"].update(title="A test", made_in_pyris=True, computers=[])
    newrig.write(folder / "rig9-x/rig.yaml", cfg)
    file = tmp_path / "one.zip"
    setupzip.write_zip(setupzip.collect([group("rig9-x")]), file)
    setupzip.bring(setupzip.read(file), {"rig9-x": "their-x"})
    assert load_config(folder / "their-x/rig.yaml")["hardware"] == load_config(folder / "rig9-x/rig.yaml")["hardware"]


# ------------------------------------------------------------------ files from elsewhere
def rig_of(folder, **more):
    a_setup(folder)
    data = setupzip.collect([group("rig9-wf")]).files["rig9-wf/rig.yaml"]
    return config._merge(copy.deepcopy(data), more)


def test_it_never_brings_ready_hardware_folders_or_looser_limits(folder, tmp_path):
    usual = newrig.empty("widefield")
    looser = {name: 1e9 for name, v in usual["laser"].items() if setupzip._MOST.search(name) and isinstance(v, (int, float))}
    assert looser
    data = rig_of(folder, rig={"ready": True, "computers": [PC], "made_in_pyris": False}, laser={**looser, "mw_at_full": 5.0}, save_folder="D:\\x", stack_id_folder=r"\\server\ids",
                  storage={"command": "format c:"}, unknown_section={"a": 1}, stim_modules=[{"name": "x", "file": "x.py"}])
    data["hardware"]["camera"] = "no-such-camera"
    bundle = setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": data}))
    setupzip.bring(bundle, {"other-wf": "other-wf"})
    cfg, text = load_config(folder / "other-wf/rig.yaml"), (folder / "other-wf/rig.yaml").read_text(encoding="utf-8")
    assert not cfg["rig"]["ready"] and cfg["rig"]["computers"] == [] and cfg["rig"]["made_in_pyris"] is True
    assert all(cfg["laser"][k] == usual["laser"][k] for k in looser) and cfg["laser"]["mw_at_full"] == usual["laser"]["mw_at_full"]
    assert not any(word in text for word in ("D:", "server", "format c", "unknown_section", "x.py", "no-such-camera", "1000000000"))
    assert "no-such-camera" in str(bundle.left) and "stricter" in str(bundle.left)


def test_a_stricter_limit_is_taken_over(folder, tmp_path):
    name, value = next((n, v) for n, v in newrig.empty("widefield")["laser"].items() if setupzip._MOST.search(n) and isinstance(v, (int, float)) and v)
    bundle = setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": rig_of(folder, laser={name: value / 2})}))
    setupzip.bring(bundle, {"other-wf": "other-wf"})
    assert load_config(folder / "other-wf/rig.yaml")["laser"][name] == value / 2


@pytest.mark.parametrize("name", ["../evil/rig.yaml", "/abs/rig.yaml", "a/../../rig.yaml", "a/run.py", "a\\b/rig.yaml", "a/b/rig.yaml", "a/b/c/d/rig.yaml", "A B/rig.yaml", "x/settings.yaml", "x/TODO.md"])
def test_other_files_are_never_written(folder, tmp_path, name):
    bundle = setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": rig_of(folder), name: "rig: {}\n"}))
    assert list(bundle.files) == ["other-wf/rig.yaml"] and bundle.left
    before = {f for f in tmp_path.rglob("*")}
    setupzip.bring(bundle, {"other-wf": "other-wf"})
    assert {f.relative_to(folder).as_posix() for f in set(tmp_path.rglob("*")) - before} == {"other-wf", "other-wf/rig.yaml", "other-wf/TODO.md"}


@pytest.mark.parametrize("text", ["rig: [", "- 1", "", "rig: 5", "rig: {engine: nothing}", "rig: {engine: widefield, title: [1]}", "rig: !!python/object/apply:os.system [ls]", "rig: &a {b: *a}",
                                  "rig: {engine: widefield}\nleds: [1]", "rig: {engine: widefield}\nextra_outputs: {a: 1}", b"\xff\xfe\x00", "[" * 5000])
def test_a_damaged_setup_is_refused(folder, tmp_path, text):
    with pytest.raises(ValueError):
        setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": text}))
    good = setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": text, "other-wf/vrcontrol/rig.yaml": rig_of(folder), "fine/rig.yaml": rig_of(folder)}))
    assert list(good.files) == ["fine/rig.yaml"] and "other-wf" in str(good.left)


def test_values_of_another_form_stay_as_here(folder, tmp_path):
    data = rig_of(folder, board={"device": ["Dev1"], "camera_trigger_lines": 5}, acquisition="fast", laser={"wavelength_nm": "red"})
    setupzip.bring(setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": data})), {"other-wf": "other-wf"})
    cfg, usual = load_config(folder / "other-wf/rig.yaml"), newrig.empty("widefield")
    assert isinstance(cfg["board"]["device"], str) and isinstance(cfg["acquisition"], dict) and cfg["laser"] == usual["laser"]


def test_no_such_file(tmp_path):
    (tmp_path / "text.zip").write_text("hello")
    with zipfile.ZipFile(tmp_path / "other.zip", "w") as z:
        z.writestr("a.txt", "x")
    for file, words in ((tmp_path / "text.zip", "cannot be read"), (tmp_path / "other.zip", "no setups"), ("pyris_setups: 2\n", "newer"), ("pyris_setups: 1\n", "no setup")):
        with pytest.raises(ValueError, match=words):
            setupzip.read(zipped(tmp_path, {}, file) if isinstance(file, str) else file)


def test_the_list_of_what_is_missing_has_only_names_of_settings(folder, tmp_path):
    about = yaml.safe_dump({"pyris_setups": 1, "to_enter": {"other-wf": ["stage com port", "\n# x", 5, "x" * 500], "nowhere": ["a"], "../x": ["a"]}})
    assert setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": rig_of(folder)}, about)).missing == {"other-wf": ["stage com port"]}
    assert setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": rig_of(folder)}, "pyris_setups: 1\nto_enter: 5\n")).missing == {}


def test_a_user_with_the_name_of_a_setting(folder, monkeypatch):
    a_setup(folder)
    monkeypatch.setattr(newrig, "host", lambda: "simultaneous")
    (users.LOCAL / "main").mkdir(parents=True)
    hide = setupzip._hide({"simultaneous", "main"})
    assert hide("simultaneous") == "simultaneous" and hide("main") == "main" and hide("LED of main") == "LED of (private)"


def test_settings_of_a_network_camera():
    said = {"genicam": {"settings": ["Width=1280", "GevPersistentIPAddress=167772161", "DeviceUserID=eye", "Gain=6"]}}
    assert setupzip.clean(said)[0] == {"genicam": {"settings": ["Width=1280", "Gain=6"]}}


def test_a_limit_that_is_empty_in_a_new_setup():
    """Either it must be entered anew, so it is not shared, or empty means that there is none, so any is stricter. Decide for a new one."""
    empty = {".".join(map(str, path)) for engine in ENGINES for path, v in setupzip._leaves({k: v for k, v in defaults(engine).items() if k in setupzip.SHARED})
             if v is None and setupzip._MOST.search(str(path[-1])) and not str(path[-1]).endswith("_nm")
             and not setupzip._is(path, setupzip.MEASURED)}
    assert empty == {"power.max_focus_nj", "power.max_pulse_nj", "second_laser.max_pulse_nj", "sensor.max_exposure_ms", "detector.gate_longest_ms"}


@pytest.mark.parametrize("optics", [{}, {"microscopes": [], "current": "A"}, {"microscopes": {"A": 1}, "current": "A"}, {"microscopes": [{"name": "A", "components": [5]}], "current": "A"},
                                    {"microscopes": [{"name": "A", "components": [{"name": "x", "bands": ["a"]}]}], "current": "A"}, {"microscopes": [{"name": "A"}], "current": "B"}])
def test_damaged_filters_are_left_out(folder, tmp_path, optics):
    bundle = setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": rig_of(folder), "other-wf/optics.yaml": optics}))
    assert list(bundle.files) == ["other-wf/rig.yaml"] and "optics" in str(bundle.left)


def test_a_listener_can_be_left_out(ours, tmp_path):
    file = tmp_path / "x.zip"
    setupzip.write_zip(setupzip.collect([group("rig2-2p")]), file)
    for name, left in (("rig2-2p", "rig2-2p-aux"), ("rig2-2p-aux", "rig2-2p")):
        assert setupzip.bring(setupzip.read(file), {name: f"lab-{name}", left: ""}) == [f"lab-{name}"]
        assert left not in (ours / f"lab-{name}/rig.yaml").read_text(encoding="utf-8").split("\n", 4)[4].replace(f"lab-{name}", "")
        assert rigs.setups() and setupzip.groups()


def test_too_large(folder, tmp_path):
    with pytest.raises(ValueError, match="too large"):
        setupzip.read(zipped(tmp_path, {"a/rig.yaml": b"#" * (setupzip.MOST_FILE + 1)}))
    with pytest.raises(ValueError):
        setupzip.read(zipped(tmp_path, {f"a{i}/rig.yaml": "x" for i in range(setupzip.MOST_FILES + 1)}))


def test_it_does_not_take_over_a_setup_that_is_here(ours, tmp_path):
    """Links in the file to a setup that is not in it, but is here."""
    data = rig_of(ours, vr={"rig2-2p-aux": "aux"}, rig={"machines": {"main": ["imaging"], 1: {"opens": "rig4-2p-aux", "modules": ["vr"]}}, "computers_of": "rig2-2p"})
    bundle = setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": data}))
    setupzip.bring(bundle, {"other-wf": "other-wf"})
    text = (ours / "other-wf/rig.yaml").read_text(encoding="utf-8")
    assert "rig2-2p" not in text and "rig4-2p" not in text
    for name in ("rig9-wf", "../x", "", "Big", "con"):
        with pytest.raises(ValueError):
            setupzip.bring(bundle, {"other-wf": name})
    assert setupzip.names_problem({"a": "x1", "b": "x1"})


def test_nothing_stays_if_one_cannot_be_used(folder, tmp_path, monkeypatch):
    bundle = setupzip.read(zipped(tmp_path, {"a-wf/rig.yaml": rig_of(folder), "b-wf/rig.yaml": rig_of(folder)}))
    write, before = newrig.write, set(folder.rglob("*"))

    def broken(path, cfg):
        write(path, cfg)
        if "b-wf" in str(path):
            raise KeyError("x")
    monkeypatch.setattr(newrig, "write", broken)
    with pytest.raises(ValueError):
        setupzip.bring(bundle, setupzip.free_names(bundle))
    assert set(folder.rglob("*")) == before


# ------------------------------------------------------------------ lab.yaml
def test_the_device_list_of_the_lab(folder, private_settings, tmp_path):
    file = private_settings / "pyris/rigs/lab.yaml"
    file.parent.mkdir(parents=True)
    file.write_text("# ours\nuser_folder: ''\n", encoding="utf-8")
    bundle = setupzip.read(zipped(tmp_path, {"other-wf/rig.yaml": rig_of(folder), "lab.yaml": {"devices": ["pco-panda-42", "nothing"], "user_folder": "D:\\x", "storage_path": "x"}}))
    assert bundle.lab == {"devices": ["pco-panda-42"]} and setupzip.lab_new(bundle) == ["devices"]
    setupzip.bring_lab(bundle)
    assert file.read_text(encoding="utf-8").startswith("# ours\n") and read_yaml(file) == {"user_folder": "", "devices": ["pco-panda-42"]}
    assert setupzip.lab_new(bundle) == []  # what the lab says itself stays
    before = file.read_bytes()
    setupzip.bring_lab(bundle)
    assert file.read_bytes() == before
