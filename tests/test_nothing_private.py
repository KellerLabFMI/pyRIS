"""Nothing private in this public repository: no computer names, no user names, no servers, no addresses in the network, no passwords, no folders of the lab's computers. That holds for the
setups in keller-lab-setups too: their wiring and to-do lists are public.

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

from pyris.engine.config import LAB_REPO, OWN_SETUPS, REPO_ROOT, read_yaml

SEP = r"(?:\\{1,2}|/)"
PART = r"[^\\/:*?\"'`<>|\n]+"
FOLDER = re.compile(rf"(?<![A-Za-z])[A-Za-z]:{SEP}({PART}){SEP}{PART}")  # two levels or more: one level says nothing about a computer
OF_USER = re.compile(rf"(?i)(?:\bRawData|(?<=[\\/])Users|(?<!\w)/home){SEP}\w")  # a home folder begins the path: .../upload/home/... is part of a web address
SERVER = re.compile(r"(?:(?<![\w\\:>)])(?:\\{4}|\\{2})|(?<=[\"'\s=])//)([A-Za-z][\w.-]+)(?:\\{1,2}|/)\w")
COMPUTER = re.compile(r"(?i)\b(?:[a-z]{3,}-rig\d+-\w+|[a-z]{2}_rig\d+\w*)")  # our setups are called rig<n>-..., computers and their LabVIEW files have something before it
ADDRESS = re.compile(r"(?<!cellpose=)(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w.]*\d)")  # Cellpose has versions with four numbers
SECRET = re.compile(r"(?i)\b(?:gh[pousr]_|github_pat_)\w{20}|^[\s\-{]*[\w-]*(?:password|passwd|token|secret|api_?key)\w*\s*:\s*[\"']?[^\s\"'#{\[<$]")  # a value in a YAML file
# this computer itself, a mask, what devices without a network give themselves, nobody (for documentation); then as SpikeGadgets delivers its unit, and an example
KNOWN_ADDRESS = re.compile(r"127\.|255\.|0\.0\.0\.0$|169\.254\.|192\.0\.2\.|192\.168\.0\.(?:254|2)$|192\.168\.1\.20$")
# folders that every Windows PC has, made-up ones
KNOWN_FOLDERS = {"windows", "program files", "program files (x86)", "path"}
KNOWN_SERVERS = {"server", "nas"}
EVERYWHERE = {"admin", "administrator", "localhost", "runner", "runneradmin", "ubuntu"}  # names that are also ordinary words


def rules(line: str) -> bool:
    return (any(len(m[1]) > 1 and m[1].lower() not in KNOWN_FOLDERS for m in FOLDER.finditer(line)) or bool(OF_USER.search(line))
            or any(m[1].lower() not in KNOWN_SERVERS for m in SERVER.finditer(line)) or bool(COMPUTER.search(line)))


def in_texts(line: str) -> bool:
    """What to look for in settings, texts and the program. The tests have made-up addresses, and versions with four numbers."""
    return any(not KNOWN_ADDRESS.match(m[0]) for m in ADDRESS.finditer(line))


def in_settings(line: str) -> bool:
    return in_texts(line) or bool(SECRET.search(line))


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
        more = in_settings if file.suffix in (".yaml", ".yml", ".md") else (lambda _: False) if name.startswith("tests/") else in_texts
        lines = [] if b"\0" in data else data.decode("utf-8", "replace").splitlines()
        found += [f"{name}:{i}" for i, line in enumerate([name, *lines]) if rules(line) or own and own.search(line) or more(line)]
    assert not found, ("A computer name, a user name, a server or a folder of a computer is in these places (line 0: the name of the file). "
                       f"It belongs in {LAB_REPO}; this repository is public:\n" + "\n".join(found))


def test_setups_name_no_computer_and_no_folder():
    def texts(value):
        if isinstance(value, dict):
            value = list(value.values())
        return [t for v in value for t in texts(v)] if isinstance(value, list) else [str(value)]
    for file in [p for folder in ("rigs", "devices", OWN_SETUPS) for p in (REPO_ROOT / folder).rglob("*.yaml")]:
        if subprocess.run(["git", "check-ignore", "-q", str(file)], cwd=REPO_ROOT).returncode == 0:
            continue  # what the program saved on this computer
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        name = file.relative_to(REPO_ROOT).as_posix()
        assert not (data.get("rig") or {}).get("computers") and not data.get("stack_id_folder"), name
        assert not [t for t in texts(data) if re.match(r"[A-Za-z]:[\\/]|\\\\|//", t)], f"{name}: a path belongs in {LAB_REPO}"


@pytest.mark.parametrize("parts, private", [
    (("D:", "Programs", "Some folder", "file.bin"), True), (("C:", "Users", "somebody"), True), (("D:", "RawData", "somebody"), True),
    (("", "", "fileserver.example.org", "group"), True), (("the PC is some", "rig7", "2pi"), True),
    (("D:", "RawData", "<user>", "AB_260101_001"), False), (("C:", "path", "to", "the.lvbitx"), False), (("D:", "movies"), False),
    (("", "", "server", "movies"), False), (("rig4", "2p"), False)])
def test_the_rules_find_what_they_should(parts, private):
    """Put together here, so that this file passes them itself."""
    for sep in ("-",) if "rig" in "".join(parts) else ("\\", "\\\\", "/"):
        assert rules(f'x = "{sep.join(parts)}"') == private, sep


@pytest.mark.parametrize("parts, private", [
    (("10", "20", "30", "40"), True), (("192", "168", "7", "31"), True), (("127", "0", "0", "1"), False), (("192", "0", "2", "1"), False), (("1", "2", "840", "10008"), False)])
def test_addresses_in_the_network_are_found(parts, private):
    assert in_settings(f"address: {'.'.join(parts)}") == private


@pytest.mark.parametrize("line, private", [("AB" + "_RIG01_XYZ.ini", True), ("pass" + "word: abc123", True), ("  api_" + "key: 'abc123'", True), ("password:  # in the environment", False), ("test_rig1_opens", False)])
def test_names_of_settings_files_and_passwords_are_found(line, private):
    assert (rules(line) or in_settings(line)) == private
