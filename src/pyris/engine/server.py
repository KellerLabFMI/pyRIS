"""What to do when a folder on the lab's file server cannot be reached, in the words of the lab: `server_help` in lab.yaml."""

from __future__ import annotations


def help_for(folder) -> str:
    """To be added behind the folder in a message. Empty for a folder of this computer, or if the lab has entered nothing."""
    if not str(folder).startswith(("\\\\", "//")):
        return ""
    from .config import private_file, read_yaml
    from .users import LAB_FILE
    try:
        text = str({**read_yaml(LAB_FILE), **read_yaml(private_file(LAB_FILE))}.get("server_help") or "").strip()
    except (OSError, ValueError):  # the message itself has to be seen
        return ""
    return f". {text}" if text else ""
