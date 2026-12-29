"""pyRIS.bat and tools/launch.py: with real git clones, and a stand-in for uv."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pyris.engine import updated, users

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("launch", ROOT / "tools" / "launch.py")
launch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launch)

TOML = """[project]
name = "pyris"
[project.optional-dependencies]
{card} = ["nifpga"]
ball-mouse = ["pyvisa>=1", "PyVISA_py"]
windows-board = ["mcculw>=1; sys_platform == 'win32'", "uldaq; sys_platform != 'win32'"]
"""


def git(folder, *what):
    return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *what], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


def commit(folder, **files):
    for name, text in files.items():
        (folder / name.replace("__", ".")).write_text(text, encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-m", "change")
    return git(folder, "rev-parse", "HEAD")


def origin(folder):
    folder.mkdir()
    git(folder, "init", "-b", "master")
    return folder


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """pyRIS and lab-config on a server, and their clones on a computer with the packages of the FPGA card."""
    class Pc:
        server, lab_server = origin(tmp_path / "server"), origin(tmp_path / "lab-server")
        root, lab = tmp_path / "pc" / "pyRIS", tmp_path / "pc" / "lab-config"
        synced = []
        fails = False
    pc = Pc()
    pc.first = commit(pc.server, pyproject__toml=TOML.format(card="card"), code__py="1", __gitignore=".venv")
    commit(pc.lab_server, a__txt="1")
    for a, b in ((pc.server, pc.root), (pc.lab_server, pc.lab)):
        git(tmp_path, "clone", str(a), str(b))
    packages = pc.root / ".venv" / ("Lib/site-packages" if os.name == "nt" else "lib/python3.12/site-packages")
    for name in ("nifpga", "numpy"):
        (packages / f"{name}-1.0.dist-info").mkdir(parents=True)
        (packages / f"{name}-1.0.dist-info" / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
    pc.packages = packages

    def sync(extras, offline=False):
        pc.synced.append((sorted(extras), offline))
        if pc.fails and not offline:
            raise launch.Failed("no network")
    monkeypatch.setattr(launch, "ROOT", pc.root)
    monkeypatch.setattr(launch, "sync", sync)
    monkeypatch.setattr(launch.helpers, "recording", lambda: False)
    monkeypatch.delenv("LAB_CONFIG", raising=False)
    pc.at = lambda folder=pc.root: git(folder, "rev-parse", "HEAD")
    return pc


def test_nothing_new(pc):
    kind, words = launch.update()
    assert kind == "ok" and "up to date" in words and not pc.synced


def test_both_are_updated_and_the_extras_stay(pc):
    new = commit(pc.server, code__py="2")
    lab = commit(pc.lab_server, a__txt="2")
    kind, words = launch.update()
    assert kind == "ok" and "was updated" in words and new[:7] in words
    assert (pc.at(), pc.at(pc.lab)) == (new, lab)
    assert pc.synced == [(["card"], False)]
    assert launch.update()[1].startswith("pyRIS is up to date") and len(pc.synced) == 1


def test_an_extra_with_a_new_name(pc):
    commit(pc.server, pyproject__toml=TOML.format(card="digitizer"))
    launch.update()
    assert pc.synced == [(["digitizer"], False)]


def test_the_default_branch_gets_another_name(pc):
    git(pc.server, "branch", "-m", "master", "main")
    new = commit(pc.server, code__py="2")
    assert launch.update()[0] == "ok" and pc.at() == new


def test_the_version_before_comes_back_if_its_packages_cannot_be_installed(pc):
    commit(pc.server, code__py="2")
    pc.fails = True
    kind, words = launch.update()
    assert kind == "warning" and "no network" in words
    assert pc.at() == pc.first and pc.synced == [(["card"], False), (["card"], True)]
    assert git(pc.root, "status", "--porcelain") == ""


def test_an_update_that_was_cut_off_is_finished(pc, monkeypatch):
    new = commit(pc.server, code__py="2")

    def off(*_, **__):
        raise SystemExit
    with monkeypatch.context() as m:
        m.setattr(launch, "sync", off)
        with pytest.raises(SystemExit):
            launch.update()
    (pc.packages / "nifpga-1.0.dist-info" / "METADATA").unlink()  # uv was in the middle of it
    (pc.packages / "nifpga-1.0.dist-info").rmdir()
    assert pc.at() == new
    assert launch.update()[0] == "ok" and pc.synced == [(["card"], False)]
    launch.update()
    assert len(pc.synced) == 1


def test_no_network(pc):
    pc.server.rename(pc.server.with_name("away"))
    pc.lab_server.rename(pc.lab_server.with_name("lab-away"))
    kind, words = launch.update()
    assert kind == "warning" and "pyRIS was not updated" in words and "lab-config was not updated" in words and pc.first[:7] in words


def test_without_git(pc, monkeypatch):
    monkeypatch.setattr(launch, "find_git", lambda: None)
    kind, words = launch.update()
    assert kind == "warning" and "Git was not found" in words and "in use" not in words
    monkeypatch.setattr(launch.helpers, "recording", lambda: True)
    monkeypatch.setenv("PATH", "")
    assert launch.update()[1].endswith("Version in use: not known.")


@pytest.mark.skipif(os.name != "nt", reason="Git for Windows")
def test_git_is_found_without_path(pc, monkeypatch, tmp_path):
    new, lab = commit(pc.server, code__py="2"), commit(pc.lab_server, a__txt="2")
    with monkeypatch.context() as m:
        m.setenv("PATH", str(Path(os.environ["SystemRoot"]) / "System32"))
        assert launch.shutil.which("git") is None and Path(launch.find_git()).is_file()
        assert launch.update()[0] == "ok"
        said = tmp_path / "ssh.txt"
        launch.git(pc.lab, "config", "core.sshCommand", f"ssh -E '{said.as_posix()}'")
        with pytest.raises(launch.Failed):  # no such computer, but the ssh of Git has looked for it
            launch.git(pc.lab, "fetch", "ssh://git@no-such-computer.invalid/a")
        assert "no-such-computer" in said.read_text()
    assert (pc.at(), pc.at(pc.lab)) == (new, lab)


def test_only_lab_config_fails(pc):
    new = commit(pc.server, code__py="2")
    pc.lab_server.rename(pc.lab_server.with_name("lab-away"))
    kind, words = launch.update()
    assert kind == "warning" and "pyRIS was not" not in words and pc.at() == new


def test_changes_on_this_computer_stay(pc):
    commit(pc.server, code__py="2")
    (pc.root / "code.py").write_text("mine")
    kind, words = launch.update()
    assert kind == "warning" and "changed on this computer" in words
    assert (pc.root / "code.py").read_text() == "mine" and pc.at() == pc.first


def test_from_a_branch_of_github_back_to_the_usual_one(pc):
    git(pc.server, "checkout", "-b", "trial")
    tried = commit(pc.server, code__py="tried")
    git(pc.server, "checkout", "master")
    new, lab = commit(pc.server, other__py="2"), commit(pc.lab_server, a__txt="2")
    git(pc.root, "fetch", "origin")
    git(pc.root, "checkout", "--no-track", "-b", "my-trial", "origin/trial")
    git(pc.lab, "checkout", "-b", "old")
    pc.fails = True
    assert "no network" in launch.update()[1] and pc.at() == tried and git(pc.root, "rev-parse", "--abbrev-ref", "HEAD") == "my-trial"
    pc.fails = False
    kind, words = launch.update()
    assert kind == "ok" and "It was on the branch my-trial" in words
    assert (pc.at(), pc.at(pc.lab)) == (new, lab) and git(pc.root, "rev-parse", "--abbrev-ref", "HEAD") == "master"
    assert git(pc.root, "rev-parse", "my-trial") == tried  # it can be looked at again
    git(pc.root, "pull", "--ff-only")
    assert launch.update()[1].startswith("pyRIS is up to date") and "branch" not in launch.update()[1]


def test_a_branch_without_anything_new(pc):
    git(pc.root, "checkout", "-b", "trial")
    kind, words = launch.update()
    assert kind == "ok" and "branch trial" in words and pc.at() == pc.first and git(pc.root, "rev-parse", "--abbrev-ref", "HEAD") == "master"


def test_own_commits_stay(pc):
    commit(pc.server, code__py="2")
    own = commit(pc.root, other__py="mine")
    assert "only on this computer" in launch.update()[1] and pc.at() == own
    git(pc.root, "checkout", "-b", "trial")
    assert "branch trial, with commits" in launch.update()[1] and pc.at() == own
    git(pc.root, "checkout", "-b", "from-github", "origin/master")
    assert "commits in its master" in launch.update()[1] and git(pc.root, "rev-parse", "--abbrev-ref", "HEAD") == "from-github"
    git(pc.root, "checkout", "--detach", pc.first)
    assert "a certain version was chosen" in launch.update()[1] and pc.at() == pc.first
    assert not pc.synced


def test_not_while_something_is_recorded(pc, monkeypatch):
    commit(pc.server, code__py="2")
    monkeypatch.setattr(launch.helpers, "recording", lambda: True)
    assert "recorded" in launch.update()[1] and pc.at() == pc.first


@pytest.mark.skipif(os.name != "nt", reason="Windows keeps a running program from being written")
def test_not_while_pyris_is_open(pc):
    import shutil
    launch.python().parent.mkdir()
    shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "ping.exe", launch.python())
    assert not launch.busy()
    p = subprocess.Popen([str(launch.python()), "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        assert "open" in launch.busy()
    finally:
        p.kill()
        p.wait()


def test_the_file_to_double_click_may_be_changed_while_it_runs():
    text = (ROOT / "pyRIS.bat").read_text(encoding="ascii").strip()
    assert "\n" not in text and text.endswith("& exit /b") and "tools\\launch.py" in text


@pytest.mark.skipif(os.name != "nt", reason="a .bat file")
def test_uv_is_found_without_path(tmp_path):
    import shutil
    folder, home = tmp_path / "with a space", tmp_path / "home"
    (folder / "tools").mkdir(parents=True)
    shutil.copy(ROOT / "pyRIS.bat", folder)
    (folder / "tools" / "launch.py").write_text("import sys; print('started with', sys.argv[1:])")
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = {**os.environ, "PATH": f"{system};C:\\Some (x86)\\folder", "USERPROFILE": str(home), "LOCALAPPDATA": str(home), "UV_PYTHON": sys.executable}

    def start():
        return subprocess.run([str(system / "cmd.exe"), "/c", str(folder / "pyRIS.bat"), "--rig", "x"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    p = start()
    assert "uv was not found" in p.stdout and "started" not in p.stdout
    (home / ".local" / "bin").mkdir(parents=True)
    shutil.copy(os.environ.get("UV") or shutil.which("uv"), home / ".local" / "bin" / "uv.exe")
    p = start()
    assert p.returncode == 0 and "started with ['--rig', 'x']" in p.stdout, p.stdout + p.stderr


def test_the_lab_decides(pc):
    new = commit(pc.server, code__py="2")
    file = pc.lab / "pyris" / "rigs" / "lab.yaml"
    file.parent.mkdir(parents=True)
    file.write_text("update_at_start: never  # for now\n")
    assert "not updated at the start" in launch.update()[1] and pc.at() == pc.first
    file.write_text("update_at_start: ask\n")
    assert "not wanted" in launch.update(ask=lambda _: "n")[1] and pc.at() == pc.first
    assert launch.update(ask=lambda _: "")[0] == "ok" and pc.at() == new


def test_the_setting_of_this_repository_is_read(monkeypatch, tmp_path):
    monkeypatch.setenv("LAB_CONFIG", str(tmp_path))
    assert "update_at_start: always" in (ROOT / "rigs/lab.yaml").read_text(encoding="utf-8") and launch.way() == "always"


def test_extras_with_packages_for_one_system(pc):
    assert launch.extras({"nifpga", "pyvisa"}) == {"card"}
    assert launch.extras({"pyvisa", "pyvisa-py", "uldaq"}) == {"ball-mouse", "windows-board"}


def test_a_program_that_does_not_answer_is_ended(tmp_path):
    with pytest.raises(launch.Failed, match="no answer in time"):
        launch.run([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, 0.5)


def test_only_the_standard_library_is_needed():
    """The environment of the script has nothing else."""
    code = f"import runpy; runpy.run_path({str(ROOT / 'tools' / 'launch.py')!r})"
    p = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_pyris_starts_whatever_happens(pc, monkeypatch):
    launch.python().parent.mkdir(parents=True, exist_ok=True)
    launch.python().touch()
    started = []

    def broken():
        raise RuntimeError("something odd")
    monkeypatch.setattr(launch, "update", broken)
    monkeypatch.setattr(launch.subprocess, "call", lambda command, cwd, env: started.append((command, env)) or 0)
    assert launch.main(["--rig", "x"]) == 0
    command, env = started[0]
    assert command[1:] == ["-m", "pyris.main", "--rig", "x"]
    monkeypatch.setenv(updated.SAID, env[launch.SAID])
    assert launch.SAID == updated.SAID and updated.state() == ("warning", "pyRIS was not updated: something odd.")
    launch.main(["--no-update"])
    assert launch.SAID not in started[1][1]


def test_installed_with_another_windows_account(pc, monkeypatch, capsys):
    commit(pc.server, code__py="2")
    launch.python().parent.mkdir(parents=True, exist_ok=True)
    launch.python().touch()
    monkeypatch.setattr(launch.subprocess, "call", lambda *_, **__: 0)
    cfg = pc.root / ".venv" / "pyvenv.cfg"
    cfg.write_text(f"home = {pc.root / 'not-to-be-reached'}\nversion_info = 3.12\n")
    assert launch.main([]) == 1 and "not-to-be-reached" in capsys.readouterr().out and not pc.synced and pc.at() == pc.first
    cfg.write_text(f"home = {pc.root}\n")
    assert launch.main([]) == 0


def test_what_the_start_window_shows(monkeypatch, tmp_path):
    from PySide6 import QtWidgets
    from pyris.gui.profile_dialog import ProfileDialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app
    monkeypatch.setenv(updated.SAID, json.dumps(["warning", "pyRIS was not updated: a reason."]))
    d = ProfileDialog(tmp_path / "rig.yaml")
    assert d.update_info.text() == "pyRIS was not updated: a reason."
    monkeypatch.delenv(updated.SAID)
    assert not hasattr(ProfileDialog(tmp_path / "rig.yaml"), "update_info")


def test_names_of_new_users(monkeypatch, tmp_path):
    lab = tmp_path / "lab.yaml"
    monkeypatch.setattr(users, "LAB_FILE", lab)
    monkeypatch.setattr(users, "private_file", lambda _: None)
    lab.write_text("")
    assert users.new_name().wrong("Anna Smith") == ""
    lab.write_text("user_names: {called: Institute user name, example: smitanna, pattern: '[a-z][a-z0-9]{2,7}'}")
    rule = users.new_name()
    assert rule.wrong("smitanna") == "" and "Institute user name" in rule.wrong("Anna")
    assert rule.wrong("") and rule.wrong("smitanna2") and rule.wrong("anna smi")
    lab.write_text("user_names: {only: [smitanna, leeb]}")
    assert users.new_name().wrong("leeb") == "" and "list" in users.new_name().wrong("other")
    lab.write_text("user_names: {pattern: '['}")
    assert users.new_name().wrong("Anna") == ""
