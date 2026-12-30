"""A signed lab-config: only what an admin has signed is used, and there is always a signed version to go on with."""

import json
import os
import shutil
import sys
import threading

import pytest
import yaml
from PySide6 import QtWidgets
from test_lab_config import PATH, RIG, app, computers, filled_in, server  # noqa: F401  (fixtures)

from pyris.engine import accounts, config, helpers, lab_admin, lab_shared, lab_signing, lab_trust, rights
from pyris.gui import lab_admin_dialog
from pyris.gui.lab_admin_dialog import LabAdminDialog

WORDS = "a few words in a row"
PLACE = lab_trust.place  # the real one: the fixture own_trust gives every test another


@pytest.fixture(autouse=True)
def quick(monkeypatch, tmp_path):
    """Keys that take no time, and an administrator who enters the password at once."""
    monkeypatch.setattr(lab_signing, "KDF", {"iterations": 1, "lanes": 1, "memory_cost": 64})
    monkeypatch.setattr(accounts, "common", lambda: tmp_path)

    def administrator(command):
        assert os.system(command if sys.platform == "win32" else f"({command})") == 0
    monkeypatch.setattr(lab_trust, "_as_administrator", administrator)


@pytest.fixture
def key(own_trust):
    """key(name): the file with the key of another admin."""
    def make(name):
        file = own_trust / f"{name}.json"
        lab_signing.make_key(name, WORDS, file)
        return file
    return make


@pytest.fixture
def lab(server):  # noqa: F811
    """The common folder, signed by Anna, and checked on this computer."""
    filled_in(server)
    lab_signing.make_key("Anna", WORDS)
    sign(server)
    lab_shared.choose(str(server))
    switch_on(server)
    assert lab_shared.checked() and lab_shared.state()[0] == "ok" and computers() == ("pc-1",)
    return server


def sign(folder, **more):
    return lab_admin.sign(lab_admin.look(folder), WORDS, **more)


def switch_on(folder):
    seen = lab_admin.to_trust(folder)
    lab_trust.install(lab_trust.prepare(seen.before, seen.files, seen.folder))
    start()


def start():
    """pyRIS is started again."""
    config._shared = None
    lab_shared.start()


def wiped():
    """Somebody deletes all that an ordinary user can delete here."""
    shutil.rmtree(config.LAB_COPY / "signed")


# ------------------------------------------------------------------ on one computer
def test_without_the_switch_nothing_is_checked(server):  # noqa: F811
    file = filled_in(server)
    lab_signing.make_key("Anna", WORDS)
    sign(server)
    lab_shared.choose(str(server))
    filled_in(server, "PC-22")
    start()
    assert not lab_shared.checked() and computers() == ("pc-22",) and lab_shared.state()[0] == "ok" and config.SIGNED not in os.environ
    assert file.is_file()


def test_a_change_counts_once_it_is_signed(lab):
    filled_in(lab, "PC-22")
    start()
    assert computers() == ("pc-1",)
    kind, words = lab_shared.state()
    assert kind == "warning" and "without the signature" in words and "Anna" in words and "rigs/rig1-wf-2c/rig.yaml" in words
    seen = lab_admin.look(lab)
    assert list(seen.changes) == [f"rigs/{RIG}/rig.yaml"] and "-  - PC-1" in seen.changes[f"rigs/{RIG}/rig.yaml"] and "+  - PC-22" in seen.changes[f"rigs/{RIG}/rig.yaml"]
    sign(lab)
    start()
    assert computers() == ("pc-22",) and lab_shared.state()[0] == "ok"


@pytest.mark.parametrize("spoil", ("new file", "file gone", "no signature", "damaged", "empty", "wrong signature", "not an object"))
def test_whatever_is_wrong_the_last_signed_version_goes_on(lab, spoil):
    signature = lab / "pyris" / lab_signing.FILE
    if spoil == "new file":
        filled_in(lab, "PC-9", "rig4-2p")
    elif spoil == "file gone":
        filled_in(lab, "PC-9", "rig4-2p")
        sign(lab)
        start()
        (lab / "pyris/rigs/rig4-2p/rig.yaml").unlink()
    elif spoil == "no signature":
        signature.unlink()
    elif spoil == "wrong signature":  # the changed file with a right checksum
        file = filled_in(lab, "PC-22")
        data = json.loads(signature.read_text(encoding="utf-8"))
        what = json.loads(data["files"]["text"])
        what["files"][f"rigs/{RIG}/rig.yaml"] = lab_signing.digest("a.yaml", file.read_bytes())
        data["files"]["text"] = json.dumps(what)
        signature.write_text(json.dumps(data), encoding="utf-8")
        assert lab_admin.look(lab).changes  # an admin sees the change all the same
    else:
        signature.write_text({"damaged": '{"lists": [', "empty": "", "not an object": "[1]"}[spoil], encoding="utf-8")
    start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning"
    assert not config.private_missing(PATH)  # the setup can record
    sign(lab)
    start()
    assert lab_shared.state()[0] == "ok"


