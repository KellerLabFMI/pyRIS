"""Users: the theme comes along to every setup, everything else stays with the setup. The copy on the NAS, and themes."""

import json

import pytest
import yaml

from pyris.engine import profiles, users
from pyris.engine.config import load_config, save_session
from pyris.engine.users import Sync


def setup(tmp_path, name, **settings):
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump({"file_prefix": name, **settings}), encoding="utf-8")
    return p


# ------------------------------------------------------------------ user and setup
def test_a_user_new_to_a_setup_brings_only_the_theme(tmp_path):
    a, b = setup(tmp_path, "a"), setup(tmp_path, "b", laser={"max_power_mw": 7})
    root = users.folder(a)
    assert root == users.folder(b)
    users.save("Anna", "carbon", root)
    assert users.names(root) == ["Anna"] and profiles.last_of("Anna", a) == ""
    profiles.create("Anna", a)
    cfg = profiles.load("Anna", a)
    cfg["acquisition"]["exposure_ms"] = 3.0
    profiles.save("Anna", cfg, None)
    other = load_config(b)  # what somebody without a user did last on b
    other["save_folder"], other["session_info"]["subject_id"] = "E:/bert", "M-1"
    save_session(other)
    assert load_config(b)["save_folder"] == "E:/bert"
    profiles.create("Anna", b)
    new, fresh = profiles.load("Anna", b), load_config(b, session=False)
    assert new["session_info"].pop("experimenter") == "Anna"
    fresh["session_info"].pop("experimenter")
    assert {k: v for k, v in new.items() if k[0] != "_"} == {k: v for k, v in fresh.items() if k[0] != "_"}
    assert profiles.load("Anna", a)["acquisition"]["exposure_ms"] == 3.0
    assert users.theme("Anna", root) == "carbon"


def test_several_profiles_of_one_user_on_a_setup(tmp_path):
    a, b = setup(tmp_path, "a"), setup(tmp_path, "b")
    cfg = load_config(a)
    for name in ("Anna", "Anna/opto", "Bert"):
        profiles.save(name, cfg, None)
    assert profiles.names(a) == ["Anna", "Anna/opto", "Bert"] and profiles.names(b) == []
    assert profiles.exists("anna/Standard", a) and profiles.title("Anna/opto") == "Anna: opto"
    profiles.remember("Anna/opto", a)
    profiles.remember("Bert", a)
    assert profiles.last_of("Anna", a) == "Anna/opto" and profiles.last_used(a) == "Bert" and profiles.last_user(b) == "Bert"
    profiles.delete("Anna/opto", a)
    assert profiles.last_of("Anna", a) == "Anna"
    users.delete_user("Anna", users.folder(a))
    assert users.names(users.folder(a)) == ["Bert"] and len(list((users.folder(a) / "Anna" / ".deleted").rglob("*.yaml"))) == 2
    profiles.remember("", a)
    assert profiles.last_used(a) == profiles.last_user(a) == ""
    for bad in ("../x", "Anna/../x", "Anna/", "/x", ".deleted"):
        with pytest.raises(ValueError):
            profiles.load(bad, a)


# ------------------------------------------------------------------ NAS
@pytest.fixture
def pcs(tmp_path):
    (tmp_path / "nas").mkdir()
    return [Sync(tmp_path / n, tmp_path / "nas") for n in ("pc1", "pc2")]


def put(sync, rel, value, saved="2026-12-24 10:00:00"):
    p = sync.local / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump({"saved": saved, "value": value}), encoding="utf-8")
    return p


def value(root, rel):
    p = root / rel
    return yaml.safe_load(p.read_text(encoding="utf-8"))["value"] if p.exists() else None


ONE, TWO = "Anna/user.yaml", "Anna/rig1/Standard.yaml"


