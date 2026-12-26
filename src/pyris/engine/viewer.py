"""The data viewer without a setup (Data viewer in the start window): the recordings in any folder that the user chooses. No Qt.

Viewer takes the place of the engine for the page Data viewer (gui/playback_page.py). It has no devices, and nothing is written into the chosen folder: what
the windows of the page save goes to records_folder, as always. While any program on this computer records it waits: the raw data need the disk. What the
user chooses for the views is the same as on every setup (viewing.py); only the folder and the look of the window are kept here.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import yaml

from . import helpers, journal, viewing
from .config import DEFAULTS, _merge, read_yaml
from .playback import Player
from .savefile import write_text
from .stim.modules import MODULES
from .timing import SensorModel

SECTIONS = ("folder", "subfolders", "display")  # what is kept


class Viewer:
    """user: whose choices are kept, empty: nobody's. kept: another folder for them (tests); the users are beside it then."""

    state, recordings = "idle", ()

    def __init__(self, user: str = "", kept: Path | None = None):
        self.file = Path(kept or viewing.KEPT) / f"{user or viewing.NOBODY}.yaml"
        self.cfg = _merge(DEFAULTS, {"folder": "", "subfolders": True, "_profile": user})
        if kept is not None:
            self.cfg["_users"] = str(Path(kept).with_name("users"))
        self.messages: list[tuple[str, str]] = []  # (text, level), taken by the window
        try:
            known = read_yaml(self.file)
            self.cfg = _merge(self.cfg, {k: v for k, v in known.items() if k in SECTIONS and type(v) is type(self.cfg[k])})
        except (OSError, ValueError) as error:
            self._msg(f"The choices of the last time cannot be read: {error}", "WARN")
        self.choose(self.cfg["folder"])
        self.sensor = SensorModel.from_config(self.cfg)
        self.stim = SimpleNamespace(modules=MODULES)
        self.player = Player(busy=helpers.recording)

    def choose(self, folder: str) -> None:
        self.cfg["folder"] = str(folder)
        self.cfg["save_folder"] = str(folder) or DEFAULTS["save_folder"]  # where the page looks

    def finished_files(self) -> list:
        return []

    def _msg(self, text: str, level: str = "INFO") -> None:
        journal.write(level, text)
        self.messages.append((text, level))

    def take_messages(self) -> list[tuple[str, str]]:
        out, self.messages = self.messages, []
        return out

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_text(self.file, yaml.safe_dump({k: self.cfg[k] for k in SECTIONS}, sort_keys=False, allow_unicode=True))

    def shutdown(self) -> None:
        self.player.shutdown()
