"""What devices and drivers say about themselves (drivers/catalogue.py)."""

import copy
import re

import pytest

from pyris import drivers, rigs
from pyris.drivers import catalogue
from pyris.engine.config import complete, defaults, load_config
from pyris.engine.device import WIRE_KINDS, Wire

ENGINES = [e for e, made in rigs.ENGINES.items() if made is not None]
LINE = re.compile(r"^/?(dev\d|port\d|a[oi]\d|pfi\d|com\d|rio\d|pxi)", re.IGNORECASE)


def leaves(at, path=()):
    if isinstance(at, (dict, list)):
        for key, value in at.items() if isinstance(at, dict) else enumerate(at):
            yield from leaves(value, (*path, key))
    else:
        yield path, at


def chosen(engine):
    """Settings of this engine with the first device of each kind, and nothing entered."""
    cfg = complete(copy.deepcopy(defaults(engine)))
    catalogue.blank(cfg)
    known = catalogue.for_engine(engine)
    cfg["hardware"].update({k: known[k][0].id for k in catalogue.engine_kinds(engine)})
    if engine == "twophoton":
        cfg["hardware"]["digitizer"] = digitizer_for(known["scanner"][0].id)
    return cfg


def digitizer_for(scanner):
    """The first one that can read these mirrors."""
    there = drivers.devices()
    mirrors = drivers.load("scanner", there[scanner].driver).mirrors
    return next(d.id for d in drivers.devices("digitizer").values() if set(mirrors) & set(drivers.load("digitizer", d.driver).mirrors))


def test_every_device_says_what_it_is_for_and_fits_an_engine():
    for d in drivers.devices().values():
        assert d.what and not d.what.endswith("."), d.id
        assert any(catalogue.fits(d, e) for e in ENGINES), d.id
    for kind in drivers.KINDS:
        assert kind in drivers.KIND_NAMES


@pytest.mark.parametrize("engine", ENGINES)
def test_every_kind_can_be_chosen_and_every_wire_has_a_place(engine):
    known = catalogue.for_engine(engine)
    settings = complete(copy.deepcopy(defaults(engine)))
    for kind in catalogue.engine_kinds(engine):
        assert known[kind], f"no file in devices/ for {kind}"
        for d in drivers.drivers(kind):
            for w in drivers.load(kind, d).wiring:
                assert w.path.split(".")[0] in settings, w.path
                assert not w.start or w.kind in ("choice", "number"), w.path  # no line has a value to start with


@pytest.mark.parametrize("engine", ENGINES)
def test_no_line_of_the_defaults_is_left_when_nothing_was_entered(engine):
    cfg = chosen(engine)
    assert not [(p, v) for p, v in leaves(cfg) if isinstance(v, str) and LINE.match(v)]
    assert not [p.path for p in catalogue.places(cfg) if not p.wire.start and p.value(cfg) is not None]
    assert catalogue.missing(cfg) and not catalogue.problems(cfg)


def test_what_is_needed_follows_the_choices():
    cfg = chosen("widefield")
    paths = lambda: {".".join(map(str, p.path)): p.needed for p in catalogue.places(cfg)}  # noqa: E731
    assert paths()["cameras.0.serial"] and paths()["board.camera_trigger_lines.1"] and paths()["board.laser_line"]
    cfg["cameras"][1]["installed"] = False
    cfg["hardware"]["opto"] = False
    now = paths()
    assert not now["cameras.0.serial"] and "board.camera_trigger_lines.1" not in now and "board.laser_line" not in now
    assert "hardware.opto_from" not in now
    cfg["board"]["frames_started_by"], cfg["acquisition"]["channel_mode"] = "camera", "multiplexed"
    assert paths()["board.camera_exposure_in.0"] and "board.camera_trigger_lines.0" not in paths()


def test_a_device_that_is_not_chosen_is_named():
    cfg = chosen("twophoton")
    cfg["hardware"]["stage"] = "simulated"
    assert "Stage: not chosen yet" in catalogue.missing(cfg)
    assert not [p for p in catalogue.places(cfg) if p.kind == "stage"]


def test_forms_of_lines():
    line = Wire("a", "", "do_timed")
    assert line.read(" port0/line5 ") == "port0/line5"
    for bad in ("port1/line5", "line5", "Dev1/port0/line5", "port0/line32", ""):
        with pytest.raises(ValueError):
            line.read(bad)
    assert Wire("a", "", "terminal", full=True).read("/Dev2/PFI0") == "/Dev2/PFI0"
    with pytest.raises(ValueError, match="/Dev1/PFI0"):
        Wire("a", "", "terminal", full=True).read("PFI0")
    assert Wire("a", "", "number").read("25,6") == 25.6 and Wire("a", "", "number").read("3") == 3
    for bad in ("x", "nan", "inf"):
        with pytest.raises(ValueError):
            Wire("a", "", "number").read(bad)
    for kind in WIRE_KINDS:
        w = Wire("a", "", kind, full=kind in ("ao", "terminal"))
        assert not w.example or w.read(w.example) == w.example


def test_one_output_for_two_signals_is_a_problem():
    cfg = chosen("widefield")
    cfg["board"]["device"] = "Dev1"
    cfg["leds"][0]["do_line"] = cfg["board"]["laser_line"] = "port0/line2"
    assert len(catalogue.problems(cfg)) == 1 and "LED 470" in catalogue.problems(cfg)[0]


@pytest.mark.parametrize("name", sorted(rigs.rigs()))
def test_wiring_of_the_setups_of_the_lab_has_the_right_form(name):
    rig = rigs.rigs()[name]
    if rig.available:
        for path in rig.units.values() or [rig.path]:
            assert not catalogue.problems(load_config(path))
