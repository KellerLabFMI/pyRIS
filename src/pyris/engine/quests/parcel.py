"""The answers of the Quests as one zip, for a training on another computer, and its networks as one zip back.

    python -m pyris.engine.quests.parcel answers FOLDER FILE.zip [--games GAME ...]      all images with an answer, and the networks in use
    python -m pyris.engine.quests.parcel networks FOLDER FILE.zip [--games GAME ...]     the newest network of each quest
    python -m pyris.engine.quests.parcel open FILE.zip FOLDER [--replace]                 either of them into another folder for Quests

Inside, the files lie as in the folder that all setups share (files.py), so tools/quests/trainer.py reads an opened one like any other. A zip with answers also
has the programs for the training (PROGRAMS), so the other computer needs no copy of pyRIS: tools/quests/train_on_colab.ipynb takes them from there. pyRIS itself
never unpacks or runs what lies there.

The zip leaves the lab. So it names no person, setup, recording, folder or computer: only the fields that a training needs are copied, and names are replaced by
numbers. The template of a quest stays in the lab as well: where it lies is enough to learn from. Which recordings a training keeps apart must not depend on that: a network would be tested with what it has learned from. Therefore the new name
of a recording says how the old one is sorted, and whether it is kept apart (networks.number).

What comes back is not trusted: only files with names that we give are taken out, nothing in them is run, and a network is tried before anybody uses it.

It runs in a process of its own, which the page Training starts and ends, and stops when something is recorded.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pickletools
import re
import shutil
import sys
import tempfile
import time
import zipfile
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np

from .. import helpers, savefile
from ..config import REPO_ROOT
from . import files, networks, own

ANSWERS, NETWORKS = "answers", "networks"
ABOUT, FORMAT, VERSION = "pyris_quests.json", "pyRIS quests", 1
LEFT_OUT = "left out of the zip"  # in place of the folder with the images of a quest
LARGEST = 2 * 2 ** 30  # bytes of a network
PROGRAMS = "programs/pyRIS"  # in a zip with answers
TRAINING = ("LICENSE", "src/pyris/__init__.py", "src/pyris/engine/**/*.py", "tools/quests/*.py", "tools/cellpose/*.py", "tools/deepd3/*.py", "tools/deeplabcut/*.py")  # these
SPARE = 2 ** 30  # bytes that stay free on the disk
SAY_S = 1.0
OLD_S = 24 * 3600.0
# What a training may need. A field that is not here stays in the lab
OF_QUESTION = ("game", "image", "kinds", "um", "aspect", "z_um", "marks", "places", "sure", "upright", "parts", "way", "title", "choices", "proposed", "across_px",
               "placed")
OF_ANSWER = ("said", "marks", "left_out", "whole", "added", "how", "clicks", "places", "parts", "chosen", "placed", "spine_shapes", "seen", "at", "seconds")
OF_NETWORK = ("at", "answers", "images", "images_apart", "spines", "none", "cells", "parts", "choices", "before", "called", "better", "from")
FOUND = ("right", "missed", "wrong", "close", "f1")
_GAME = rf"(?:{'|'.join(files.GAMES)}|(?:{'|'.join(files.OWN)})-[A-Za-z0-9][\w-]*)"
_QUESTION = re.compile(rf"({_GAME})/setup\d+/rec\d+__\d+(?:\.person\d+(?:-vr)?|\.{files.PROGRAM})?\.npz", re.ASCII)
_NETWORK = re.compile(rf"({_GAME})/{networks.FOLDER}/([\w-]+)\.(?:onnx|json|pt|pth)", re.ASCII)
_OWN = re.compile(rf"{own.FOLDER}/({_GAME})/(?:{re.escape(own.ABOUT)}|{re.escape(own.CODE)})", re.ASCII)
_PROGRAM = re.compile(rf"{PROGRAMS}/(?:LICENSE|(?:src|tools)/(?:\w+/)+\w+\.py)", re.ASCII)
# What the weights of a network may be made of. Python runs whatever else such a file names
_IN_WEIGHTS = re.compile(r"collections OrderedDict|torch\._utils _rebuild_(?:tensor_v2|parameter)|torch (?:Float|Half|Double|Long|Int|Bool|Byte|BFloat16)Storage")


class Nothing(ValueError):
    """There is nothing to put into a zip."""


# ------------------------------------------------------------------ new names
def _key(game: str, by_code: bool, setup: str, place: str) -> str:
    """As the training of this game calls a recording when it decides which ones are kept apart."""
    return f"{setup}/{place}" if files.like(game) in ("choice", "cells", "place") and not by_code else place


def new_places(keys) -> dict[str, str]:
    """{key: new name}. They are sorted as before, both by their names and by networks.number, and the same ones are kept apart."""
    keys = sorted(set(keys))
    by_chance = {key: n for n, key in enumerate(sorted(keys, key=networks.number))}
    return {key: networks.renamed(n, by_chance[key], networks.number(key) % networks.ONE_OF == 0) for n, key in enumerate(keys)}


def _people(entries) -> dict[str, str]:
    """The same person with a headset stays the same person."""
    names = sorted({who.removesuffix(files.IN_VR) for e in entries for who in e.by})
    known = {name: f"person{n}" for n, name in enumerate(names, 1)}
    return {who: known[who.removesuffix(files.IN_VR)] + files.IN_VR * who.endswith(files.IN_VR) for e in entries for who in e.by}


def _place(e: files.Entry) -> str:
    """ValueError: the file is damaged."""
    try:
        place, recording = files.glance(e.file, "place", "recording")
    except ValueError:  # one from before there were places, or a damaged one
        q = files.read(e.file)
        place, recording = q.place, q.recording
    return str(place or recording)


# ------------------------------------------------------------------ into a zip
class _Waits:
    """Whoever packs or opens asks it between two files."""

    def __init__(self, rests, say, disk: Path | None = None):
        """disk: a folder on that which is written to. Some space stays free there: recordings may need it."""
        self.rests, self.say, self.disk, self._said = rests, say, disk, -SAY_S

    def __call__(self, words: str = "") -> None:
        if self.rests():
            raise InterruptedError("This computer records")
        if time.monotonic() - self._said > SAY_S:
            self._said = time.monotonic()
            if self.disk is not None and shutil.disk_usage(self.disk).free < SPARE:
                raise ValueError(f"Not enough space on the disk: {SPARE / 1e9:.0f} GB have to stay free in {self.disk}")
            if words:
                self.say(words)


def _put(z: zipfile.ZipFile, name: str, data: bytes, at: float, how: int = zipfile.ZIP_STORED) -> None:
    when = max(time.localtime(at)[:6], (1980, 1, 1, 0, 0, 0))
    z.writestr(zipfile.ZipInfo(name, when), data, how)  # not compressed once more: what is large is so already


def _new_zip(out: Path, fill) -> dict:
    """As a whole or not at all. fill(zip) gives what is said about it."""
    out = Path(out)
    part = out.with_name(out.name + ".part")
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED) as z:
            about = {"format": FORMAT, "version": VERSION, **fill(z)}
            _put(z, ABOUT, json.dumps(about, indent=1).encode(), time.time())
        savefile.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return about


def about_network(about: dict) -> dict:
    """Without the names of setups and recordings that are in there too."""
    out = {k: about[k] for k in OF_NETWORK if k in about}
    return {**out, **{which: {k: about[which][k] for k in FOUND if k in about[which]} for which in ("old", "new") if isinstance(about.get(which), dict)}}


def without_origin(onnx: bytes) -> bytes:
    """The network without the entry `trained_as`: the name of the file from which it was made, which may be anything. An .onnx file is a row of numbered
    fields (protobuf); such entries are those with the number 14. ValueError: it is no such file."""
    def number(at):
        value = shift = 0
        while True:
            value |= (onnx[at] & 127) << shift
            at, shift = at + 1, shift + 7
            if onnx[at - 1] < 128:
                return value, at
    out, at = [], 0
    try:
        while at < len(onnx):
            tag, end = number(at)
            if tag & 7 == 2:
                size, end = number(end)
                what = onnx[end:end + size] if tag >> 3 == 14 else b""
                end += size
            elif tag & 7 == 0:
                what, (_, end) = b"", number(end)
            else:
                raise ValueError("This is no network in an .onnx file")
            if end > len(onnx):
                raise IndexError
            if not what.startswith(b"\n\x0atrained_as"):
                out.append(onnx[at:end])
            at = end
    except IndexError:
        raise ValueError("The .onnx file is damaged") from None
    return b"".join(out)


def _put_network(z, folder, game: str) -> tuple[str, dict]:
    file, about = networks.newest(folder, game)
    about = about_network(about)
    for end in (".onnx", *networks.WEIGHTS):
        if (one := file.with_suffix(end)).is_file():
            data = one.read_bytes()
            if end == ".onnx":
                try:
                    data = without_origin(data)
                except ValueError:  # the lab's own code may write what it wants
                    pass
            _put(z, f"{game}/{networks.FOLDER}/{file.stem}{end}", data, one.stat().st_mtime)
    _put(z, f"{game}/{networks.FOLDER}/{file.stem}.json", json.dumps(about, indent=1).encode(), time.time())
    return file.name, about


def programs(root: Path = REPO_ROOT) -> list[Path]:
    """The files with which a training runs, without the rest of pyRIS. ValueError: they are not here."""
    found = [file for pattern in TRAINING for file in sorted(root.glob(pattern))]
    if not (root / "tools" / "quests" / "trainer.py").is_file() or not (root / "src" / "pyris" / "engine").is_dir():
        raise ValueError(f"The programs for the training are missing in {root}")
    return found


def pack_answers(folder, out, games=None, rests=helpers.recording, say=lambda words: None) -> dict:
    """All images that somebody has answered, with the answers and the networks in use. Gives what stands in ABOUT. ValueError: there is nothing."""
    folder, waits = Path(folder), _Waits(rests, say, Path(out).parent)

    def fill(z):
        told = {}
        for game in games or files.games_in(folder):
            entries = [e for e in sorted(files.look(folder, game).values()) if e.by or e.started]
            if not any(e.by for e in entries):
                continue
            try:
                quest = None if game in files.GAMES else own.read(folder, game)
            except (OSError, ValueError) as error:
                say(f"{game} is left out: {error}")
                continue
            by_code = quest is not None and "train" in quest.does
            people, setups = _people(entries), {s: f"setup{n:02d}" for n, s in enumerate(sorted({e.setup for e in entries}), 1)}
            recordings = {r: f"rec{n:05d}" for n, r in enumerate(sorted({(e.setup, e.recording) for e in entries}), 1)}
            keys = {}
            for n, e in enumerate(entries):
                waits(f"{game}: looking at {n} of {len(entries)} images")
                try:
                    keys[e] = _key(game, by_code, e.setup, _place(e))
                except (OSError, ValueError) as error:
                    say(f"Left out: {error}")
            places, images = new_places(keys.values()), 0
            for n, (e, key) in enumerate(keys.items()):
                waits(f"{game}: {n} of {len(keys)} images")
                try:
                    q, answers = files.read(e.file), {who: files.read_answer(e.answer_of(who)) for who in (*sorted(e.by), *(files.PROGRAM,) * e.started)}
                except (OSError, ValueError) as error:
                    say(f"Left out: {error}")
                    continue
                recording, number = recordings[e.setup, e.recording], e.name.rpartition("__")[2]
                if quest or not number.isdecimal() or "__" not in e.name:  # there it is made from the name of a file. For spines it says how long the piece is
                    number = n
                name = f"{recording}__{number:>03}"
                q = files.Question(setup=setups[e.setup], recording=recording, place=places[key], name=name, **{k: getattr(q, k) for k in OF_QUESTION})
                at = f"{game}/{q.setup}/{name}"
                _put(z, at + files.END, files._pack(q), e.file.stat().st_mtime)
                for who, a in answers.items():
                    by = files.PROGRAM if who == files.PROGRAM else people[who]
                    _put(z, f"{at}.{by}{files.END}", files._pack(files.Answer(by=by, **{k: getattr(a, k) for k in OF_ANSWER})), e.answer_of(who).stat().st_mtime)
                images += bool(e.by)
            told[game] = {"title": quest.title if quest else "", "images": images, "network": "", "code": by_code}
            if quest is not None:
                _put(z, f"{own.FOLDER}/{game}/{own.ABOUT}", own.as_text(replace(quest, images=LEFT_OUT, files="*", even=quest.both_sides)).encode(), time.time())
                if by_code:
                    _put(z, f"{own.FOLDER}/{game}/{own.CODE}", quest.code, time.time())
        if not told:
            raise ValueError("No image is answered yet: play Quests first")
        begin = {"cells"} if any(files.like(g) == "cells" and networks.newest(folder, g) is None for g in told) else set()  # other outlines begin with that for cells
        for game in sorted({*told, *begin}):
            if networks.newest(folder, game):
                waits(f"{game}: its network")
                name = _put_network(z, folder, game)[0]
                if game in told:
                    told[game]["network"] = name
        waits("The programs for the training")
        for file in programs():
            _put(z, f"{PROGRAMS}/{file.relative_to(REPO_ROOT).as_posix()}", file.read_bytes(), file.stat().st_mtime, zipfile.ZIP_DEFLATED)
        return {"what": ANSWERS, "games": told}
    return _new_zip(out, fill)


def pack_networks(folder, out, games=None, rests=helpers.recording, say=lambda words: None) -> dict:
    """The newest network of each quest, but none that came here in a zip with answers. ValueError: there is none."""
    folder, waits = Path(folder), _Waits(rests, say, Path(out).parent)

    def fill(z):
        told = {}
        for game in games or files.games_in(folder):
            found = networks.newest(folder, game)
            if found and not found[1].get("came"):
                waits(f"{game}: its network")
                name, about = _put_network(z, folder, game)
                try:
                    quest = None if game in files.GAMES else own.read(folder, game)
                except (OSError, ValueError):  # its network may be of use all the same
                    quest = None
                told[game] = {"title": quest.title if quest else "", "network": name, "about": about}
        if not told:
            raise Nothing("There is no new network")
        return {"what": NETWORKS, "games": told}
    return _new_zip(out, fill)


# ------------------------------------------------------------------ out of a zip
_BROKEN = zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, KeyError


def look(file) -> dict:
    """What is in it: {"what": ANSWERS or NETWORKS, "games": {game: ...}}. ValueError: why it cannot be used."""
    try:
        with zipfile.ZipFile(file) as z:
            return _looked(z)
    except _BROKEN as error:
        raise ValueError(f"{Path(file).name} is not a zip that Quests has written, or it is damaged ({error})") from None


def _looked(z: zipfile.ZipFile) -> dict:
    if z.getinfo(ABOUT).file_size > 2 ** 20:
        raise ValueError("The zip is damaged")
    try:
        about = json.loads(z.read(ABOUT))
        what, games = about["what"], about["games"]
        good = about["format"] == FORMAT and what in (ANSWERS, NETWORKS) and all(re.fullmatch(_GAME, g, re.ASCII) and isinstance(v, dict) for g, v in games.items()) and games
    except (ValueError, TypeError, KeyError, AttributeError):
        good = False
    if not good:
        raise ValueError("This zip was not written by Quests")
    if about["version"] != VERSION:
        raise ValueError("This zip was written by another version of pyRIS. Use the same version at both places")
    names = [i.filename for i in z.infolist()]
    if len(set(names)) < len(names):
        raise ValueError("The zip is damaged: it has a file twice")
    for i in z.infolist():
        name, network = i.filename, _NETWORK.fullmatch(i.filename)
        if not (name == ABOUT or network or what == ANSWERS and (_QUESTION.fullmatch(name) or _OWN.fullmatch(name) or _PROGRAM.fullmatch(name))):
            raise ValueError(f"The zip has a file that does not belong there: {name[:80]!r}")
        if network and i.file_size > LARGEST:
            raise ValueError(f"{name} is too large for a network")
    return about


def _take_out(z: zipfile.ZipFile, to: Path, waits) -> None:
    all_ = [i for i in z.infolist() if not i.filename.startswith(PROGRAMS)]  # we have our own, and run none from a zip
    needed = sum(i.file_size for i in all_)
    if needed + SPARE > shutil.disk_usage(to).free:
        raise ValueError(f"Not enough space on the disk: {needed / 1e9:.1f} GB are needed in {to}")
    for n, i in enumerate(all_):
        waits(f"{n} of {len(all_)} files")
        file = to / i.filename  # its name was compared with those that we give
        file.parent.mkdir(parents=True, exist_ok=True)
        with z.open(i) as source, open(file, "wb") as target:
            shutil.copyfileobj(source, target, 2 ** 20)
        at = time.mktime((*i.date_time, 0, 0, -1))  # the training for cells takes the newest answer by this
        os.utime(file, (at, at))


def _check_weights(file: Path) -> None:
    """The weights from which a training goes on are a file of PyTorch, in which Python objects are described. Whoever opens it carelessly runs what stands
    there, so it may name nothing but the parts of tables of numbers. It is only read for that."""
    try:
        with zipfile.ZipFile(file) as z:
            inside = [n for n in z.namelist() if n.endswith(".pkl")]
            if len(inside) != 1 or z.getinfo(inside[0]).file_size > 2 ** 26:
                raise ValueError
            for op, what, _ in pickletools.genops(z.read(inside[0])):
                if op.name == "GLOBAL" and not _IN_WEIGHTS.fullmatch(what) or op.name in ("STACK_GLOBAL", "INST", "OBJ", "NEWOBJ", "NEWOBJ_EX", "EXT1", "EXT2", "EXT4"):
                    raise ValueError
    except (*_BROKEN, ValueError):
        raise ValueError(f"The weights ({file.name}) are not only numbers, or damaged. They are not used") from None


def check_network(game: str, file: Path, quest: own.Quest | None = None) -> None:
    """Tries it with an empty image. ValueError: it is none for this quest."""
    if quest is not None and "train" in quest.does:
        return  # only the lab's own code knows what it is
    kind = files.like(game)
    try:
        if kind == "spines":
            from ..twophoton.spines import TILE, Network
            net = Network(file, 2)
            good = all(np.isfinite(part).all() for both in net.planes(np.zeros((1, TILE, TILE), np.float32), net.um_per_z) for part in both)
        elif kind == "cells":
            from ..twophoton.cells import Network
            net = Network(file, 2)
            out = net(np.zeros((net.tile, net.tile), np.float32))
            good = out.shape == (3, net.tile, net.tile) and np.isfinite(out).all()
        elif kind == "pose":
            from ..behaviour.model import PoseModel
            net = PoseModel(str(file.resolve()))
            good = net.find(np.zeros((256, 320), np.uint8)).shape == (len(net.parts), 3)
            if quest is not None and not set(net.parts) <= set(quest.points):
                raise ValueError(f"It finds other points: {', '.join(net.parts)}")
        elif kind == "place":
            from .placing import Network
            net = Network(file, 2)
            good = np.isfinite(net(np.zeros((64, 64), np.float32)).placed).all()
        else:
            from .choice import Network
            net = Network(file, 2)
            good = net.likely(np.zeros((64, 64), np.float32)).shape == (len(net.choices),)
            if quest is not None and "images" not in quest.does and not set(net.choices) <= set(quest.choices):
                raise ValueError(f"It knows other answers: {', '.join(net.choices)}")
    except ImportError as error:
        raise ValueError(f"The library for networks is not installed. In the folder of pyRIS: uv sync --extra find-cells-spines ({error})") from None
    except ValueError as error:
        raise ValueError(f"The network for {quest.title if quest else game} cannot be used. {error}") from None
    except Exception as error:  # whatever the library says about a file that is none
        raise ValueError(f"The network for {quest.title if quest else game} cannot be used: {' '.join(str(error).split())[:300]}") from None
    if not good:
        raise ValueError(f"The network for {quest.title if quest else game} gives no sensible answer")


def doubts(folder, game: str, about: dict) -> str:
    """Why somebody should look before this network is used. Empty: it is clearly better than the one in use."""
    now = networks.newest(folder, game)
    if now and about.get("from") != now[0].name:
        return "It was not compared with the network that is in use now"
    try:
        against = networks.against(about["old"], about["new"])
    except (KeyError, TypeError):
        return "It is not known how good it is"
    return "By its comparison it is not clearly better than the one before" if against else ""


def in_use(folder, file, games) -> set[str]:
    """Of which games the network in this zip is the one that the folder uses already."""
    out = set()
    with zipfile.ZipFile(file) as z:
        inside = {m[1]: i for i in z.infolist() if (m := _NETWORK.fullmatch(i.filename)) and i.filename.endswith(".onnx")}
    for game in inside.keys() & set(games):
        now = networks.newest(folder, game)
        if now and now[0].stat().st_size == inside[game].file_size and zlib.crc32(now[0].read_bytes()) == inside[game].CRC:
            out.add(game)
    return out


def _open_answers(folder: Path, place: Path, games) -> None:
    for game in games:
        if files.look(folder, game):
            raise ValueError("This folder has images of the same quest already. Open the zip in a folder for Quests that has none, on the computer that trains")
        if own.folder_of(folder, game).exists():
            raise ValueError(f"There is a quest {game} in this folder already")
        if game not in files.GAMES:
            own.read(place, game)  # ValueError: it cannot be used
    for network in place.glob(f"*/{networks.FOLDER}/*.onnx"):
        if networks.newest(folder, network.parent.parent.name):
            raise ValueError("This folder has a network of the same quest already, which would be replaced. Open the zip in a folder for Quests that has none")
    for file in sorted(place.glob(f"*/{networks.FOLDER}/*"), key=lambda f: f.suffix == ".json"):  # the .json last: from then on it counts
        if file.suffix in networks.WEIGHTS:
            _check_weights(file)
        elif file.suffix == ".json":
            file.write_text(json.dumps({**networks._read(file), "came": True}), encoding="utf-8")
    for file in sorted(place.glob(f"*/{networks.FOLDER}/*"), key=lambda f: f.suffix == ".json"):
        to = folder / file.relative_to(place)
        to.parent.mkdir(parents=True, exist_ok=True)
        savefile.replace(file, to)
    for game in games:
        for setup in (place / game).glob("setup*"):
            (folder / game).mkdir(parents=True, exist_ok=True)
            savefile.replace(setup, folder / game / setup.name)
        if game not in files.GAMES:
            own.folder_of(folder, game).parent.mkdir(parents=True, exist_ok=True)
            savefile.replace(own.folder_of(place, game), own.folder_of(folder, game))


def _open_networks(folder: Path, place: Path, games, replace_: bool) -> None:
    ready = []
    for game in games:
        found = networks.newest(place, game)
        if found is None:
            raise ValueError(f"The zip has no network for {game}")
        file, about = found
        quest = None
        if game not in files.GAMES:
            try:
                quest = own.read(folder, game)
            except FileNotFoundError:
                raise ValueError(f"There is no quest {game} in this folder") from None
        if networks.state(folder, game).get("state") == "training":
            raise ValueError("A network of the same quest is being trained now. Wait until it is done")
        now = networks.newest(folder, game)
        if now and now[0].read_bytes() == file.read_bytes():  # the others may be new
            continue
        if not replace_ and (why := doubts(folder, game, about)):
            raise ValueError(f"{why}. With --replace it is used nevertheless")
        for end in networks.WEIGHTS:
            if file.with_suffix(end).is_file():
                _check_weights(file.with_suffix(end))
        check_network(game, file, quest)
        ready.append((game, file, about_network(about)))
    if not ready:
        raise ValueError("These networks are in use already")
    for game, file, about in ready:  # all of them can be used
        networks.put(folder, game, file, {**about, "better": True})
        answers = about.get("answers")
        told = networks.state(folder, game)
        networks.say(folder, game, state="done", better=True, words="The network came from another computer",
                     answers=answers if isinstance(answers, int) and answers >= 0 else networks.learned_from(told))


def unpack(file, folder, replace_: bool = False, rests=helpers.recording, say=lambda words: None, mark: str = "") -> dict:
    """Answers or networks into this folder: all of the zip, or nothing. replace_: networks also if there are doubts(). mark: stands in the name of the folder
    .zip_<mark>_... in which it is opened, so that whoever ends this in the middle can take that away. Gives what stands in ABOUT. ValueError: why not."""
    folder, waits = Path(folder), _Waits(rests, say)
    folder.mkdir(parents=True, exist_ok=True)
    for left in folder.glob(".zip_*"):  # by one that was cut off; not by one that another computer opens now
        if time.time() - left.stat().st_mtime > OLD_S:
            shutil.rmtree(left, ignore_errors=True)
    try:
        with zipfile.ZipFile(file) as z, tempfile.TemporaryDirectory(prefix=f".zip_{mark}_", dir=folder, ignore_cleanup_errors=True) as place:
            about = _looked(z)
            _take_out(z, Path(place), waits)
            if about["what"] == ANSWERS:
                _open_answers(folder, Path(place), about["games"])
            else:
                _open_networks(folder, Path(place), about["games"], replace_)
            return about
    except _BROKEN as error:
        raise ValueError(f"{Path(file).name} is not a zip that Quests has written, or it is damaged ({error})") from None


def in_words(about: dict, file=None) -> str:
    games = about["games"]
    n = f"{len(games)} quest{'s' * (len(games) != 1)}"
    size = f", {max(1, math.ceil(Path(file).stat().st_size / 1e6))} MB" if file else ""
    if about["what"] == NETWORKS:
        return f"The networks of {n}{size}"
    images = sum(int(g.get("images", 0)) for g in games.values())
    return f"{images} answered image{'s' * (images != 1)} of {n}{size}"


def main(*arguments) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("do", choices=(ANSWERS, NETWORKS, "open"))
    p.add_argument("source", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--games", nargs="+", metavar="GAME")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--mark", default="", help=argparse.SUPPRESS)
    a = p.parse_args(arguments or None)
    if hasattr(sys.stdout, "reconfigure"):  # a packed pyRIS on Windows writes in the alphabet of the computer, and a quest may have any name
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from ..compression import _set_low_priority
    _set_low_priority()

    def say(words):
        print(words, flush=True)
    try:
        if a.do == "open":
            say(f"{in_words(unpack(a.source, a.target, a.replace, say=say, mark=a.mark))}: taken over from {a.source.name}")
        else:
            about = (pack_answers if a.do == ANSWERS else pack_networks)(a.source, a.target, a.games, say=say)
            say(f"{in_words(about, a.target)}: {a.target}")
    except (OSError, ValueError) as error:
        say(str(error) or "This computer records")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