def test_an_older_signed_version_is_not_taken_over(lab, tmp_path):
    shutil.copytree(lab, tmp_path / "old")
    filled_in(lab, "PC-22")
    sign(lab)
    start()
    shutil.rmtree(lab)
    shutil.copytree(tmp_path / "old", lab)
    start()
    assert computers() == ("pc-22",) and lab_shared.state()[0] == "warning" and "older version" in lab_shared.state()[1]
    assert lab_admin.look(lab).problem and lab_admin.look(lab).changes  # an admin who wants the old one back signs it
    sign(lab)
    start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "ok"


def test_the_copy_on_this_computer_is_checked_too(lab, tmp_path):
    filled_in(lab, "PC-22")
    sign(lab)
    start()
    lab.rename(tmp_path / "gone")
    start()
    assert computers() == ("pc-22",) and "not reached" in lab_shared.state()[1]
    file = config.private_file(PATH)
    file.write_text(yaml.safe_dump({"rig": {"computers": ["PC-EVIL"]}}), encoding="utf-8")
    start()
    assert computers() == ("pc-1",)  # the version signed before
    wiped()
    start()
    assert computers() == ("pc-1",) and lab_shared.checked()  # the one that the administrator has put there
    (tmp_path / "gone").rename(lab)
    start()
    assert computers() == ("pc-22",) and lab_shared.state()[0] == "ok"


def test_nothing_is_taken_over_while_something_is_recorded(lab, monkeypatch):
    filled_in(lab, "PC-22")
    sign(lab)
    monkeypatch.setattr(helpers, "recording", lambda: True)
    start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "idle" and "recorded" in lab_shared.state()[1]
    monkeypatch.setattr(helpers, "recording", lambda: False)
    assert lab_shared.look() and computers() == ("pc-22",)


def test_a_slow_server_does_not_hold_up_the_start(lab, monkeypatch):
    go, read = threading.Event(), lab_shared._read
    monkeypatch.setattr(lab_shared, "_read", lambda *a: go.wait(30) and read(*a))
    config._shared = None
    lab_shared.start(0.05)
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning"
    go.set()
    assert lab_shared._asked.done.wait(30) and lab_shared.look() and lab_shared.state()[0] == "ok"


@pytest.mark.parametrize("what", (b"{", b"[]", b'{"admin_list": "{}", "files": {}}', b'{"admin_list": 1}'))
def test_a_damaged_list_of_the_administrator_stops_no_setup(lab, what):
    lab_trust.place().write_bytes(what)
    start()
    assert not lab_shared.checked() and computers() == ("pc-1",) and lab_shared.state()[0] == "warning" and "unchecked" in lab_shared.state()[1]


def test_only_a_signed_lab_config_can_be_chosen(lab, tmp_path):
    other = tmp_path / "other"
    filled_in(other, "PC-EVIL")
    not_fixed(lab)
    with pytest.raises(ValueError, match="an admin has signed"):
        lab_shared.choose(str(other))
    assert config.shared_lab() == str(lab) and computers() == ("pc-1",)
    lab_shared.choose("")
    assert computers() == ("pc-1",) and config.shared_lab() == ""


def test_a_folder_named_by_the_environment_is_checked_too(lab, tmp_path, monkeypatch):
    not_fixed(lab)
    filled_in(tmp_path / "other", "PC-EVIL")
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path / "other"))
    monkeypatch.setenv(config.SIGNED, str(tmp_path / "other" / "pyris"))
    start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning"
    monkeypatch.setenv("LAB_CONFIG", str(lab))
    start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "ok"


