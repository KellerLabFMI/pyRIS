"""Networks that were trained with the answers, and how far the next training is.

    <folder>/<game>/networks/<when>.onnx    and <when>.json with how good it is
    <folder>/<game>/training.json           what the computer that trains does (`state`)
    <folder>/settings.json                  after how many images a training begins (`enough`)

There is one network for each game, for all setups. The computer that trains (tools/quests/trainer.py) puts a network there only if it does clearly better
than the one before, in recordings that were kept out of the training. Its .json comes last: from then on it counts. A file with the same name and
another ending belongs to it: the weights from which the next training goes on.

That computer reads this file too, so only the standard library is needed here.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path

from ..savefile import write_bytes

FOLDER, STATE, SETTINGS = "networks", "training.json", "settings.json"
MORE = 100  # images that were answered: so many until the first training, and until each further one, if the lab has chosen no other number (`enough`)
FEWEST = 30  # spines, cells or points to find in the images of a comparison: with fewer, one or two images decide it
FINDS = 0.9  # of what the network before found, a new one has to find
WEIGHTS = (".pt", ".pth")  # of spines and of cells
ROOT = Path(__file__).resolve().parents[4]
MODELS = ROOT / "models"  # all networks on this computer: spines/, cells/, behaviour/, widefield/. Nothing that somebody has put there is ever deleted
COPIES = MODELS / "from_quests"  # of those in the shared folder: <game>/<when>.onnx. Old ones are deleted
KEPT = 2  # copies of each game: the last but one may still be in use
WITH_PYRIS = {"pose": (MODELS / "behaviour" / "pupil.onnx", MODELS / "behaviour" / "mouse_from_the_side.onnx")}  # used until there is a better one


def _read(file: Path) -> dict:
    try:
        got = json.loads(file.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(file: Path, what: dict) -> None:
    write_bytes(file, json.dumps(what, indent=1).encode())


# ------------------------------------------------------------------ the networks
def all_of(folder, game: str) -> list[tuple[Path, dict]]:
    """[(network, what is known about it)], the newest last."""
    try:
        files = sorted((Path(folder) / game / FOLDER).glob("*.json"), key=lambda f: f.name)
    except OSError:
        return []
    return [(f.with_suffix(".onnx"), about) for f in files if (about := _read(f)) and f.with_suffix(".onnx").is_file()]


def newest(folder, game: str) -> tuple[Path, dict] | None:
    found = all_of(folder, game)
    return found[-1] if found else None


def put(folder, game: str, network: Path, about: dict) -> Path:
    """A new one, with its weights, if they are beside it. Everybody uses it from now on."""
    network, name, last = Path(network), time.strftime("%Y-%m-%d_%H%M%S"), newest(folder, game)
    if last and last[0].stem >= name:  # of the same second, or of a computer whose clock is ahead: the last name is the newest one
        name = last[0].stem + "a"
    to = Path(folder) / game / FOLDER / f"{name}.onnx"
    for end in (*WEIGHTS, ".onnx"):
        if network.with_suffix(end).is_file():
            write_bytes(to.with_suffix(end), network.with_suffix(end).read_bytes())
    _write(to.with_suffix(".json"), {"at": time.strftime("%Y-%m-%d"), **about})
    return to


def _drop(copies) -> None:
    for f in copies:
        try:
            f.unlink()
        except OSError:  # in use
            pass


def fetch(folder, game: str, to, rests=lambda: False) -> tuple[Path, dict] | None:
    """The newest one, copied to this computer: a server that is away then stops nothing. May take long, so not in the thread of a window.
    rests: this computer has something more important to do. Then copying is given up (InterruptedError)."""
    found = newest(folder, game)
    if found is None:
        if (Path(folder) / game / FOLDER).is_dir():  # the folder is not away: the last one was taken back
            _drop((Path(to) / game).glob("*.onnx"))
        return None
    file, about = found
    own = Path(to) / game / file.name
    if not own.is_file() or own.stat().st_size != file.stat().st_size:
        own.parent.mkdir(parents=True, exist_ok=True)
        part = own.with_name(own.name + ".tmp")
        with open(file, "rb") as source, open(part, "wb") as target:
            while piece := source.read(2 ** 20):
                if rests():
                    raise InterruptedError
                target.write(piece)
        part.replace(own)
    copies = sorted(own.parent.glob("*.onnx"), key=lambda f: f.name)
    at = copies.index(own)
    _drop((*copies[:max(0, at + 1 - KEPT)], *copies[at + 1:]))  # those after it were taken out of the shared folder
    return own, about


def here(to, game: str) -> Path | None:
    """The newest one that was copied to this computer."""
    files = sorted((Path(to) / game).glob("*.onnx"), key=lambda f: f.name)
    return files[-1] if files else None


def at_hand(to, game: str) -> Path | None:
    """The newest one from the shared folder, or, if there is none, the last by name in models/<game>/. For a quest of the lab itself with outlines: then that for
    cells."""
    first = here(to, game) or here(MODELS, game)
    return at_hand(to, "cells") if first is None and game.startswith("cells-") else first  # outlines of other things: what finds cells is a beginning


def with_those_of_pyris(network, game: str) -> tuple[str, ...]:
    """What proposes the marks: this network (None: there is none yet), and behind it those that come with pyRIS, for the body parts that it does not know."""
    return tuple(map(str, [*([network] if network else []), *(f for f in WITH_PYRIS.get(game, ()) if f.is_file())]))


# ------------------------------------------------------------------ the training
def state(folder, game: str) -> dict:
    """What the computer that trains has said last: state (training | waiting: it was interrupted | done | failed), answers (images of this training), before
    (of the one before it, while it trains), done (0 to 1), better, words, computer. An empty dict: nothing yet."""
    return _read(Path(folder) / game / STATE)


def learned_from(told: dict) -> int:
    """How many answered images there were at the last training that has ended."""
    return int(told.get("before" if told.get("state") == "training" else "answers", 0))


def say(folder, game: str, **what) -> None:
    _write(Path(folder) / game / STATE, {**what, "at": time.strftime("%Y-%m-%d %H:%M:%S")})


def enough(folder) -> int:
    """How many images of a game have to be answered before its first training, and before each further one. The same number for all games and all computers."""
    images = _read(Path(folder) / SETTINGS).get("images")
    return images if isinstance(images, int) and images > 0 else MORE


def set_enough(folder, images: int) -> None:
    _write(Path(folder) / SETTINGS, {"images": int(images)})


def next_at(before: int, images: int = MORE) -> int:
    """How many images have to be answered for the next training, after one with so many. images: from enough(). Later it is a quarter more."""
    return before + max(images, before // 4)


def in_words(told: dict, answered: int, images: int = MORE) -> str:
    """told: from state(); images: from enough(). For the page."""
    if told.get("state") == "training":
        return f"A network learns from {told.get('answers', 0)} images now, {100 * told.get('done', 0):.0f} % done"
    missing = next_at(learned_from(told), images) - answered
    words = f"The next network learns after {missing} more image{'s' * (missing != 1)}" if missing > 0 else "There are enough images for the next network"
    return f"The last training failed: {told.get('words', '')}\n{words}" if told.get("state") == "failed" else words


def against(old: dict, new: dict) -> str:
    """What speaks against a new network. If nothing does (""), all setups use it before anybody has looked at it.

    old, new: what both found in the same images, which neither has learned from: right, missed, wrong, and f1. For points also close: at most as many as are
    right, fewer the farther away they are. In a comparison, a network that is no better wins half of the time. So a new one has to make fewer errors by more
    than such numbers vary by themselves: by the root of all of them. And it has to find about as much as the one before: otherwise one that marks hardly
    anything wins, because it is seldom wrong, and Quests would not ask about the rest any more."""
    before, after = (n["right"] + n["missed"] + n["wrong"] - n.get("close", n["right"]) for n in (old, new))
    if new["f1"] <= old["f1"]:
        return "So the one before stays"
    if new["right"] + new["missed"] < FEWEST:
        return f"With fewer than {FEWEST} to find, this says little, so the one before stays until there are more answers"
    if new["right"] < FINDS * old["right"]:
        return "It is seldom wrong, but it finds less than the one before, so that one stays"
    if before - after <= math.sqrt(before + after):
        return "That can be chance, so the one before stays until there are more answers"
    return ""


def clearly_better(old: dict, new: dict) -> bool:
    return not against(old, new)


ONE_OF = 5
_RENAMED = re.compile(r"(?:.*/)?r\d{5}-(\d{5})([ab])", re.DOTALL)


def renamed(by_name: int, by_chance: int, apart: bool) -> str:
    """The name of a place in a zip for another computer (parcel.py): how the real one is sorted by its name and by its number(), and whether it is kept apart."""
    return f"r{by_name:05d}-{by_chance:05d}{'a' if apart else 'b'}"


def number(name: str) -> int:
    """Of a place: by chance, but always the same, on each computer."""
    if m := _RENAMED.fullmatch(name):
        return ONE_OF * int(m[1]) + (m[2] == "b")
    return int(hashlib.md5(name.encode()).hexdigest(), 16)


def kept_apart(places) -> set:
    """One of five places in the brain (or recordings) is never trained with, and serves to compare the networks: always the same ones, also when others
    are added."""
    names = sorted(set(places), key=number)
    if len(names) < 2:
        raise ValueError("Answers for at least two recordings are needed: one of them is kept apart for the comparison.")
    return {n for n in names if number(n) % ONE_OF == 0 and n != names[-1]} or {names[0]}
