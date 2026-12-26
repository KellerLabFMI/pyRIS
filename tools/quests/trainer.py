"""Trains the networks of the page Quests with the answers, as soon as there are enough new ones. For a computer with a graphics card.

    python trainer.py [FOLDER] [--once] [--games spines cells pose] [--work FOLDER]
    python trainer.py [FOLDER] --begin GAME NETWORK

The page Training in pyRIS (start window, Train models) starts this program with --once --now --with-window, so nothing has to be typed.

FOLDER is the one that all setups share; without it, the one that is entered in pyRIS (quest_folder in rigs/lab.yaml). The program looks there every
minute. After 100 newly answered images it trains the network of this game, later after a quarter more each time (engine/quests/networks.py). The page Training
in pyRIS sets another number, for all computers that look at this folder. A new network
goes into the shared folder only if it does clearly better than the one before in recordings that were kept out of the training. Every pyRIS uses it from
then on. The page Quests says how far a training is. It goes on until Ctrl+C. With --once it ends when nothing is left to do, for example as a job of a cluster. --now trains once with the answers that there are,
however few are new.

Spines and cells are trained further from a network that is there already. --begin puts the first one into the folder: for spines a network of DeepD3 (.h5),
for cells one of Cellpose 3 as tools/cellpose/export_model.py makes it (.onnx, with its .pth beside it). Body parts need none.

While this computer records with pyRIS, nothing is trained on it: a training is ended at once, and begins anew afterwards. Several computers can look at
the same folder: each one takes what no other one is at.

It runs in an environment with PyTorch, DeepLabCut 3 and Cellpose 3, from any folder of a copy of pyRIS: docs/quests.md.
"""

import argparse
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(ROOT / "tools" / "deeplabcut"))

from training_computer import AGAIN_S, CARD, Program, tell

from pyris.engine import helpers
from pyris.engine.quests import files, networks

LOOK_S = 60.0  # between two looks into the shared folder
SAY_S = 5.0  # between two reports of how far it is
STOP_S = 0.5  # within this time a training is ended when a recording begins
BOTH_S = 1.0  # until it is clear which of two computers has a training that both want
SILENT_S = 1800.0  # a computer that has said nothing for so long has given up
NEEDED = {"spines": ("torch", "onnx", "onnxruntime"), "cells": ("torch", "onnx", "onnxruntime", "cellpose"), "pose": ("torch", "onnx", "onnxruntime", "deeplabcut")}
WHAT = {"spines": "spines", "cells": "cells", "pose": "body parts"}


class Recording(Exception):
    """This computer has begun to record."""