# ------------------------------------------------------------------ the folder
def not_fixed(lab):
    """The file of the administrator as it was before the folder was in it."""
    data = json.loads(lab_trust.place().read_bytes())
    assert data.pop("folder") == str(lab.resolve()) == lab_shared.fixed()
    lab_trust.place().write_text(json.dumps(data), encoding="utf-8")
    start()
    assert lab_shared.checked() and not lab_shared.fixed()


@pytest.mark.parametrize("how", ("environment", "environment of the program", "shared.json", "no shared.json", "damaged shared.json"))
def test_only_the_folder_of_the_administrator_counts(lab, tmp_path, monkeypatch, how):
    shutil.copytree(lab, tmp_path / "mine")
    choice = config.LAB_COPY / "shared.json"
    if how == "environment":
        monkeypatch.setenv("LAB_CONFIG", str(tmp_path / "mine"))
    elif how == "environment of the program":
        monkeypatch.setenv(config.FIXED, str(tmp_path / "mine"))
    elif how == "no shared.json":
        choice.unlink()
    else:
        choice.write_text(json.dumps({"folder": str(tmp_path / "mine")}) if how == "shared.json" else "{", encoding="utf-8")
    filled_in(lab, "PC-22")
    sign(lab)
    start()
    assert computers() == ("pc-22",) and lab_shared.state()[0] == "ok" and lab_shared.original() == lab.resolve()


def test_a_fixed_folder_is_moved_by_the_administrator_only(lab, tmp_path):
    new = tmp_path / "new"
    shutil.copytree(lab, new)
    for other in (str(new), str(tmp_path / "nothing")):
        with pytest.raises(ValueError, match="fixed on this computer"):
            lab_shared.choose(other)
    lab_shared.choose(str(lab))  # the same is no change
    lab_shared.choose("")
    assert lab_shared.original() == lab.resolve() and lab_shared.state()[0] == "ok"
    switch_on(new)
    filled_in(new, "PC-22")
    sign(new)
    start()
    assert computers() == ("pc-22",) and lab_shared.original() == new.resolve()
    shutil.rmtree(lab)
    lab_trust.install(None)  # the new one stays the choice without the check, too
    start()
    assert not lab_shared.checked() and not lab_shared.fixed() and config.shared_lab() == str(new.resolve()) and computers() == ("pc-22",)
    lab_shared.choose("")
    assert config.shared_lab() == ""


def test_a_fixed_folder_that_is_not_reached_stops_no_setup(lab, tmp_path):
    lab.rename(tmp_path / "gone")
    start()
    assert computers() == ("pc-1",) and not config.private_missing(PATH) and lab_shared.state()[0] == "warning" and "not reached" in lab_shared.state()[1]
    assert not lab_shared.look_again()
    with pytest.raises((OSError, ValueError)):
        lab_shared.choose("")
    assert computers() == ("pc-1",) and lab_shared.checked()


