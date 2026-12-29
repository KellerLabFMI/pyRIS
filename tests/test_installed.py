"""What an installed pyRIS does without a Python beside it: packages that are added later, its version, what is said without a command line."""

import hashlib
import importlib
import io
import json
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

from pyris import installed, main
from pyris.engine import added, own_process, report

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import prepare  # noqa: E402


def wheel(files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The folder packages/ of an installed pyRIS with two packages that can be added."""
    monkeypatch.setattr(added, "FOLDER", tmp_path)
    monkeypatch.setattr(added, "CHOICES", {"cam": ("Cameras of somebody", ("trycam", "trylib"))})
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "meta_path", list(sys.meta_path))
    files = {"trycam": wheel({"trycam-1.2.data/purelib/trycam/__init__.py": "from trylib import x", "trycam-1.2.dist-info/METADATA": "Name: trycam\nVersion: 1.2\n"}),
             "trylib": wheel({"trylib.py": "x = 7", "trylib-2.0.dist-info/METADATA": "Name: trylib\nVersion: 2.0\n"})}
    names = {"trycam": "trycam-1.2-py3-none-any.whl", "trylib": "trylib-2.0-py3-none-any.whl"}
    listed = {n: {"url": f"https://nowhere.invalid/{names[n]}", "sha256": hashlib.sha256(d).hexdigest(), "size": len(d)} for n, d in files.items()}
    (tmp_path / "list.json").write_text(json.dumps(listed))
    for n, d in files.items():
        (tmp_path / names[n]).write_bytes(d)
    yield tmp_path
    for n in names:
        sys.modules.pop(n, None)


def test_a_package_is_added_and_found(folder):
    added.use()
    with pytest.raises(ModuleNotFoundError, match="installer of pyRIS again and tick \"Cameras of somebody\""):
        importlib.import_module("trycam")
    old = folder / "trycam-1.1-py3-none-any"
    old.mkdir()
    assert added.main(["cam"]) == 0
    assert not old.exists() and "trylib is installed" in (folder / added.SAID).read_text()
    added.use()
    assert importlib.import_module("trycam").x == 7
    assert importlib.metadata.version("trycam") == "1.2"  # for the list of what a device needs
    assert not list(folder.glob("*.part")) and not list(folder.glob("*.download"))
    said = []
    added.add("cam", said.append)
    assert said == ["trycam is there already.", "trylib is there already."]


def test_a_wrong_file_is_not_installed(folder):
    (folder / "trycam-1.2-py3-none-any.whl").write_bytes(wheel({"trycam.py": "evil"}))
    assert added.main(["cam"]) == 1
    assert "checksum is different" in (folder / added.SAID).read_text() and not [d for d in folder.iterdir() if d.is_dir()]


def test_without_a_network_it_says_what_to_do(folder, monkeypatch):
    (folder / "trycam-1.2-py3-none-any.whl").unlink()

    def none(*_, **__):
        raise OSError("no network")
    monkeypatch.setattr("urllib.request.urlopen", none)
    with pytest.raises(RuntimeError, match="on another computer"):
        added.add("cam", lambda _: None)
    with pytest.raises(RuntimeError, match="There is no x"):
        added.add("x")


def test_how_to_get_a_missing_package(monkeypatch):
    assert added.how("pco", "uv sync") == "uv sync"
    monkeypatch.setattr(own_process, "packed", lambda: True)
    assert "tick" in added.how("genicam", "uv sync") and added.how("numpy", "uv sync") == "uv sync"


def test_what_is_added_later_is_in_the_lock_file_for_windows():
    listed = prepare.to_add()
    assert set(listed) == prepare.not_shipped()
    assert all(re.fullmatch("[0-9a-f]{64}", e["sha256"]) and e["url"].startswith("https://files.pythonhosted.org/") for e in listed.values())
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    asked = {re.match(r"[\w-]+", d)[0] for deps in extras.values() for d in deps}
    assert set(added.CHOICES) <= asked


def test_the_installer_offers_them_all():
    text = (ROOT / "packaging" / "pyris.iss").read_text(encoding="utf-8")
    for choice, (title, _) in added.CHOICES.items():
        assert f'Name: {choice}; Description: "{title}' in text and f"'{choice}'" in text


def test_version(tmp_path, monkeypatch, capsys):
    assert main.main(["--version"]) == 0 and "source code" in capsys.readouterr().out
    monkeypatch.setattr(added, "VERSION_FILE", tmp_path / "version.txt")
    (tmp_path / "version.txt").write_text("0.1.0rc1 84669ff184\n")
    monkeypatch.setattr(report, "commit", lambda: "84669ff184")
    assert installed.run(["--version"]) == 0 and capsys.readouterr().out.strip() == "0.1.0rc1 84669ff184"
    assert report._versions("")[0] == "Version of pyRIS: 84669ff184 (0.1.0rc1, installed)"


def test_what_is_said_without_a_command_line_goes_into_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr("faulthandler.enable", lambda *_, **__: None)
    monkeypatch.setattr(own_process, "without_command_line", False)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", None)
    own_process.begin(tmp_path / "logs")
    print("lost")
    print("a camera failed", file=sys.stderr)
    assert own_process.without_command_line
    sys.stderr.close()
    sys.stdout.close()
    assert (tmp_path / "logs" / own_process.SAID).read_text() == "a camera failed\n"


def test_every_part_can_be_loaded(monkeypatch):
    monkeypatch.setattr("pkgutil.walk_packages", lambda *_, **__: [])  # all of them: only in the installed program (packaging/try_installer.py)
    monkeypatch.setattr(added, "CHOICES", {"none": ("", ("no_such_package",))})
    assert installed.check() == 0


def test_a_licence_that_nobody_has_looked_at_stops_the_installer(tmp_path, monkeypatch):
    class Package:
        version, files = "1.0", ()

        def __init__(self, licence):
            self.metadata = type("About", (dict,), {"get_all": lambda self, key, other=None: other, "__missing__": lambda self, key: None})(Name="secret", License=licence)
    for licence in ("All rights reserved", "Proprietary", "GPL-2.0-only", ""):
        monkeypatch.setattr("importlib.metadata.distributions", lambda licence=licence: [Package(licence)])
        with pytest.raises(SystemExit, match="secret"):
            prepare.licences(tmp_path)


def test_what_is_kept_out_and_whose_licences_are_there():
    lock = {p["name"]: p["version"] for p in tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]}
    have = {f.name.lower() for f in (ROOT / "packaging" / "licences").glob("*.txt")}
    for name in prepare.OWN_TEXT:  # a new version of one of these needs its texts anew
        assert {f"{name}-{lock[name]}.txt", f"{name.replace('-', '_')}-{lock[name]}.txt"} & have
    assert prepare.kept_out("hdf5plugin/plugins/libh5sz.dll") and prepare.kept_out("imagecodecs/_heif.pyd")
    assert not prepare.kept_out("hdf5plugin/plugins/libh5zstd.dll") and not prepare.kept_out("libportaudio64bit.dll")


def test_licence_texts_that_the_list_names_are_in_git():
    """The installer takes from models/ only what is in git, and .gitignore leaves out most of that folder."""
    named = re.findall(r"`(models/[^`]*LICENSE[^`]*)`", (ROOT / "packaging" / "licences" / "SOURCES.md").read_text(encoding="utf-8"))
    files = subprocess.run(["git", "ls-files", "models"], cwd=ROOT, capture_output=True, text=True)
    if files.returncode:
        pytest.skip("not a git checkout")
    assert named and set(named) <= set(files.stdout.splitlines())
