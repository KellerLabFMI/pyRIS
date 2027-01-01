"""Whether this machine of a setup shows the pages Quests and Optics, which can be on several machines, and Training, which not every lab uses. It is a choice for the machine and not for a user: it is
kept beside its rig file, on this computer only, and not in the user profiles. `rig: {training: false, quests: false, optics: false}` in the rig file is the same for all
computers."""

from __future__ import annotations

from pathlib import Path

import yaml

from .config import DEFAULT_CONFIG_PATH, read_yaml
from .savefile import write_text


PAGES = ("Training", "Quests", "Optics")


def _file(cfg: dict) -> Path:
    return Path(cfg.get("_path") or DEFAULT_CONFIG_PATH).with_name("pages.yaml")


def _chosen(cfg: dict) -> dict:
    try:
        return dict(read_yaml(_file(cfg)) or {})
    except (OSError, ValueError, TypeError):  # there is none, or it was spoiled by hand
        return {}


def is_on(cfg: dict, page: str) -> bool:
    key = page.lower()
    return bool(_chosen(cfg).get(key, (cfg.get("rig") or {}).get(key, True)))


def switch(cfg: dict, page: str, on: bool) -> None:
    write_text(_file(cfg), yaml.safe_dump({**_chosen(cfg), page.lower(): bool(on)}))
