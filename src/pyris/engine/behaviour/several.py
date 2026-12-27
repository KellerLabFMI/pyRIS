"""Several behaviour cameras on one computer. Each has an engine of its own, with its own processes, settings and files; all follow the same start signal and stack ID.

What they have to know of each other is here: the word in the names of the files, which tells them apart, and whether images of another one wait."""

from __future__ import annotations

from .room import Room


def free_ending(word: str, taken) -> str:
    """This word for the names of the files, or the next one with a number: eye2. Windows does not tell large and small letters apart."""
    taken = {str(t).lower() for t in taken}
    plain = word.rstrip("0123456789")
    return word if word.lower() not in taken else next(w for k in range(2, 1000) if (w := f"{plain}{k}").lower() not in taken)


def tell_apart(cfgs: dict, new=None) -> list[str]:
    """Each camera gets a word that no other one has: they write into the same folder under the same stack ID. cfgs: name -> settings; new: names of those that
    may get another word, None: all but the first with a word. The names of those that got one."""
    cameras = {k: c for k, c in cfgs.items() if c["rig"].get("engine") == "behaviour"}
    fixed = [k for k in cameras if new is not None and k not in new]
    taken, changed = [cameras[k]["save"]["ending"] for k in fixed], []
    for k, cfg in cameras.items():
        if k in fixed:
            continue
        own = str(cfg["save"]["ending"])
        if (word := free_ending(own, taken)) != own:
            cfg["save"]["ending"] = word
            changed.append(k)
        taken.append(word)
    return changed


def connect(engines) -> None:
    """The engines of the cameras on this computer know each other from now on."""
    for e in engines:
        e.others = tuple(o for o in engines if o is not e)


def open_engines(make, cfgs, host) -> list:
    """One engine for each of these settings. They know each other before the first of them starts its tracking, which shares the cores."""
    engines = [make(cfg, host) for cfg in cfgs]
    connect(engines)
    return engines


def waits(others) -> str:
    """Whether images of another camera wait until they are saved, in words. All share the disk and the processor, so all make room."""
    late = [o for o in others if o.state == "recording" and o.now["late"] > Room.LATE_S]
    return f"Images of another behaviour camera ({late[0].cfg['save']['ending']}) wait until they are saved" if late else ""
