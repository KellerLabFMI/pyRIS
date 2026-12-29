"""The PIN of a user, an option of the lab that is off at first (user_pin in lab.yaml). What the file server refuses: test_rights.py."""

import zipfile

import pytest
import yaml

from pyris.engine import config, profiles, rights, users, userzip, viewing
from pyris.engine.config import save_overrides, save_session
from pyris.engine.rights import NotYours


def switch(on) -> None:
    users.LAB_FILE.write_text(yaml.safe_dump({"user_pin": on}), encoding="utf-8")


@pytest.fixture(autouse=True)
def with_pins(own_users):
    switch(True)


@pytest.fixture
def rig(tmp_path):
    p = tmp_path / "a.yaml"
    p.write_text(yaml.safe_dump({"file_prefix": "a", "save_folder": str(tmp_path / "rec"), "records_folder": str(tmp_path / "records"), "min_free_disk_gb": 0,
                                 "lost_frames_folder": str(tmp_path / "lost"), "test_stack_id_folder": str(tmp_path / "ids")}), encoding="utf-8")
    return p


@pytest.fixture
def anna(rig):
    """She has a PIN and a profile, and the program was started again since."""
    root = users.folder(rig)
    users.save("Anna", "carbon", root, pin="2580")
    profiles.create("Anna", rig)
    users.save("Bert", "chalk", root)
    rights._entered.clear()
    return root


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


# ------------------------------------------------------------------ the option
def test_it_is_off_until_a_lab_switches_it_on(own_users, private_settings, monkeypatch):
    assert config.read_yaml(config.REPO_ROOT / "rigs" / "lab.yaml")["user_pin"] is False  # as pyRIS is given to everybody
    for value in (False, None, "no", "true", 1):
        switch(value)
        assert not rights.pins()
    users.LAB_FILE.unlink()
    assert not rights.pins()
    users.LAB_FILE.write_text("user_pin: [", encoding="utf-8")  # damaged: nobody is kept from working
    assert not rights.pins()
    monkeypatch.setattr(users, "LAB_FILE", config.REPO_ROOT / "rigs" / "lab.yaml")
    file = private_settings / "pyris" / "rigs" / "lab.yaml"
    file.parent.mkdir(parents=True)
    file.write_text("user_pin: true\n", encoding="utf-8")
    assert rights.pins()


def test_switched_off_a_pin_protects_nothing_and_is_kept(anna, rig, capsys, monkeypatch):
    from pyris import main
    from pyris.engine import lab_shared
    assert rights.asks("Anna", anna)
    switch(False)
    assert not rights.asks("Anna", anna) and not rights.why_not("Anna", anna)
    cfg = profiles.load("Anna", rig)
    save_overrides(cfg, {"file_prefix": "mine"})
    users.save("Anna", "chalk", anna)
    assert profiles.load("Anna", rig)["file_prefix"] == "mine" and users.theme("Anna", anna) == "chalk"
    monkeypatch.setattr(lab_shared, "start", lambda: None)
    assert main.main(["--remove-pin", "Anna"]) == 0 and "not used here" in capsys.readouterr().out
    switch(True)
    assert rights.asks("Anna", anna) and rights.enter("Anna", anna, "2580")


