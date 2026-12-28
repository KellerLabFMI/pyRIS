"""Inputs of what the lab-config decides: shown, but locked, with the reason under the mouse. Which ones these are: labformats.fixed."""

from __future__ import annotations

from PySide6 import QtWidgets

from ..engine import enforced, labformats
from ..engine.config import LAB_REPO

WORDS = f"Set for the lab in {LAB_REPO}: change it there."


def limit(cfg: dict, path, widget, tip: str) -> str:
    """The hover text of an input whose limit the lab enforces: it takes stricter values only. Empty: it has none."""
    lab = (cfg.get("_enforced") or {}).get(setting := ".".join(map(str, path)))
    if lab is None or not enforced.is_limit(setting):
        return ""
    at_least = setting in enforced.AT_LEAST or setting.endswith(".min")
    if isinstance(widget, QtWidgets.QAbstractSpinBox):
        widget.setMinimum(lab) if at_least else widget.setMaximum(lab)
    words = f"from {lab[0]:g} to {lab[1]:g}" if isinstance(lab, list) else f"{'at least' if at_least else 'at most'} {lab:g}"
    return f"{tip}\nFor the lab: {words}. Set in {LAB_REPO}, a stricter value can be entered here".strip()


def folder(cfg: dict, edit) -> bool:
    """The input of the save folder (theme.PathEdit in a theme.folder_row). The path can still be read and copied. Gives whether it is locked."""
    if not labformats.fixed(cfg, "save_folder"):
        return False
    edit.setReadOnly(True)
    edit.browse.hide()
    edit.setToolTip(f"{edit.text()}\n{WORDS}")
    return True
