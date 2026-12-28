"""An installed pyRIS (packaging/): its version, and the packages that are added on the user's computer.

Some packages of makers bring libraries that may not be handed on together with pyRIS (GPL-3.0), or whose source code is not published. The installer downloads them from PyPI if they are
ticked there. By hand, with the program for the command line in the folder of pyRIS:

    pyris-console --add pco

Which file is meant, and its checksum, is in packages/list.json, made of uv.lock when the installer was made. Without a network, the file
can be put into the folder packages/ before.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from . import own_process

CHOICES = {  # what is added together: (as the installer calls it, packages)
    "pco": ("Cameras of pco (pco.edge, pco.panda)", ("pco",)),
    "harvesters": ("GenICam cameras (Basler, FLIR, Allied Vision)", ("harvesters", "genicam")),
    "pyxdaq": ("XDAQ of KonteX", ("pyxdaq", "pylibxdaq")),
    "brainflow": ("EEG amplifiers for people (BrainFlow)", ("brainflow",)),
    "sensapex": ("Micromanipulators of Sensapex", ("sensapex",)),
    "sonpy": ("Spike2 files of CED (.smrx)", ("sonpy",)),
}
FOLDER = own_process.ROOT / "packages"
VERSION_FILE = own_process.ROOT / "version.txt"
SAID = "last.txt"  # in FOLDER: what the last --add said, for the installer
WAIT_S = 30.0  # without any answer of PyPI


def version() -> str:
    """Of an installed pyRIS, as "0.1.0rc1 84669ff1ab": number and version in git. "" if it runs from a clone."""
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _listed() -> dict:
    """{package: {url, sha256, size}}"""
    try:
        return json.loads((FOLDER / "list.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _place(entry: dict) -> Path:
    """One folder for each file: after an update that needs another version, the old one is not used any more."""
    return FOLDER / Path(entry["url"].rsplit("/", 1)[-1]).stem


def use() -> None:
    """Makes the added packages known to this process. After those of pyRIS itself, so that they replace none."""
    for entry in _listed().values():
        if (place := _place(entry)).is_dir() and str(place) not in sys.path:
            sys.path.append(str(place))
    if not any(isinstance(f, _Missing) for f in sys.meta_path):
        sys.meta_path.append(_Missing())


class _Missing:
    """Asked last: says how to add a package, in place of "No module named"."""

    def find_spec(self, name, path=None, target=None):
        if how_to_add(name):
            raise ModuleNotFoundError(f"The package {name} is not installed. {how_to_add(name)}", name=name)


def how_to_add(package: str) -> str:
    choice = next((c for c, (_, packages) in CHOICES.items() if package in packages), None)
    return f'Start the installer of pyRIS again and tick "{CHOICES[choice][0]}".' if choice else ""


def how(package: str, otherwise: str) -> str:
    """How the user gets a package that is missing. otherwise: with a clone of pyRIS."""
    return own_process.packed() and how_to_add(package) or otherwise


def _fetch(entry: dict) -> bytes:
    import hashlib  # these here, because every process of pyRIS reads this file at its start
    import urllib.request
    name = entry["url"].rsplit("/", 1)[-1]
    if (here := FOLDER / name).is_file():
        data = here.read_bytes()
    else:
        try:
            with urllib.request.urlopen(entry["url"], timeout=WAIT_S) as answer:
                data = answer.read()
        except OSError as error:
            raise RuntimeError(f"{name} could not be downloaded ({error}). Without a network: download {entry['url']} on another computer, put the file into "
                               f"{FOLDER} and try again.") from None
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise RuntimeError(f"{name} is not the file that this version of pyRIS was made with (its checksum is different). It was not installed.")
    return data


def _unpack(file: Path, place: Path) -> None:
    """As pip does it, for packages without programs of their own."""
    import zipfile
    new = place.with_name(place.name + ".part")
    shutil.rmtree(new, ignore_errors=True)
    with zipfile.ZipFile(file) as z:
        z.extractall(new)
    for data in list(new.glob("*.data")):
        for kind in ("purelib", "platlib"):
            if (data / kind).is_dir():
                shutil.copytree(data / kind, new, dirs_exist_ok=True)
        shutil.rmtree(data)
    shutil.rmtree(place, ignore_errors=True)
    new.rename(place)


def add(choice: str, say=print) -> None:
    """Raises RuntimeError with what the user can do."""
    if choice not in CHOICES:
        raise RuntimeError(f"There is no {choice}. There are: {', '.join(CHOICES)}.")
    listed = _listed()
    for package in CHOICES[choice][1]:
        if package not in listed:
            raise RuntimeError(f"{package} is not in {FOLDER / 'list.json'}: only an installed pyRIS can add packages.")
        entry = listed[package]
        place = _place(entry)
        if place.is_dir():
            say(f"{package} is there already.")
            continue
        say(f"{package}, {entry['size'] / 1e6:.1f} MB ...")
        file = FOLDER / f"{place.name}.download"
        try:
            file.write_bytes(_fetch(entry))
            _unpack(file, place)
        except OSError as error:
            raise RuntimeError(f"{package} could not be written: {error}") from None
        finally:
            file.unlink(missing_ok=True)
        for old in FOLDER.glob(f"{place.name.partition('-')[0]}-*"):  # of the version before
            if old.is_dir() and old != place:
                shutil.rmtree(old, ignore_errors=True)
        say(f"{package} is installed.")


def main(choices) -> int:
    said, code = [], 0

    def say(text: str) -> None:
        said.append(text)
        print(text, flush=True)
    for choice in choices or [""]:
        try:
            add(choice, say)
        except RuntimeError as error:
            say(str(error))
            code = 1
    if FOLDER.is_dir():
        (FOLDER / SAID).write_text("\n".join(said), encoding="utf-8")
    return code
