"""How exactly this engine times its stimulation, and what that needs: for the bar Timing of the Stimulation page (engine/stim/precision.py) and for
the acceptable delay of the closed loop.

The steps within a waveform or a train are made by a clock of the board, whatever the computer does. The start is given by the program, once it has
seen the start trigger or an event: how long that takes depends on the computer, and is measured at each start (core.py). So whatever only makes the
delay longer is never refused, but said.
"""

from __future__ import annotations

import os

from ..resources import full_speed
from ..sampling import SHORT_US, what_to_know
from ..stim.precision import FINE_US, Need, Precision, in_words
from .detectors import waits_ms
from .electrical import name_of
from .protocol import command_hz
from .settings import COMMAND, latency_ms

HEADSTAGE_HZ = 30000.0  # the highest rate of the headstages, and one sample is the step of their stimulator
PROCESSORS = 4
QUICK_MS = 1.0


# ------------------------------------------------------------------ delays, as they were measured
def _lateness(e, what: str) -> str:
    """what: starts, after the start trigger; answers, of the current through electrodes after an event."""
    s, sample = e.now.get(what), 1000 / e.rate

    def words(ms):
        return f"{ms:.2f} ms" if ms > 1.01 * sample else f"less than {max(sample, 0.01):.2f} ms"
    return "the time that the program needs to begin: measured with each start, and then said here" if not s else \
        f"{words(s['late_ms'])} (measured" + (f", median of the last {s['count']}; the slowest: {words(s['slowest_ms'])})" if s["count"] > 1 else ")")


def _after_start(e) -> str:
    return "the time that is set, and " + _lateness(e, "starts")


def _after_event(e) -> str | None:
    loop = e.now.get("loop") or {}
    if loop.get("delay_ms") is None:
        return None
    reached = loop.get("reached_ms")
    return f"{loop['delay_ms']:.2f} ms (measured, median" + (f"; 99 of 100 would begin within {reached:.2f} ms)" if reached is not None else ")")


# ------------------------------------------------------------------ what a short delay needs
def _computer() -> list[Need]:
    n, fast = os.cpu_count() or 1, full_speed()
    return [Need(f"A computer with {PROCESSORS} processors or more", n >= PROCESSORS or None, f"this one has {n}."),
            Need("The power plan High performance", fast or None, "it is on." if fast else "" if fast is None else "another one is on. Change it in the "
                 "settings of Windows, Power."),
            Need("No other program that keeps the computer busy", None, "record images on another computer if you can.")]


def _slot(inside: bool | None) -> Need:
    """Of an NI board."""
    return Need("The NI board in a slot of the computer (PCIe or PXIe)", inside or None, "it is." if inside else
                "it is at a cable, where each start takes longer." if inside is False else "at a USB cable each start takes longer.")


def _board(e, outputs: bool = True) -> list[Need]:
    """outputs: also what gives the pulses of the closed loop."""
    if e.cell:
        return [_slot(e.limits[0].inside if e.limits[0] else None)]
    out = [Need("The XDAQ at a Thunderbolt 3 or 4 port of the computer itself", None, "not at a hub.") if e.stim.electrical else
           Need("The board at a USB 3 port of the computer itself", None, "not at a hub. With their own program, Open Ephys measured 10 to 20 ms from an input "
                "of this board back to an output. For 1 ms use an XDAQ, which has Thunderbolt.")]
    if outputs and e.cfg["pulse_outputs"]:
        out.append(_slot(None))
    if ms := (e.now.get("loop") or {}).get("board_ms"):
        out.append(Need("The rules before Listen is pressed", None, f"the board now sends {ms:.1f} ms at once. Stop listening, and listen again."))
    return out


def _detectors(e, outputs=None) -> list[Need]:
    """Those that need some time themselves before they are sure, of the rules that are on. outputs: only of those that use one of them."""
    known, out = {d["name"]: d for d in e.cfg["event_detectors"]}, {}
    for r in e.cfg["closed_loop"]["rules"]:
        if r["on"] and (outputs is None or r["output"] in outputs) and r["detector"] in known:
            d = known[r["detector"]]
            ms = waits_ms(d, int(r["spike_unit"]))
            slow = d["kind"] in ("band", "phase")
            out[d["name"], ms] = Need(f"A detector that answers at once: {d['name']}", None if ms or slow else True, (
                f"it needs {ms:g} ms of signal before it is sure. " if ms else "") + (
                "Its filter follows some ms behind the signal, the more the lower its frequencies are." if slow else "" if ms else "it does."))
    return list(out.values())