def test_both_computers_have_the_same(pcs):
    a, b = pcs
    put(a, ONE, 1), put(b, TWO, 2)
    assert a.sync() and b.sync() and a.sync()
    assert [value(x.local, r) for x in pcs for r in (ONE, TWO)] == [1, 2, 1, 2]
    put(b, ONE, 3, "2020-01-01 00:00:00")  # changed only there: a clock that is wrong does not matter
    assert b.sync() and a.sync() and value(a.local, ONE) == 3
    assert not a.replaced and not b.replaced


def test_changed_on_both_the_newer_one_wins_and_the_other_is_kept(pcs):
    a, b = pcs
    put(a, ONE, 1)
    a.sync(), b.sync()
    put(a, ONE, "old", "2026-12-24 11:00:00"), put(b, ONE, "new", "2026-12-24 12:00:00")
    a.sync(), b.sync(), a.sync()
    assert value(a.local, ONE) == value(b.local, ONE) == value(a.server, ONE) == "new"
    kept = list((b.local / "Anna" / ".replaced").rglob("*.yaml"))
    assert len(kept) == 1 and yaml.safe_load(kept[0].read_text(encoding="utf-8"))["value"] == "old" and b.replaced == [ONE]


def test_deleting_reaches_the_other_computer_but_a_change_there_wins(pcs):
    a, b = pcs
    put(a, ONE, 1), put(a, TWO, 1)
    a.sync(), b.sync()
    users.delete(a.local / ONE, a.local), users.delete(a.local / TWO, a.local)
    put(b, TWO, 2)
    a.sync(), b.sync(), a.sync()
    assert value(a.local, ONE) is value(b.local, ONE) is value(a.server, ONE) is None
    assert value(a.local, TWO) == value(b.local, TWO) == 2
    p = next((b.local / "Anna" / ".deleted").rglob("user *.yaml"))
    p.replace(b.local / ONE)  # put back by hand
    b.sync(), a.sync()
    assert value(a.local, ONE) == 1


def test_a_nas_that_was_emptied_deletes_nothing(pcs):
    a, _ = pcs
    put(a, ONE, 1)
    a.sync()
    (a.server / ONE).unlink()
    assert a.sync() and value(a.local, ONE) == value(a.server, ONE) == 1


def test_a_damaged_file_never_replaces_a_good_one(pcs):
    a, b = pcs
    put(a, ONE, 1)
    a.sync(), b.sync()
    (a.server / ONE).write_text("a: [", encoding="utf-8")
    assert b.sync() and value(b.local, ONE) == value(b.server, ONE) == 1


def test_without_the_nas_everything_works_and_is_copied_later(tmp_path):
    said = []
    s = Sync(tmp_path / "pc", tmp_path / "nas", say=lambda level, text: said.append(level))
    put(s, ONE, 1)
    assert not s.sync() and not s.sync() and "cannot be reached" in s.error and not s.server.exists()
    s.server.mkdir()
    assert s.sync() and value(s.server, ONE) == 1 and said == ["WARN", "INFO"]
    other = Sync(s.local, tmp_path / "dummy", dummy=True)  # another folder gets everything; only a dummy is made
    assert other.sync() and value(other.server, ONE) == 1


def test_the_program_copies_in_the_background(tmp_path, own_users, private_settings):
    own_users.parent.mkdir(exist_ok=True)
    assert users.server() == (None, False) and users.start() is None and users.state()[0] == "warning"
    users.LAB_FILE.write_text(f"user_folder: '{(tmp_path / 'nas').as_posix()}'\n", encoding="utf-8")
    (tmp_path / "nas").mkdir()
    s = users.start()
    try:
        assert s.wait_first(10)
        users.save("Anna", "chalk", own_users)
        s._idle.wait(10)
        assert users.state()[0] == "ok" and users.theme("Anna", tmp_path / "nas") == "chalk"
    finally:
        users.finish()
    assert json.loads((own_users / "on_server.json").read_text(encoding="utf-8"))["files"]


def test_the_folder_in_the_repository_is_a_dummy():
    from pyris.engine.config import REPO_ROOT, read_yaml
    assert read_yaml(REPO_ROOT / "rigs" / "lab.yaml")["user_folder"] == "data/users_dummy_server"


