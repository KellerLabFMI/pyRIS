"""Lab-Config: the lab's private settings, which pyRIS and Calliopy read (private_folder in config.py). Here: is it there, and a first one from a template,
for a lab that has none. No Qt.

  <lab-config>/README.md                      what belongs into it
  <lab-config>/pyris/rigs/lab.yaml            what holds for all setups
  <lab-config>/pyris/rigs/<setup>/rig.yaml    what is private about one setup
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import private_folder

LAB = """# What holds for all setups of this lab. pyRIS and Calliopy read it. What is not entered here is as in rigs/lab.yaml of pyRIS.
# No passwords and no tokens: they go into environment variables of each computer.

# NEEDED FOR A BACKUP. One or several folders on a file server, which exist already and can be written to from every setup.
# Recordings go to <folder>/<user>/<mouse>/. Example: ['\\\\\\\\server\\\\share\\\\RawData']
backup_folders: {backup_folders}

# Who makes the backup: explog (Calliopy, only what is in the ExpLog), calliopy (without the ExpLog), or pyris (pyRIS alone).
backup_by: {backup_by}

# NEEDED FOR explog, if there is no package calliopy_config with a function connect(). The ExpLog as an SQLite file.
explog: {explog}

# The Python that has Calliopy. Empty: that in .venv of this folder, else the one of pyRIS.
calliopy_python: {calliopy_python}

# The users with their profiles and themes, for all setups. Take the # away and enter a folder that exists.
# user_folder: ''

# The page Quests: images, answers and networks of all setups.
# quest_folder: ''
"""

README = """# Lab-Config

Private settings of this lab for pyRIS and Calliopy. Keep it private, for example as a private repository, and put a copy beside the folder of pyRIS on
every computer (or name its folder in the environment variable LAB_CONFIG).

| What | Where | Needed for |
|---|---|---|
| Backup folders | `pyris/rigs/lab.yaml`, `backup_folders` | every backup |
| Who makes the backup | `pyris/rigs/lab.yaml`, `backup_by` | another way than Calliopy with the ExpLog |
| The ExpLog | `pyris/rigs/lab.yaml`, `explog`, or a Python package `calliopy_config` with `connect()` | a backup with the ExpLog |
| Python with Calliopy | `pyris/rigs/lab.yaml`, `calliopy_python`, or an environment `.venv` here | a backup by Calliopy |
| Folder of the stack IDs | `pyris/rigs/<setup>/rig.yaml`, `stack_id_folder` | numbers that all setups share |
| File with the running stack ID | `pyris/rigs/<setup>/rig.yaml`, `current_stack_id_file` | Listeners on other computers |
| Names of the computers | `pyris/rigs/<setup>/rig.yaml`, `rig: {computers: [...]}` | opening the right setup at the start |

No passwords and no tokens in here.
"""


def lab_file() -> Path:
    return private_folder() / "rigs" / "lab.yaml"


def found() -> bool:
    return lab_file().is_file()


def make(backup_folders, backup_by: str = "explog", explog: str = "", calliopy_python: str = "") -> Path:
    """A first Lab-Config, or only the file that is missing in it. Nothing that is there is changed. JSON words are YAML too."""
    folders = [str(f).strip() for f in backup_folders if str(f).strip()]
    for f in folders:
        if not Path(f).is_absolute():
            raise ValueError(f"{f} is not a whole path. Enter it from the drive or the server on.")
    file, readme = lab_file(), private_folder().parent / "README.md"
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(file, "x", encoding="utf-8") as f:  # FileExistsError if somebody was faster
        f.write(LAB.format(backup_folders=json.dumps(folders), backup_by=backup_by, explog=json.dumps(explog.strip()),
                           calliopy_python=json.dumps(calliopy_python.strip())))
    if not readme.exists():
        readme.write_text(README, encoding="utf-8")
    return file
