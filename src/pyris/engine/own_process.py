"""Processes of pyRIS that are started as a program of their own, because they have to outlive the one that starts them, or need nothing of it:

    python -m module arguments

A pyRIS that was packed into one program (for an installer) has no Python that could be asked for that: sys.executable is pyRIS itself. So main.py gives
such a call to run() before it does anything else. Without that, the safeguards that switch off lights and lines after a crash would not start.
"""

from __future__ import annotations

import importlib
import os
import sys

MODULES = ("pyris.engine.auxrec.last_resort", "pyris.engine.human.sources")  # each has main(*arguments), all of them text
WINDOW = "PYRIS_ALONE_WINDOW"  # environment: one more, the window for a recording that goes on alone (alone.py), set by main.py


def modules() -> tuple[str, ...]:
    return (*MODULES, *filter(None, [os.environ.get(WINDOW)]))


def packed() -> bool:
    """This pyRIS is one program, without a Python beside it."""
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()  # PyInstaller and others; Nuitka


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