def test_switched_off_no_window_has_anything_of_it(app, anna, rig, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.engine.engine import Engine
    from pyris.gui import pin_dialog
    from pyris.gui import profile_dialog as pd
    from pyris.gui.main_window import MainWindow
    monkeypatch.setattr(pin_dialog.AskPin, "exec", lambda d: pytest.fail("asked for a PIN"))

    def seen(window):
        window.show()
        app.processEvents()
        return " ".join(w.text() for w in window.findChildren(QtWidgets.QLabel) if w.isVisible()) + str(
            [e.toolTip() for e in window.findChildren(QtWidgets.QLineEdit) if e.isVisible()])
    for on in (True, False):
        switch(on)
        new = pd.NewUser(None, rig, preview=False)
        assert ("PIN" in seen(new)) == on
        new.deleteLater()
    d = pd.ProfileDialog(rig)
    d._fill_users("Anna")
    assert "PIN" not in d.user_info.text() and pin_dialog.ask_pin(d, "Anna", anna)
    d.deleteLater()
    w = MainWindow(Engine({**profiles.load("Anna", rig), "_simulate": True}))
    try:
        assert "PIN" not in seen(w) and not w.pin_action.isVisible() and w.profile_btn.text() == "Anna" and w.update_action.isEnabled()
    finally:
        w._may_close = True
        w.close()


# ------------------------------------------------------------------ the PIN
def test_without_the_pin_nothing_of_the_user_changes(anna, rig):
    files = {p: p.read_bytes() for p in anna.rglob("*.yaml")}
    assert "2580" not in (anna / "Anna" / "user.yaml").read_text(encoding="utf-8")
    cfg = profiles.load("Anna", rig)  # open to everybody
    for do in (lambda: profiles.save("Anna", cfg, None), lambda: profiles.save("Anna/opto", cfg, None), lambda: profiles.delete("Anna", rig),
               lambda: users.save("Anna", "chalk", anna), lambda: users.save("Anna", None, anna, pin=""), lambda: users.delete_user("Anna", anna)):
        with pytest.raises(NotYours):
            do()
    assert files == {p: p.read_bytes() for p in anna.rglob("*.yaml")}
    profiles.save("Bert", cfg, None)
    assert not rights.enter("Anna", anna, "0000") and not rights.enter("Anna", anna, "") and rights.enter("anna", anna, "2580")
    users.save("Anna", "chalk", anna)
    assert rights.pin_of("Anna", anna) and users.theme("Anna", anna) == "chalk"  # the PIN stays
    rights.only("Bert", anna)  # somebody else is opened
    assert rights.asks("Anna", anna)
    rights.enter("Anna", anna, "2580")
    file = anna / "Anna" / "user.yaml"
    file.write_text(file.read_text(encoding="utf-8") + "more: [1, 2]\n", encoding="utf-8")
    users.save("Anna", None, anna, pin="")
    assert yaml.safe_load(file.read_text(encoding="utf-8"))["more"] == [1, 2]  # of another version
    rights.only("", anna)
    assert not rights.why_not("Anna", anna) and users.theme("Anna", anna) == "chalk"


def test_a_pin_has_digits_and_a_damaged_one_is_none(anna):
    for bad in ("123", "abcd", "1234567890123", "12 34"):
        with pytest.raises(ValueError):
            users.save("Bert", None, anna, pin=bad)
    file = anna / "Bert" / "user.yaml"
    for bad in (1234, "1$2$3", ["x"]):
        file.write_text(yaml.safe_dump({"name": "Bert", "theme": "chalk", "pin": bad}), encoding="utf-8")
        assert not rights.asks("Bert", anna)


def test_changes_of_a_protected_profile_hold_until_the_program_ends(anna, rig):
    cfg = profiles.load("Anna", rig)
    file = anna / "Anna" / "a" / "Standard.yaml"
    before = file.read_bytes()
    save_overrides(cfg, {"file_prefix": "mine"})
    save_session(cfg)
    assert file.read_bytes() == before and profiles.load("Anna", rig)["file_prefix"] == "mine" and "until pyRIS is closed" in profiles.not_kept(cfg)
    rights.enter("Anna", anna, "2580")
    profiles.settle("Anna", rig)
    assert yaml.safe_load(file.read_text(encoding="utf-8"))["config"]["file_prefix"] == "mine" and not profiles.not_kept(cfg) and not profiles._only_here


def test_choices_of_the_data_viewer_are_not_kept_for_somebody_else(anna, rig):
    cfg = {**profiles.load("Anna", rig), "_users": str(anna)}
    viewing.take(cfg)
    cfg["display"]["responses"] = {"changed": True}
    viewing.keep(cfg)
    assert not viewing.file_of(cfg).exists()
    rights.enter("Anna", anna, "2580")
    viewing.keep(cfg)
    assert viewing.file_of(cfg).exists()


def test_a_changed_setup_reaches_profiles_with_a_pin(anna, rig):
    data = profiles.read("Anna", rig)
    data["config"]["file_prefix"] = "new"
    profiles.rewrite("Anna", data, rig)
    assert profiles.load("Anna", rig)["file_prefix"] == "new"
    rights.may_only_read(anna, ["Anna"])  # it would only come back from there
    data["config"]["file_prefix"] = "newer"
    profiles.rewrite("Anna", data, rig)
    assert profiles.load("Anna", rig)["file_prefix"] == "new"


def test_the_pin_is_taken_away_on_the_command_line(own_users, capsys, monkeypatch):
    from pyris import main
    from pyris.engine import lab_shared
    monkeypatch.setattr(lab_shared, "start", lambda: None)
    users.save("Anna", "carbon", own_users, pin="2580")
    rights._entered.clear()
    assert main.main(["--remove-pin", "anna"]) == 0 and not rights.pin_of("Anna", own_users) and users.theme("Anna", own_users) == "carbon"
    assert main.main(["--remove-pin", "Anna"]) == 0 and "has no PIN" in capsys.readouterr().out
    assert main.main(["--remove-pin", "Carl"]) == 1


def test_start_window_asks_once(app, own_users, monkeypatch):
    from pyris import rigs
    from pyris.gui import pin_dialog
    from pyris.gui import profile_dialog as pd
    known = rigs.rigs()
    users.save("Anna", "carbon", own_users, pin="2580")
    profiles.create("Anna", known["rig1-wf-2c"].path)
    rights._entered.clear()
    asked = []

    def answer(press):
        def run(d):
            asked.append(d.user)
            press(d)
            return d.result()
        monkeypatch.setattr(pin_dialog.AskPin, "exec", run)
    d = pd.ProfileDialog(known["rig1-wf-2c"].path, rigs=known.values(), simulate=True)
    d._fill_users("Anna")
    assert "protected by a PIN" in d.user_info.text()

    def wrong_then_cancel(box):
        box.edit.setText("1111")
        box._check()
        assert "not the PIN" in box.problem.text() and not box.edit.text()
        box.reject()
    answer(wrong_then_cancel)
    d._next()
    assert d.steps.currentIndex() == 0
    answer(lambda box: box.without_btn.click())
    d._next()
    assert d.steps.currentIndex() == 1 and not d.guard.isHidden() and d.open_btn.isEnabled() and not d.new_btn.isEnabled() and not d.delete_btn.isEnabled()
    d.choose("rig2-2p")  # nothing there yet, and nothing can be made
    assert not d.open_btn.isEnabled() and "your own user" in d.info.text()
    d._back()
    answer(lambda box: (box.edit.setText("2580"), box._check()))
    d._next()
    assert d.guard.isHidden() and d.open_btn.isEnabled() and len(asked) == 3
    d._back()
    d._next()
    assert len(asked) == 3
    d.deleteLater()


def test_window_with_a_protected_profile(app, anna, rig, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.engine.engine import Engine
    from pyris.gui import base_window, pin_dialog
    from pyris.gui.main_window import MainWindow
    w = MainWindow(Engine({**profiles.load("Anna", rig), "_simulate": True}))
    w.show()
    app.processEvents()
    file = anna / "Anna" / "a" / "Standard.yaml"
    before = file.read_bytes()
    try:
        assert w.profile_btn.text() == "Anna (protected)" and not w.update_action.isEnabled() and not w.theme_menu.isEnabled() and w.pin_action.text() == "Enter PIN…"
        w.cfg["file_prefix"] = "mine"
        monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: pytest.fail("closing asks nothing"))
        assert w._keep_changes() and "protected" in w._profile_told and file.read_bytes() == before
        monkeypatch.setattr(base_window, "ask_whose", lambda parent, root, not_of, new_user: "Bert")
        w._save_as_profile()  # a copy for Bert, who has nothing here yet
        assert w.cfg["_profile"] == "Bert" and profiles.load("Bert", rig)["file_prefix"] == "mine" and file.read_bytes() == before
        assert profiles.load("Bert", rig)["session_info"]["experimenter"] == "Bert" == w.engine.session["experimenter"]
        assert w.profile_btn.text() == "Bert" and w.update_action.isEnabled() and w.pin_action.text() == "Set a PIN…"
        w.cfg["_profile"] = "Anna"
        monkeypatch.setattr(pin_dialog.AskPin, "exec", lambda d: (d.edit.setText("2580"), d._check()))
        w._pin()
        assert w.update_action.isEnabled() and w.pin_action.text() == "Change PIN…"
        w._update_profile()
        assert profiles.load("Anna", rig)["file_prefix"] == "mine"
    finally:
        w._may_close = True
        w.close()


def test_import_over_a_user_with_a_pin_and_export_without_it(anna, tmp_path):
    file = tmp_path / "anna.zip"
    userzip.export("Anna", anna, file)
    bundle = userzip.read(file)
    of_all, _ = userzip.of_user(bundle, lambda name, t: "", ["carbon"])
    kept = rights.pin_of("Anna", anna)
    with zipfile.ZipFile(file) as z:
        assert not any(kept in z.read(n).decode() or "pin:" in z.read(n).decode() for n in z.namelist())
    before = (anna / "Anna" / users.USER_FILE).read_bytes()
    with pytest.raises(NotYours):
        userzip.bring(bundle, "Anna", anna, of_all, [])
    assert (anna / "Anna" / users.USER_FILE).read_bytes() == before
    rights.enter("Anna", anna, "2580")
    userzip.bring(bundle, "Anna", anna, of_all, [])
    assert rights.pin_of("Anna", anna) == kept
