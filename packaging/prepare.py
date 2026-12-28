"""For the installer (.github/workflows/installer.yml):

    python packaging/prepare.py --leave-out       options for uv sync, for the packages that are not handed on with pyRIS
    python packaging/prepare.py 0.1.0rc1          puts what else belongs to pyRIS beside the packed program in dist/pyRIS
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "dist" / "pyRIS"
BESIDE = ("rigs", "keller-lab-setups", "devices", "models", "quests", "roi_templates", "tools", "src", "labstyle", "LICENSE")  # read or run as files. src: also by programs that train networks
AS_SHIPPED = ("rigs", "devices")  # twice, so that an update sees which of them were changed on the computer
TAGS = ("cp312-win_amd64", "none-win_amd64", "none-any")  # of files that run there
VERSION = r"\d+\.\d+\.\d+((a|b|rc)\d+)?"


def _choices() -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from pyris.engine.added import CHOICES
    return CHOICES


def not_shipped() -> set[str]:
    return {p for _, packages in _choices().values() for p in packages}


def to_add() -> dict:
    """{package: {url, sha256, size}} as in uv.lock."""
    lock = {p["name"]: p for p in tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]}
    out = {}
    for name in sorted(not_shipped()):
        fits = [w for w in lock[name]["wheels"] if any(w["url"].endswith(f"{t}.whl") for t in TAGS)]
        if len(fits) != 1:
            raise SystemExit(f"{name}: {len(fits)} files in uv.lock fit Windows and Python 3.12, not one.")
        out[name] = {"url": fits[0]["url"], "sha256": fits[0]["hash"].removeprefix("sha256:"), "size": fits[0]["size"]}
    return out


# Licences that ask only for their text to be handed on. Everything else is looked at by a person and then named in licences/SOURCES.md and here
SIMPLE = re.compile(r"\b(MIT|MIT-0|BSD|0BSD|Apache|ISC|PSF|Zlib|CC0|Python Software Foundation)\b", re.IGNORECASE)
LOOKED_AT = {"pyside6-essentials", "shiboken6", "pylablib-lightweight", "certifi", "tqdm"}
OWN_TEXT = {"av", "hdf5plugin", "pyserial", "pyside6-essentials", "sounddevice"}  # their packages do not have all texts: licences/<name>-<version>.txt
MADE_WITH = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pywin32-ctypes", "pip", "pyris"}  # not in it, or pyRIS itself


def _licence(about) -> str:
    named = [c.rsplit("::", 1)[-1].strip() for c in about.get_all("Classifier", []) if c.startswith("License") and not c.endswith("OSI Approved")]
    return about["License-Expression"] or ", ".join(named) or " ".join((about["License"] or "").split())[:60]


def _source(about) -> str:
    urls = dict([part.strip() for part in u.split(",", 1)] for u in about.get_all("Project-URL", []))
    known = next((url for name, url in urls.items() if re.search("source|repo|code|github", name, re.IGNORECASE)), "")
    return known or next((url for url in urls.values() if re.match(r"https?://github\.com/", url)), "") or about["Home-page"] or f"https://pypi.org/project/{about['Name']}/"


def licences(to: Path) -> None:
    """The licence of every package that is installed here. Stops if one has none, or one that nobody has looked at."""
    import importlib.metadata as metadata
    to.mkdir(parents=True, exist_ok=True)
    rows, wrong = [], []
    for d in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
        about, name = d.metadata, d.metadata["Name"].lower().replace("_", "-")
        if name in MADE_WITH:
            continue
        licence, own = _licence(about), HERE / "licences" / f"{d.metadata['Name']}-{d.version}.txt"
        texts = [f for f in d.files or () if re.search(r"licen[sc]e|copying|copyright|notice", str(f), re.IGNORECASE) and f.suffix not in (".py", ".pyc", ".pyi")]
        for f in texts:
            place = to / name / str(f).replace("..", "").replace("/", "_").replace("\\", "_")
            place.parent.mkdir(exist_ok=True)
            shutil.copyfile(f.locate(), place)
        if name in OWN_TEXT and not own.is_file():
            wrong.append(f"{name} {d.version}: there is no {own.name} for this version")
        if not texts and name not in OWN_TEXT | {"shiboken6"}:  # its licence is LGPL-3.0.txt
            wrong.append(f"{name}: no text of its licence in the package")
        copied = SIMPLE.search(licence) and not re.search("GPL|Proprietary", licence) or not licence and texts
        if not copied and name not in LOOKED_AT:
            wrong.append(f"{name}: {licence or 'it does not say which licence it has'}")
        rows.append(f"| {about['Name']} {d.version} | {licence or 'see its text'} | {_source(about)} |")
    if wrong:
        raise SystemExit("Look at these licences before pyRIS is handed on with them (packaging/licences/SOURCES.md):\n" + "\n".join(wrong))
    for f in (HERE / "licences").glob("*.txt"):
        shutil.copyfile(f, to / f.name)
    python = next(p for p in (Path(sys.base_prefix) / n for n in ("LICENSE.txt", "LICENSE", "lib/python3.12/LICENSE.txt")) if p.is_file())
    shutil.copyfile(python, to / "Python.txt")
    sources = (HERE / "licences" / "SOURCES.md").read_text(encoding="utf-8")
    (to / "SOURCES.md").write_text(sources + "\n## All packages\n\n| Package | Licence | Source code |\n|---|---|---|\n" + "\n".join(rows) + "\n", encoding="utf-8")


# Codecs whose terms do not fit the GPL or that need the library of a company, and files for other computers: pyris.spec leaves them out
KEPT_OUT = ("libh5sz.dll", "libh5sz3.dll", "_sz3.", "_heif.", "_jetraw.", "-asio.dll", "libportaudio32bit", "libportaudioarm64")


def kept_out(name: str) -> bool:
    return any(k in name for k in KEPT_OUT)


def beside(version: str) -> None:
    if there := [str(f) for f in (OUT / "_internal").rglob("*") if kept_out(f.name)]:
        raise SystemExit(f"These should not be in it: {', '.join(there)}")
    if not re.fullmatch(VERSION, version):
        raise SystemExit(f"{version} is no version such as 0.1.0 or 0.1.0rc1.")
    files = subprocess.run(["git", "ls-files", "-z", *BESIDE], cwd=ROOT, check=True, capture_output=True, encoding="utf-8").stdout.split("\0")
    for name in filter(None, files):
        for to in (OUT / name, *([OUT / "shipped" / name] if name.split("/")[0] in AS_SHIPPED else [])):
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, to)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    (OUT / "version.txt").write_text(f"{version} {commit[:10]}\n", encoding="utf-8")
    licences(OUT / "licences")
    (OUT / "packages").mkdir(exist_ok=True)
    (OUT / "packages" / "list.json").write_text(json.dumps(to_add(), indent=1), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "--leave-out":
        print(" ".join(f"--no-install-package {p}" for p in sorted(not_shipped())))
    else:
        beside(sys.argv[1])
