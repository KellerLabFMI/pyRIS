"""Inputs of what the lab-config decides: shown, but locked, with the reason under the mouse. Which ones these are: labformats.fixed."""

from __future__ import annotations

from ..engine import labformats
from ..engine.config import LAB_REPO

WORDS = f"Set for the lab in {LAB_REPO}: change it there."


def folder(cfg: dict, edit) -> bool:
    """The input of the save folder (theme.PathEdit in a theme.folder_row). The path can still be read and copied. Gives whether it is locked."""
    if not labformats.fixed(cfg, "save_folder"):
        return False
    edit.setReadOnly(True)
    edit.browse.hide()
    edit.setToolTip(f"{edit.text()}\n{WORDS}")
    return True
