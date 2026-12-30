"""A first lab-config, the folder with the lab's private settings (config.private_folder), for a computer that has none. No Qt.

  <lab-config>/README.md                             what belongs into each part
  <lab-config>/pyris/rigs/lab.yaml                   what holds for all setups
  <lab-config>/pyris/rigs/<setup>/rig.yaml           what is private about one computer: the setup it opens, and below `parts` what else runs there

Only the structure, with examples in comments: nothing in here is known about any lab, because pyRIS is public. The file of a computer says
`rig: template: true` until somebody has filled it in, and counts as missing until then (config.private_missing), so no hardware is used."""

from __future__ import annotations

import json
from pathlib import Path

from .config import REPO_ROOT, on_computer_of, place_in, private_folder, read_rig, rig_files, shared_lab

README = """# lab-config

Private settings of this lab for pyRIS. Made from a template: nothing is entered yet.

pyRIS is public and knows no address, path or computer name of the lab. They are entered here. Keep this folder private, for example as a private
repository, or as a folder on a file server that only the lab can read.

**One folder for all computers:** choose it in the start window of pyRIS (*Choose lab-config*). Each computer keeps a copy, which is brought up to date when
pyRIS starts and used when the server does not answer. So enter everything here, never in the copy; it counts from the next start of pyRIS on.

Or have a clone of it beside the folder of pyRIS on every computer, or name its folder in the environment variable `LAB_CONFIG`.

**No passwords and no tokens in here.** They go into environment variables of each computer.

| Where | What belongs there |
|---|---|
| `pyris/rigs/lab.yaml` | what holds for all setups: how the names of all recordings begin (`file_prefix`), the standard file formats (`formats`), the theme of whoever has not chosen one (`default_theme`), settings that no user can change (`enforce`), the devices that the lab has (`devices`), the folders on the file server for users, Quests and backups |
| `pyris/rigs/<setup>/rig.yaml` | one file for each computer, named after the setup that it opens: the name of the computer, network folders, serial numbers, files on it |
| section `parts:` in it | what is private about the other programs on this computer: VR controller, behaviour camera, EEG, one of several cameras |
| `pyris/brain-map/` | own outlines of cortical areas for the widefield setups, if the lab has any |

## How to fill in a computer

1. Open `pyris/rigs/<setup>/rig.yaml`. It has the settings that are usually private, as examples behind a `#`. Any other setting of the setup can be
   entered too. What stands here comes over the file of the same name in pyRIS; what does not is as there.
2. Take the `#` away from a line that you need, and enter the value of your lab.
3. The other programs on this computer have a section each below `parts:`. The name of the computer counts for all of them, so it is entered once.
4. Delete the line `template: true`. Until then pyRIS uses simulated devices only.

Delete the folders of setups that your lab does not have. A setup that is made in the start window of pyRIS (*New setup*) gets its file here by itself.

Devices, wiring and limits are not private: they stay in pyRIS.
"""

