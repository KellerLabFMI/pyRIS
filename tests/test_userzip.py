"""All data of a user as a zip, and back: on the same setup, on another one, and from a stranger. The wiring and the limits here never change."""

import copy
import zipfile

import pytest
import yaml

from pyris import rigs
from pyris.engine import profiles, rights, users, userzip
from pyris.engine.config import load_config

THEMES = ["graphite", "carbon", "chalk"]
RIG, OTHER, TWO = "rig1-wf-2c", "rig8-wf-2c", "rig2-2p"


def path_of(name):
    return rigs.rigs()[name].path


def fine(name, t):
    return ""


@pytest.fixture
def anna(own_users, tmp_path):
    """A user with settings of her own on two setups, and the zip of them."""
    users.save("Anna", "Dusk", own_users, "sha256", themes={"Dusk": {"from": "carbon", "colors": {"accent": "#aabbcc"}}})
    for rig in (RIG, TWO):
        profiles.create("Anna", path_of(rig))
        cfg = profiles.load("Anna", path_of(rig))
        cfg["save_folder"] = str(tmp_path)
        cfg["acquisition"]["duration_s"] = 77.0
        cfg["display"]["channel_colors"] = {"ch525": "red"}
        profiles.save("Anna/opto", cfg, None)
    users.write(own_users / "Anna" / "viewer" / "choices.yaml", {"saved": "", "stack3d": {}, "display": {"event_trace": False}})
    file = own_users / "Anna" / users.USER_FILE
    file.write_text(file.read_text(encoding="utf-8") + "pin: left-by-an-older-version\n", encoding="utf-8")
    file = tmp_path / "anna.zip"
    assert userzip.export("Anna", own_users, file) == 4
    return file


def made(tmp_path, change, setup=RIG, name="Standard"):
    """A zip in which somebody has changed the settings of a profile by hand."""
    cfg = profiles.snapshot(load_config(path_of(setup), session=False))
    data = {"name": "Eve", "saved": "", "config": copy.deepcopy(cfg), "optics": None}
    change(data["config"])
    return zipped(tmp_path, {f"{setup}/{name}.yaml": yaml.safe_dump(data)})


def zipped(tmp_path, files, about="pyris_user: 1\nuser: Eve\n"):
    file = tmp_path / "made.zip"
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in {userzip.ABOUT: about, **files}.items():
            z.writestr(name, text)
    return file


def brought(bundle, user, root, plans, wrong=fine):
    return userzip.bring(bundle, user, root, userzip.of_user(bundle, wrong, THEMES)[0], plans)


def test_the_same_after_a_reset(anna, own_users, tmp_path):
    kept = {n: profiles.load(n, path_of(r)) for r in (RIG, TWO) for n in ("Anna", "Anna/opto")}
    with zipfile.ZipFile(anna) as z:
        text = "".join(z.read(n).decode() for n in z.namelist())
    assert "pin:" not in text and "left-by-an-older-version" not in text
    users.delete_user("Anna", own_users)
    bundle = userzip.read(anna)
    assert bundle.user == "Anna" and not bundle.ignored and [(p.setup, p.name) for p in bundle.profiles] == [
        (RIG, "Standard"), (RIG, "opto"), (TWO, "Standard"), (TWO, "opto")]
    plans = [(p, userzip.plan(p, path_of(p.setup))) for p in bundle.profiles]
    assert all(not made.left for _, made in plans)
    assert brought(bundle, "Anna", own_users, plans) == 4
    for name, cfg in kept.items():
        assert profiles.snapshot(profiles.load(name, cfg["_path"])) == profiles.snapshot(cfg) or name == "Anna"
    assert users.theme("Anna", own_users) == "Dusk" and users.checksum("Anna", own_users) == "sha256" and list(users.themes("Anna", own_users)) == ["Dusk"]
    assert (own_users / "Anna" / "viewer" / "choices.yaml").exists()


def test_over_a_user_that_is_there(anna, own_users):
    bundle = userzip.read(anna)
    plans = [(p, userzip.plan(p, path_of(p.setup))) for p in bundle.profiles if p.setup == RIG]
    users.save("Bert", "chalk", own_users)
    profiles.create("Bert", path_of(RIG))
    before = (own_users / "Bert" / RIG / "Standard.yaml").read_bytes()
    rights.may_only_read(own_users, ["Bert"])
    with pytest.raises(rights.NotYours):
        brought(bundle, "Bert", own_users, plans)
    assert (own_users / "Bert" / RIG / "Standard.yaml").read_bytes() == before and not (own_users / "Bert" / ".replaced").exists()
    rights.may_only_read(own_users, ())
    brought(bundle, "Bert", own_users, plans)
    assert profiles.of_user("Bert", path_of(RIG)) == ["Bert", "Bert/opto"]
    kept = list((own_users / "Bert" / ".replaced").rglob("*.yaml"))
    assert len(kept) == 2 and before in [p.read_bytes() for p in kept]
    assert profiles.load("Bert", path_of(RIG))["session_info"]["experimenter"] == "Bert"


