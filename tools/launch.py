# /// script
# requires-python = ">=3.12"
# ///
"""What pyRIS.bat does, the file to double-click in the folder of pyRIS: brings pyRIS and lab-config up to date, then starts pyRIS.

    pyRIS.bat                   what follows goes to pyRIS, such as --rig rig2-2p
    pyRIS.bat --desktop-icon    puts an icon for it on the desktop, once for each Windows account
    pyRIS.bat --no-update       only starts

pyRIS.bat has a single line, because Windows goes on reading a .bat file while it runs, and the update may have changed it by then.
It also looks for uv where its installers put it, because Windows does not always name that folder in PATH, and says so if there is none.

pyRIS starts in any case. Without a network, or if anything goes wrong here, it is the installed version, and the start window says why. Nothing is updated while
a pyRIS is open or something is recorded on this computer, and nothing that was changed by hand is touched: only a clone without changes
is moved, and only forward. One that is on another branch, from a test for example, goes back to master; the branch stays in it. To start a branch: --no-update. If the packages of the new version cannot be installed, the version before is put back.

The packages are installed with the extras (pyproject.toml) that this computer has already. A lab chooses in its lab-config whether the update is made
always, after a question or never: update_at_start in rigs/lab.yaml.

It runs in an environment of its own (the three lines at the top are for uv), because that of pyRIS is changed here. So only the standard library is used."""

from __future__ import annotations

import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from pyris.engine import helpers  # noqa: E402  needs nothing but the standard library (tested)

WINDOWS = sys.platform == "win32"
SAID = "PYRIS_START"  # environment variable for pyRIS: [kind, words] about the update (engine/updated.py)
WAYS = ("always", "ask", "never")
BRANCHES = ("master", "main")
FETCH_S, GIT_S, SYNC_S = 20, 60, 1200  # the longest that each may take
QUIET = ("-c", "gc.auto=0", "-c", "maintenance.auto=false")  # git must not tidy up in the background while something is recorded


class Failed(Exception):
    """Why there is no update, in words for the user."""


# ------------------------------------------------------------------ other programs
def run(command, folder: Path, seconds: float, env: dict | None = None, show: bool = False) -> str:
    """What it printed. Failed with its last words, or if it takes too long. show: on the command line, in place of returning it."""
    with tempfile.TemporaryFile() as out:  # not a pipe: a program that git has started would keep it open after git was ended
        to = {} if show else {"stdout": out, "stderr": subprocess.STDOUT}
        try:
            p = subprocess.Popen([str(c) for c in command], cwd=folder, stdin=subprocess.DEVNULL, env=env, **to)
        except OSError as error:
            raise Failed(f"{Path(command[0]).stem} cannot be started ({error})") from None
        try:
            code = p.wait(seconds)
        except BaseException as error:  # also Ctrl+C
            if WINDOWS:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                p.kill()
            p.wait()
            if isinstance(error, subprocess.TimeoutExpired):
                raise Failed("there was no answer in time") from None
            raise
        out.seek(0)
        said = out.read().decode("utf-8", "replace").strip()
    if code:
        lines = said.splitlines()
        told = [x for x in lines if x.startswith(("fatal:", "error:"))] or lines[-1:]
        raise Failed(told[0] if told else f"{Path(command[0]).stem} ended with code {code}")
    return said


def find_git() -> str | None:
    """Also if Windows does not name it in PATH: Git for Windows was installed that way, or so recently that running programs do not know it yet."""
    found = shutil.which("git")
    if found or not WINDOWS:
        return found
    import winreg
    folders = []
    for where in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(where, r"SOFTWARE\GitForWindows") as key:  # written by its installer
                folders.append(winreg.QueryValueEx(key, "InstallPath")[0])
        except OSError:
            pass
    folders += [Path(os.environ[name], *more) for name, *more in (("ProgramFiles", "Git"), ("ProgramFiles(x86)", "Git"), ("LOCALAPPDATA", "Programs", "Git"))
                if os.environ.get(name)]
    # the one in cmd, because it also finds the ssh that comes with Git, which lab-config needs
    return next((str(file) for file in (Path(folder, "cmd", "git.exe") for folder in folders) if file.is_file()), None)