LAB = """# What holds for all setups of this lab. It comes over rigs/lab.yaml of pyRIS, where every setting is explained.
# These are examples: take the # away and enter the value of your lab. A folder has to exist, and every setup must be able to write to it. No passwords here.

# How the names of all recordings begin; the stack ID follows: S1-T350012_ch525.wid. Letters, digits and -, not a digit at the end. Without this line it is S1-T,
# or what is entered in Settings. Recordings that were made with another one can still be opened.
# file_prefix: 'S1-T'

# The standard file formats, for all setups. What is entered here can no longer be changed in the windows; without a line it is as in Settings or on the page.
# One line for each source of data. An ending of your own for the names of the raw files: {format: wid, ending: raw}, in versions of pyRIS that have it.
# formats:
#   widefield: wid  # with .wii. Or nwb: one file per channel with its settings inside
#   miniscope: wid  # with .wii, or nwb
#   two_photon: bin  # with .ini, or nwb
#   fibers: tif  # with _config.h5 and _aux.h5
#   photometry: lvd  # with .ach and _photometry.csv
#   auxiliary_recorder: lvd  # with .ach
#   patch_clamp: dat  # with .npy and .oebin
#   electrodes: dat  # EEG, LFP, tetrodes, Neuropixels, with .npy and .oebin
#   behaviour_camera: avi  # Motion JPEG, about 10 times smaller. Or avi_finest (4 times), avi_coarse (20 times), eye (uncompressed)
#   compressed_copy: none  # a lossless .h5 beside the raw images of a widefield camera, made while recording. Or zstd (fast, MATLAB needs a plugin), gzip (plain h5read)
#   details_file: false  # true makes a text file with all details beside the images (_acq.json)
#   nwb_file: false  # true makes one .nwb file of each recording, after it, with all its files in it. The raw files stay

# The theme before a user is chosen, and the one that is preselected for a new user: graphite, carbon or chalk. A user who has chosen one keeps it.
# Without this line it is carbon.
# default_theme: graphite

# Settings that no user can change, in no window and no profile. Written like the settings themselves. The rig.yaml of a setup can have such a section too, for this setup
# alone; it comes before this one. After a change look at the start window: it names what pyRIS does not know.
# Good to enforce is what could damage something or mix up data. Of a limit (max_..., limit_v, min_on_us) a user can still enter a stricter one. Leave out calibrations, which
# are measured again. The advice is in docs/setups-and-devices.md of pyRIS, "What to enforce".
# enforce:
#   stack_id_first: 500000  # where an empty folder of stack IDs starts (without it 350000). A number that is taken is never given again
#   save_folder: 'D:/RawData'  # where all recordings go, if it is the same on every computer
#   power: {max_power_mw: 75}  # highest power of the imaging laser at the sample
#   laser: {max_power_mw: 50}  # and of the stimulation laser
#   led_limits: {max_rate_hz: 1000}
#   galvo: {max_step_v: 10}
#   piezo: {limit_v: [0, 10]}
#   storage: {limit_file: true, max_file_min: 5}

# What the lab has, beside the devices that its setups name: names of files in devices/ of pyRIS, without .yaml. The window for a new setup then offers
# these first (Only hardware of this lab), in versions of pyRIS that have it.
# devices: [kinetix, ni-pcie-6363, obis-473]

# Devices and signals that pyRIS does not have: files like those in devices/ of pyRIS, in pyris/devices beside the folder rigs. One of the same name comes in
# place of that of pyRIS. More brain regions: pyris/brain-map/regions_<name>.csv.

# The rooms of the setups (room in the rig file) and their names in the start window.
# rooms: {rig5: Rig 5}

# The users with their profiles and themes.
# user_folder: '//server/share/pyris-users'

# How the name of a new user has to look. Or only: [a list of names].
# user_names: {called: Institute user name, example: smitanna, pattern: '[a-z][a-z0-9]{2,7}', help: 'Small letters and digits, at most 8, such as smitanna.'}

# Whether pyRIS.bat updates pyRIS at the start: always, ask or never.
# update_at_start: always

# The page Quests: images, answers and networks.
# quest_folder: '//server/share/pyris-quests'

# The backup on the page Recordings. pyRIS calls primary_backup and check_backup of Calliopy; as long as Calliopy does not have them, pyRIS copies and checks by itself.
# true: only Calliopy, never pyRIS itself. If its functions are missing, nothing is copied and pyRIS says so.
# enforce_calliopy: true
# Where pyRIS itself copies the recordings to: <folder>/<user>/<mouse>. One folder, or a list of them.
# storage_path: '//server/share/RawData'
# The way at first: explog (Calliopy, with the ExpLog), calliopy (without it) or pyris (pyRIS alone).
# backup_by: explog
# The ExpLog as an SQLite file, and the Python that has Calliopy.
# explog: '//server/share/explog.sqlite'
# calliopy_python: 'C:/path/to/python.exe'

# Notes of all programs about who recorded what, for one file per recording, in versions of pyRIS that have it.
# notes_folder: '//server/share/pyris-notes'
"""

