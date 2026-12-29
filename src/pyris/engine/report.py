"""The text of a report about an error or a crash, or of a request for a feature, for the list of issues of pyRIS on GitHub (gui/report_window.py shows it).

That list is public. So a report has only what is chosen here: the error, where in the program it happened, the last steps without what was typed or
chosen, the versions, the setup. From these texts clean() takes out what could be private: folders, servers, computers, people, mice, recordings, serial
numbers. The person reads and may change the text before it goes anywhere. pyRIS itself sends nothing: link() is a page of GitHub with the text filled in.
"""

from __future__ import annotations

import ast
import getpass
import platform
import re
import socket
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from . import added, lab_shared, lab_signing, users
from .config import REPO_ROOT, private_folder, read_yaml, setup_id

NEW_ISSUE = "https://github.com/KellerLabFMI/pyRIS/issues/new"
# GitHub refuses a link of more than about 8,200 characters. Whoever is not signed in comes to the page to sign in first, which has the link in its own,
# with every % written as %25: from about 8,000 of those on, GitHub forgets the text (tried on 2026-12-26). Windows itself opens links of 12,000.
LONGEST = 7000
STEPS = 25
TRACE_LINES = 30
READ = 1_000_000  # bytes of the end of the log file
LOG_LINES = 100
LOG_LINE = 300  # characters; the text of an issue may have 65,536
ASKED = "(What did you do just before? Does it happen again?)"
LOG_HERE = "(Click here, select this line and press Ctrl+V: pyRIS has copied the lines)"  # they are too long for a link
FAULT = "(What happens, and what did you expect?)"
NOTHING = "(For example: settings, firmware, what was tried besides)"
WISH = "Feature request:"
PROBLEM = "Issue:"
WISHED = "(What should pyRIS do? For a device: its maker and model)"

_traces: deque = deque(maxlen=20)  # (text of the error as the windows show it, where it happened)


def remember(text: str, trace: str) -> None:
    """An error that no code expected."""
    _traces.append((text, trace))


