"""Nothing private in this public repository: no computer names, no user names, no servers, no folders of the lab's computers.

They belong in the lab's private settings (docs/setups-and-devices.md). The rules are general, because the names themselves must not be here
either. On a computer of the lab its own name, its user, and what the private settings beside pyRIS name are looked for too; on GitHub
only the general rules work. Pictures are not read. A failure says file and line, not what was found: the log on GitHub is public.
"""

import getpass
import re
import socket
import subprocess

import pytest
import yaml

from pyris.engine.config import LAB_REPO, REPO_ROOT, read_yaml

SEP = r"(?:\\{1,2}|/)"
PART = r"[^\\/:*?\"'`<>|\n]+"
FOLDER = re.compile(rf"(?<![A-Za-z])[A-Za-z]:{SEP}({PART}){SEP}{PART}")  # two levels or more: one level says nothing about a computer
OF_USER = re.compile(rf"(?i)(?:\bRawData|(?<=[\\/])Users|/home){SEP}\w")
SERVER = re.compile(r"(?:(?<![\w\\:>)])(?:\\{4}|\\{2})|(?<=[\"'\s=])//)([A-Za-z][\w.-]+)(?:\\{1,2}|/)\w")
COMPUTER = re.compile(r"(?i)\b(?:[a-z]{3,}-rig\d+-\w+|[a-z]{2}_rig\d+\w*)")  # our setups are called rig<n>-..., computers have a word
# before it. The settings files of the LabVIEW programs are named after the computers, with _
# folders that every Windows PC has, made-up ones
KNOWN_FOLDERS = {"windows", "program files", "program files (x86)", "path"}
KNOWN_SERVERS = {"server", "nas"}
EVERYWHERE = {"admin", "administrator", "localhost", "runner", "runneradmin", "ubuntu"}  # names that are also ordinary words


def rules(line: str) -> bool:
    return (any(len(m[1]) > 1 and m[1].lower() not in KNOWN_FOLDERS for m in FOLDER.finditer(line)) or bool(OF_USER.search(line))
            or any(m[1].lower() not in KNOWN_SERVERS for m in SERVER.finditer(line)) or bool(COMPUTER.search(line)))


def names_of_the_lab() -> set[str]:
    """Known only on a computer of the lab: this computer, its user, and computers and servers in the private settings beside pyRIS."""
    names = {socket.gethostname(), getpass.getuser()}
    for file in (REPO_ROOT.parent / LAB_REPO / "pyris").rglob("*.yaml"):
        names.update(str(n) for n in (read_yaml(file).get("rig") or {}).get("computers") or [])
        names.update(n for m in re.finditer(r"(?:\\\\|//)([\w.-]+)[\\/]([\w.-]+)", file.read_text(encoding="utf-8")) for n in m.groups())
    return {n for n in names if len(n) >= 5 and n.lower() not in EVERYWHERE}


def tracked() -> list:
    """Text files that are in git, or would be with the next git add."""
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO_ROOT, capture_output=True)
    if out.returncode:
        pytest.skip("not a git clone")
    return [REPO_ROOT / n for n in out.stdout.decode("utf-8").split("\0") if n and n != "uv.lock" and (REPO_ROOT / n).is_file()]


def test_nothing_private_in_this_repository():
    names = names_of_the_lab()
    own = re.compile(r"(?i)(?<![\w-])(?:" + "|".join(map(re.escape, names)) + r")(?![\w-])") if names else None
    found = []
    for file in tracked():
        data, name = file.read_bytes(), file.relative_to(REPO_ROOT).as_posix()
        lines = [] if b"\0" in data else data.decode("utf-8", "replace").splitlines()
        found += [f"{name}:{i}" for i, line in enumerate([name, *lines]) if rules(line) or own and own.search(line)]
    assert not found, ("A computer name, a user name, a server or a folder of a computer is in these places (line 0: the name of the file). "
                       f"It belongs in {LAB_REPO}; this repository is public:\n" + "\n".join(found))


def test_no_list_of_what_the_lab_has():
    """What is known and what is to be checked about our setups is in the private repository, not here."""
    names = [f.relative_to(REPO_ROOT).as_posix() for f in tracked()]
    assert not [n for n in names if n.startswith("rigs/") and n.endswith(".md") or n == "docs/lab-hardware.md"], f"to-do lists belong in {LAB_REPO}"


def test_setups_name_no_computer_and_no_folder():
    def texts(value):
        if isinstance(value, dict):
            value = list(value.values())
        return [t for v in value for t in texts(v)] if isinstance(value, list) else [str(value)]
    for file in [*(REPO_ROOT / "rigs").rglob("*.yaml"), *(REPO_ROOT / "devices").rglob("*.yaml")]:
        if subprocess.run(["git", "check-ignore", "-q", str(file)], cwd=REPO_ROOT).returncode == 0:
            continue  # what the program saved on this computer
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        name = file.relative_to(REPO_ROOT).as_posix()
        assert not (data.get("rig") or {}).get("computers") and not data.get("stack_id_folder"), name
        assert not [t for t in texts(data) if re.match(r"[A-Za-z]:[\\/]|\\\\|//", t)], f"{name}: a path belongs in {LAB_REPO}"


@pytest.mark.parametrize("parts, private", [
    (("D:", "Programs", "Some folder", "file.bin"), True), (("C:", "Users", "somebody"), True), (("D:", "RawData", "somebody"), True),
    (("", "", "fileserver.example.org", "group"), True), (("the PC is some", "rig7", "2pi"), True), (("AB_" "RIG07_XYZ.ini",), True),
    (("D:", "RawData", "<user>", "AB_260101_001"), False), (("C:", "path", "to", "the.lvbitx"), False), (("D:", "movies"), False),
    (("", "", "server", "movies"), False), (("rig4", "2p"), False)])
def test_the_rules_find_what_they_should(parts, private):
    """Put together here, so that this file passes them itself."""
    for sep in ("-",) if "rig" in "".join(parts) else ("\\", "\\\\", "/"):
        assert rules(f'x = "{sep.join(parts)}"') == private, sep