def git(folder: Path, *what, seconds: float = GIT_S) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "LC_ALL": "C"}  # nobody is asked for a password
    if "GIT_SSH_COMMAND" not in env and "GIT_SSH" not in env and what[0] == "fetch":
        try:
            ssh = git(folder, "config", "core.sshCommand")
        except Failed:
            ssh = "ssh"
        env["GIT_SSH_COMMAND"] = f"{ssh} -o BatchMode=yes -o ConnectTimeout=10"
    return run([find_git() or "git", *QUIET, *what], folder, seconds, env)


def sync(extras, offline: bool = False) -> None:
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # that of this script
    command = [os.environ.get("UV") or shutil.which("uv") or "uv", "sync", "--frozen", *(["--offline"] if offline else [])]
    run([*command, *(x for e in sorted(extras) for x in ("--extra", e))], ROOT, SYNC_S, env, show=True)


# ------------------------------------------------------------------ this computer
def python() -> Path:
    return ROOT / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def of_another_account() -> str:
    """The folder of the Python that .venv uses, if this account cannot reach it: uv keeps it in the profile of the account that installed pyRIS. uv would then
    build .venv anew, with a Python that the first account cannot reach."""
    try:
        home = re.search(r"^home\s*=\s*(.+)$", (ROOT / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8"), re.MULTILINE)
    except (OSError, UnicodeDecodeError):
        return ""
    return home[1].strip() if home and not os.path.isdir(home[1].strip()) else ""


def packages_folder() -> Path | None:
    return next(iter((ROOT / ".venv").glob("Lib/site-packages" if WINDOWS else "lib/python3*/site-packages")), None)


def busy() -> str:
    """Why nothing may be changed now, or an empty text."""
    if helpers.recording():
        return "something is recorded on this computer"
    if WINDOWS:  # Windows lets nobody write a program or a library that is in use. The library: a recording can go on after its window has gone (engine/alone.py)
        for file in (python(), *(packages_folder() or ROOT / ".venv").glob("numpy/_core/_multiarray_umath*.pyd")):
            try:
                with open(file, "r+b"):
                    pass
            except FileNotFoundError:
                pass
            except OSError:
                return "another pyRIS is open on this computer, or this Windows account may not change its folder"
    return ""


def installed() -> set[str]:
    folder = packages_folder()
    return {_plain(d.metadata["Name"] or "") for d in importlib.metadata.distributions(path=[str(folder)])} if folder else set()


def _plain(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def extras(there: set[str]) -> set[str]:
    """The extras of the present pyproject.toml whose packages are all there. Of packages that are only for one system, one is enough."""
    out = set()
    for name, needs in tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"].get("optional-dependencies", {}).items():
        always = [_plain(re.match(r"[\w.-]+", n)[0]) for n in needs if ";" not in n]
        some = [_plain(re.match(r"[\w.-]+", n)[0]) for n in needs if ";" in n]
        if there.issuperset(always) and (always or there.intersection(some)):
            out.add(name)
    return out


def lab_config() -> Path:
    return Path(os.environ.get("LAB_CONFIG") or ROOT.parent / "lab-config")


def way() -> str:
    """update_at_start of the lab. Read without a YAML library, which is not in the standard library."""
    copy = ROOT / "data" / "lab-config"  # of a lab-config on a file server (engine/lab_shared.py)
    for file in ((copy if (copy / "shared.json").is_file() else lab_config()) / "pyris/rigs/lab.yaml", ROOT / "rigs/lab.yaml"):
        try:
            found = re.search(r"^update_at_start:[ \t]*['\"]?(\w+)", file.read_text(encoding="utf-8"), re.MULTILINE)
        except (OSError, UnicodeDecodeError):
            continue
        if found:
            return found[1] if found[1] in WAYS else "never"
    return "always"


# ------------------------------------------------------------------ the update
def fetch(folder: Path) -> str:
    """Get what is new, without using it yet. The commit that is the newest."""
    if git(folder, "status", "--porcelain", "--untracked-files=no"):
        raise Failed("files in it were changed on this computer")
    if git(folder, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD":
        raise Failed("a certain version was chosen on this computer")
    git(folder, "fetch", "--quiet", "--no-tags", "origin", "HEAD", seconds=FETCH_S)  # the usual branch there, whatever it is called
    return git(folder, "rev-parse", "FETCH_HEAD")


def is_new(folder: Path, newest: str) -> int:
    return int(git(folder, "rev-list", "--count", f"HEAD..{newest}"))


def other_branch(folder: Path) -> str:
    """The branch that the clone is on, or an empty text if it is the usual one."""
    branch = git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    return "" if branch in BRANCHES else branch


def forward(folder: Path, newest: str) -> None:
    if branch := other_branch(folder):
        if int(git(folder, "rev-list", "--count", "HEAD", "--not", "--remotes", newest)):
            raise Failed(f"it is on the branch {branch}, with commits that are only on this computer")
        usual = next((b for b in BRANCHES if git(folder, "branch", "--list", b)), BRANCHES[0])
        if git(folder, "branch", "--list", usual) and int(git(folder, "rev-list", "--count", usual, "--not", newest)):
            raise Failed(f"there are commits in its {usual} that are only on this computer")
        git(folder, "checkout", "--quiet", "--no-track", "-B", usual, newest)
        return
    try:
        git(folder, "merge", "--ff-only", "--quiet", newest)
    except Failed as error:
        raise Failed("there are commits in it that are only on this computer" if "fast-forward" in str(error) else str(error)) from None


def version() -> str:
    try:
        return git(ROOT, "log", "-1", "--format=%cd (%h)", "--date=format-local:%d %B %Y, %H:%M")
    except Failed:
        return "not known"


def _unfinished() -> Path:
    """Tells the next start that the packages do not fit the code yet: the computer was switched off in the middle, for example."""
    return Path(git(ROOT, "rev-parse", "--absolute-git-dir")) / "pyris_update.json"


def update_pyris(newest: str) -> bool:
    """To this commit, with its packages. True: something is new. Failed: all is as it was."""
    note, branch = _unfinished(), other_branch(ROOT)
    try:
        kept = set(json.loads(note.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        kept = None
    if not is_new(ROOT, newest) and not branch and kept is None:
        return False
    before, there = git(ROOT, "rev-parse", "HEAD"), installed()
    old = extras(there) | (kept or set())
    note.write_text(json.dumps(sorted(old)), encoding="utf-8")
    try:
        forward(ROOT, newest)
    except Failed:
        note.unlink()
        raise
    names = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"].get("optional-dependencies", {})
    try:
        sync(old & set(names) | extras(there))  # the second: those that have another name now
    except (Failed, KeyboardInterrupt) as error:
        git(ROOT, *(("checkout", "--quiet", branch) if branch else ("reset", "--keep", before)))
        sync(old, offline=True)  # Failed: the note stays, and the next start tries again
        note.unlink()
        raise Failed(f"its packages could not be installed: {error or 'it was stopped'}") from None
    note.unlink()
    return True


def update(ask=input) -> tuple[str, str]:
    """(kind, words) for the start window."""
    how = way()
    if how == "never":
        return "idle", f"pyRIS is not updated at the start (update_at_start in lab-config). Version in use: {version()}."
    if why := busy():
        return "idle", f"No update now: {why}. Version in use: {version()}."
    if not find_git():
        return "warning", "pyRIS and lab-config were not updated: Git was not found on this computer. Is Git for Windows installed?"
    print("Looking for a new version of pyRIS and lab-config ...", flush=True)
    problems, back, lab = [], "", lab_config()
    with ThreadPoolExecutor(2) as both:
        new = both.submit(fetch, ROOT)
        new_lab = both.submit(fetch, lab) if (lab / ".git").exists() else None
    if new_lab:
        try:
            newest_lab, branch = new_lab.result(), other_branch(lab)
            forward(lab, newest_lab)
            if branch:
                back += f"\nlab-config was on the branch {branch}, and is back on the usual one."
        except Failed as error:
            problems.append(f"lab-config was not updated: {error}.")
    done = False
    try:
        newest = new.result()
        n, branch = is_new(ROOT, newest), other_branch(ROOT)
        on = f"pyRIS is on the branch {branch}. " if branch else ""
        if (n or branch) and how == "ask" and not _yes(ask, f"{on}There is a new version of pyRIS ({n} changes). Update now? [Y/n] "):
            problems.append(f"{on}There is a new version of pyRIS, which was not wanted now.")
        else:
            if n or branch:
                print("Updating pyRIS ...", flush=True)
            done = update_pyris(newest)
            if branch:
                back = f"\nIt was on the branch {branch}, and is back on the usual one." + back
    except Failed as error:
        problems.append(f"pyRIS was not updated: {error}.")
    if problems:
        return "warning", "\n".join([*problems, f"Version in use: {version()}."]) + back
    return "ok", f"pyRIS {'was updated' if done else 'is up to date'}: version of {version()}.{back}"


def _yes(ask, question: str) -> bool:
    try:
        return ask(question).strip().lower() in ("", "y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


class _Alone:
    """Two that are started at the same time, by a double click too many: the second waits until the first has finished its update."""

    def __enter__(self):
        self.file = open(ROOT / ".venv" / "pyris_update.lock", "a+b")
        until = time.monotonic() + SYNC_S
        while time.monotonic() < until:
            try:
                if WINDOWS:
                    import msvcrt
                    self.file.seek(0)
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                time.sleep(0.3)
        return self

    def __exit__(self, *_):
        self.file.close()


# ------------------------------------------------------------------ the icon, and the start
ICON = """$ErrorActionPreference = 'Stop'
$file = Join-Path ([Environment]::GetFolderPath('Desktop')) 'pyRIS.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($file)
$s.TargetPath = $env:PYRIS_ICON_STARTS
$s.Arguments = $env:PYRIS_ICON_ARGUMENTS
$s.WorkingDirectory = $env:PYRIS_ICON_FOLDER
$s.IconLocation = $env:PYRIS_ICON_PICTURE
$s.Description = 'Brings pyRIS up to date and starts it'
$s.Save()
Write-Output $file"""


def desktop_icon(more) -> int:
    if not WINDOWS:
        print("The icon can only be made on Windows.")
        return 1
    env = {**os.environ, "PYRIS_ICON_STARTS": str(ROOT / "pyRIS.bat"), "PYRIS_ICON_ARGUMENTS": subprocess.list2cmdline(more), "PYRIS_ICON_FOLDER": str(ROOT),
           "PYRIS_ICON_PICTURE": str(ROOT / "src/pyris/gui/logo/pyris.ico")}
    try:
        print(f"Made: {run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ICON], ROOT, 60, env)}")
    except Failed as error:
        print(f"The icon could not be made: {error}")
        return 1
    return 0


def main(given) -> int:
    given = list(given)
    if "--desktop-icon" in given:
        given.remove("--desktop-icon")
        return desktop_icon(given)
    if not python().is_file():
        print("The packages of pyRIS are not installed yet: uv sync, with the extras for this setup (README.md).")
        return 1
    if folder := of_another_account():
        print(f"pyRIS cannot start with this Windows account: the Python that it was installed with cannot be reached ({folder}).\n"
              "Sign in with the account that pyRIS was installed with. Do not run uv sync here: pyRIS would then stop working for that account.")
        return 1
    env = {k: v for k, v in os.environ.items() if k not in (SAID, "VIRTUAL_ENV")}
    if "--no-update" in given:
        given.remove("--no-update")
    else:
        try:
            with _Alone():
                said = update()
        except KeyboardInterrupt:
            said = "warning", "The update was stopped."
        except Exception as error:  # whatever it is, it must not keep anybody from recording
            said = "warning", f"pyRIS was not updated: {error or type(error).__name__}."
        print(said[1], flush=True)
        env[SAID] = json.dumps(said)
    try:
        return subprocess.call([str(python()), "-m", "pyris.main", *given], cwd=ROOT, env=env)  # not 0: pyRIS.bat leaves its window open, with the reason
    except KeyboardInterrupt:
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
