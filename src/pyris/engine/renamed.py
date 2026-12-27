"""Setups that had another name. What was saved under the old one goes on under the new one. No Qt in here.

Since 24 December 2026 the computer beside an imaging setup is one setup, named after it with -aux. Before, its auxiliary recorder, its VR controller
and its virtual reality were setups with names of their own. Since 27 December 2026 this holds for setups on a single computer too: they have no -aux."""

from __future__ import annotations

from pathlib import Path

from .savefile import write_text

# old folder in rigs/ -> new one. If a setup had several old names, the latest comes first
OLD = {
    # since 27 December 2026: what runs on the computer of an imaging setup is a part of it
    "rig1-wf-optostim-aux": "rig1-wf-optostim/vrcontrol",
    "rig1-wf-optostim-photometry": "rig1-wf-optostim/photometry",
    "rig1-wf-1c-4x-aux/vr": "rig1-wf-1c-4x/vr",
    "rig1-wf-1c-4x-aux": "rig1-wf-1c-4x/vrcontrol",
    "rig4-aux": "rig4-2p-aux",
    "rig4-vrcontrol": "rig4-2p-aux/vrcontrol",
    "rig4-vr": "rig4-2p-aux/vr",
    "rig1-wf-2cx": "rig1-wf-2c-aux",
    "rig1-wf-2c-vrcontrol": "rig1-wf-2c-aux/vrcontrol",
    "rig2-2p-vrcontrol": "rig2-2p-aux",
    "rig2-wf-1c-vrcontrol": "rig2-wf-1c-aux/vrcontrol",
    "rig1-wf-optostim-vrcontrol": "rig1-wf-optostim/vrcontrol",
    "rig1-wf-1c-4x-vrcontrol": "rig1-wf-1c-4x/vrcontrol",
    "rig1-wf-1c-4x-vr": "rig1-wf-1c-4x/vr",
    "rig2-eeg": "rig2-wf-1c/eeg",  # since 25 December 2026: a part of its imaging setup
}
_LONGEST = sorted(OLD, key=len, reverse=True)  # the parts before the setup that they were in


def new_name(name: str) -> str:
    """The present name of a setup or of one of its units ("<setup> A"); any other name as it is."""
    for old in _LONGEST:
        said = old.replace("/", " ")
        if name == said or name.startswith(said + " "):
            return OLD[old].replace("/", " ") + name[len(said):]
    return name


def new_setup(name: str) -> str:
    """The same for a name in the settings that stands for a setup with all its parts, such as `vr: {rig1-wf-1c-4x-aux: imaging}`."""
    new = new_name(name)
    return new.split(" ")[0] if new != name and name.endswith("-aux") else new


def old_files(file: Path, rigs: Path) -> list[Path]:
    """Where this file of a setup can be under old names, the latest first. rigs: the folder of all setups."""
    rel, out = file.relative_to(rigs).as_posix(), []
    for new in sorted(set(OLD.values()), key=len, reverse=True):
        if rel.startswith(new + "/"):
            out += [rigs / old / rel[len(new) + 1:] for old, to in OLD.items() if to == new]
            break
    return out


def _under(place: str) -> str:
    """The old folder that this place in rigs/ belongs to, or an empty text."""
    return next((old for old in _LONGEST if place == old or place.startswith(old + "/")), "")


def new_text(text: str) -> str:
    """Saved settings name files in the folder of the setup, for example that of the ball calibration."""
    for old in _LONGEST:
        text = text.replace(f"rigs/{old}/", f"rigs/{OLD[old]}/")
    return text


def _copy(old: Path, new: Path) -> bool:
    if new.exists() or not old.is_file() or old.suffix not in (".yaml", ".txt"):
        return False
    new.parent.mkdir(parents=True, exist_ok=True)
    write_text(new, new_text(old.read_text(encoding="utf-8")))
    return True


def carry_files(rigs: Path) -> list[str]:
    """Settings, calibrations and old profiles in the folders with the old names, which git leaves there. The old files stay as they are."""
    done = []
    for old, new in OLD.items():
        folder = rigs / old
        if not folder.is_dir() or (folder / "rig.yaml").exists() or not (rigs / new / "rig.yaml").exists():
            continue  # a setup that somebody made under this name is not touched
        for file in sorted(folder.rglob("*")):
            if _under(file.relative_to(rigs).as_posix()) == old and _copy(file, rigs / new / file.relative_to(folder)):
                done.append(file.relative_to(rigs).as_posix())
    return done


def carry_profiles(root: Path, users: list[str]) -> list[str]:
    """Profiles of the users, root/<user>/<setup>/<profile>.yaml. One that was deleted under the new name does not come back."""
    done = []
    for user in users:
        for folder in sorted(p for p in (root / user).iterdir() if p.is_dir() and new_name(p.name) != p.name):
            to = root / user / new_name(folder.name)
            gone = root / ".deleted" / user / to.name
            for file in sorted(folder.glob("*.yaml")):
                if not any(gone.glob(f"{file.stem} *.yaml")) and _copy(file, to / file.name):
                    done.append(file.relative_to(root).as_posix())
    return done


def carry_choices(data: dict) -> bool:
    """The last choices on this computer (users.last). True: something was changed."""
    found = False
    for part in ("open", "profiles", "carried"):
        for name in [n for n in data[part] if new_name(n) != n]:
            data[part].setdefault(new_name(name), data[part].pop(name))
            found = True
    return found
