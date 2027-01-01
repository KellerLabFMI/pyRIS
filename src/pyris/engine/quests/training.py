"""What is behind the page Training: starts and ends the training of the networks of Quests on this computer, and knows how far all of them are.

The training itself is a program of its own, tools/quests/trainer.py. It runs in the Python of another environment, because PyTorch, DeepLabCut and
Cellpose are not among the packages of pyRIS. It is started here with an open input: when that is closed, because somebody pressed Stop, the window was
closed, or pyRIS is gone, it ends by itself and says so in the shared folder.

The page reads what is known and is never held up: a thread (`_work`) looks into the shared folder, starts and ends. While `rests()` is true, because this
computer records, it reads nothing and starts nothing, and what runs is ended: the training by itself, the installation from here. A training that was
ended for that begins anew afterwards.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path

from .. import helpers, own_process
from ..config import REPO_ROOT
from ..savefile import write_bytes
from . import choice, files, networks, own, parcel, sources, turns

TRAINER = REPO_ROOT / "tools" / "quests" / "trainer.py"
NOTEBOOK = "tools/quests/train_on_colab.ipynb"
COLAB = f"https://colab.research.google.com/github/KellerLabFMI/pyRIS/blob/master/{NOTEBOOK}"  # opens it. The branch will be called main
KEPT = REPO_ROOT / "data" / "quest_training.json"  # on this computer: which Python, and whether it trains by itself
PLACE = Path.home() / "pyris_training" / "programs"  # where Install puts them
# With exact versions they are found in half a minute; with "at least 3.0" it took seven (2026-12-28), which Google Colab would do each time
# jasper: opencv 4.12.0 cannot be loaded with a newer one, though it says so nowhere
PACKAGES = ("python=3.11", "deeplabcut=3.0.3", "cellpose=3.1.1.3", "pytorch=2.5.1=cuda126*", "onnx=1.18", "onnxruntime", "h5py", "timm", "opencv=4.12.0", "jasper=4.2.8")
INSTALLERS = ("micromamba", "mamba", "conda")
LOOK_S = 30.0  # until the answers in the shared folder are counted again
STATE_S = 2.0  # the same while something is trained, only for how far it is
SILENT_S = 60.0  # this computer has said nothing about its training for so long: it was cut off. Others: as long as the trainer waits for them
OTHERS_SILENT_S = 1800.0
END_S = 15.0  # a training that was told to end gets so long; then it is ended from outside
LINES = 400  # of what the program says
CHECKING, NOT_FOUND = "Looking what is installed for the training", "The programs for the training are not installed on this computer"
ZIPS = {"export": "The zip is being written", "peek": "Looking into the zip", "import": "The zip is being checked and opened"}
RESTS_LABEL = "This computer records: the folder is labelled afterwards, from the beginning"
RESTS = "This computer records: the training waits until it has ended."


@dataclass
class Known:
    """About one game."""
    answered: int = 0  # images
    people: Counter = field(default_factory=Counter)
    told: dict = field(default_factory=dict)  # by the computer that trains: networks.state
    networks: list = field(default_factory=list)  # [(file, about)], the newest last
    since: float = 0.0  # when `told` was new

    def missing(self, images: int) -> int:
        """Until the next training that begins by itself. images: networks.enough()."""
        return max(0, networks.next_at(networks.learned_from(self.told), images) - self.answered)


def python_in(folder) -> Path | None:
    """The Python of an environment."""
    return next((p for name in ("python.exe", "bin/python") if (p := Path(folder) / name).is_file()), None)


def find_python() -> Path | None:
    """That of an environment made as docs/quests.md says: by Install, or by hand with the name quests."""
    home = Path.home()
    roots = [Path(r) for r in (os.environ.get("MAMBA_ROOT_PREFIX"), os.environ.get("APPDATA") and Path(os.environ["APPDATA"]) / "mamba") if r]
    roots += [home / name for name in ("micromamba", ".local/share/mamba", "miniforge3", "mambaforge", "miniconda3", "AppData/Local/miniforge3")]
    return next((p for folder in (PLACE, *(r / "envs" / "quests" for r in roots)) if (p := python_in(folder))), None)


def find_installer() -> str | None:
    """Not a .bat: Windows would take the > in the names of the packages for a file to write to."""
    home = Path.home()
    usual = [home / "micromamba" / "micromamba.exe", *(home / "miniforge3" / where for where in ("Library/bin/mamba.exe", "Scripts/conda.exe", "bin/mamba", "bin/conda"))]
    found = [*filter(None, map(shutil.which, INSTALLERS)), *(str(p) for p in usual if p.is_file())]
    return next((f for f in found if not f.lower().endswith((".bat", ".cmd"))), None)


def install_command(installer: str = "micromamba") -> list[str]:
    """Only from conda-forge: the lab has no license for the channel `defaults`."""
    return [installer, "create", "-y", "-p", str(PLACE), "-c", "conda-forge", "--override-channels", *PACKAGES]


def as_typed(command) -> str:
    return " ".join(f'"{c}"' if set(c) & set(" *<>=&") else c for c in command)


def _surroundings(python: str) -> dict:
    """Environment variables for the Python of another environment, as if it had been activated. OPENBLAS_NUM_THREADS is only for pyRIS."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "OPENBLAS_NUM_THREADS")}
    folder = Path(python).parent
    if sys.platform == "win32":
        folders = [folder, *(folder / f for f in ("Library/mingw-w64/bin", "Library/usr/bin", "Library/bin", "Scripts"))]
    else:
        folders = [folder]
    return {**env, "PATH": os.pathsep.join([*map(str, folders), env.get("PATH", "")]), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}


