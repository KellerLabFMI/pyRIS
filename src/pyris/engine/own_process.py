"""Processes of pyRIS that are started as a program of their own, because they have to outlive the one that starts them, or need nothing of it:

    python -m module arguments

A pyRIS that was packed into one program (for an installer) has no Python that could be asked for that: sys.executable is pyRIS itself. So main.py gives
such a call to run() before it does anything else. Without that, the safeguards that switch off lights and lines after a crash would not start.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

MODULES = ("pyris.engine.auxrec.last_resort", "pyris.engine.human.sources", "pyris.engine.quests.parcel", "pyris.engine.quests.choice")  # each has main(*arguments), all of them text
ROOT = Path(__file__).resolve().parents[3]  # the folder of pyRIS, as REPO_ROOT in config.py, which would load much more
SAID, SAID_MB = "without_command_line.txt", 5  # in logs/
WINDOW = "PYRIS_ALONE_WINDOW"  # environment: one more, the window for a recording that goes on alone (alone.py), set by main.py


def modules() -> tuple[str, ...]:
    return (*MODULES, *filter(None, [os.environ.get(WINDOW)]))


def packed() -> bool:
    """This pyRIS is one program, without a Python beside it."""
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()  # PyInstaller and others; Nuitka


without_command_line = False  # a packed pyRIS that was started with its icon: what is said there would be lost


def begin(folder: Path = ROOT / "logs") -> None:
    """At the start of each process of a packed pyRIS. folder: for what is said if there is no command line, such as an error in the process of a camera."""
    import faulthandler  # a packed program reads no PYTHONFAULTHANDLER
    global without_command_line
    if sys.stderr is None:
        without_command_line = True
        try:
            folder.mkdir(exist_ok=True)
            file = folder / SAID
            sys.stderr = open(file, "w" if file.exists() and file.stat().st_size > SAID_MB * 1e6 else "a", encoding="utf-8", buffering=1)
        except OSError:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    faulthandler.enable()


def refuse(text: str) -> None:
    """In place of ArgumentParser.error(), which speaks on the command line."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "pyRIS", 0x10)  # with the sign for an error
    raise SystemExit(2)


def command(module: str, *arguments) -> list[str]:
    if module not in modules():
        raise ValueError(f"{module} is not one of modules(): a packed pyRIS could not start it.")
    return [sys.executable, "-m", module, *map(str, arguments)]


def is_meant(arguments) -> bool:
    """Was pyRIS started for one of these?"""
    return list(arguments[:1]) == ["-m"]


def run(arguments) -> int:
    module = arguments[1] if len(arguments) > 1 else ""
    if module not in modules():
        raise SystemExit(f"pyRIS has no program {module or 'without a name'}.")
    return importlib.import_module(module).main(*arguments[2:]) or 0
