"""What pyRIS can use, for a person who puts a setup together: which devices fit a kind of setup, and what has to be entered for them.

Nothing here is a list of its own. A kind of device belongs to every engine whose defaults name it under `hardware`; an entry (LED, signal)
to every engine with a board that has a wire for its list; what has to be entered is the `wiring` of the driver classes.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, replace
from functools import lru_cache

from ..engine.config import defaults, has_opto, own_outputs
from ..engine.device import Wire
from . import KIND_NAMES, KINDS, SIMULATED, Device, _candidates, devices, drivers, each_stage, expected, is_simulated, kinds, load, optional


@dataclass(frozen=True)
class Place:
    """One wire of one setup: where its value is in the settings."""
    wire: Wire
    path: tuple  # ("leds", 0, "do_line")
    kind: str  # of the device that it belongs to
    label: str  # with the name of the entry: "LED 470: TTL input of the light"
    needed: bool

    def value(self, cfg: dict):
        """None if nobody has entered it."""
        at = cfg
        for key in self.path:
            try:
                at = at[key]
            except (KeyError, IndexError, TypeError):
                return None
        # a serial number of 0 is that of no camera
        return None if at is None or at == "" or (at == 0 and self.wire.kind == "serial") else at


def kind_name(kind: str) -> str:
    return KIND_NAMES.get(kind, kind.replace("_", " ").capitalize())


@lru_cache
def _wiring(kind: str, driver: str) -> tuple:
    return load(kind, driver).wiring


def engine_kinds(engine: str) -> tuple:
    """The kinds of devices that a setup with this engine has."""
    return tuple(k for k in KINDS if k in defaults(engine)["hardware"])


@lru_cache
def _lists(engine: str) -> frozenset:
    """Lists of the rig file with one wire for each entry."""
    return frozenset(w.path.split(".")[0] for k in engine_kinds(engine) for d in drivers(k) for w in _wiring(k, d)
                     if w.path.split(".")[1] == "*")


OWN_ONLY = {("miniscope", "camera")}  # (engine, kind): only devices that name this engine


def fits(device: Device, engine: str) -> bool:
    if device.entry:
        return set(device.entry) <= _lists(engine)
    if device.engines or (engine, device.kind) in OWN_ONLY:
        return engine in device.engines
    return device.kind in defaults(engine)["hardware"]


def for_engine(engine: str) -> dict:
    """Kind -> the devices of the lab that a setup with this engine can have."""
    out: dict = {k: [] for k in engine_kinds(engine)}
    for d in devices().values():
        if fits(d, engine):
            out.setdefault(d.kind, []).append(d)
    return out


def present(cfg: dict) -> tuple:
    """The kinds of devices that this setup has. Without opto stimulation the laser is not one of them."""
    return tuple(k for k in kinds(cfg) if k != "laser" or has_opto(cfg))


def _expand(at, path: list, done: tuple = ()):
    if not path:
        yield done
    elif path[0] == "*":
        for key in range(len(at)) if isinstance(at, list) else list(at):
            yield from _expand(at[key], path[1:], (*done, key))
    elif isinstance(at, dict):
        # a place that the rig file does not name is there all the same, only empty
        yield from _expand(at.get(path[0], {} if len(path) > 1 else None), path[1:], (*done, path[0]))


def _entry_name(cfg: dict, path: tuple) -> str:
    """For a wire that several entries have: which one it is."""
    if path[0] == "board" and path[1] in ("camera_trigger_lines", "camera_exposure_in") or path[0] == "cameras":
        k = path[1] if path[0] == "cameras" else path[2]
        return f"Camera {k}"
    for i, key in enumerate(path[:-1]):
        at = cfg
        for k in path[:i + 1]:
            at = at[k]
        if isinstance(key, int) and isinstance(at, dict):
            return str(at.get("name") or f"{path[0]} {key}")
    if path[:2] == ("stage", "axes"):
        return str(path[2]).replace("_", " ")
    if path[-2:] in (("limit_v", 0), ("limit_v", 1)):
        return ("Lowest", "Highest")[path[-1]]
    return f"{path[-1]}" if isinstance(path[-1], int) else ""


def _there(cfg: dict, path: tuple) -> bool:
    """False for the lines of a camera that the setup does not have."""
    k = path[1] if path[0] == "cameras" else path[2] if path[:2] in (("board", "camera_trigger_lines"), ("board", "camera_exposure_in")) else None
    return k is None or (k < len(cfg["cameras"]) and cfg["cameras"][k].get("installed", True))


def drivers_of(cfg: dict):
    """(kind, driver) of what the rig file names. With `auto` it is any that can be found."""
    for kind in present(cfg):
        if cfg["hardware"][kind] != SIMULATED:
            each = each_stage({**cfg, "_simulate": False}) if kind == "stage" else [{**cfg, "_simulate": False}]
            yield from dict.fromkeys((kind, driver) for c in each for _, driver in _candidates(c, kind))
    for name in dict.fromkeys(led.get("driver") for led in cfg.get("leds") or []):
        if name:
            yield "led", name


def notes(cfg: dict, kind: str) -> list[str]:
    """What has to be known before the devices of this kind are plugged in."""
    return [n for k, d in drivers_of(cfg) if k == kind and (n := load(k, d).note)]


EXTRA = "extra_outputs"  # those that the user has added
_OWN = Wire(f"{EXTRA}.*.line", "Own output", "do_timed", needed=False,
            hint="Line of the board for an output that you added on the page Channels, without the name of the board")


def own_output_kind(cfg: dict) -> str:
    """The device whose board gives the outputs that a user adds. Empty: this program has none for them. Those of a recorder are modules of the stimulation."""
    return next((k for k in ("board", "scanner") if k in cfg["hardware"] and k in cfg and ("leds" in cfg if k == "board" else "detectors" in cfg)), "")


def places(cfg: dict, only: str | None = None) -> list[Place]:
    """Everything that has to be, or can be, entered for the devices of this setup, or for one kind of them."""
    out = {}
    if (kind := own_output_kind(cfg)) and only in (None, kind):
        out.update({(EXTRA, k, "line"): Place(_OWN, (EXTRA, k, "line"), kind, f"{o['name']}: {_OWN.label}", False) for k, o in own_outputs(cfg).items()})
    for kind, driver in drivers_of(cfg):
        if only not in (None, kind):
            continue
        for w in _wiring(kind, driver):
            if w.applies is not None and not w.applies(cfg):
                continue
            for path in _expand(cfg, w.path.split(".")):
                if not _there(cfg, path) or (kind == "led" and cfg["leds"][path[1]].get("driver") != driver):
                    continue
                name = _entry_name(cfg, path)
                needed = w.needed(cfg) if callable(w.needed) else w.needed
                out.setdefault(path, Place(w, path, kind, f"{name}: {w.label}" if name else w.label, bool(needed)))
    return list(out.values())


@dataclass(frozen=True)
class Line:
    """One input or output for the page Channels."""
    name: str
    line: str  # as it is entered, without the name of the board; empty: not entered
    device: str  # the board, because a setup can have several: Dev1 (NI PCIe-6363)
    what: str  # what is connected there
    module: str = ""  # the part of the setup that it belongs to
    path: tuple = ()  # its place in the settings; empty: it cannot be changed here
    kind: str = ""  # of the device that it belongs to
    test: str = ""  # its key in Engine.outputs()

    @property
    def key(self) -> str:
        """Under this its own name and description are kept (line_notes)."""
        return ".".join(map(str, self.path)) or self.test


_MODULES = {"leds": "Light sources", "led_switch": "Light sources", "shutters": "Shutters", "cameras": "Cameras", "galvo_x": "Galvos", "galvo_y": "Galvos",
            "camera_trigger_lines": "Cameras", "camera_exposure_in": "Cameras", "laser_line": "Opto laser", "opto_line": "Opto laser", "flicker": "Monitor",
            "led": "Light sources", "shutter": "Shutters", "camera": "Cameras", "laser": "Opto laser", "galvo": "Galvos", "piezo": "Piezo", "shutter_line": "Shutters"}

_OF_KIND = {"analog_out": "VR controller", "patch": "Electrophysiology", "modulation": "Light sources"}


def _module(kind: str, path: tuple, test: str = "") -> str:
    """What the line belongs to, in the words of the filter on the page Channels."""
    names = [str(p) for p in path if isinstance(p, str)] or [test.partition(":")[0]]
    if path[:1] == (EXTRA,):
        return "Own outputs"
    known = next((_MODULES[n] for n in names if n in _MODULES), "") or _OF_KIND.get(kind)
    return known or ("Triggers and markers" if kind in ("board", "lines") else kind_name(kind) if kind else "")


BOARD_OF = {"board": "board", "scanner": "scanner", "modulation": "modulation", "analog_in": "analog_in", "patch": "patch", "led_switch": "led_switch",
            "lines": "lines"}  # kind of device: section of the settings with the name of its board
_WITH_BOARD = re.compile(r"/?((?!port\d)[A-Za-z]\w*)/(.+)", re.IGNORECASE)  # Dev1/port0/line2, but not port0/line2


def device_of(cfg: dict, kind: str, line: str = "") -> str:
    """The board with this line, by its name in NI MAX and its model, or the device if it has no such name."""
    named, own = _WITH_BOARD.fullmatch(line), str((cfg.get(BOARD_OF.get(kind)) or {}).get("device") or "")
    name = named[1] if named else own
    if kind not in cfg["hardware"] or (name and kind not in BOARD_OF) or (named and own and named[1].lower() != own.lower()):  # another board than that of this kind
        return name
    model = "simulated" if is_simulated(cfg, kind) else _model(cfg, kind)
    name = name or ("not entered" if kind in BOARD_OF else "")
    return f"{name} ({model})" if name and model else name or model


def _model(cfg: dict, kind: str) -> str:
    chosen = expected(cfg, kind)
    return devices()[chosen].name if chosen in devices() else ""


def _direction(wire: Wire) -> str:
    if wire.kind in ("ao", "do", "do_timed") or wire.gives:
        return "out"
    return "in" if wire.kind in ("ai", "di", "terminal") else ""  # a counter inside the board has no wire


def in_and_out(cfg: dict, switched=()) -> tuple[list[Line], list[Line]]:
    """The inputs, without those of the list `channels`, and the outputs. switched: Engine.outputs(), those that the panel Test outputs has. They are
    there also with simulated devices, whose lines nobody has to enter; those with a `risk` are in the settings, so they are there anyway. Lines that were
    changed and wait for a restart are as changed, and names and descriptions as the user has entered them."""
    tests = {o["key"] for o in switched if o.get("risk")}
    wanted, notes = {**cfg, **(cfg.get("_pending") or {})}, cfg.get("line_notes") or {}

    def now(x: Line) -> Line:
        if x.path:
            again = _line(wanted, x.kind, x.name, str(_at(wanted, x.path) or ""), x.what, x.path)
            x = replace(x, line=again.line, device=again.device, test=x.test or (x.key if x.key in tests else ""))
        own = notes.get(x.key) or {}
        return replace(x, name=own.get("name") or x.name, what=own.get("what", x.what))
    ins, outs = _lines({**cfg, EXTRA: wanted.get(EXTRA)}, [o for o in switched if not o.get("risk")])
    return [now(x) for x in ins], [x for x in map(now, outs) if x.line or not (notes.get(x.key) or {}).get("removed")]


def _at(cfg: dict, path: tuple):
    at = cfg
    for key in path:
        try:
            at = at[key]
        except (KeyError, IndexError, TypeError):
            return None
    return at


def _lines(cfg: dict, switched) -> tuple[list[Line], list[Line]]:
    ways: dict = {"in": [], "out": []}
    recorded = {str(c.get("input") or "").lower() for c in cfg.get("channels") or [] if isinstance(c, dict)}
    for p in places(cfg):
        way = _direction(p.wire)
        value = str(p.value(cfg) or "")
        if way and p.path[0] != "channels" and not (p.wire.kind == "ai" and value.lower() in recorded):
            ways[way].append((p, value))
    hidden, out = set(), []
    for o in switched:
        same = next((k for k, (p, value) in enumerate(ways["out"]) if k not in hidden and
                     (value and value in o["line"].split(", ") or not value and not o["line"] and p.label.startswith(o["name"]))), None)
        p = None if same is None else ways["out"][same][0]
        hidden.add(same)
        kind = p.kind if p else next((k for k in ("board", "patch", "lines") if k in cfg["hardware"]), "")
        path = p.path if p and ways["out"][same][1] == o["line"] else ()  # a counter with its terminal is two settings: not changed here
        out.append(_line(cfg, kind, o["name"], o["line"], p.wire.label if p and p.wire.label != o["name"] else "", path, o["key"]))
    out += [_of(cfg, p, value) for k, (p, value) in enumerate(ways["out"]) if k not in hidden]
    return [_of(cfg, p, value) for p, value in ways["in"]], out + _stimulation(cfg)


def _line(cfg: dict, kind: str, name: str, line: str, what: str, path: tuple = (), test: str = "") -> Line:
    named = _WITH_BOARD.fullmatch(line)
    return Line(name, named[2] if named else line, device_of(cfg, kind, line), what, _module(kind, path, test), path, kind, test)


def board_name(shown: str) -> str:
    """Dev1, of what device_of() gives. Empty if it names no board."""
    m = re.fullmatch(r"([A-Za-z]\w*)(?: \(.*\))?", shown.strip())
    return m[1] if m else ""


def with_line(cfg: dict, x: Line, line: str, board: str) -> dict:
    """The changed sections of the settings when this output or input is on another line or board. The board of a line that is entered without
    it is that of all lines of its device. ValueError if it cannot be. Whether two signals then have the same line is told by problems(). The stimulation and the valves have checks of their own: whole_line()."""
    p = next((p for p in places(cfg) if p.path == x.path), None)
    if p is None:
        raise ValueError(f"{x.name}: its line cannot be changed here.")
    line, board = line.strip().strip("/"), board.strip()
    new = copy.deepcopy(cfg)
    if board and not re.fullmatch(r"[A-Za-z]\w*", board):
        raise ValueError(f"{x.name}: {board} is not the name of a board, such as Dev1.")
    if not line and p.needed and p.value(cfg) is not None:
        raise ValueError(f"{x.name}: this setup needs its line.")
    if line and p.wire.full:
        line = f"{'/' if p.wire.kind == 'terminal' else ''}{whole_line(x, line, board)}"
    if line:
        try:
            line = p.wire.read(line)
        except ValueError as error:
            raise ValueError(f"{x.name}: {error}") from None
    at = new
    for key in p.path[:-1]:
        at = at[key]
    at[p.path[-1]] = line
    sections = {p.path[0]}
    if not p.wire.full and board and board != board_name(x.device):
        section = BOARD_OF.get(p.kind)
        if section is None or "device" not in (cfg.get(section) or {}):
            raise ValueError(f"{x.name}: its board cannot be changed here.")
        new[section]["device"] = board
        sections.add(section)
    return {k: new[k] for k in sections}


def shared_board(x: Line) -> bool:
    """Its board is entered once for all lines of its device."""
    kind = x.kind in BOARD_OF and x.path[:1] not in (("stim_lines",), ("valves",))
    return kind and not any(w.full for k in drivers(x.kind) for w in _wiring(x.kind, k) if _same_place(w.path, x.path))


def _same_place(entry: str, path: tuple) -> bool:
    parts = entry.split(".")
    return len(parts) == len(path) and all(a in ("*", str(b)) for a, b in zip(parts, path))


def whole_line(x: Line, line: str, board: str) -> str:
    """Dev1/port0/line2"""
    line = line.strip().strip("/")
    if not line or _WITH_BOARD.fullmatch(line):
        return line
    if not board:
        raise ValueError(f"{x.name}: enter its board as well, such as Dev1.")
    return f"{board}/{line}"


def _of(cfg: dict, p: Place, line: str) -> Line:
    entry = p.label.removesuffix(p.wire.label).rstrip(": ")
    if not entry and p.path[0] == "led_switch" and p.path[-2] == "leds":
        entry = str(p.path[-1])  # the name of the LED
    return _line(cfg, p.kind, entry or p.wire.label, line, p.wire.label if entry else "", p.path)


def _stimulation(cfg: dict) -> list[Line]:
    """Lines of an auxiliary computer that belong to the pages for stimulation and training. Only those that are entered."""
    from ..engine.licks.settings import OUTPUTS
    from ..engine.stim.modules import MODULES
    from ..engine.stim.own import own_modules
    modules = {**MODULES, **own_modules(cfg)}
    if "pulse_out" not in cfg["hardware"]:
        return []
    out = []
    for key, entered in (cfg.get("stim_lines") or {}).items():
        m = modules.get(key)
        for signal, words in (m.signals if m else {}).items():
            if line := str((entered or {}).get(signal) or "").strip():
                out.append(replace(_line(cfg, m.board, f"{m.name}: {words}", line, f"Used on the page {m.page}", ("stim_lines", key, signal)), module=m.page))
    return out + [replace(_line(cfg, "valves", OUTPUTS[k], line, "Used on the page Training", ("valves", k, "line")), module="Valves")
                  for k, v in (cfg.get("valves") or {}).items() if k in OUTPUTS and (line := str(v.get("line") or "").strip())]


def choices_of(cfg: dict, kind: str, path: str) -> list[tuple]:
    """(value, words) that the device of this kind offers for one setting. Empty: it does not have it, or it is simulated: then its driver is not loaded."""
    wires = [] if is_simulated(cfg, kind) else [w for k, driver in drivers_of(cfg) if k == kind for w in _wiring(kind, driver)]
    return next(([(v, words[:1].upper() + words[1:]) for v, words in w.options] for w in wires if w.path == path and (w.applies is None or w.applies(cfg))), [])


def missing(cfg: dict) -> list[str]:
    """What has to be entered or chosen before the setup can use its hardware, in words."""
    out = [f"{kind_name(k)}: not chosen yet" for k in present(cfg) if cfg["hardware"][k] == SIMULATED
           and not optional(defaults(cfg["rig"].get("engine") or "widefield")["hardware"], k)]
    return out + [f"{kind_name(p.kind)}: {p.label}" for p in places(cfg) if p.needed and p.value(cfg) is None]


def problems(cfg: dict) -> list[str]:
    """What was entered and cannot be right: a value of the wrong form, or one output for two signals."""
    out, used = [], {}
    board = {"board": "board.device", "scanner": "scanner.device", "modulation": "modulation.device"}  # to tell Dev1/ao0 from Dev2/ao0
    if "digitizer" in cfg["hardware"]:
        scanner, digitizer = (next((load(k, d) for k, d in drivers_of(cfg) if k == kind), None) for kind in ("scanner", "digitizer"))
        if scanner and digitizer and not set(scanner.mirrors) & set(digitizer.mirrors):
            out.append(f"Scanner and digitizer do not fit together: {scanner.title}, {digitizer.title}. Choose another one of them.")
    for p in places(cfg):
        value = p.value(cfg)
        if value is None:
            continue
        if p.wire.kind == "choice":
            if value not in [v for v, _ in p.wire.options]:
                out.append(f"{p.label}: {value} is not one of the choices.")
            continue
        try:
            p.wire.read(value)
        except ValueError as error:
            out.append(f"{p.label}: {error}")
            continue
        if p.path == ("piezo", "um_per_v") and not float(value) > 0:
            out.append(f"{p.label}: enter how far, more than 0. The direction is asked below.")
        if p.wire.kind in ("do", "do_timed", "ao", "ai", "com", "visa", "counter", "serial"):
            line = str(value).lower().strip("/")
            if not p.wire.full and p.kind in board:
                section, key = board[p.kind].split(".")
                line = f"{str(cfg[section][key] or p.kind).lower()}/{line}"
            elif p.wire.kind in ("ai", "serial"):
                line = f"{p.kind}/{line}"
            if line in used:
                out.append(f"{used[line]} and {p.label} have the same {value}: give each its own.")
            used.setdefault(line, p.label)
    if any(p.path == ("piezo", "limit_v", 0) for p in places(cfg)) and not float(cfg["piezo"]["limit_v"][0]) < float(cfg["piezo"]["limit_v"][1]):
        out.append("Piezo: its lowest voltage has to be below the highest one.")
    return out


def _wires(cfg: dict) -> dict:
    """wire on this computer -> (label, value as entered): lines with the name of their board, ports, serial numbers. Only what is entered."""
    entered = [(p, p.value(cfg)) for p in places(cfg) if p.value(cfg) is not None]
    boards = {p.kind: str(value).lower() for p, value in entered if p.wire.kind == "board"}
    out = {}
    for p, value in entered:
        name = str(value).lower().strip("/")
        if p.wire.kind in ("do", "do_timed", "ao", "ai", "counter"):
            out[p.wire.kind[:2], name if p.wire.full or p.kind not in boards else f"{boards[p.kind]}/{name}"] = p.label, value
        elif p.path == ("camera", "name"):  # of a behaviour camera
            out["camera", name] = p.label, value
        elif p.wire.kind in ("com", "visa", "serial"):
            out[p.kind if p.wire.kind == "serial" else "port", name] = p.label, value
    return out


def clashes(cfgs: dict) -> list[str]:
    """What two programs on one computer cannot both have. cfgs: name in words -> settings."""
    out, seen = [], {}
    for name, cfg in cfgs.items():
        wires = _wires(cfg)
        out += [f"{seen[w][0]} ({seen[w][1]}) and {name} ({label}) have the same {value}: give each its own." for w, (label, value) in wires.items() if w in seen]
        seen.update({w: (name, label) for w, (label, _) in wires.items() if w not in seen})
    return out


def same_boards(cfgs: dict) -> list[str]:
    """NI boards that two programs use. It can work, but only with different parts of the board, and pyRIS cannot know that before."""
    names: dict = {}
    for name, cfg in cfgs.items():
        for board in dict.fromkeys(str(p.value(cfg)) for p in places(cfg) if p.wire.kind == "board" and p.value(cfg) is not None):
            names.setdefault(board.lower(), (board, []))[1].append(name)
    return [f"{' and '.join(who)} use the same board {board}. That only works if they use different parts of it (analog inputs, analog outputs, digital lines); "
            "it has not been tried. A board for each is safer." for board, who in names.values() if len(who) > 1]


def blank(cfg: dict) -> None:
    """Take every wire out of these settings that nobody has entered: a line of the engine's defaults is not one of this setup.
    For all drivers of the engine's kinds, also those that are not chosen yet."""
    for kind, driver in [(k, d) for k in (*(k for k in KINDS if k in cfg["hardware"]), "led") for d in drivers(k)]:
        for w in _wiring(kind, driver):
            if w.start or w.path.startswith("leds.") and not cfg.get("leds"):
                continue
            for path in _expand(cfg, w.path.split(".")):
                at = cfg
                for key in path[:-1]:
                    at = at[key] if isinstance(at, list) else at.setdefault(key, {})
                old = at[path[-1]] if isinstance(at, list) else at.get(path[-1])
                at[path[-1]] = 0 if w.kind == "serial" and kind == "camera" else None if old is None or w.kind in ("number", "choice") else ""


def entry(device: Device) -> tuple[str, dict]:
    """(list of the rig file, a new entry for it)."""
    (name, values), = device.entry.items()
    return name, copy.deepcopy(values)


def light(led: dict) -> str:
    """The device in devices/ that an LED of the rig file is: the one with its wavelength and driver, else the one for any wavelength."""
    known = {i: entry(d)[1] for i, d in devices("led").items()}
    nm, driver = float(led.get("center_nm") or 0), led.get("driver") or ""
    alike = {i: e for i, e in known.items() if bool(e.get("laser")) == bool(led.get("laser"))}
    same = [i for i, e in alike.items() if e["center_nm"] == nm and (e.get("driver") or "") == driver]
    return next(iter(same or [i for i, e in alike.items() if e["center_nm"] is None]), "")


def in_use(cfg: dict, kind: str) -> str:
    """The device of this kind that has answered, or else the one that is expected. Empty: not known."""
    return (cfg.get("_devices") or {}).get("camera 0" if kind == "camera" else kind) or expected(cfg, kind)
