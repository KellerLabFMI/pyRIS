"""Who may change the files of a user: whoever has the PIN, and a Windows account that the file server allows to write there. Two accounts on one computer."""

import json
import os
import stat
import time

import pytest
import yaml

from pyris.engine import accounts, alone, profiles, rights, users, viewing
from pyris.engine.config import save_overrides, save_session
from pyris.engine.rights import NotYours
from pyris.engine.users import Sync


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


# ------------------------------------------------------------------ rights on the file server
@pytest.fixture
def two(tmp_path, monkeypatch):
    """Two Windows accounts, each with a pyRIS of its own, and a server on which each may only write in one folder. This is done by hand here: tests may run
    as somebody who is allowed everything."""
    server = tmp_path / "nas"
    server.mkdir()
    pcs = {n: Sync(tmp_path / n, server) for n in ("Anna", "Bert")}
    now = [""]
    write, move = users.write_bytes, users.replace

    def refuse(file):
        if file.is_relative_to(server) and file.relative_to(server).parts[0] != now[0]:
            raise PermissionError(13, "Access is denied", str(file))
    monkeypatch.setattr(users, "write_bytes", lambda file, data: (refuse(file), write(file, data))[1])
    monkeypatch.setattr(users, "replace", lambda new, file: (refuse(file), move(new, file))[1])
    monkeypatch.setattr(Sync, "_may_write", staticmethod(lambda file: file.relative_to(server).parts[0] == now[0]))

    def sync(who):
        now[0] = who
        return pcs[who].sync()
    return pcs, sync, server


def put(root, rel, value, saved="2026-12-28 10:00:00"):
    file = root / rel
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump({"saved": saved, "value": value}), encoding="utf-8")


def value(root, rel):
    file = root / rel
    return yaml.safe_load(file.read_text(encoding="utf-8"))["value"] if file.exists() else None


OF_ANNA, OF_BERT = "Anna/rig1/Standard.yaml", "Bert/rig1/Standard.yaml"


def test_each_writes_only_in_the_own_folder(two):
    pcs, sync, server = two
    put(pcs["Anna"].local, OF_ANNA, 1), put(pcs["Bert"].local, OF_BERT, 1)
    assert sync("Anna") and sync("Bert") and sync("Anna")
    assert all(value(root, rel) == 1 for root in (server, *(p.local for p in pcs.values())) for rel in (OF_ANNA, OF_BERT))
    assert pcs["Bert"].only_read == {"Anna"} and "only read" in rights.why_not("Anna", pcs["Bert"].local) and not rights.why_not("Bert", pcs["Bert"].local)
    assert Sync(pcs["Bert"].local, server).only_read == {"Anna"}  # known at the next start, also without the server
    with pytest.raises(NotYours):
        users.save("Anna", "chalk", pcs["Bert"].local)
    put(pcs["Bert"].local, OF_ANNA, "by hand"), put(pcs["Bert"].local, OF_BERT, 2)
    assert sync("Bert") and value(server, OF_BERT) == 2 and value(server, OF_ANNA) == value(pcs["Bert"].local, OF_ANNA) == 1
    kept = list((pcs["Bert"].local / "Anna" / ".replaced").rglob("*.yaml"))
    assert len(kept) == 1 and "by hand" in kept[0].read_text(encoding="utf-8") and pcs["Bert"].taken_back == [OF_ANNA]
    put(pcs["Anna"].local, OF_ANNA, 3)
    assert sync("Anna") and sync("Bert") and value(pcs["Bert"].local, OF_ANNA) == 3
    users.delete(pcs["Anna"].local / OF_ANNA, pcs["Anna"].local)
    assert sync("Anna") and sync("Bert") and value(server, OF_ANNA) is value(pcs["Bert"].local, OF_ANNA) is None
    assert {p.name for p in server.iterdir()} == {"Anna", "Bert"}  # what was deleted is in the folder of the user too
    assert users.names(server) == ["Bert"]


def test_a_refused_user_does_not_hold_up_the_others(two):
    pcs, sync, server = two
    said = []
    pcs["Bert"].say = lambda level, text: said.append(level)
    put(pcs["Bert"].local, "Aaron/user.yaml", 1), put(pcs["Bert"].local, OF_BERT, 1)
    assert sync("Bert") and value(server, OF_BERT) == 1 and pcs["Bert"].refused == {"Aaron"} and not (server / "Aaron" / "user.yaml").exists()
    assert sync("Bert") and said == ["WARN"] and value(pcs["Bert"].local, "Aaron/user.yaml") == 1  # told once, and it stays here
    pcs["Aaron"] = pcs["Bert"]  # the rights were corrected
    assert sync("Aaron") and value(server, "Aaron/user.yaml") == 1 and not pcs["Bert"].refused


def test_other_errors_of_the_server_still_end_the_round(two, monkeypatch):
    pcs, sync, server = two
    put(pcs["Anna"].local, OF_ANNA, 1)
    monkeypatch.setattr(users, "write_bytes", lambda file, data: (_ for _ in ()).throw(OSError("the network has gone")))
    assert not sync("Anna") and "network" in pcs["Anna"].error


def test_a_file_that_may_not_be_written_is_known_without_changing_it(tmp_path):
    file = tmp_path / "user.yaml"
    file.write_text("a: 1", encoding="utf-8")
    before = file.stat().st_mtime_ns
    assert Sync._may_write(file) and file.stat().st_mtime_ns == before and Sync._may_write(tmp_path / "gone.yaml")
    file.chmod(stat.S_IREAD)
    try:
        if not hasattr(os, "geteuid") or os.geteuid():  # root may write everything
            assert not Sync._may_write(file)
    finally:
        file.chmod(stat.S_IREAD | stat.S_IWRITE)


# ------------------------------------------------------------------ two accounts on one computer
def test_a_setup_that_another_account_has_open_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "_folder", lambda: tmp_path)
    monkeypatch.setattr(accounts, "_told", {})
    accounts.say_open("rig1")
    assert len(list(tmp_path.iterdir())) == 1 and not accounts.open_elsewhere("rig1")  # this program itself
    other = tmp_path / "1 rig1.json"
    other.write_text(json.dumps({"setup": "rig1", "account": "somebody"}), encoding="utf-8")
    assert "Windows account somebody" in accounts.open_elsewhere("rig1") and not accounts.open_elsewhere("rig2")
    os.utime(other, (time.time() - 60,) * 2)  # it has ended without saying so
    assert not accounts.open_elsewhere("rig1")
    other.write_text("{", encoding="utf-8")
    assert not accounts.open_elsewhere("rig1")
    accounts.say_closed("rig1")
    assert not list(tmp_path.glob(f"{os.getpid()} *"))


def test_an_old_stop_does_not_end_a_new_recording(tmp_path, monkeypatch):
    monkeypatch.setattr(alone, "FOLDER", tmp_path)

    class Gone:
        pid = 4711

        def is_alive(self):
            return False
    monkeypatch.setattr(alone.mp, "parent_process", Gone)
    alone.stop(4711)  # left behind, for a program that had this number before
    os.utime(tmp_path / "4711.stop", (time.time() - 3600,) * 2)
    a = alone.Alone("Board")
    a.gone = True
    assert not a.stop_asked
    alone.stop(4711)
    assert a.stop_asked