# ------------------------------------------------------------------ nothing private
SEP = r"(?:\\{1,2}|/)"
REST = r"[^\"'`<>|*?\n,;:()\[\]]*"  # to the end of the path or later: a folder can have spaces in its name, and rather too much goes than too little
_RULES = [(re.compile(rule), put) for rule, put in (
    (r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "<address>"),
    (r"(?i)\b(?:https?|ftp|file)://(?!github\.com/KellerLabFMI/pyRIS\b)[^\s\"'<>)]+", "<link>"),
    (rf"(?<![A-Za-z])[A-Za-z]:{SEP}{REST}", "<path>"),
    (rf"(?<![\w\\:/<])(?:\\{{2,4}}|//)[\w.?$-]+{SEP}{REST}", "<path>"),
    (rf"(?<![\w.<>/])~?/(?:home|Users|root|mnt|media|tmp|var|srv|data|Volumes){SEP}{REST}", "<path>"),
    (r"(?i)\b(VID_\w{4}&PID_\w{4})[\\&#][^\s\"',;)]+", r"\1"),  # the serial number stands behind it
    (r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", "<address>"),
    (r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", "<address>"),
    (r"(?i)\b[a-z]{3,}-rig\d+(?:-\w+)*", "<computer>"),  # the setups are called rig<n>-..., the computers have a word before it
    (r"(?<![A-Za-z0-9])[A-Za-z]{1,4}\d*_\d{6}(?:_\d+)?(?![0-9])", "<recording>"),  # initials and the day
)]
# stack IDs, serial numbers, days. Not a number after a point, not one that Windows or a driver gives an error (-200088, 0x80070005)
VERSION = "Version of pyRIS: "
_NUMBER = re.compile(rf"(?P<stays>0x[0-9A-Fa-f]+|(?<={VERSION})[0-9a-f]+\b)|" r"(?<![\d.-])\d{6,}(?!\.?\d)")
# names that are also words of the program or of every computer
_ORDINARY = {"user", "admin", "administrator", "root", "runner", "ubuntu", "localhost", "pyris", "standard", "default", "none", "test", "true", "false", "error",
             "line", "file", "path", "computer", "recording", "number", "address", "link", "name"}


def clean(text: str, names=()) -> str:
    """names: what has to go besides, whole words, small and large letters alike."""
    for rule, put in _RULES:
        text = rule.sub(put, text)
    names = {n for n in (str(n).strip() for n in names) if _is_name(n)}
    if names:
        words = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        text = re.sub(rf"(?i)(?<![A-Za-z0-9<])(?:{words})(?![A-Za-z0-9>])", "<name>", text)
    return _NUMBER.sub(lambda m: m["stays"] or "<number>", text)


def _is_name(n: str) -> bool:
    if n.lower() in _ORDINARY or not re.search(r"[^\W\d_]", n):  # numbers alone: the values of settings
        return False
    return len(n) >= 3 or len(n) == 2 and any(c.isdigit() for c in n)  # "M7"


def names_in(cfgs=(), sessions=()) -> set[str]:
    """What the settings in use and the sessions name: people, the mouse, computers, serial numbers. Quick: for the thread of the window."""
    found: set = set()
    for cfg in cfgs:
        _in_settings(cfg, found)
    for session in sessions:
        found.update(str(v) for k, v in (session or {}).items() if k != "state" and isinstance(v, str))
    return found


def names_here(roots=()) -> set[str]:
    """This computer and its user, the users of pyRIS (roots: their folders), and what the lab's private settings name. Reads files."""
    found = {socket.gethostname(), socket.gethostname().split(".")[0]}
    try:
        found.add(getpass.getuser())
    except (OSError, KeyError, ImportError):
        pass
    for file in private_folder().rglob("*.yaml") if private_folder().is_dir() else ():
        _in_settings(_yaml(file), found)
    if signed := lab_shared.signed():  # the start says in the log who signed lab-config
        found.update(a.name for a in signed.admins)
    try:
        if me := lab_signing.my_admin():  # somebody with a key who is not an admin yet
            found.add(me.name)
    except (OSError, ValueError):
        pass
    for root in {users.LOCAL, *roots}:
        try:
            found.update(users.names(root))
        except OSError:
            pass
    return found


def _yaml(file: Path) -> dict:
    try:
        return read_yaml(file) or {}
    except Exception:  # it cannot be read: the program has said so elsewhere
        return {}


def _in_settings(value, found: set, key: str = "") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _in_settings(v, found, key if key in ("computers", "session_info") and not isinstance(v, dict) and k != "state" else str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            _in_settings(v, found, key)
    elif key in ("computers", "session_info") or "serial" in key:
        found.add(str(value or ""))
    elif key == "_profile" and value:
        found.add(str(value).split("/")[0])


# ------------------------------------------------------------------ from the log file
_LINE = re.compile(r"(\d\d:\d\d:\d\d)\.\d{3}  ([A-Z]+) +(.*)")
_DONE = re.compile(r"^(.*?): (pressed|changed|tab|clicked|=)(?: .*)?$")
_SETUP = re.compile(r"^Setup (.*), profile (.*?)(, simulated)?$")
_QUOTED = re.compile(r"'(?:[^'\\]|\\.)*(?:'|$)|\"(?:[^\"\\]|\\.)*(?:\"|$)")
OWN_TITLE = "pyRIS: report a problem"  # of the window with the report: what is done there is none of the steps
WISH_TITLE = "pyRIS: request a feature"


@dataclass
class Log:
    steps: list  # as text
    names: set  # what was typed into fields: mice, people, recordings
    setup: str = ""
    lines: list = field(default_factory=list)  # the last ones, as text


def read_log(path: Path | None, until: str = "") -> Log:
    """until: the error. What came after it is left out."""
    if path is None:
        return Log([], set())
    first = path.with_name(re.sub(r"^(pyris_\d{8}_\d{6}_\d+)_\d+$", r"\1", path.stem) + path.suffix)  # a long log goes on in other files
    lines, names, setup, steps = [], set(), "", []
    try:
        with open(first, "rb") as f:
            lines = f.read(20_000).decode("utf-8", "replace").splitlines()
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - READ))
            last = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return Log([], set())
    for line in [*lines, *last]:
        if (m := _LINE.match(line)) and m[2] == "INFO" and (s := _SETUP.match(m[3])):
            setup = _setup(Path(s[1]), bool(s[3]))
            names.add(s[2].split("/")[0])
        elif m and m[2] == "INFO" and (s := re.match(r"(?:Train models|Data viewer), user (.*)", m[3])):
            names.add(s[1])
        elif m and m[2] == "ACTION" and not _of_report(m[3]) and (typed := re.search(r": = ('.*'|\".*\")(?:  \(\d+ before it left out\))?$", m[3])):
            try:
                names.add(ast.literal_eval(typed[1]))
            except (ValueError, SyntaxError):
                pass
    error: list = []
    if until:
        head = until.splitlines()[0]
        # a window of several setups puts the name of one before it
        ends = [i for i, line in enumerate(last) if head in line or (m := _LINE.match(line)) and m[2] in ("ERROR", "WARN") and len(m[3]) > 9 and m[3] in head]
        last, error = (last[:ends[-1]], last[ends[-1]:ends[-1] + 1]) if ends else (last, [])
    for line in last:
        m = _LINE.match(line)
        if m and not _of_report(m[3]) and (words := _step(m[2], m[3])):
            steps.append(f"{m[1]}  {words}")
    return Log(steps[-STEPS:], names, setup, _last_lines([*last, *error]))


def _of_report(text: str) -> bool:
    return OWN_TITLE in text or WISH_TITLE in text


def _last_lines(lines: list) -> list:
    """As they are in the file, but without what was typed, chosen or given to a command. clean() has to follow."""
    out: list = []
    for line in reversed(lines):
        if len(out) == LOG_LINES:
            break
        if m := _LINE.match(line):
            if _of_report(m[3]):
                continue
            words = m[3]
            if m[2] in ("ACTION", "COMMAND"):
                words = _step(m[2], words).removeprefix("command ") or "(left out)"
            elif m[2] not in ("INFO", "WARN", "ERROR", "REFUSED"):  # what a device or a command was given and has answered: numbers may stay
                words = _QUOTED.sub("'…'", words)
            elif s := _SETUP.match(words):
                words = "Setup " + _setup(Path(s[1]), bool(s[3]))
            line = f"{m[1]}  {m[2]:<8} {words}"
        elif m := _AT.match(line):  # of a traceback
            line = f'{m[1]}File "{_short(m[2])}", line {m[3]}, in {m[4]}'
        if line.strip():
            out.append(line if len(line) <= LOG_LINE else line[:LOG_LINE] + "…")
    return out[::-1]


def _step(kind: str, text: str) -> str:
    """Without values: what was typed, chosen from a list, or given to a command."""
    if kind == "ACTION":
        if text.startswith("Menu: "):
            return text
        m = _DONE.match(text)
        return f"{m[1]}: {'set' if m[2] == '=' else m[2]}" if m else ""
    if kind == "COMMAND":
        return "command " + re.sub(r"^(?:\[[^\]]*\] )?(?:\([^)]*\) )?", "", text).partition("(")[0]  # [setup] (thread) name(values)
    return {"REFUSED": "refused: ", "WARN": "warning: ", "ERROR": "error: "}[kind] + text if kind in ("REFUSED", "WARN", "ERROR") else ""


def _setup(path: Path, simulated: bool) -> str:
    return _name_of(path) + (", simulated devices" if simulated else ", real devices")


def _name_of(path: Path) -> str:
    name = setup_id(path) if path.name == "rig.yaml" else ""
    made = bool((_yaml(path).get("rig") or {}).get("made_in_pyris")) if name else False
    return name if name and not made and re.fullmatch(r"(rig\d+-[\w -]+|behaviour-camera|xdaq-lfp)", name) else \
        "one that was made in the start window" if made else "settings of its own"


# ------------------------------------------------------------------ where it happened
_AT = re.compile(r'^(\s*)File "(.*?)", line (\d+),? in (.*)$')


def _short(path: str) -> str:
    """Of a file of the program or of a package, without the folders of this computer."""
    p = path.replace("\\", "/")
    for mark, put in (("/src/pyris/", "pyris/"), ("/site-packages/", ""), ("/Lib/", ""), ("/lib/python3", "python3")):
        if mark in p:
            return put + p.rpartition(mark)[2]
    root = REPO_ROOT.as_posix() + "/"
    if p.startswith(root):
        return p.removeprefix(root)
    return p.rpartition("/")[2]


def _where(trace: str) -> str:
    """The part that counts, without private folders. A crash writes where every thread was: the one that crashed is enough."""
    lines, starts = trace.splitlines(), []
    if "most recent call first" in trace:
        starts = [i for i, line in enumerate(lines) if line.startswith(("Fatal Python error", "Windows fatal exception"))]
        lines = lines[starts[-1]:] if starts else lines  # those before it did not end the program
        current = next((i for i, line in enumerate(lines) if line.startswith("Current thread")), None)
        if current is not None:
            end = next((i for i in range(current + 1, len(lines)) if not lines[i].strip().startswith(("File", "...", "<"))), len(lines))
            lines = [*lines[:1], *lines[current:end]]
        lines = [re.sub(r"thread 0x\w+", "thread", line) for line in lines if line.strip()]
    if len(lines) > TRACE_LINES:
        half = TRACE_LINES // 2
        lines = [*lines[:half], f"  … {len(lines) - 2 * half} lines left out", *lines[-half:]]
    return "\n".join(f'{m[1]}File "{_short(m[2])}", line {m[3]}, in {m[4]}' if (m := _AT.match(line)) else line for line in lines)


def _title_of(trace: str) -> str:
    lines = [line for line in trace.splitlines() if line.strip()]
    at = [m for line in lines if (m := _AT.match(line))]
    crash = "most recent call first" in trace
    own = [m for m in at if m[2].startswith("pyris/")] or at
    place = (own[0] if crash else own[-1]) if own else None
    if crash:
        what = "Crash: " + re.sub(r"^(Fatal Python error|Windows fatal exception): ", "", lines[0])
    else:
        what = next((line for line in reversed(lines) if line[:1].strip()), "Error")
    return f"{place[2].rpartition('/')[2]}, {place[4]}: {what}" if place else what


# ------------------------------------------------------------------ the report
@dataclass
class Report:
    title: str
    text: str
    names: set  # for clean(), once more before it is sent
    log: str = ""  # the last lines of the log file, which go beside the link
    head: str = ""  # what the title begins with, before the person has written one

    def cleaned(self, title: str, text: str) -> tuple[str, str]:
        return clean(title, self.names), clean(text, self.names)


def with_log(text: str, log: str) -> str:
    """The whole issue: the lines of the log in their place. Whoever has taken that place out of the text does not want them."""
    return text.replace(LOG_HERE, _block(log), 1)


def link(title: str, text: str) -> str:
    return f"{NEW_ISSUE}?title={quote(title, safe='')}&body={quote(text, safe='')}"


def too_long(title: str, text: str) -> int:
    """How many characters have to go, about; 0: none."""
    over = len(quote(link(title, text), safe="")) - LONGEST
    return max(1, over * len(text) // max(1, LONGEST + over)) if over > 0 else 0


def of_problems(messages, log: Path | None, names=()) -> Report:
    """For what the problem strip of a window shows, the newest last."""
    messages = [str(m) for m in messages]
    traces = list(dict.fromkeys(_where(t) for text, t in _traces if any(text in m for m in messages)))
    return _made(messages, traces, read_log(log, messages[-1] if messages else ""), names)


def of_crash(log: Path | None, trace: Path | None, names=()) -> Report:
    """For a pyRIS that ended without closing."""
    where = ""
    if trace is not None:
        try:
            where = _where(trace.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    said = ["pyRIS ended without closing." + ("" if where else " It left no trace of an error: ended by force, a power cut, or a crash inside Windows or a driver.")]
    return _made(said, [where] if where else [], read_log(log), names)


def of_wish(cfg: dict | None = None, names=()) -> Report:
    """A request for a feature: a form. cfg: the settings of the window that it is made in."""
    path = Path(cfg["_path"]) if cfg and cfg.get("_path") else None
    parts = ["**What is missing**", WISHED, "**What it is for**", "(The experiment, and how you do it now)", "\n".join(f"- {x}" for x in _versions(_name_of(path) if path else ""))]
    return Report(f"{WISH} ", clean("\n\n".join(parts), names), set(names), head=WISH)


def of_issue(cfg: dict | None, log: Path | None, names=()) -> Report:
    """Something that does not work as it should, told by the person: pyRIS itself need not have noticed anything. cfg: as in of_wish."""
    found = read_log(log)
    if not found.setup and cfg and cfg.get("_path"):
        found.setup = _name_of(Path(cfg["_path"]))
    return _made([], [], found, names)


def of_device(trial, found, connected, label: str, log: Path | None, names=()) -> Report:
    """What came out of the checklist of an untested device (firstuse.py): trial. found: the state of its driver. connected, label: does it answer."""
    from .firstuse import FAILS, SKIPPED, WORKS
    bad = bool(trial.failed) or connected is False or any(f.state == "error" for f in found)
    good = not bad and trial.all_work
    title = f"Untested device {'does not work as expected' if bad else 'works' if good else 'partly checked'}: {trial.name} ({trial.kind}/{trial.driver})"
    log_ = read_log(log)
    names = {*names, *log_.names}

    def line(c, short: bool) -> str:
        is_, text = trial.answer(c), " ".join(trial.text(c).split())
        said = f" {c.ask or 'Noted'}: {text}" if text and is_ else ""
        if is_ == FAILS:
            return f"- **{c.id}: does not work.** {c.do} Expected: {c.see}{' What happened: ' + text if text else ''}"
        return f"- {c.id}: {({WORKS: 'works.', SKIPPED: 'could not be checked.'}).get(is_, 'not done.')}" + ("" if short else f" {c.do}") + said
    for short in (False, True):
        parts = ["**What does not work as expected**" if bad else "**Anything that others should know**", FAULT if bad else NOTHING,
                 "**Driver and device**", "\n".join([*(f"- {f.name}: {f.text}" for f in found),
                                                    f"- The device {'answers' if connected else 'does not answer' if connected is False else 'has not answered yet'}"
                                                    + (f": {label}" if label else ""), *(f"- {w}" for w in trial.wired())]),
                 f"**Checklist, {trial.done} of {len(trial.checks)} done**", "\n".join(line(c, short) for c in trial.checks)]
        if log_.lines and not good:
            parts += [f"**The last {len(log_.lines)} lines of the log**", LOG_HERE]
        parts += ["\n".join(f"- {x}" for x in _versions(log_.setup))]
        text = clean("\n\n".join(parts), names)
        if not too_long(title, text + " " * 250):
            break
    return Report(clean(title, names), text, names, "" if good else clean("\n".join(log_.lines), names))


def _made(messages, traces, log: Log, names) -> Report:
    names = {*names, *log.names}
    if traces:
        title = _title_of(traces[-1])
    else:
        title = re.split(r"(?<=[.!?])\s|\n", messages[-1])[0].rstrip(".") if messages else PROBLEM
    title = " ".join(clean(title, names).split())
    title = title if len(title) <= 100 else title[:99].rstrip() + "…"
    told = not messages and not traces  # only the person knows what it is
    if told:
        title += " "
    steps = log.steps
    while True:
        parts = ["**What does not work**", FAULT, "**When it happens**", ASKED] if told else \
            ["**What happened**", ASKED, "**What pyRIS says**", _block("\n".join(messages))]
        for t in traces[-2:]:
            parts += [_block(t)]
        if steps:
            parts += ["**The last steps**" if told else "**The last steps before it**", _block("\n".join(steps))]
        if log.lines:
            parts += [f"**The last {len(log.lines)} lines of the log**", LOG_HERE]
        parts += ["\n".join(f"- {x}" for x in _versions(log.setup))]
        text = clean("\n\n".join(parts), names)
        if not too_long(title, text + " " * 250):  # for what the person writes
            break
        if steps:
            steps = steps[max(1, len(steps) // 5):]
        elif len(traces) > 1:
            traces = traces[-1:]
        elif told:
            break
        else:  # one very long error
            longest = max([*messages, *traces], key=len)
            if len(longest) < 200:
                break
            cut = longest[:len(longest) * 3 // 4].rstrip() + "…"
            messages, traces = [cut if m is longest else m for m in messages], [cut if t is longest else t for t in traces]
    return Report(title, text, names, clean("\n".join(log.lines), names), PROBLEM if told else "")


def _block(text: str) -> str:
    return "```text\n" + text.replace("```", "'''") + "\n```"


def _versions(setup: str) -> list[str]:
    qt = sys.modules.get("PySide6")
    number = added.version().partition(" ")[0]
    return [f"{VERSION}{commit() or 'unknown'}" + (f" ({number}, installed)" if number else ""), *([f"Setup: {setup}"] if setup else []),
            f"Python {platform.python_version()}" + (f", PySide6 {qt.__version__}" if qt else "") + f", {platform.platform()}"]


def commit(root: Path = REPO_ROOT) -> str:
    """The version in git that this program is, from its files: git itself need not be installed."""
    try:
        git = root / ".git"
        if git.is_file():  # a second working folder
            git = (root / git.read_text(encoding="utf-8").partition(":")[2].strip()).resolve()
        common = git / "commondir"
        common = (git / common.read_text(encoding="utf-8").strip()).resolve() if common.exists() else git
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:10]
        ref = head[5:]
        if (common / ref).exists():
            return (common / ref).read_text(encoding="utf-8").strip()[:10]
        for line in (common / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(f" {ref}"):
                return line[:10]
    except OSError:
        pass
    return added.version().partition(" ")[2][:10] if root == REPO_ROOT else ""