# ------------------------------------------------------------------ one training, in a process of its own
def train_here(game: str, place: Path) -> int:
    """With the answers in <place>/labels and the network in <place>/old. What came out is in <place>/new and result.json."""
    from pyris.engine.compression import _set_low_priority
    _set_low_priority()
    if game == "cells":
        sys.path.insert(0, str(ROOT / "tools" / "cellpose"))
        from training import train
    elif game == "spines":
        from train_spines import train
    else:
        from train_body_parts import train
    old = place / "old" / "network.onnx"
    try:
        result = train(place / "labels" / game, old if old.is_file() else None, place / "new", lambda k, n, words: print(f"Epoch {k}/{n} {words}", flush=True))
    except ValueError as problem:  # with these answers it is not possible: said in its words
        result = {"problem": str(problem)}
    (place / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return 0


# ------------------------------------------------------------------ the program that looks for them
class Trainer:
    def __init__(self, folder, work, games=files.GAMES, command=None, rests=helpers.recording, say=tell, now=False):
        """command: that trains, with the game and its folder behind it. rests: this computer has something more important to do. now: the first training of
        each game needs only one answer."""
        self.folder, self.work, self.games = Path(folder), Path(work), tuple(games)
        self.command = command or [sys.executable, str(Path(__file__).resolve()), "--train"]
        self.rests, self.say = rests, say
        self.me = socket.gethostname().lower()
        self._now = set(self.games) if now else set()
        self._said: dict = {}  # {game: words}, so that nothing is said twice
        self._others: dict = {}  # {game: (what another computer has said, when that was new)}

    def _once(self, game: str, words: str) -> None:
        if words and self._said.get(game) != words:
            self.say(words)
        self._said[game] = words

    def due(self, game: str) -> int:
        """With how many answered images a training should begin now. 0: with none."""
        told = networks.state(self.folder, game)
        if told.get("state") == "training" and told.get("computer") != self.me:
            before, since = self._others.get(game, (None, 0.0))
            if told != before:
                self._others[game] = told, time.monotonic()
                return 0
            if time.monotonic() - since < SILENT_S:
                return 0
        answered = sum(bool(e.by) for e in files.look(self.folder, game).values())
        if answered < (1 if game in self._now else networks.next_at(networks.learned_from(told), networks.enough(self.folder))):
            self._once(game, "")
            return 0
        if game != "pose" and networks.newest(self.folder, game) is None:
            self._once(game, f"There are {answered} images with {WHAT[game]}, but no network to begin with: --begin {game} FILE")
            return 0
        return answered

    def train(self, game: str, answered: int) -> bool:
        """False if it failed. Then it is tried again with more answers."""
        self._now.discard(game)
        told = networks.state(self.folder, game)
        before = networks.learned_from(told)
        result_before = {k: told[k] for k in ("words", "better") if k in told and told.get("state") in ("done", "waiting")}  # still true if this one is interrupted
        about = {"answers": answered, "before": before, "computer": self.me}
        networks.say(self.folder, game, state="training", done=0.0, **about)
        time.sleep(BOTH_S)
        if networks.state(self.folder, game).get("computer") != self.me:
            return True  # another one has begun with it in the same moment
        self.say(f"{WHAT[game].capitalize()}: a training with {answered} images begins")
        self.work.mkdir(parents=True, exist_ok=True)
        place = Path(tempfile.mkdtemp(prefix=f"{game}_{time.strftime('%Y-%m-%d_%H%M%S')}_", dir=self.work))
        try:
            old = self._insist(lambda: self._fetch(game, place), tries=20)
            if old is None:
                raise OSError("The shared folder does not answer")
            result = self._run(game, place, about)
            if result.get("problem"):
                raise ValueError(result["problem"])
            result["better"] = networks.clearly_better(result["old"], result["new"])
            words = in_words(game, result)
            if result["better"]:
                self._insist(lambda: networks.put(self.folder, game, place / "new" / result["network"], {**result, "answers": answered, "from": old}))
            self._insist(lambda: networks.say(self.folder, game, state="done", better=result["better"], words=words, answers=answered, computer=self.me))
            self.say(f"{WHAT[game].capitalize()}: {words}")
            shutil.rmtree(place, ignore_errors=True)
            return True
        except (Recording, KeyboardInterrupt) as why:
            self._insist(lambda: networks.say(self.folder, game, state="waiting", answers=before, computer=self.me, **result_before), tries=1)
            shutil.rmtree(place, ignore_errors=True)
            if isinstance(why, KeyboardInterrupt):
                raise
            self.say("This computer records. The training was ended, and begins anew afterwards")
            return True
        except Exception as error:  # with these answers; more of them may do
            if not isinstance(error, ValueError):
                traceback.print_exc()
            words = str(error) or repr(error)
            self._insist(lambda: networks.say(self.folder, game, state="failed", words=words[:300], answers=answered, computer=self.me))
            self.say(f"{WHAT[game].capitalize()}: the training failed. {words}\n    Its files are in {place}")
            return False

    def _fetch(self, game: str, place: Path) -> str:
        """Copies everything here, so that nothing changes meanwhile and a slow server does not matter. Gives the name of the network in use."""
        for e in files.look(self.folder, game).values():
            if self.rests():
                raise Recording
            answers = [e.answer_of(who) for who in (*e.by, *(files.PROGRAM,) * e.started)]
            if answers:
                to = place / "labels" / game / e.setup
                to.mkdir(parents=True, exist_ok=True)
                for file in (e.file, *answers):
                    shutil.copy2(file, to / file.name)
        (place / "old").mkdir(exist_ok=True)
        found = networks.newest(self.folder, game)
        if found is None:
            return ""
        for end in (".onnx", *networks.WEIGHTS):
            if found[0].with_suffix(end).is_file():
                shutil.copyfile(found[0].with_suffix(end), place / "old" / f"network{end}")
        return found[0].name

    def _run(self, game: str, place: Path, about: dict) -> dict:
        program, said, shown = Program([*self.command, game, str(place)], place / "log.txt"), time.monotonic(), 0
        try:
            while program.runs(STOP_S):
                if self.rests():
                    raise Recording
                done = program.epoch / program.epochs if program.epochs else 0.0
                if time.monotonic() - said > SAY_S:
                    said = time.monotonic()
                    self._insist(lambda done=done: networks.say(self.folder, game, state="training", done=round(done, 3), **about), tries=1)
                if int(10 * done) > shown:
                    shown = int(10 * done)
                    self.say(f"    {10 * shown} %")
        finally:
            code = program.end()
        try:
            return json.loads((place / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RuntimeError(f"It ended with {code}: {program.last[-1] if program.last else 'no words'}") from None

    def _insist(self, do, tries: int = 0):
        """What do() gives. The shared folder may be away for a while: that does not end a training. tries: 0: until it is there again; otherwise None after so
        many."""
        n = 0
        while True:
            try:
                return do()
            except OSError as error:
                n += 1
                if n == 1:
                    self.say(f"The shared folder does not answer: {error}")
                if n == tries:
                    return None
                time.sleep(AGAIN_S)

    def look(self) -> bool | None:
        """Trains what is due. None: nothing was; False: one failed."""
        out = None
        for game in self.games:
            if not self.rests() and (answered := self.due(game)):
                out = self.train(game, answered) and out is not False
        return out


def in_words(game: str, result: dict) -> str:
    """How good the new network is."""
    def one(n):
        seen = n["right"] + n["missed"]
        return f"{n['right']:g} of {seen:g}, and {n['wrong']:g} where there are none" if seen else "nothing"
    end = networks.against(result["old"], result["new"]) or "It is used from now on"
    called = result.get("called", "The new network")
    return f"{called} finds {one(result['new'])}, in recordings that it never saw. The one before: {one(result['old'])}. {end}"


def begin(folder: Path, game: str, file: Path) -> None:
    """The first network of a game."""
    if game == "pose":
        raise SystemExit("Body parts need no network to begin with.")
    if not file.is_file():
        raise SystemExit(f"There is no file {file}.")
    with tempfile.TemporaryDirectory() as place:
        if game == "spines" and file.suffix != ".onnx":  # from DeepD3
            sys.path.insert(0, str(ROOT / "tools" / "deepd3"))
            import network
            made = Path(place) / "network.onnx"
            network.save(network.load(file), made, {"made_by": "pyRIS tools/quests", "um_per_px": network.PX, "trained_as": file.stem})
        else:
            made = file
        end = networks.WEIGHTS[game == "cells"]
        if not made.with_suffix(end).is_file():
            raise SystemExit(f"{file.with_suffix(end).name} is missing beside {file.name}: without it the network cannot be trained further.")
        tell(f"{networks.put(folder, game, made, {'trained_as': file.stem, 'images': 0})} is the first network for {WHAT[game]}.")


def card() -> tuple[str, str]:
    """(name of the graphics card, "") or ("", why none can be used)"""
    got = subprocess.run([sys.executable, "-c", CARD], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    return ("", (got.stderr.strip().splitlines() or ["?"])[-1]) if got.returncode else (got.stdout.strip(), "")


def missing(game: str) -> list[str]:
    """Packages that a training of this game needs, and that are not installed here."""
    return [name for name in NEEDED[game] if importlib.util.find_spec(name) is None]


def until_the_window_closes():
    """rests() for a Trainer that a window has started: ends the training, as Ctrl+C does, when the window closes our input, or is gone itself."""
    gone = threading.Event()

    def read():
        try:
            while os.read(0, 1):
                pass
        except OSError:
            pass
        gone.set()
    threading.Thread(target=read, daemon=True).start()

    def rests() -> bool:
        if gone.is_set():
            raise KeyboardInterrupt
        return helpers.recording()
    return rests


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path, nargs="?")
    p.add_argument("--once", action="store_true")
    p.add_argument("--games", nargs="+", choices=files.GAMES, default=files.GAMES)
    p.add_argument("--work", type=Path, default=Path.home() / "pyris_training" / "quests", help="here a training has its files; those of a failed one stay")
    p.add_argument("--begin", nargs=2, metavar=("GAME", "NETWORK"))
    p.add_argument("--now", action="store_true", help="train once with the answers that there are, however few are new")
    p.add_argument("--with-window", action="store_true", help=argparse.SUPPRESS)  # started by pyRIS: ends when its input is closed
    p.add_argument("--check", action="store_true", help="only say what is installed here, as JSON")
    p.add_argument("--train", nargs=2, metavar=("GAME", "PLACE"), help=argparse.SUPPRESS)  # the process that Trainer starts
    a = p.parse_args()
    if a.train:
        raise SystemExit(train_here(a.train[0], Path(a.train[1])))
    if a.check:
        name, why = card()
        print(json.dumps({"missing": {game: missing(game) for game in files.GAMES}, "card": name, "no_card": why}))
        return None
    if a.folder is None:
        from pyris.engine.quests import sources
        a.folder = sources.shared_folder()[0]
    if a.folder is None or not a.folder.is_dir():
        raise SystemExit(f"The folder {a.folder or 'for Quests'} cannot be reached.")
    if a.begin:
        if a.begin[0] not in files.GAMES:
            p.error(f"--begin: one of {', '.join(files.GAMES)}")
        return begin(a.folder, a.begin[0], Path(a.begin[1]))
    games = []
    for game in a.games:
        if gaps := missing(game):
            tell(f"{WHAT[game].capitalize()} cannot be trained here. Not installed: {', '.join(gaps)}")
        else:
            games.append(game)
    if not games:
        raise SystemExit("Start this program in the environment for the training: docs/quests.md.")
    name, why = card()
    tell(f"Graphics card: {name}" if name else f"No graphics card can be used: {why}. The training runs on the processor, which takes many times longer.")
    rests = until_the_window_closes() if a.with_window else helpers.recording
    trainer, away, failed = Trainer(a.folder, a.work.resolve(), games, rests=rests, now=a.now), False, False
    tell(f"Looking for answers in {a.folder}. Ctrl+C ends it.")
    try:
        while True:
            did = None
            try:
                did = trainer.look()
                failed |= did is False
                away = False
            except OSError as error:
                if not away:
                    tell(f"The shared folder does not answer: {error}")
                away = True
            if did is None:
                if a.once:
                    raise SystemExit(1 if failed or away else 0)
                time.sleep(LOOK_S)
    except KeyboardInterrupt:
        tell("Ended.")


if __name__ == "__main__":
    main()
