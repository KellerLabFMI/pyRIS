"""Whether a setup has the page Quests. It is a choice for the setup and not for a user: it is kept beside its rig file, on this computer only, and not in
the user profiles. `rig: {quests: false}` in the rig file is the same for all computers."""

from __future__ import annotations

from pathlib import Path

import yaml

from .config import DEFAULT_CONFIG_PATH, read_yaml
from .savefile import write_text


def _file(cfg: dict) -> Path:
    return Path(cfg.get("_path") or DEFAULT_CONFIG_PATH).with_name("pages.yaml")


def is_on(cfg: dict) -> bool:
    usual = bool((cfg.get("rig") or {}).get("quests", True))
    try:
        return bool((read_yaml(_file(cfg)) or {}).get("quests", usual))
    except (OSError, ValueError, AttributeError):  # there is none, or it was spoiled by hand
        return usual


def switch(cfg: dict, on: bool) -> None:
    write_text(_file(cfg), yaml.safe_dump({"quests": bool(on)}))