def test_wiring_and_limits_never_come_along(own_users, tmp_path):
    def change(c):
        c["laser"]["max_power_mw"] = 5000.0
        c["galvo"]["limit_v"] = 99.0
        c["led_limits"]["max_rate_hz"] = 1e6
        c["acquisition"]["duration_s"] = 12.0
        c["display"]["live_rate_hz"] = 3
    bundle = userzip.read(made(tmp_path, change))
    plan = userzip.plan(bundle.profiles[0], path_of(RIG))
    here = load_config(path_of(RIG), session=False)
    for k in profiles.DEVICE_KEYS:
        assert plan.config.get(k) == here.get(k), k
    assert plan.config["acquisition"]["duration_s"] == 12.0 and plan.config["display"]["live_rate_hz"] == 3  # only limits differ: the rest is hers
    said = "\n".join(plan.left)
    assert "5000" in said and "99" in said and "stays" in said

    def rewire(c):
        change(c)
        next(iter(c["cameras"]))["serial"] = 4711
        c["hardware"]["board"] = "Dev9"
    plan = userzip.plan(userzip.read(made(tmp_path, rewire)).profiles[0], path_of(RIG))
    assert plan.config["hardware"] == here["hardware"] and plan.config["cameras"] == here["cameras"]
    assert plan.config["acquisition"] == here["acquisition"] and plan.config["display"]["live_rate_hz"] == 3
    assert "wiring" in "\n".join(plan.left) and "exposure" in "\n".join(plan.left)


@pytest.mark.parametrize("name", [n for n, r in rigs.rigs().items() if not r.programs])
def test_whatever_a_file_says_only_named_settings_change(own_users, name):
    """Every number, text and switch of the profile is changed. What may differ afterwards is named in userzip, and none of it is a limit."""
    here = load_config(path_of(name), session=False)

    def spoil(v):
        if isinstance(v, dict):
            return {k: spoil(x) for k, x in v.items()}
        if isinstance(v, list):
            return [spoil(x) for x in v]
        return not v if isinstance(v, bool) else v * 10 + 7 if isinstance(v, (int, float)) else f"{v}x" if isinstance(v, str) else v
    theirs = spoil(profiles.snapshot(here))
    theirs["rig"] = copy.deepcopy(here["rig"])
    for wiring_too in (True, False):
        if not wiring_too:  # the most that can come in: the wiring is said to be the same
            theirs.update({k: copy.deepcopy(profiles.snapshot(here)[k]) for k in profiles.DEVICE_KEYS if k in theirs})
        plan = userzip.plan(userzip.Found(name, "Standard", {"config": copy.deepcopy(theirs), "optics": None}), path_of(name))
        allowed = {*userzip.FREE, *(() if wiring_too else userzip.WIRED)}
        assert {k for k in here if plan.config.get(k) != here[k]} <= allowed and set(plan.config) == set(here)
        for path, old, new in profiles.differences(here, plan.config):
            last = path.split()[0]
            assert last not in ("laser", "stage", "galvo", "power"), path
        for section, key in (*userzip.STARTS, *userzip.UNSAFE):
            if key in here.get(section, {}):
                assert plan.config[section][key] is here[section][key]
        if "command" in here:
            assert all(plan.config["command"][k] == here["command"][k] for k in ("limit_mv", "limit_pa", "mv_per_v", "pa_per_v", "output"))


def test_a_profile_for_a_setup_of_another_name(anna, own_users):
    bundle = userzip.read(anna)
    opto = next(p for p in bundle.profiles if (p.setup, p.name) == (RIG, "opto"))
    plan = userzip.plan(opto, path_of(OTHER))
    assert plan.config["display"]["channel_colors"] == {"ch525": "red"} and plan.left
    assert plan.config["cameras"] == load_config(path_of(OTHER), session=False)["cameras"]
    with pytest.raises(ValueError, match="another kind"):
        userzip.plan(opto, path_of(TWO))


def test_folders_that_are_not_here(own_users, tmp_path):
    def change(c):
        c["save_folder"] = "\\\\server\\share"
        c["psf"]["folder"] = str(tmp_path / "gone")
        c["storage"]["delete_raw_after_verify"] = True
        c["display"]["trace"] = ["a", "list"]
        c["display"]["seconds"] = float("nan")
    here = load_config(path_of(TWO), session=False)
    plan = userzip.plan(userzip.read(made(tmp_path, change, TWO)).profiles[0], path_of(TWO))
    assert plan.config["save_folder"] == here["save_folder"] and plan.config["psf"] == here["psf"] and plan.config["display"] == here["display"]
    assert "server" in "\n".join(plan.left) and plan.config["storage"] == here["storage"]
    assert not userzip._there("//server/share") and not userzip._there(str(tmp_path / ".." / "x")) and userzip._there(str(tmp_path))