class Program:
    """A program without a window. What it says goes line by line to say()."""

    def __init__(self, command, say, env=None):
        own = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
        self.last = ""
        self._say = say
        self._child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                       env=env, cwd=str(REPO_ROOT), **own)
        self._reader = threading.Thread(target=self._read, name="what the training says", daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for line in self._child.stdout:
            if line := line.rstrip():
                self.last = line
                self._say(line)

    @property
    def code(self) -> int | None:
        """None while it runs."""
        return self._child.poll()

    def tell_to_end(self) -> None:
        try:
            self._child.stdin.close()
        except OSError:
            pass

    def kill(self) -> None:
        """With all that it has started."""
        if self.code is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self._child.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                try:
                    os.killpg(self._child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self._child.wait()

    def wait(self, seconds: float) -> int | None:
        """Its exit code, when all that it said was read. None: it still runs."""
        try:
            code = self._child.wait(seconds)
        except subprocess.TimeoutExpired:
            return None
        self._reader.join(5)
        return code


class Training:
    def __init__(self, folder=None, rests=helpers.recording, say=lambda text, level="INFO": None, trainer=TRAINER, kept=KEPT, python=find_python):
        """folder: that all setups share. rests: this computer has something more important to do. say(text, level): into the log. python(): finds the
        Python of the environment if none was chosen."""
        dummy = False
        if folder is None:
            folder, dummy = sources.shared_folder()
        self.folder, self.dummy, self.rests, self.say = folder, dummy, rests, say
        self.me = socket.gethostname().lower()
        self.trainer, self._kept_at, self._find = str(trainer), Path(kept), python
        self.kept = self._read_kept()
        self.python = ""  # that is used
        self.missing: dict | None = None  # {game: packages that are not there}; None: not known (yet)
        self.card = ("", "")  # (its name, why there is none)
        self.programs = ("busy", CHECKING)  # (status kind, words)
        self.known = {game: Known() for game in files.GAMES}  # and the quests of the lab itself, as soon as the folder was looked at
        self.quests: dict[str, own.Quest] = {}  # these
        self.enough = networks.MORE  # images before a training, for the whole lab
        self._wanted = 0  # another number that was entered here, and does not stand in the shared folder yet
        self.looked = False
        self.error = ""  # why the shared folder cannot be used
        self.busy = ""  # game that is trained from here, "install", or a game whose first network is put in place ("begin")
        self.zip = ("", "")  # (status kind, what became of the last zip)
        self.labelled = ("", "", "")  # (game, status kind, what became of the last folder that its network has labelled)
        self.opened: tuple | None = None  # (zip that was chosen, what is in it: parcel.look, {network's game: doubts}), until the page takes it
        self.game = ""  # that `busy` is about
        self.ending = self.resting = False
        self.lines: deque[str] = deque(maxlen=LINES)
        self.said = 0  # lines, since the start
        self._tasks: queue.Queue = queue.Queue()
        self._program: Program | None = None
        self._ends_at = 0.0
        self._again: list[tuple] = []  # what a recording has ended: (what, game)
        self._recorded = False  # since the program was started
        self._mark = ""  # of the folder in which the last zip is opened
        self._task: tuple = ()  # that was begun last
        self._before: dict = {}  # what the shared folder said about the game when its training was started
        self._tried: dict[str, int] = {}  # {game: images with which it was started by itself}
        self._looked = self._state_at = -1e9
        self._over = False
        self._thread = threading.Thread(target=self._work, name="training", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ the page asks; nothing here waits
    @property
    def by_itself(self) -> bool:
        """Whether a training begins here as soon as there are enough new answers."""
        return bool(self.kept.get("by_itself"))

    def says(self) -> str:
        """The last line of the program that runs now."""
        program = self._program
        return program.last if program is not None else ""

    def set_by_itself(self, on: bool) -> None:
        self._tried.clear()
        self._keep(by_itself=bool(on))

    def set_enough(self, images: int) -> None:
        """Another number of images before a training, for all computers of the lab."""
        self.enough = self._wanted = int(images)
        self._tasks.put(("enough",))

    def train(self, game: str) -> None:
        self._tasks.put(("train", game))

    def begin(self, game: str, file) -> None:
        """The first network of a game."""
        self._tasks.put(("begin", game, str(file)))

    def export(self, what: str, file) -> None:
        """what: parcel.ANSWERS or parcel.NETWORKS, of all quests, into this zip for another computer."""
        self._tasks.put(("export", "", what, str(file)))

    def peek(self, file) -> None:
        """What is in a zip from another computer: then `opened` has it, or `zip` says why not."""
        self._tasks.put(("peek", "", str(file)))

    def bring(self, file, replace: bool = False) -> None:
        """Takes over a zip from another computer. replace: networks also if there are doubts, which somebody has read."""
        self._tasks.put(("import", "", str(file), *(["--replace"] if replace else [])))

    def label(self, game: str, folder, every: int, table) -> None:
        """The newest network of a quest in which an answer is chosen answers for all images of a folder. A table that is there already is replaced."""
        self._tasks.put(("label", game, str(folder), int(every), str(table)))

    def why_no_label(self, game: str) -> str:
        """Why its network cannot label a folder now. Empty: it can."""
        if self.resting:
            return RESTS
        if self.busy:
            return "Something else is done on this computer now"
        if not (known := self.known.get(game)) or not known.networks:
            return "There is no network yet: answer images and train it first"
        if game in self.quests and "train" in self.quests[game].does:
            return "This quest trains with code of its own, and only that code knows how to use the network"
        return ""

    def why_no_zip(self) -> str:
        """Why none can be written or opened now. Empty: it can."""
        if self.resting:
            return RESTS
        if self.error or self.folder is None:
            return self.error or "No folder for Quests is entered"
        return "Something else is done on this computer now" if self.busy else "" if self.looked else "Looking into the shared folder"

    def install(self) -> None:
        self._tasks.put(("install",))

    def choose(self, python: str) -> None:
        """Another Python, or the folder of its environment. Empty: the one that is found."""
        python = python.strip().strip('"')
        self._keep(python=str(python_in(python) or python) if python else "")
        self.check()

    def check(self) -> None:
        self.programs = ("busy", CHECKING)
        self._tasks.put(("check",))

    def stop(self) -> None:
        self._tasks.put(("stop",))

    def close(self) -> None:
        """At the end of the program. What is trained is ended, and may say so in the shared folder first."""
        self._over = True
        self._tasks.put(("stop",))
        self._thread.join(END_S + 5)

    def why_not(self, game: str) -> str:
        """Why no training of this game can be started here now. Empty: it can."""
        known, quest, kind = self.known.get(game) or Known(), self.quests.get(game), files.like(game)
        by_code = quest is not None and "train" in quest.does
        if self.resting:
            return RESTS
        if self.busy:
            return "Something else is done on this computer now: one training at a time"
        if self.error or self.folder is None:
            return self.error or "No folder for Quests is entered"
        if self.missing is None:
            return self.programs[1]
        if self.missing.get(kind) and not by_code:
            return f"Not installed: {', '.join(self.missing[kind])}"
        if not self.looked:
            return "Looking into the shared folder"
        if self.is_trained(game):
            return f"It is trained now, on {known.told.get('computer') or 'another computer'}"
        if not known.answered:
            return "No image is answered yet: play Quests first"
        if by_code and not own.is_allowed(quest):
            return "The code of this quest was not allowed on this computer yet: open the quest once"
        if self.needs_first(game):
            return "There is no network to begin with: choose the first one"
        return ""

    def needs_first(self, game: str) -> bool:
        """Whether there is no network from which a training could go on, and one is needed. Outlines of other things begin with that for cells."""
        quest, kind = self.quests.get(game), files.like(game)
        if kind not in ("spines", "cells") or quest is not None and "train" in quest.does:
            return False
        return not any(self.known[g].networks for g in {game, kind} & self.known.keys())

    def is_trained(self, game: str) -> bool:
        """Somewhere, as far as the shared folder says. One that has gone silent does not count."""
        known = self.known.get(game) or Known()
        if known.told.get("state") != "training":
            return False
        return time.monotonic() - known.since < (SILENT_S if known.told.get("computer") == self.me else OTHERS_SILENT_S)

    def part(self, game: str) -> float | None:
        """How far a training is, 0 to 1. None: there is none."""
        if self.is_trained(game):
            return min(1.0, max(0.0, float(self.known[game].told.get("done", 0))))
        return 0.0 if self.busy == "train" and self.game == game else None

    # ------------------------------------------------------------------ what this computer keeps
    def _read_kept(self) -> dict:
        try:
            got = json.loads(self._kept_at.read_text(encoding="utf-8"))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def _keep(self, **what) -> None:
        self.kept = {**self.kept, **what}
        try:
            write_bytes(self._kept_at, json.dumps(self.kept, indent=1).encode())
        except OSError as error:
            self.say(f"Training: the choice could not be kept: {error}", "WARN")

    # ------------------------------------------------------------------ the thread
    def _line(self, words: str) -> None:
        self.lines.append(words)
        self.said += 1

    def _work(self) -> None:
        self._tasks.put(("check",))
        while True:
            try:
                task = self._tasks.get(timeout=0.2)
            except queue.Empty:
                task = None
            self.resting = self.rests()
            try:
                if task and task[0] == "stop":
                    self._stop()
                    task = None
                if self._program is not None:
                    self._watch()
                if self._over:
                    if self._program is None:
                        return
                    continue
                if self.resting:
                    if task and task[0] in ("check", "begin", "install", "enough", "export", "peek", "import", "label"):  # afterwards
                        self._again.append(task)
                    continue
                self._look()
                if task is None and self._again and self._program is None:
                    task = self._again.pop(0)
                if task is not None:
                    self._do(*task)
                if self.by_itself and self._program is None and self._tasks.empty() and not self._again:
                    self._begin_by_itself()
            except Exception as error:  # said, and the page goes on
                self.busy = self.busy if self._program is not None else ""
                self._line(f"{type(error).__name__}: {error}")
                self.say(f"Training: {error}", "WARN")

    def _do(self, what: str, game: str = "", *more) -> None:
        if what == "enough":
            wanted, self._wanted, self._looked = self._wanted, 0, -1e9
            if wanted:
                networks.set_enough(self.folder, wanted)
            return
        if self._program is not None:  # one thing at a time; the page offers nothing else
            return
        self._task = (what, game, *more)
        if what == "check":
            self._check()
        elif what == "install":
            installer = find_installer()
            if installer is None:
                raise FileNotFoundError("Neither micromamba nor conda was found. Install one of them first")
            self._start("install", "", install_command(installer), os.environ.copy())
        elif what == "peek":
            self._peek(*more)
        elif what == "export":
            kind, file = more
            self._start(what, "", own_process.command(parcel.__name__, kind, self.folder, file), {**os.environ, "PYTHONUTF8": "1"})
        elif what == "import":
            (file, *how), self._mark = more, uuid.uuid4().hex[:12]
            self._start(what, "", own_process.command(parcel.__name__, "open", file, self.folder, "--mark", self._mark, *how), {**os.environ, "PYTHONUTF8": "1"})
        elif what == "label":
            folder, every, table = more
            found = networks.newest(self.folder, game)
            if found is None:
                raise FileNotFoundError("The network is not there any more")
            self.labelled = game, "", ""
            self._start(what, game, own_process.command(choice.__name__, found[0], folder, table, "--every", every, "--replace"), {**os.environ, "PYTHONUTF8": "1"})
        elif what == "tidy":
            for left in self.folder.glob(f".zip_{more[0]}_*"):
                shutil.rmtree(left, ignore_errors=True)
        elif what == "begin":
            self._start("begin", game, [self.python, self.trainer, str(self.folder), "--begin", game, *more])
        elif what == "train" and not self.why_not(game):
            self._start("train", game, [self.python, self.trainer, str(self.folder), "--once", "--now", "--games", game, "--with-window"])

    def _peek(self, file: str) -> None:
        try:
            about = parcel.look(file)
            doubts = {}
            if about["what"] == parcel.NETWORKS:
                known = parcel.in_use(self.folder, file, about["games"])
                if known == about["games"].keys():
                    raise ValueError("These networks are in use already")
                about["games"] = {game: g for game, g in about["games"].items() if game not in known}
                doubts = {game: parcel.doubts(self.folder, game, g.get("about", {})) for game, g in about["games"].items()}
            self.opened = file, about, doubts
        except (OSError, ValueError) as error:
            self.zip = "error", str(error)

    def _start(self, what: str, game: str, command, env=None) -> None:
        self._line("")
        if what in ZIPS:
            self.zip = "", ""
        self._program = Program(command, self._line, env or _surroundings(self.python))
        self.busy, self.game, self.ending, self._recorded = what, game, False, False
        self._before = networks.state(self.folder, game) if what == "train" else {}

    def _stop(self) -> None:
        """Pressed by a person, or the window closes: then nothing begins by itself either."""
        self._again.clear()
        if self.by_itself and not self._over:
            self.set_by_itself(False)
        self._end()

    def _end(self) -> None:
        if self._program is not None and not self.ending:
            self.ending, self._ends_at = True, time.monotonic() + (END_S if self.busy == "train" else 0)
            self._program.tell_to_end()

    def _watch(self) -> None:
        if self.resting and not self._recorded:
            self._recorded = True
            if not self.ending and self.busy != "train":  # a training ends by itself, and says so
                self._again.append(self._task)
                self._line("This computer records: ended until later")
                self._end()
        if self.ending and time.monotonic() > self._ends_at:
            self._program.kill()
        code = self._program.wait(0)
        if code is None:
            return
        what, stopped, last = self.busy, self.ending, self._program.last
        if what == "train" and self._recorded and not stopped and (
                (told := networks.state(self.folder, self.game)).get("state") == "waiting" or told == self._before):  # else it was done just before
            self._again.append(self._task)
        elif code and not stopped:
            self.say(f"Training: {what} {self.game} ended with {code}: {last}", "WARN")
        if what in ZIPS:
            self.zip = ("idle", "") if self._recorded and self._again else ("idle", "Ended before it was done") if stopped else ("error" if code else "ok", last)
            if what == "export" and (stopped or self._recorded):  # it had no time to take its beginning away
                Path(self._task[3] + ".part").unlink(missing_ok=True)
            if what == "import" and (stopped or self._recorded):
                self._again.insert(0, ("tidy", "", self._mark))
        if what == "label":
            ended = stopped or self._recorded and self._again  # it had no time to take its beginning away
            self.labelled = self.game, *(("idle", RESTS_LABEL if self._recorded and self._again else "Ended. There is no table") if ended else ("error" if code else "ok", last))
            if ended:
                Path(self._task[4] + ".part").unlink(missing_ok=True)
        self._program, self.busy, self.game, self.ending = None, "", "", False
        self._looked = -1e9
        if what == "install":
            if not code and not stopped:
                self._keep(python="")
            self._tasks.put(("check",))

    # ------------------------------------------------------------------ what is installed
    def _check(self) -> None:
        self.missing, self.card = None, ("", "")
        python = self.kept.get("python") or self._find()
        self.python = str(python or "")
        if not python:
            self.programs = ("warning", NOT_FOUND)
            return
        if not Path(python).is_file():
            self.programs = ("error", f"There is no {python}")
            return
        self.programs = ("busy", CHECKING)
        said: list[str] = []
        program = Program([self.python, self.trainer, "--check"], said.append, _surroundings(self.python))
        while (code := program.wait(0.2)) is None:
            if self._over or self.rests():
                program.kill()
                self._again.append(("check",))
                return
        try:
            got = json.loads(said[-1])
            self.missing, self.card = got["missing"], (got["card"], got["no_card"])
        except (ValueError, KeyError, IndexError, TypeError):
            self.programs = ("error", f"This Python cannot train (it ended with {code}): {program.last or 'no words'}")
            return
        self.programs = self._in_words()

    def _in_words(self) -> tuple[str, str]:
        gaps = sorted({name for names in self.missing.values() for name in names})
        if gaps:
            return "warning", f"Not installed: {', '.join(gaps)}"
        name, why = self.card
        if name:
            return "ok", f"Ready. Graphics card: {name}"
        return "warning", f"Ready, but without a graphics card a training takes many times longer. {why}"

    # ------------------------------------------------------------------ the shared folder
    def _look(self) -> None:
        now = time.monotonic()
        everything = now - self._looked > LOOK_S
        if self.folder is None or not everything and (now - self._state_at < STATE_S or not any(k.told.get("state") == "training" for k in self.known.values())
                                                      and self.busy != "train"):
            return
        self._state_at = now
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if everything:
                images = networks.enough(self.folder)
                self.enough = self._wanted or images
                self.quests = own.all_of(self.folder)[0]
                self.known = {**{game: self.known[game] for game in files.GAMES}, **{game: self.known.get(game) or Known() for game in self.quests}}
            for game, known in self.known.items():
                told = networks.state(self.folder, game)
                if told != known.told:
                    known.told, known.since = told, time.monotonic()
                if everything:
                    entries = [e for e in files.look(self.folder, game).values() if e.by]
                    known.answered, known.people = len(entries), turns.by_person(entries)
                    known.networks = networks.all_of(self.folder, game)
            self.error, self.looked = "", True
        except OSError as error:
            self.error = f"The folder for Quests cannot be used: {error}"
        if everything:
            self._looked = time.monotonic()

    def look_again(self) -> None:
        """Somebody comes to the page: the answers are counted at once."""
        self._looked = -1e9

    def _begin_by_itself(self) -> None:
        for game, known in self.known.items():
            if not known.missing(self.enough) and not self.why_not(game) and self._tried.get(game) != known.answered:
                self._tried[game] = known.answered
                self._do("train", game)
                return
