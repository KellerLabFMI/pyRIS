"""Trains the networks of the page Quests with the answers, as soon as there are enough new ones. For a computer with a graphics card.

    python trainer.py [FOLDER] [--once] [--games spines cells pose choice-...] [--work FOLDER]
    python trainer.py [FOLDER] --begin GAME NETWORK
    python trainer.py ANSWERS.zip [--games ...] [--allow-code] [--begin GAME NETWORK ...]

The page Training in pyRIS (start window, Train models) starts this program with --once --now --with-window, so nothing has to be typed.

FOLDER is the one that all setups share; without it, the one that is entered in pyRIS (quest_folder in rigs/lab.yaml). The program looks there every
minute. After 100 newly answered images it trains the network of this game, later after a quarter more each time (engine/quests/networks.py). The page Training
in pyRIS sets another number, for all computers that look at this folder. A new network
goes into the shared folder only if it does clearly better than the one before in recordings that were kept out of the training. Every pyRIS uses it from
then on. The page Quests says how far a training is. It goes on until Ctrl+C. With --once it ends when nothing is left to do, for example as a job of a cluster. --now trains once with the answers that there are,
however few are new.

Quests that the lab has described itself (engine/quests/own.py) are trained as well: outlines as cells, points as body parts, answers for a whole image with
train_choice.py, or all of it with the lab's own code, if somebody has allowed it on this computer.

ANSWERS.zip: what "Export answers" on the page Training has written (engine/quests/parcel.py), on a computer that cannot reach the shared folder, for example a rented one.
Each quest in it is trained once. The new networks are in ANSWERS_networks.zip beside it, for "Import zip" on the same page. It is written anew after each quest, so
what is trained is not lost if the computer is taken away. Code of the lab in it is run only with --allow-code. --begin is for a zip in which spines or
cells have no network yet. train_on_colab.ipynb does all this in Google Colab.

Spines and cells are trained further from a network that is there already. --begin puts the first one into the folder: for spines a network of DeepD3 (.h5),
for cells one of Cellpose 3: as tools/cellpose/export_model.py makes it (.onnx, with its .pth beside it), its own file, or the name of one that comes with
Cellpose (cyto3). Body parts need none.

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
from pyris.engine.quests import files, networks, own, parcel

LOOK_S = 60.0  # between two looks into the shared folder
SAY_S = 5.0  # between two reports of how far it is
STOP_S = 0.5  # within this time a training is ended when a recording begins
BOTH_S = 1.0  # until it is clear which of two computers has a training that both want
SILENT_S = 1800.0  # a computer that has said nothing for so long has given up
NEEDED = {"spines": ("torch", "onnx", "onnxruntime"), "cells": ("torch", "onnx", "onnxruntime", "cellpose"), "pose": ("torch", "onnx", "onnxruntime", "deeplabcut"),
          "choice": ("torch", "onnx", "onnxruntime", "timm"), "place": ("torch", "onnx", "onnxruntime", "timm")}
WHAT = {"spines": "spines", "cells": "cells", "pose": "body parts"}


class Recording(Exception):
    """This computer has begun to record."""


# ------------------------------------------------------------------ one training, in a process of its own
def train_here(game: str, place: Path) -> int:
    """With the answers in <place>/labels and the network in <place>/old. What came out is in <place>/new and result.json."""
    from pyris.engine.compression import _set_low_priority
    _set_low_priority()
    kind, code, more = files.like(game), None, {}
    if game not in files.GAMES:
        quest = own.read(place, game)
        if "train" in quest.does:
            code = own.load(quest)
        elif kind == "choice":
            more["choices"] = quest.choices
        elif kind == "place":
            more["even"] = quest.both_sides
    if code is not None:
        train = code.train
        (place / "new").mkdir(exist_ok=True)
    elif kind == "cells":
        sys.path.insert(0, str(ROOT / "tools" / "cellpose"))
        from training import train
    elif kind == "spines":
        from train_spines import train
    elif kind == "choice":
        from train_choice import train
    elif kind == "place":
        from train_place import train
    else:
        from train_body_parts import train
    old = place / "old" / "network.onnx"
    try:
        result = train(place / "labels" / game, old if old.is_file() else None, place / "new", lambda k, n, words: print(f"Epoch {k}/{n} {words}", flush=True), **more)
        if code is not None:
            result = checked(result, place / "new")
    except ValueError as problem:  # with these answers it is not possible: said in its words
        result = {"problem": str(problem)}
    (place / "result.json").write_text(json.dumps(result, default=float), encoding="utf-8")
    return 0


def checked(result, new: Path) -> dict:
    """What the train() of a lab has given, as the other trainings give it. ValueError: what is missing."""
    try:
        name = str(result["network"])
        out = {"network": name}
        for which in ("old", "new"):
            n = {k: float(result[which].get(k, 0)) for k in ("right", "missed", "wrong")}
            many = 2 * n["right"] + n["missed"] + n["wrong"]
            out[which] = {**n, "f1": float(result[which].get("f1", 2 * n["right"] / many if many else 0.0))}
    except (TypeError, KeyError, AttributeError, ValueError):
        raise ValueError('train() has to give {"network": name of the file, "old": {"right": , "missed": , "wrong": }, "new": the same}') from None
    if Path(name).name != name or Path(name).suffix != ".onnx" or not (new / name).is_file():
        raise ValueError(f"train() has written no {name} into the folder `new`. Its name has to end with .onnx")
    return out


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

    def quest(self, game: str) -> own.Quest | None:
        """ValueError: what is wrong with one of the lab itself."""
        try:
            return None if game in files.GAMES else own.read(self.folder, game)
        except FileNotFoundError:
            raise ValueError(f"{own.ABOUT} is missing") from None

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
        try:
            quest = self.quest(game)
        except ValueError as error:
            self._once(game, f"{game}: {error}")
            return 0
        by_code = quest is not None and "train" in quest.does
        if by_code and not own.is_allowed(quest):
            self._once(game, f"{quest.title}: its own code was not allowed on this computer. Open the quest in pyRIS on this computer to allow it")
            return 0
        if files.like(game) in ("spines", "cells") and not by_code and self._network(game) is None:
            self._once(game, f"There are {answered} images with {what(game, quest)}, but no network to begin with: --begin {game} FILE")
            return 0
        return answered

    def _network(self, game: str) -> tuple[Path, dict] | None:
        """In use, or with which a quest of the lab with outlines begins: that for cells."""
        return networks.newest(self.folder, game) or (networks.newest(self.folder, "cells") if files.like(game) == "cells" else None)

    def train(self, game: str, answered: int) -> bool:
        """False if it failed. Then it is tried again with more answers."""
        quest = self.quest(game)
        called = what(game, quest)
        called = called[:1].upper() + called[1:]
        self._now.discard(game)
        told = networks.state(self.folder, game)
        before = networks.learned_from(told)
        result_before = {k: told[k] for k in ("words", "better") if k in told and told.get("state") in ("done", "waiting")}  # still true if this one is interrupted
        about = {"answers": answered, "before": before, "computer": self.me}
        networks.say(self.folder, game, state="training", done=0.0, **about)
        time.sleep(BOTH_S)
        if networks.state(self.folder, game).get("computer") != self.me:
            return True  # another one has begun with it in the same moment
        self.say(f"{called}: a training with {answered} images begins")
        self.work.mkdir(parents=True, exist_ok=True)
        place = Path(tempfile.mkdtemp(prefix=f"{game}_{time.strftime('%Y-%m-%d_%H%M%S')}_", dir=self.work))
        try:
            old = self._insist(lambda: self._fetch(game, place, quest), tries=20)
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
            self.say(f"{called}: {words}")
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
            self.say(f"{called}: the training failed. {words}\n    Its files are in {place}")
            return False

    def _fetch(self, game: str, place: Path, quest: own.Quest | None = None) -> str:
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
        if quest is not None:
            to = own.folder_of(place, game)
            to.mkdir(parents=True, exist_ok=True)
            (to / own.ABOUT).write_text(own.as_text(quest), encoding="utf-8")
            if quest.code:  # what was read, and allowed; not the file once more
                (to / own.CODE).write_bytes(quest.code)
        found = networks.newest(self.folder, game) if quest is not None and "train" in quest.does else self._network(game)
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


def what(game: str, quest: own.Quest | None = None) -> str:
    return quest.title if quest else WHAT.get(game, game)


def in_words(game: str, result: dict) -> str:
    """How good the new network is."""
    def one(n):
        seen = n["right"] + n["missed"]
        return f"{n['right']:g} of {seen:g}, and {n['wrong']:g} where there are none" if seen else "nothing"
    end = networks.against(result["old"], result["new"]) or "It is used from now on"
    called = result.get("called", "The new network")
    if files.like(game) == "place":
        old, new = ("{right:g} of {all:g}".format(**n, all=n["right"] + n["missed"]) for n in (result["old"], result["new"]))
        return (f"{called} puts the template where people did in {new} images, in recordings that it never saw (within 3 % of its length). "
                f"{result.get('before', 'The one before')}: {old}. {end}")
    if files.like(game) == "choice":
        old, new = ("{right:g} of {all:g}".format(**n, all=n["right"] + n["missed"]) for n in (result["old"], result["new"]))
        return f"{called} answers {new} images as the people did, in recordings that it never saw. {result.get('before', 'The one before')}: {old}. {end}"
    return f"{called} finds {one(result['new'])}, in recordings that it never saw. The one before: {one(result['old'])}. {end}"


def begin(folder: Path, game: str, file: Path, **about) -> None:
    """The first network of a game. about: more that is kept about it."""
    kind = files.like(game)
    if kind in ("pose", "choice", "place"):
        raise SystemExit("Points, answers and templates need no network to begin with.")
    comes_with_it = kind == "cells" and not file.suffix and file.name == str(file) and not file.is_file()
    if not file.is_file() and not comes_with_it:
        raise SystemExit(f"There is no file {file}.")
    with tempfile.TemporaryDirectory() as place:
        if kind == "spines" and file.suffix != ".onnx":  # from DeepD3
            sys.path.insert(0, str(ROOT / "tools" / "deepd3"))
            import network
            made = Path(place) / "network.onnx"
            network.save(network.load(file), made, {"made_by": "pyRIS tools/quests", "um_per_px": network.PX, "trained_as": file.stem})
        elif kind == "cells" and file.suffix != ".onnx":  # from Cellpose
            made = Path(place) / "network.onnx"
            command = [sys.executable, str(ROOT / "tools" / "cellpose" / "export_model.py"), str(file), "--out", str(made)]
            if subprocess.run(command, stdin=subprocess.DEVNULL).returncode or not made.is_file():
                raise SystemExit(f"{file.name} cannot be used as the first network: see above.")
        else:
            made = file
        end = networks.WEIGHTS[kind == "cells"]
        if not made.with_suffix(end).is_file():
            raise SystemExit(f"{file.with_suffix(end).name} is missing beside {file.name}: without it the network cannot be trained further.")
        tell(f"{networks.put(folder, game, made, {'trained_as': file.stem, 'images': 0, **about})} is the first network for {what(game)}.")


def card() -> tuple[str, str]:
    """(name of the graphics card, "") or ("", why none can be used)"""
    got = subprocess.run([sys.executable, "-c", CARD], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    return ("", (got.stderr.strip().splitlines() or ["?"])[-1]) if got.returncode else (got.stdout.strip(), "")


def missing(game: str) -> list[str]:
    """Packages that a training of this game, or of one of this kind, needs, and that are not installed here."""
    return [name for name in NEEDED[game if game in NEEDED else files.like(game)] if importlib.util.find_spec(name) is None]


def by_own_code(folder: Path, game: str) -> bool:
    """What such a training needs, nobody knows but the lab."""
    try:
        return game not in files.GAMES and "train" in own.read(folder, game).does
    except (OSError, ValueError):
        return False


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


def train_zip(file: Path, work: Path, games=None, allow_code: bool = False, first=()) -> int:
    """Trains each quest in a zip with answers once, and writes the networks that became better into a zip beside it. first: [(game, its first network)], used
    where the zip has none."""
    out = file.with_name(f"{file.stem}_networks.zip")
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zip_", dir=work, ignore_cleanup_errors=True) as place:
        folder = Path(place)
        try:
            about = parcel.look(file)
            if about["what"] != parcel.ANSWERS:
                raise ValueError(f"{file.name} has networks. Open it in pyRIS, on the page Training, with Import zip")
            tell(f"{file.name}: {parcel.in_words(about)}")
            parcel.unpack(file, folder, say=tell)
        except (OSError, ValueError) as error:
            tell(str(error))
            return 1
        for game, network in first:
            if networks.newest(folder, game) is None and any(files.like(g) == files.like(game) for g in games or about["games"]):
                begin(folder, game, Path(network), came=True)  # nobody has trained it here, so it is not taken back
        wanted, failed, written = [], False, False

        def write() -> None:
            nonlocal failed, written
            try:
                words = parcel.in_words(parcel.pack_networks(folder, out), out)
                written = True
                tell(f"{words}: {out}. Import it in pyRIS, on the page Training")
            except parcel.Nothing:
                pass
            except OSError as error:
                tell(f"The networks could not be written: {error}")
                failed = True
        for game in games or about["games"]:
            if game not in about["games"]:
                tell(f"{file.name} has no {game}")
                failed = True
                continue
            quest = own.read(folder, game) if game not in files.GAMES else None
            by_code = quest is not None and "train" in quest.does
            if by_code and allow_code:
                own.allow(quest)
            elif by_code and not own.is_allowed(quest):
                tell(f"{quest.title} is trained by the lab's own code ({own.CODE} in the zip). Read it, then start this once more with --allow-code")
                failed = True
                continue
            if gaps := [] if by_code else missing(game):
                tell(f"{what(game, quest)} cannot be trained here. Not installed: {', '.join(gaps)}")
                failed = True
                continue
            if files.like(game) in ("spines", "cells") and not by_code and not any(networks.newest(folder, g) for g in {game, files.like(game)}):
                tell(f"{what(game, quest)} cannot be trained: the zip has no network to begin with. Name one with --begin {files.like(game)} FILE (in Google Colab: "
                     "step 3), or choose the first network in pyRIS at the lab, on the page Training, and export the answers once more")
                failed = True
                continue
            wanted.append(game)
        if wanted:
            name, why = card()
            tell(f"Graphics card: {name}" if name else f"No graphics card can be used: {why}. The training runs on the processor, which takes many times longer.")
        trainer = Trainer(folder, work, wanted, now=True)
        try:
            for game in wanted:
                while trainer.rests():
                    time.sleep(STOP_S)
                while (answered := trainer.due(game)):
                    failed |= not trainer.train(game, answered)
                    if networks.state(folder, game).get("state") != "waiting":  # else a recording has ended it
                        break
                    while trainer.rests():
                        time.sleep(STOP_S)
                    trainer._now.add(game)
                else:
                    failed = True  # it has said why
                write()
        except KeyboardInterrupt:
            tell("Ended.")
            failed = True
        if not written and not failed:
            tell("No network has become better, so there is nothing to take back. More answers help")
    return int(failed)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path, nargs="?")
    p.add_argument("--once", action="store_true")
    p.add_argument("--games", nargs="+", metavar="GAME", help=f"{', '.join(files.GAMES)}, or the folder of a quest of the lab itself. Without it: all")
    p.add_argument("--work", type=Path, default=Path.home() / "pyris_training" / "quests", help="here a training has its files; those of a failed one stay")
    p.add_argument("--begin", nargs=2, action="append", metavar=("GAME", "NETWORK"))
    p.add_argument("--now", action="store_true", help="train once with the answers that there are, however few are new")
    p.add_argument("--allow-code", action="store_true", help="for a zip: the lab's own code in it may run on this computer. Read it first: it has your rights")
    p.add_argument("--with-window", action="store_true", help=argparse.SUPPRESS)  # started by pyRIS: ends when its input is closed
    p.add_argument("--check", action="store_true", help="only say what is installed here, as JSON")
    p.add_argument("--train", nargs=2, metavar=("GAME", "PLACE"), help=argparse.SUPPRESS)  # the process that Trainer starts
    a = p.parse_args()
    if a.train:
        raise SystemExit(train_here(a.train[0], Path(a.train[1])))
    if a.check:
        name, why = card()
        print(json.dumps({"missing": {game: missing(game) for game in (*files.GAMES, "choice", "place")}, "card": name, "no_card": why}))
        return None
    for game, _ in a.begin or ():
        try:
            files.like(game)
        except ValueError as error:
            p.error(f"--begin: {error}")
    if a.folder is None:
        from pyris.engine.quests import sources
        a.folder = sources.shared_folder()[0]
    if a.folder is not None and a.folder.is_file():
        raise SystemExit(train_zip(a.folder, a.work.resolve(), a.games, a.allow_code, a.begin or ()))
    if a.folder is None or not a.folder.is_dir():
        raise SystemExit(f"The folder {a.folder or 'for Quests'} cannot be reached.")
    if a.begin:
        for game, network in a.begin:
            begin(a.folder, game, Path(network))
        return None
    cannot: dict[str, list[str]] = {}

    def possible(wanted) -> list[str]:
        """Those of these games that can be trained here. Said once of each one that cannot."""
        for game in wanted:
            if game not in cannot:
                cannot[game] = [] if by_own_code(a.folder, game) else missing(game)
                if cannot[game]:
                    words = what(game)
                    tell(f"{words[:1].upper()}{words[1:]} cannot be trained here. Not installed: {', '.join(cannot[game])}")
        return [game for game in wanted if not cannot[game]]
    try:
        games = possible(a.games or files.games_in(a.folder))
    except ValueError as error:
        p.error(str(error))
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
                if not a.games:  # the lab may have made a new quest
                    trainer.games = tuple(possible(files.games_in(a.folder)))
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
