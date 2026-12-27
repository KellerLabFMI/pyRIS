"""Setups that had another name. What was saved under the old one goes on under the new one. No Qt in here.

Since 24 December 2026 the computer beside an imaging setup is one setup, named after it with -aux. Before, its auxiliary recorder, its VR controller
and its virtual reality were setups with names of their own."""

from __future__ import annotations

from pathlib import Path

from .savefile import write_text

# old folder in rigs/ -> new one
OLD = {
    "rig4-aux": "rig4-2p-aux",
    "rig4-vrcontrol": "rig4-2p-aux/vrcontrol",
    "rig4-vr": "rig4-2p-aux/vr",
    "rig1-wf-2cx": "rig1-wf-2c-aux",
    "rig1-wf-2c-vrcontrol": "rig1-wf-2c-aux/vrcontrol",
    "rig2-2p-vrcontrol": "rig2-2p-aux",
    "rig2-wf-1c-vrcontrol": "rig2-wf-1c-aux/vrcontrol",
    "rig1-wf-optostim-vrcontrol": "rig1-wf-optostim-aux",
    "rig1-wf-1c-4x-vrcontrol": "rig1-wf-1c-4x-aux",
    "rig1-wf-1c-4x-vr": "rig1-wf-1c-4x-aux/vr",
    "rig2-eeg": "rig2-wf-1c/eeg",  # since 25 December 2026: a part of its imaging setup
}


def new_name(name: str) -> str:
    """The present name of a setup or of one of its units ("<setup> A"); any other name as it is."""
    first, blank, rest = name.partition(" ")
    return OLD.get(first, first).replace("/", " ") + blank + rest


def old_file(file: Path, rigs: Path) -> Path | None:
    """Where this file of a setup was under the old name. rigs: the folder of all setups."""
    rel = file.relative_to(rigs).as_posix()
    for old, new in sorted(OLD.items(), key=lambda x: -len(x[1])):  # the parts before the setup that they are in
        if rel.startswith(new + "/"):
            return rigs / old / rel[len(new) + 1:]
    return None


def new_text(text: str) -> str:
    """Saved settings name files in the folder of the setup, for example that of the ball calibration."""
    for old, new in OLD.items():
        text = text.replace(f"rigs/{old}/", f"rigs/{new}/")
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
            if _copy(file, rigs / new / file.relative_to(folder)):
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