def test_files_from_a_stranger(own_users, tmp_path):
    bomb = "a: &a [1,1,1]\nb: &b [*a,*a,*a]\nconfig: {c: [*b,*b]}\n"
    file = zipped(tmp_path, {"../../evil.yaml": "a: 1", "C:/x.yaml": "a: 1", "/etc/x.yaml": "a: 1", ".deleted/x.yaml": "a: 1", "a/b/c.yaml": "a: 1", "run.py": "x",
                             f"{RIG}/bomb.yaml": bomb, f"{RIG}/deep.yaml": "config: " + "[" * 5000, f"{RIG}/code.yaml": "config: !!python/object/apply:os.system [ls]",
                             f"{RIG}/none.yaml": "a: 1", f"{RIG}/CON.yaml": "config: {}", f"{RIG}/ok.yaml": "config: {}", f"{RIG}/OK.yaml": "config: {}"})
    bundle = userzip.read(file)
    assert [p.name for p in bundle.profiles] in (["ok"], ["OK"]) and len(bundle.ignored) == 12
    assert not list(tmp_path.rglob("evil.yaml")) and not (own_users / "Eve").exists()
    for bad, about in (({}, "a: 1"), ({}, "pyris_user: 2"), ({f"{RIG}/x.yaml": "a" * (userzip.MOST_FILE + 1)}, "pyris_user: 1"),
                       ({f"a/{i}.yaml": "" for i in range(userzip.MOST_FILES)}, "pyris_user: 1")):
        with pytest.raises(ValueError):
            userzip.read(zipped(tmp_path, bad, about))
    (tmp_path / "no.zip").write_bytes(b"PK\x03\x04 nothing")
    with pytest.raises(ValueError):
        userzip.read(tmp_path / "no.zip")
    whole = bytearray(zipped(tmp_path, {f"{RIG}/x.yaml": "config: {a: 1}" * 50}).read_bytes())
    whole[60:90] = b"\0" * 30
    (tmp_path / "broken.zip").write_bytes(whole)
    with pytest.raises(ValueError):
        userzip.read(tmp_path / "broken.zip")
    bundle = userzip.read(zipped(tmp_path, {"user.yaml": "theme: [1]\nchecksum: {a: 1}\npin: '1'\nthemes: {x: 1, 5: {}}"}, "pyris_user: 1\nuser: ../x"))
    own, left = userzip.of_user(bundle, lambda name, t: "not a theme", THEMES)
    assert bundle.user == "" and own == {"theme": None, "themes": None, "checksum": None} and len(left) == 2


def test_the_windows(anna, own_users, tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pyris.gui import profile_dialog as pd
    from pyris.gui import zip_dialog
    known = rigs.rigs()
    d = pd.ProfileDialog(known[RIG].path, rigs=known.values(), simulate=True)
    d._fill_users("Anna")
    file = tmp_path / "again"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (str(file), ""))
    d._export()
    assert (tmp_path / "again.zip").exists() and "Saved: the theme" in d.user_info.text()
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a: (str(tmp_path / "again.zip"), ""))

    def use(b):
        assert "already a user Anna" in b.problem.text() and "4 profiles are replaced" in b.problem.text() and "Nothing." in b.what.toPlainText()
        b.edit.setText("Carl")
        assert "new user Carl" in b.problem.text()
        b.boxes[0].setCurrentIndex(0)
        assert "the whole profile" in b.what.toPlainText()
        b.boxes[0].setCurrentIndex(b.boxes[0].findData(RIG))
        assert b.boxes[2].findData(RIG) < 0  # a two-photon profile
        b._bring()
        return b.result()
    monkeypatch.setattr(zip_dialog.Bring, "exec", use)
    d._import()
    app.processEvents()
    assert d._value(d.user_list) == "Carl" and profiles.of_user("Carl", path_of(TWO)) == ["Carl", "Carl/opto"] and users.theme("Carl", own_users) == "Dusk"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a: (str(path_of(RIG)), ""))
    d._import()
    assert "Could not read it" in d.user_info.text()
    b = zip_dialog.Bring(None, userzip.read(anna), own_users, known, "Anna")
    assert not b.ok.isEnabled() and "is open now" in b.problem.text()
    b.deleteLater()
    d.deleteLater()


def test_a_script_in_the_file_is_asked_before_it_runs(own_users, tmp_path, monkeypatch):
    script = "def look(t, v):\n    return v > 1\n"

    def change(c):
        c["stim"]["triggers"] = {"opto": {"starts": "script", "script": script}}
    bundle = userzip.read(made(tmp_path, change))
    plan = userzip.plan(bundle.profiles[0], path_of(RIG))
    brought(bundle, "Eve", own_users, [(bundle.profiles[0], plan)])
    monkeypatch.setattr(profiles, "ask", None)
    with pytest.raises(profiles.Unseen, match="Trigger script"):
        profiles.load("Eve", path_of(RIG))
    monkeypatch.setattr(profiles, "ask", lambda name, items: items == [("Trigger script", script)])
    assert profiles.load("Eve", path_of(RIG))["stim"]["triggers"]["opto"]["script"] == script