def of_loop(e) -> tuple[Need, ...]:
    """What the closed loop needs to answer within 1 ms."""
    return (*_board(e), *_detectors(e), *_computer(),
            Need("To know the true delay: the pulses also at an input of the recording board", None, "pyRIS measures up to the order to start them. The way "
                 "through the board and the cables comes on top."))


def _starts(e) -> list[Need]:
    """What the start of a protocol or a train needs, to come soon after the start trigger."""
    ms = latency_ms(e.cfg)
    return [Need("An acceptable delay of 1 ms or less (page Electrophysiology, Closed loop)", ms <= QUICK_MS or None,
                 f"it is {ms:g} ms. In such short pieces pyRIS also looks for the start trigger."), *_computer()]


# ------------------------------------------------------------------ the bar
def of_command(e, us: float | None = None) -> Precision:
    """Patch clamp. us: with this step in place of the present one."""
    sample = 1e6 / e.rate
    now = 1e6 / command_hz(e.cfg, e.rate)
    us = us or now
    hz, own = 1e6 / us, us < sample / 1.001
    outputs, inputs = e.limits
    needs = []
    if own:
        words = f"An analog output with {hz:,.0f} values per second or more, by a clock of the board"
        needs.append(Need(words, None, "the board has not been asked yet.") if outputs is None else
                     Need(words, outputs.analog_hz >= hz, f"{outputs.name} gives up to {outputs.analog_hz:,.0f}." if outputs.analog_hz else f"{outputs.name} has none."))
        filters = " and ".join(f"{o / 1000:g} kHz" for o in _filters(e))
        needs.append(Need(f"To see each step in the recording: {hz:,.0f} samples per second, and a filter of {350 / us:.0f} kHz or more at the amplifier",
                          None, f"now {e.rate:,.0f} samples per second{f', filter {filters}' if filters else ''}. The command itself does not need it. A pulse "
                          "that is shorter than the time between two samples can be missing in the recorded command, _estim.csv has its times."))
    tip = what_to_know(len(e.cfg["channels"]), hz, inputs, value_bytes=2) if own and us < SHORT_US else ()
    return Precision(us, tuple(sorted({FINE_US, sample, now})) if sample > FINE_US * 1.001 else (), after_start=_after_start(e), after_event=_after_event(e),
                     needs=(*needs, *_board(e), *_detectors(e, [COMMAND]), *_starts(e)), tip=tip,
                     limit="The voltage at the cell follows later, as fast as its membrane is charged." if own else
                     f"One sample of the inputs, {e.rate:,.0f} per second. Shorter steps do not need a faster recording.")


def _filters(e) -> list[float]:
    """Of the two outputs of the amplifier, if it tells them."""
    told = e.amplifier.told if e.amplifier else None
    return sorted({o.filter_hz for o in (told.primary, told.secondary) if o.filter_hz}) if told else []


def of_electrodes(e, sites: list[dict], key: str) -> Precision:
    """DBS and transcranial stimulation, by the stimulator of the headstage. sites: what is set for this module."""
    trigger, line = str(e.cfg["trigger"]["channel"]), e.cfg["lines"]["start_in"]
    needs = _board(e, outputs=False)
    at_events = [name_of(key, s["electrode"]) for s in sites if s.get("start") == "event"]
    with_the_recording = len(at_events) < len(sites) or not sites
    if with_the_recording and e.cfg["started_by"] == "trigger":
        needs.append(Need("The start trigger at an input of the XDAQ", bool(trigger) or None, f"it is {trigger}." if trigger else
                          f"it is at {line or 'no input'}, which is looked at only every 5 ms. Wire it to TTL1 of the XDAQ."))
    return Precision(1e6 / e.rate, after_start=_after_start(e) if with_the_recording else "", after_event=(
        "the delay of its rule, and " + _lateness(e, "answers")) if at_events else "", needs=(*needs, *_detectors(e, at_events), *_starts(e)), limit=(
        "One sample of the headstage, at its highest rate." if e.rate >= HEADSTAGE_HZ * 0.999 else
        f"One sample of the headstage. The shortest is {in_words(1e6 / HEADSTAGE_HZ)}, with {HEADSTAGE_HZ:,.0f} samples per second (Settings, Board).")
        + f" Steps of {in_words(FINE_US)} need a stimulator of its own, triggered by a module of the auxiliary recorder.")