# ------------------------------------------------------------------ themes
def _light(code):
    c = [int(code[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    a, b = sorted((_light(a), _light(b)))
    return (b + 0.05) / (a + 0.05)


def test_every_theme_can_be_read_and_keeps_the_meaning_of_colours():
    from pyris.gui import theme
    assert set(theme.THEMES) == {"graphite", "carbon", "chalk"} and theme.known("no such theme") == theme.DEFAULT
    assert theme.colors(theme.LABSTYLE) == theme._LAB_COLORS  # the look of the lab
    for name, t in theme.THEMES.items():
        assert set(t["colors"]) <= set(theme._LAB_COLORS), name
        c = theme.colors(name)
        for on in ("window", "panel", "control"):
            assert contrast(c["text"], c[on]) >= 7 and contrast(c["text_secondary"], c[on]) >= 4.5, (name, on)
        for fill, words in (("accent", "on_accent"), ("ok", "on_accent"), ("error", "on_error")):
            assert contrast(c[fill], c[words]) >= 4.5, (name, fill)
        for role in ("ok", "warning", "error", "accent"):
            assert contrast(c[role], c["panel"]) >= 4.5, (name, role)
            r, g, b = (int(c[role][i:i + 2], 16) for i in (1, 3, 5))
            assert {"ok": g > r and g > b, "warning": r > g > b, "error": r > max(g, b) + 60, "accent": b > max(r, g)}[role], (name, role)


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_default_theme_of_pyris_and_of_a_lab(app, own_users, private_settings, monkeypatch):
    from labstyle import COLOR
    from pyris import rigs
    from pyris.engine import config
    from pyris.gui import profile_dialog as pd
    from pyris.gui import theme
    file = private_settings / "pyris" / "rigs" / "lab.yaml"
    file.parent.mkdir(parents=True)
    monkeypatch.setattr(users, "LAB_FILE", config.REPO_ROOT / "rigs" / "lab.yaml")

    def of_lab(text):
        file.write_text(text, encoding="utf-8")
    users.save("Anna", "chalk", own_users)
    assert theme.default() == "carbon" and not theme.default_problem()
    known = rigs.rigs()
    d = pd.ProfileDialog(known["rig1-wf-2c"].path, rigs=known.values(), simulate=True)
    theme.wear(app, users.theme("", own_users))
    assert COLOR["window"] == theme.colors("carbon")["window"]

    of_lab("default_theme: Graphite\n")
    d._lab_is_new()  # another lab-config was chosen in the start window
    assert theme.worn() == theme.default() == "graphite" and not theme.default_problem()
    new = pd.NewUser(d, d.cfg_path)
    assert new.theme == "graphite" and new.choices["graphite"].isChecked()
    assert [n for n, b in new.choices.items() if "(default)" in b.text()] == ["graphite"]
    assert theme.known(users.theme("Anna", own_users)) == "chalk"  # chosen, so it stays

    of_lab("default_theme: pink\n")
    assert theme.default() == "carbon" and "pink" in theme.default_problem()
    of_lab("default_theme: [\n")  # damaged: the start window names the file
    assert theme.default() == "carbon"
    new.deleteLater()
    d.deleteLater()


def test_start_window_user_first_then_setup(app, own_users, monkeypatch):
    from labstyle import COLOR
    from pyris import rigs
    from pyris.gui import profile_dialog as pd
    from pyris.gui import theme
    known = rigs.rigs()

    def dialog():
        return pd.ProfileDialog(known["rig1-wf-2c"].path, rigs=known.values(), simulate=True)
    d = dialog()
    assert d.steps.currentIndex() == 0 and d.user_list.count() == 1

    def answer(new):
        new.edit.setText("Anna")
        new.choices["carbon"].setChecked(True)
        assert COLOR["accent"] == theme.colors("carbon")["accent"]  # seen at once
        return pd.QtWidgets.QDialog.DialogCode.Accepted
    monkeypatch.setattr(pd.NewUser, "exec", answer)
    d._new_user()
    assert d.steps.currentIndex() == 1 and d.user == "Anna" and theme.worn() == "carbon"
    assert "has not used this setup" in d.info.text() and not d.new_btn.isEnabled()
    d._open()
    assert d.chosen == "Anna" and profiles.names(d.cfg_path) == ["Anna"]
    profiles.remember("Anna", d.cfg_path)
    d.deleteLater()
    d = dialog()  # the next start
    assert d._value(d.user_list) == "Anna"
    d._next()
    assert d._value(d.list) == "Anna" and d.new_btn.isEnabled() and not d._is_new()
    d.choose("rig2-2p")
    assert d._is_new() and d.open_btn.isEnabled()
    d._back()
    d.user_list.setCurrentRow(0)
    d._next()
    assert theme.worn() == theme.DEFAULT and d._value(d.list) == "" and not d.new_btn.isEnabled()
    d._open()
    assert d.chosen == "" and profiles.names(known["rig2-2p"].path) == []

    monkeypatch.setattr(pd.NewUser, "exec", lambda new: (new.choices["chalk"].setChecked(True), pd.QtWidgets.QDialog.DialogCode.Rejected)[1])
    d._new_user()
    assert theme.worn() == theme.DEFAULT  # as before
    d.deleteLater()


def test_own_themes_are_kept_with_the_user_and_nothing_else_in_the_file_is_lost(own_users):
    from pyris.gui import theme
    own = {"Night": {"from": "carbon", "colors": {"accent": "#40c0a0"}}}
    users.save("Anna", "Night", own_users, "sha256", themes=own)
    file = own_users / "Anna" / "user.yaml"
    file.write_text(file.read_text(encoding="utf-8") + "of_a_newer_pyris: 1\n", encoding="utf-8")
    users.save("Anna", "chalk", own_users)
    assert users.themes("Anna", own_users) == own and users.checksum("Anna", own_users) == "sha256"
    assert yaml.safe_load(file.read_text(encoding="utf-8"))["of_a_newer_pyris"] == 1
    assert theme.of_user("Anna", own_users)[0] == "chalk" and list(theme.of_user("", own_users)[1]) == list(theme.THEMES)
    users.save("Anna", "Night", own_users)
    name, among = theme.of_user("Anna", own_users)
    c, carbon = theme.colors(name, among), theme.colors("carbon")
    assert name == "Night" and c["accent"] == c["active"] == "#40c0a0" and c["window"] == carbon["window"]
    assert c["accent_hover"] != carbon["accent_hover"] and c["on_accent"] != carbon["on_accent"]  # they follow
    users.save("Anna", None, own_users, themes={})
    assert theme.of_user("Anna", own_users)[0] == theme.DEFAULT and not users.themes("Anna", own_users)  # it is gone


def test_a_damaged_own_theme_does_no_harm(own_users):
    from pyris.gui import theme
    users.save("Anna", "A", own_users, themes={"A": {"from": "gone", "colors": {"text": "red", "window": 5, "nothing": "#111111", "border": "#334455"}},
                                               "B": "x", "C": {"colors": []}, "carbon": {"from": "chalk"}})
    name, among = theme.of_user("Anna", own_users)
    assert name == "A" and set(among) == {*theme.THEMES, "A", "C"}
    assert among["carbon"] is theme.THEMES["carbon"]  # those of pyRIS stay as they are
    assert theme.colors("A", among) == {**theme.colors(theme.DEFAULT), "border": "#334455"} and theme.colors("C", among) == theme.colors(theme.DEFAULT)


def test_a_theme_from_elsewhere_is_checked():
    from pyris.gui.own_theme import wrong
    good = {"from": "carbon", "colors": {"accent": "#40c0a0"}}
    assert wrong("Night", good) == ""
    assert wrong("Graphite", good) and wrong("../x", good)
    for bad in (None, [], {}, {**good, "from": "gone"}, {**good, "from": []}, {**good, "more": 1}, {"from": "carbon", "colors": {"on_accent": "#000000"}},
                {"from": "carbon", "colors": {"accent": "red"}}, {"from": "carbon", "colors": {"accent": 5}}, {"from": "carbon", "colors": {"text": "#101010"}},
                {"from": "carbon", "colors": {"error": "#40c040"}}):
        assert wrong("Night", bad), bad


def test_the_editor_keeps_text_readable_and_the_meaning_of_colours(app):
    from pyris.gui import own_theme, theme
    for name in theme.THEMES:
        assert own_theme.problem(theme.colors(name)) == ("", ""), name
    d = own_theme.ThemeEditor(None, {}, begin="carbon")
    assert d.edit.text() == "My Carbon" and d.ok.isEnabled() and d.chosen() == {}
    carbon = theme.colors("carbon")

    def refused(role, code):
        d.rows[role].edit.setText(code)
        no = not d.ok.isEnabled() and bool(d.said.text()) and d.rows[role].edit.property("state") == "error"
        d.rows[role].back.click()
        assert d.ok.isEnabled() and not d.said.text() and not d.chosen()
        return no
    assert refused("error", "#40c040") and refused("ok", "#ff4040") and refused("warning", "#4040ff") and refused("accent", "#ff3030")
    assert refused("text", "#202020") and refused("text", "#12") and refused("error", "#300000") and refused("text_secondary", "#111111")
    d.rows["window"].edit.setText("ffffff")
    assert not d.ok.isEnabled()
    d.rows["window"].back.click()
    d.rows["accent"].edit.setText("40C0A0")  # as it is pasted
    assert d.ok.isEnabled() and d.preview.colors["accent"] == "#40c0a0" and d.preview.colors["panel"] == carbon["panel"]
    d.base.setCurrentIndex(d.base.findData("chalk"))  # what was changed stays, the rest is of the other theme
    assert d.chosen() == {"accent": "#40c0a0"} and d.preview.colors["panel"].lower() == theme.colors("chalk")["panel"].lower()
    for name, fine in (("", False), ("Carbon", False), ("a/b", False), ("Night", True)):
        d.edit.setText(name)
        assert d.ok.isEnabled() == fine, name
    name, own = d.made()
    assert (name, own) == ("Night", {"Night": {"from": "chalk", "colors": {"accent": "#40c0a0"}}})
    again = own_theme.ThemeEditor(None, {**own, "Day": {"from": "carbon", "colors": {}}}, "Night")
    assert again.ok.isEnabled() and again.made()[1]["Night"] == own["Night"]
    again.edit.setText("day")
    assert not again.ok.isEnabled()
    again.edit.setText("Late")
    assert set(again.made()[1]) == {"Late", "Day"}  # another name, not a second theme
    copy = own_theme.ThemeEditor(None, own, begin="Night")
    assert copy.edit.text() == "My Night" and copy.chosen() == {"accent": "#40c0a0"}
    for x in (d, again, copy):
        x.deleteLater()


def test_a_new_user_with_an_own_theme(app, own_users, monkeypatch):
    from labstyle import COLOR
    from pyris import rigs
    from pyris.gui import own_theme, theme
    from pyris.gui import profile_dialog as pd
    path = rigs.rigs()["rig1-wf-2c"].path
    yes = pd.QtWidgets.QDialog.DialogCode.Accepted

    def colors(d):
        d.edit.setText("Night")
        d.rows["accent"].edit.setText("#40c0a0")
        return yes

    def person(d):
        d.edit.setText("Anna")
        d.make_btn.click()
        assert d.choices["Night"].isChecked() and COLOR["accent"] == "#40c0a0"  # seen at once
        return yes
    monkeypatch.setattr(own_theme.ThemeEditor, "exec", colors)
    monkeypatch.setattr(pd.NewUser, "exec", person)
    d = pd.NewUser(None, path)
    assert d.ask() == "Anna" and theme.of_user("Anna", own_users)[0] == "Night"
    d.deleteLater()
    monkeypatch.setattr(pd.NewUser, "exec", lambda new: (new.choices["chalk"].setChecked(True), pd.QtWidgets.QDialog.DialogCode.Rejected)[1])
    d = pd.NewUser(None, path)
    d.ask()
    assert theme.worn() == "Night" and COLOR["accent"] == "#40c0a0"  # as before
    d.deleteLater()


def _own_theme_in_the_menu(w, root, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui import own_theme, theme

    def code(value):
        def answer(d):
            d.rows["accent"].edit.setText(value)
            return QtWidgets.QDialog.DialogCode.Accepted
        monkeypatch.setattr(own_theme.ThemeEditor, "exec", answer)

    def act(words, menu=None):
        w.theme_menu.aboutToShow.emit()
        found = [a for m in [w.theme_menu, *w.theme_menu.findChildren(QtWidgets.QMenu)] if menu in (None, m.title()) for a in m.actions() if a.text() == words]
        found[-1].trigger()
    code("#40c0a0")
    act("Make your own theme…")
    assert theme.of_user("Anna", root)[0] == "My Chalk" and theme.worn() == "graphite" and w.next_profile is None
    code("#50d0b0")
    act("My Chalk…", "Change own theme")
    assert users.themes("Anna", root) == {"My Chalk": {"from": "chalk", "colors": {"accent": "#50d0b0"}}} and users.checksum("Anna", root) == "sha256"
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: QtWidgets.QMessageBox.StandardButton.Yes)
    act("My Chalk", "Delete own theme")
    assert users.themes("Anna", root) == {} and users.theme("Anna", root) == "chalk"
    w.theme_menu.aboutToShow.emit()
    assert "Delete own theme" not in [a.text() for a in w.theme_menu.actions()]


@pytest.mark.parametrize("answer", ["Open again now", "At the next start"])
def test_another_theme_while_the_program_runs(app, tmp_path, monkeypatch, answer):
    from PySide6 import QtWidgets

    from pyris.engine.engine import Engine
    from pyris.gui import theme
    from pyris.gui.main_window import MainWindow
    path = setup(tmp_path, "a", save_folder=str(tmp_path / "rec"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0,
                 lost_frames_folder=str(tmp_path / "lost"), test_stack_id_folder=str(tmp_path / "ids"))
    root = users.folder(path)
    users.save("Anna", "graphite", root)
    profiles.create("Anna", path)
    theme.wear(app, users.theme("Anna", root))
    w = MainWindow(Engine({**profiles.load("Anna", path), "_simulate": True}))
    w.show()
    app.processEvents()
    try:
        assert not w._profile_changed() and w.profile_btn.text() == "Anna" and w.engine.session["experimenter"] == "Anna"
        assert [a.data() for a in w.theme_menu.actions() if a.isChecked()] == ["graphite"]
        monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: next(b.click() for b in box.buttons() if b.text() == answer))
        w._choose_theme("chalk")
        assert users.theme("Anna", root) == "chalk" and theme.worn() == "graphite"
        assert w.next_profile == ("Anna" if answer == "Open again now" else None)
        assert w.isVisible() == (answer != "Open again now")
        assert not profiles.load("Anna", path).get("theme")  # it is no setting of the setup
        if w.isVisible():
            assert [a.text() for a in w.checksum_menu.actions() if a.isChecked()] == ["BLAKE3"]
            next(a for a in w.checksum_menu.actions() if a.text() == "SHA-256").trigger()
            assert users.checksum("Anna", root) == "sha256" and users.theme("Anna", root) == "chalk" and not w._profile_changed()
            assert [a.text() for a in w.checksum_menu.actions() if a.isChecked()] == ["SHA-256"]
            _own_theme_in_the_menu(w, root, monkeypatch)
    finally:
        w._may_close = True
        w.close()
