"""What pyRIS.bat (tools/launch.py) has said about the update before this start. No Qt."""

from __future__ import annotations

import json
import os

SAID = "PYRIS_START"  # environment variable, the same name as there


def state() -> tuple[str, str]:
    """(kind, words) for the start window. Empty words: pyRIS was not started with it."""
    try:
        kind, words = json.loads(os.environ.get(SAID) or "")
        return str(kind), str(words)
    except (ValueError, TypeError):
        return "idle", ""