def test_the_lab_config_beside_pyris_can_be_the_fixed_one(server, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.delenv("LAB_CONFIG", raising=False)
    monkeypatch.setattr(config, "LAB_REPO", str(server.resolve()))  # an absolute path takes the place of the one beside pyRIS
    filled_in(server)
    lab_signing.make_key("Anna", WORDS)
    sign(server)
    shutil.copytree(server, tmp_path / "mine")
    lab_shared.choose(str(tmp_path / "mine"))
    switch_on(server)
    assert config.shared_lab() == "" and lab_shared.original() == server.resolve() and computers() == ("pc-1",) and lab_shared.state()[0] == "ok"
    filled_in(server, "PC-22")
    sign(server)
    lab_shared.choose("")
    assert computers() == ("pc-22",) and not (config.LAB_COPY / "shared.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="a link needs rights there")
def test_a_link_is_not_what_is_fixed(lab, tmp_path):
    (tmp_path / "link").symlink_to(lab)
    switch_on(tmp_path / "link")
    assert lab_shared.fixed() == str(lab.resolve())
    lab_shared.choose(str(tmp_path / "link"))
    assert lab_shared.state()[0] == "ok"


# ------------------------------------------------------------------ before a setup is opened
def test_the_version_in_use_is_looked_at_again(lab):
    assert not lab_shared.look_again()
    file = config.private_file(PATH)
    file.write_text(yaml.safe_dump({"rig": {"computers": ["PC-EVIL"]}}), encoding="utf-8")
    assert lab_shared.look_again() and computers() == ("pc-1",) and lab_shared.state()[0] == "ok" and not lab_shared.look_again()
    wiped()
    assert lab_shared.look_again() and computers() == ("pc-1",)


@pytest.mark.parametrize("spoil", ("a file", "no data folder"))
def test_signatures_are_checked_also_where_nothing_can_be_written(lab, spoil):
    wiped()
    if spoil == "a file":
        (config.LAB_COPY / "signed").write_text("", encoding="utf-8")
    else:
        shutil.rmtree(config.LAB_COPY)
        config.LAB_COPY.write_text("", encoding="utf-8")
    filled_in(lab, "PC-EVIL")
    start()
    assert lab_shared.checked() and computers() == ("pc-1",) and lab_shared.state()[0] == "warning"
    shutil.rmtree(config.private_folder().parents[1])


def test_a_settings_file_outside_rigs(lab, tmp_path):
    file = tmp_path / "own.yaml"
    file.write_text("save_folder: data", encoding="utf-8")
    assert "--simulate" in lab_shared.only_simulated(file) and not lab_shared.only_simulated(PATH)
    lab_trust.install(None)
    start()
    assert not lab_shared.only_simulated(file)


def test_the_program_refuses_it_and_opens_it_simulated(app, lab, tmp_path, monkeypatch, capsys):  # noqa: F811
    from pyris import main, rigs
    import pyqtgraph  # noqa: F401  (before the next line: it keeps the QApplication that it finds when it is loaded)
    monkeypatch.setattr(QtWidgets, "QApplication", lambda *a: app)
    monkeypatch.setattr("labstyle.apply_style", lambda app: None)
    monkeypatch.setattr("pyris.gui.base_window.tell_unexpected_errors", lambda: None)
    monkeypatch.setattr("pyris.gui.report_window.offer_crash", lambda: None)

    def load_class(name, window=False):
        raise KeyboardInterrupt  # far enough
    monkeypatch.setattr(rigs, "load_class", load_class)
    file = tmp_path / "rig.yaml"
    file.write_text("save_folder: data", encoding="utf-8")
    with pytest.raises(SystemExit):
        main.main(["--config", str(file), "--profile", ""])
    assert "outside rigs/" in capsys.readouterr().err
    with pytest.raises(KeyboardInterrupt):
        main.main(["--config", str(file), "--profile", "", "--simulate"])
    lab_trust.install(None)
    with pytest.raises(KeyboardInterrupt):  # nothing is different without the check
        main.main(["--config", str(file), "--profile", ""])


def test_what_pyris_enters_waits_for_an_admin(lab):
    copy = config.private_file(PATH)
    file = lab_shared.original_file(copy)
    lab_shared.write(copy, "rig: {computers: [PC-3]}\n", file.read_bytes())
    assert "PC-3" in file.read_text(encoding="utf-8") and computers() == ("pc-1",) and "once an admin has signed" in lab_shared.state()[1]
    sign(lab)
    start()
    assert computers() == ("pc-3",)


def test_switched_off_again(lab):
    filled_in(lab, "PC-22")
    lab_trust.install(None)
    start()
    assert not lab_shared.checked() and computers() == ("pc-22",) and lab_trust.read() is None


# ------------------------------------------------------------------ admins
def test_a_new_admin_counts_everywhere_and_a_removed_one_no_more(lab, key):
    bert = key("Bert")
    filled_in(lab, "PC-2")
    with pytest.raises(ValueError, match="not an admin"):
        sign(lab, key_file=bert)
    anna, new = lab_signing.my_admin(), lab_signing.my_admin(bert)
    assert lab_signing.admin_of(new.line) == new
    sign(lab, admins=(anna, new))
    start()  # nobody has to tell this computer
    filled_in(lab, "PC-3")
    sign(lab, key_file=bert)
    start()
    assert computers() == ("pc-3",) and lab_shared.signed().by == "Bert"
    before = (lab / "pyris" / lab_signing.FILE).read_bytes()
    sign(lab, admins=(anna,))
    start()
    filled_in(lab, "PC-EVIL")
    with pytest.raises(ValueError, match="not an admin"):
        sign(lab, key_file=bert)
    # Bert goes on from the list that still had Bert on it
    files = {**lab_admin.look(lab).files, lab_signing.FILE: before}
    old = lab_signing.statement(before, None)
    data = lab_signing.sign(files, old, lab_signing.open_key(WORDS, bert), new, (new,))
    (lab / "pyris" / lab_signing.FILE).write_bytes(data)
    start()
    assert computers() == ("pc-3",) and lab_shared.state()[0] == "warning"


def test_nobody_can_put_themselves_on_the_list(lab, key):
    eve = key("Eve")
    signature = lab / "pyris" / lab_signing.FILE
    data = json.loads(signature.read_text(encoding="utf-8"))
    admins = [vars(lab_signing.my_admin()), vars(lab_signing.my_admin(eve))]
    data["lists"].append(lab_signing._doc(lab_signing.open_key(WORDS, eve), lab_signing.my_admin(eve), {"kind": "admins", "version": 2, "admins": admins}))
    signature.write_text(json.dumps(data), encoding="utf-8")
    start()
    assert lab_shared.state()[0] == "warning" and [a.name for a in lab_admin.look(lab).admins] == ["Anna"]
    sign(lab)  # Anna's next signature does not take Eve in
    start()
    assert [a.name for a in lab_shared.signed().admins] == ["Anna"] and lab_shared.state()[0] == "ok"


def test_a_lab_config_of_strangers_does_not_count(lab, key):
    eve = key("Eve")
    filled_in(lab, "PC-EVIL")
    (lab / "pyris" / lab_signing.FILE).unlink()
    seen = lab_admin.look(lab)
    data = lab_signing.sign(seen.files, None, lab_signing.open_key(WORDS, eve), lab_signing.my_admin(eve))
    (lab / "pyris" / lab_signing.FILE).write_bytes(data)
    start()
    assert computers() == ("pc-1",) and "not the one that this computer knows" in lab_shared.state()[1]


def test_all_keys_are_lost(lab, own_trust):
    lab_signing.key_file().rename(own_trust / "lost.json")
    lab_signing.make_key("Clara", WORDS)
    filled_in(lab, "PC-22")
    with pytest.raises(ValueError, match="not an admin"):
        sign(lab)
    sign(lab, anew=True)
    start()
    assert computers() == ("pc-1",)  # until the administrator of the computer says so
    switch_on(lab)
    assert computers() == ("pc-22",) and lab_shared.signed().by == "Clara"
    filled_in(lab, "PC-23")
    sign(lab)
    start()
    assert computers() == ("pc-23",)


def test_the_list_needs_different_people_and_the_one_who_signs(lab, key):
    anna, bert = lab_signing.my_admin(), lab_signing.my_admin(key("Bert"))
    for admins in ((bert,), (anna, anna), (anna, lab_signing.Admin("anna", bert.key))):
        with pytest.raises(ValueError):
            sign(lab, admins=admins)
    assert not lab_admin.look(lab).problem


# ------------------------------------------------------------------ keys
def test_the_key_needs_its_password_and_is_never_replaced():
    file = lab_signing.key_file()
    for name, password in (("Anna", "short"), ("", WORDS), ("a\nb", WORDS)):
        with pytest.raises(ValueError):
            lab_signing.make_key(name, password)
    assert not file.exists() and lab_signing.my_admin() is None
    anna = lab_signing.make_key("Anna", WORDS)
    assert lab_signing.my_admin() == anna and (sys.platform == "win32" or file.stat().st_mode & 0o77 == 0)
    with pytest.raises(ValueError, match="not the password"):
        lab_signing.open_key(WORDS + "x")
    with pytest.raises(ValueError, match="already a key"):
        lab_signing.make_key("Anna", WORDS)
    for wrong in ("", "Anna", "ssh-ed25519 AAAA Anna", "ssh-rsa AAAAB3NzaC1yc2E= Anna", anna.line.rsplit(" ", 1)[0]):
        with pytest.raises(ValueError):
            lab_signing.admin_of(wrong)


def test_the_real_strength_of_the_password(monkeypatch):
    monkeypatch.undo()
    assert lab_signing.KDF["memory_cost"] >= 2 ** 16 and lab_signing.KDF["iterations"] >= 3


def test_line_ends_of_git_change_nothing(lab):
    file = lab / "pyris/rigs" / RIG / "rig.yaml"
    unix = file.read_bytes().replace(b"\r\n", b"\n")
    for text in (unix, unix.replace(b"\n", b"\r\n")):
        file.write_bytes(text)
        assert not lab_admin.look(lab).problem
    assert lab_signing.digest("a.sys", b"1\r\n2") != lab_signing.digest("a.sys", b"1\n2")  # in a program they would


def test_a_file_that_changes_while_it_is_signed(lab, monkeypatch):
    filled_in(lab, "PC-22")
    seen = lab_admin.look(lab)
    filled_in(lab, "PC-EVIL")
    with pytest.raises(ValueError, match="somebody else at the same time"):
        lab_admin.sign(seen, WORDS)
    start()
    assert computers() == ("pc-1",) and lab_shared.state()[0] == "warning"


# ------------------------------------------------------------------ the command line, for a clone from GitHub
def test_signing_on_the_command_line(lab):
    said = []
    assert lab_admin.check_here(str(lab), said.append) == 0 and "Fingerprint" in said[-1]
    filled_in(lab, "PC-22")
    assert lab_admin.check_here(str(lab), said.append) == 1
    assert lab_admin.sign_here(str(lab), said.append, lambda _: "") == 1 and "+  - PC-22" in "".join(said)
    assert lab_admin.sign_here(str(lab), said.append, lambda _: "another password") == 1 and "not the password" in said[-1]
    assert lab_admin.look(lab).problem
    assert lab_admin.sign_here(str(lab), said.append, lambda _: WORDS) == 0 and lab_admin.check_here(str(lab), said.append) == 0
    assert lab_admin.check_here(str(lab / "nothing"), said.append) == 1


def test_no_program_answers_in_place_of_a_person(lab, monkeypatch):
    said = []
    filled_in(lab, "PC-22")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    assert lab_admin.sign_here(str(lab), said.append) == 1 and "typed by the admin" in said[-1]


# ------------------------------------------------------------------ rights
def test_who_may_write_on_windows():
    usual = "D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)"
    assert rights.open_groups(usual) == []
    assert rights.open_groups(usual + "(A;OICI;0x1301bf;;;AU)") == ["Authenticated Users"]
    assert rights.open_groups("D:(A;;FA;;;WD)(A;OICI;FRFW;;;BU)(D;;FA;;;AU)") == ["Everyone", "Users"]
    assert rights.open_groups("D:(A;;0x1301bf;;;S-1-5-21-1-2-3-513)(A;;FRFX;;;WD)(A;;LC;;;BU)") == ["Domain Users", "Users"]
    assert rights.open_groups("D:(A;;FR;;;WD)S:(AU;SAFA;FA;;;WD)") == []


def test_everybody_can_write_there(lab):
    if sys.platform == "win32":
        assert os.system(f'icacls "{lab / "pyris"}" /grant *S-1-1-0:(OI)(CI)M >nul') == 0
    else:
        (lab / "pyris").chmod(0o755)
        assert lab_admin.rights_there(lab)[0] != "warning"
        (lab / "pyris").chmod(0o777)
    kind, words = lab_admin.rights_there(lab)
    assert kind == "warning" and words.startswith("Every")


def test_the_file_of_the_administrator_is_in_a_place_of_the_system(monkeypatch):
    monkeypatch.setattr(lab_trust, "place", PLACE)
    monkeypatch.setenv("ProgramFiles", "elsewhere")
    place = lab_trust.place()
    assert place.parent.name == ("pyRIS lab-config" if sys.platform == "win32" else "pyris") and place.name == lab_trust.NAME
    assert place.is_absolute() and "elsewhere" not in str(place) and str(place) in lab_trust.commands(None)


# ------------------------------------------------------------------ the window
@pytest.fixture
def window(app, server, monkeypatch):  # noqa: F811
    filled_in(server)
    lab_shared.choose(str(server))
    monkeypatch.setattr(lab_admin_dialog.LabAdminDialog, "_sure", lambda *a: True)

    def make():
        d = LabAdminDialog(None, server)
        settle(d)
        return d
    return make


def settle(d):
    assert d._ask is None or d._ask.done.wait(30)
    while d._ask is not None:
        assert d._ask.done.wait(30)
        d._answer()


def test_from_the_first_key_to_a_checked_computer(window, server, key):  # noqa: F811
    d = window()
    assert "Not signed yet" in d.state.text() and not d.sign_btn.isEnabled() and not d.make.isHidden()
    d.name.setText("Anna")
    d.first.setText(WORDS)
    d.second.setText(WORDS + "x")
    d.make_btn.click()
    assert "differ" in d.msg.text() and lab_signing.my_admin() is None
    d.second.setText(WORDS)
    d.make_btn.click()
    settle(d)
    assert lab_signing.my_admin().name == "Anna" and d.make.isHidden() and not d.first.text()
    assert d.names.count() == 1 and "PC-1" in d.text.toPlainText()
    d.password.setText(WORDS)
    d.sign_btn.click()
    settle(d)
    assert "Signed by Anna" in d.state.text() and "only one admin" in d.few.text() and not d.password.text() and d.names.count() == 0
    d.other.setText(lab_signing.my_admin(key("Bert")).line)
    d.add_btn.click()
    assert d.list.count() == 2 and "once you have signed" in d.few.text()
    d.password.setText(WORDS)
    d.sign_btn.click()
    settle(d)
    assert [a.name for a in d.seen.admins] == ["Anna", "Bert"]
    d.on_btn.click()
    settle(d)
    assert lab_shared.checked() and d.on_btn.text() == "Renew" and "Fingerprint" in d.print.text() and d.by_hand.isHidden()
    filled_in(server, "PC-22")
    d.look()
    settle(d)
    assert "Not signed as it is" in d.state.text() and "PC-22" in d.text.toPlainText()
    d.password.setText(WORDS)
    d.sign_btn.click()
    settle(d)
    assert computers() == ("pc-22",)
    d.off_btn.click()
    settle(d)
    assert not lab_shared.checked() and lab_trust.read() is None
    d.close()


def test_the_window_shows_and_moves_the_fixed_folder(app, lab, tmp_path, monkeypatch):  # noqa: F811
    from pyris.gui.lab_config_dialog import LabConfigDialog
    said, new = [], tmp_path / "new"
    monkeypatch.setattr(lab_admin_dialog.LabAdminDialog, "_sure", lambda self, title, words, yes: said.append(words) or True)
    shutil.copytree(lab, new)
    c = LabConfigDialog()
    assert c.edit.text() == str(lab.resolve()) and "fixed" in c.msg.text() and c.edit.isEnabled()
    c.edit.setText(str(new))
    c.use_btn.click()
    assert "Renew" in c.msg.text() and lab_shared.fixed() == str(lab.resolve()) and c.result() == 0
    d = LabAdminDialog(c, new)
    settle(d)
    assert str(lab.resolve()) in d.here.text()
    d.on_btn.click()
    settle(d)
    assert "Folder until now" in said[-1] and str(new.resolve()) in said[-1] and lab_shared.fixed() == str(new.resolve()) and str(new.resolve()) in d.here.text()
    not_fixed(new)
    d._show_here()
    assert "not fixed yet" in d.here.text()
    d.close()
    c.close()


def test_without_the_administrator_password_there_is_the_command(window, server, monkeypatch):  # noqa: F811
    lab_signing.make_key("Anna", WORDS)
    sign(server)
    do = lab_trust._as_administrator

    def declined(command):
        raise lab_trust.Declined("The administrator password was not entered.")
    monkeypatch.setattr(lab_trust, "_as_administrator", declined)
    d = window()
    d.on_btn.click()
    settle(d)
    assert not lab_shared.checked() and not d.by_hand.isHidden() and "not entered" in d.msg.text() and str(lab_trust.place()) in d.command.text()
    do(lab_trust.commands(d._new))  # an administrator runs it
    d.again_btn.click()
    settle(d)
    assert lab_shared.checked() and d.by_hand.isHidden()
    d.on_btn.click()
    settle(d)
    left = d._new
    assert left.is_file()
    d.reject()
    assert not left.exists()  # nothing stays behind


def test_every_control_there_says_what_it_does(window):
    from test_hover_texts import wrong
    d = window()
    d.show()
    for k in range(3):
        d.tabs.setCurrentIndex(k)
        QtWidgets.QApplication.processEvents()
        assert wrong(d) == []
    d.close()


def test_no_admin_is_named_in_a_report(lab):
    from pyris.engine import report
    assert "Anna" in lab_shared.state()[1] and "Anna" in report.names_here()


def test_the_owner_of_a_key_is_not_named_in_a_report():
    """Also before they are an admin of a lab-config."""
    from pyris.engine import report
    lab_signing.make_key("Zora Example", WORDS)
    assert "Zora Example" in report.names_here()
    lab_signing.key_file().write_text("{", encoding="utf-8")
    assert "Zora Example" not in report.names_here()