TOP = """# Private settings of {name}, which come over rigs/{place}/rig.yaml of pyRIS. No passwords here.
# What stands behind a # is an example: take the # away and enter the value of your lab.
rig:
"""
MARK = "  template: true  # delete this line when the file is filled in. Until then {until}\n"
COMPUTERS = """  computers: []  # Windows name of the computer, once for all that runs on it, for example [PC-NAME] (hostname in a terminal)
  # aliases: {main: 'Microscope PC', 1: 'Dome PC'}  # names of the machines in the start window
  # shared_folder: '//server/pyRIS'  # shared folder of the Main, only if it is not shared as pyRIS on the computer named above
"""

# (setting, explanation, example): written into the file of a setup that has this setting
EXAMPLES = (
    ("stack_id_folder", "The lab's folder with the stack IDs, the same for all setups. Until it is entered, pyRIS gives test numbers", "//server/share/StackIDs"),
    ("mouse_folder", "Places, ROIs and reference images of each subject", "//server/share/mice"),
    ("save_folder", "Where the recordings go", "D:/RawData"),
    ("digitizer.bitfile", "The FPGA program (.lvbitx) on this computer", "C:/path/to/program.lvbitx"),
    ("ball.resource", "The running sensor: its VISA name in NI MAX, which has its serial number in it", "USB0::0x0000::0x0000::SERIAL::RAW"),
    ("camera.name", "The camera: its name in NI MAX", "cam0"),
)


def missing() -> bool:
    """There is no lab-config on this computer, or nothing for pyRIS in it."""
    return not private_folder().is_dir() and not shared_lab()


def _examples(path: Path) -> str:
    cfg, out = read_rig(path), []
    for setting, words, example in EXAMPLES:
        *above, key = setting.split(".")
        section = cfg.get(above[0]) if above else cfg
        if isinstance(section, dict) and key in section:
            out += ["", f"# {words}.", *(f"# {a}:" for a in above), f"# {'  ' * len(above)}{key}: '{example}'"]
    cameras = cfg.get("cameras")
    if isinstance(cameras, list) and any("serial" in c for c in cameras):
        out += ["", "# Serial numbers of the cameras. This list replaces the one of pyRIS, so it needs every camera with all that is said there.", "# cameras:",
                *(f"# - {json.dumps({**c, **({'serial': 0} if 'serial' in c else {})})}" for c in cameras)]
    return "\n".join([*out, ""]) if out else ""


def _setup(path: Path, others: list[Path]) -> str:
    """The template for the computer that opens this setup. others: the rig files of what else runs there."""
    name = path.parent.name
    text = TOP.format(name=name, place=name) + MARK.format(until="no hardware of this computer is used") + COMPUTERS + _examples(path)
    sections = [(place_in(p, path), _examples(p)) for p in others]
    if any(found for _, found in sections):
        text += "\n# The other programs on this computer\nparts:\n"
        for place, found in sections:
            if found:
                text += f"  {place}:\n" + "".join(f"    {line}\n" for line in found.splitlines() if line)
    return text


def template(folder: Path | None = None) -> dict:
    """File -> its text. folder: of the lab-config; None: where this computer looks for it."""
    folder = Path(folder or private_folder().parent)
    out = {folder / "README.md": README, folder / "pyris" / "rigs" / "lab.yaml": LAB}
    setups = REPO_ROOT / "rigs"
    files = rig_files(setups, "*/rig.yaml", "*/*/rig.yaml")
    for path in files:
        if on_computer_of(path) == path:
            out[folder / "pyris" / path.relative_to(REPO_ROOT)] = _setup(path, [p for p in files if p != path and on_computer_of(p) == path])
    return out


def make(folder: Path | None = None) -> list[Path]:
    """Write the template. What is there already stays as it is. Gives the files that were written."""
    written = []
    for file, text in template(folder).items():
        file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(file, "x", encoding="utf-8") as f:  # never over an existing one
                f.write(text)
        except FileExistsError:
            continue
        written.append(file)
    return written
