"""What the NI boards can do, and what that means for a task that somebody has chosen one for.

MODELS: from NI's data sheets, for a board that is not there yet. A board of this computer that is not in it is asked itself (`ask`), which opens nothing and sets
no output. The tasks are the drivers for NI boards; `against` says what a board cannot do for one of them, or what to know. It only informs: the drivers
look for themselves when they connect.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..engine.config import camera_timed, plays_opto

SPECS = "https://www.ni.com/docs/en-US/bundle/"


@dataclass(frozen=True)
class NiBoard:
    """None: not known. Rates in samples per second; 0: only by software, one value after the other."""
    model: str
    ai: int | None = None  # inputs, each against ground
    ai_hz: float | None = None  # one input alone
    ai_all_hz: float | None = None  # all together
    ai_at_once: bool = False  # a converter for each input
    ao: int | None = None
    ao_hz: float | None = None  # one output alone
    clocked: int | None = None  # lines of port0 that a clock can play
    do_hz: float | None = None  # their highest rate
    own_clock: bool | None = None  # the digital lines have a clock of their own (X Series); if not, they need that of another part of the board
    counters: int | None = None
    pulses: int | None = None  # of the counters, those that can give pulses
    note: str = ""
    source: str = ""


def _x(model, ai, ai_hz, ai_all_hz, ao, ao_hz, lines, do_hz, source) -> NiBoard:
    """X Series: 63xx."""
    return NiBoard(model, ai, ai_hz, ai_all_hz, False, ao, ao_hz, lines, do_hz, True, 4, 4, source=source)


def _small(model, ai_hz, ao_hz, source, note="") -> NiBoard:
    return NiBoard(model, 8, ai_hz, ai_hz, False, 2, ao_hz, 0, 0, False, 1, 0, note, source)


LOW_COST = "https://www.ni.com/en-us/landing/low-cost-daq.html"
MODELS = {b.model: b for b in (
    _x("PCIe-6321", 16, 250e3, 250e3, 2, 900e3, 8, 1e6, "https://apexwaves.com/pdf/manuals/781044-01/PCIe-6321-Specifications.pdf"),
    _x("PCIe-6323", 32, 250e3, 250e3, 4, 900e3, 32, 1e6, SPECS + "pcie-6323-specs/page/specs.html"),
    _x("PCIe-6341", 16, 500e3, 500e3, 2, 900e3, 8, 1e6, SPECS + "pcie-6341-specs/page/specs.html"),
    _x("PCIe-6343", 32, 500e3, 500e3, 4, 900e3, 32, 1e6, SPECS + "pcie-6343-specs"),
    _x("USB-6343", 32, 500e3, 500e3, 4, 900e3, 32, 1e6, SPECS + "usb-6343-specs"),
    _x("PCIe-6353", 32, 1.25e6, 1e6, 4, 2.86e6, 32, 10e6, "https://apexwaves.com/pdf/manuals/781049-01/NI-6353+Device+Specifications.pdf"),
    _x("PCIe-6363", 32, 2e6, 1e6, 4, 2.86e6, 32, 10e6, SPECS + "pcie-6363-specs/page/specs.html"),
    _x("PXIe-6363", 32, 2e6, 1e6, 4, 2.86e6, 32, 10e6, SPECS + "pxie-6363-specs"),
    _x("USB-6363", 32, 2e6, 1e6, 4, 2.86e6, 32, 1e6, SPECS + "usb-6363-specs/page/specs.html"),
    NiBoard("PCI-6229", 32, 250e3, 250e3, False, 4, 833e3, 32, 1e6, False, 2, 2, source=SPECS + "pci-pxi-usb-6229-specs/page/specs.html"),
    NiBoard("PCI-6259", 32, 1.25e6, 1e6, False, 4, 2.86e6, 32, 10e6, False, 2, 2, source=SPECS + "pci-pcie-pxi-pxie-usb-6259-specs/page/specs.html"),
    NiBoard("USB-6211", 16, 250e3, 250e3, False, 2, 250e3, 0, 0, False, 2, 2, source=SPECS + "usb-6211-specs/page/specs.html"),
    _small("USB-6001", 20e3, 5e3, "https://download.ni.com/support/manuals/374369a_0112.pdf"),
    replace(_small("USB-6002", 50e3, 5e3, LOW_COST), counters=None, pulses=None),
    replace(_small("USB-6003", 100e3, 5e3, LOW_COST), counters=None, pulses=None),
    _small("USB-6009", 48e3, 0, "https://people.ece.cornell.edu/land/courses/ece5030/labs/s2014/NI6008manual.pdf",
           "Its analog outputs give 0 to 5 V only, and its digital lines are high until a program sets them."),
    NiBoard("PXIe-6386", 8, 14.29e6, 14.29e6, True, 2, 3.3e6, 8, 10e6, True, 4, 4, source=SPECS + "pxie-6386-specs/page/specs.html"),
    NiBoard("PCIe-6738", 0, 0, 0, False, 32, 1e6, 2, 10e6, None, 4, 4, source=SPECS + "pcie-6738-specs/page/specs.html"),
)}


def known(model: str) -> NiBoard | None:
    """The board with this product type, as NI-DAQmx says it ("PCIe-6363", "USB-6001")."""
    return next((b for name, b in MODELS.items() if name.lower() == model.lower().removeprefix("ni ").strip()), None)


def ask(name: str) -> NiBoard:
    """The board of this computer with this name in NI MAX. RuntimeError if it is entered there but does not answer."""
    from nidaqmx.system import Device
    device = Device(name)
    try:
        model = str(device.product_type)
        simulated = bool(device.is_simulated)
    except Exception as error:
        raise RuntimeError("It is entered in NI MAX, but does not answer") from error
    board = known(model) or _asked(device, model)
    return replace(board, note=" ".join(filter(None, ("A simulated board of NI MAX: it stands for no hardware.", board.note)))) if simulated else board


def _asked(device, model: str) -> NiBoard:
    def get(what, otherwise=None):
        try:
            return what()
        except Exception:  # the driver has no such property for a board that cannot do it, and does not say more
            return otherwise
    ai, ao = get(lambda: len(device.ai_physical_chans)), get(lambda: len(device.ao_physical_chans))
    lines = get(lambda: sum("/port0/" in c.name for c in device.do_lines))
    do_hz = get(lambda: float(device.do_max_rate), 0.0)
    category = str(get(lambda: device.product_category.name, "")).upper()
    return NiBoard(model, ai, get(lambda: float(device.ai_max_single_chan_rate)) if ai else 0, get(lambda: float(device.ai_max_multi_chan_rate)) if ai else 0,
                   bool(get(lambda: device.ai_simultaneous_sampling_supported, False)), ao, get(lambda: float(device.ao_max_rate), 0.0) if ao else 0,
                   lines if do_hz else 0, do_hz, True if "X_SERIES" in category else False if "M_SERIES" in category or not do_hz else None,
                   get(lambda: len(device.ci_physical_chans)), get(lambda: len(device.co_physical_chans)))


def rate(hz: float) -> str:
    """2 MS/s, 250 kS/s, 150 per second"""
    return f"{hz / 1e6:.3g} MS/s" if hz >= 1e6 else f"{hz / 1e3:.3g} kS/s" if hz >= 1e3 else f"{hz:.3g} per second"


def facts(b: NiBoard) -> list[tuple[str, str]]:
    out = []
    if b.ai:
        speed = "" if not b.ai_hz else f", {rate(b.ai_hz)} for one" + (", the same for each of several" if b.ai_at_once else
                                                                          f", {rate(b.ai_all_hz)} for all together" if b.ai_all_hz else "")
        out.append(("Analog inputs", f"{b.ai}{speed}"))
    elif b.ai == 0:
        out.append(("Analog inputs", "none"))
    if b.ao is not None:
        out.append(("Analog outputs", "none" if not b.ao else f"{b.ao}" + (f", {rate(b.ao_hz)} for one" if b.ao_hz else ", by software only" if b.ao_hz == 0 else "")))
    if b.clocked is not None:
        clock = "" if b.own_clock is not False else ", with the clock of another part of the board"
        out.append(("Digital lines with a clock", "none, by software only" if not b.clocked else
                    f"port0/line0 to {b.clocked - 1}" + (f", {rate(b.do_hz)}" if b.do_hz else "") + clock))
    if b.counters is not None:
        out.append(("Counters", str(b.counters) + (", without pulse outputs" if b.counters and b.pulses == 0 else "")))
    return out


def limits(b: NiBoard) -> list[str]:
    """What it cannot do, whatever it is chosen for."""
    out = [b.note] if b.note else []
    if b.clocked == 0:
        out.append("Its digital lines are set by software only: no camera triggers, no lights in turn, no timed pulses on them.")
    elif b.own_clock is False:
        out.append("Its digital lines have no clock of their own (M Series).")
    if b.ai and b.ai > 1 and not b.ai_at_once:
        out.append("Its analog inputs are read one after the other and share the highest rate.")
    return out


# ------------------------------------------------------------------ for a task
@dataclass(frozen=True)
class Verdict:
    cannot: tuple[str, ...] = ()  # what the chosen task needs and the board does not have
    know: tuple[str, ...] = ()


class _Notes:
    def __init__(self):
        self.cannot, self.know = [], []

    def need(self, has, least, words) -> None:
        if has is not None and has < least:
            self.cannot.append(words)


def _imaging(b, cfg, n) -> None:
    opto, follows = plays_opto(cfg), camera_timed(cfg)
    hz = float(cfg["board"]["sample_rate_hz"])
    if b.clocked == 0 or b.do_hz is not None and b.do_hz < hz:
        words = "It has no fast clock for its digital lines, so it can only keep one LED on and give the start signal, with a camera that runs at its own rate"
        if opto or not follows:
            n.cannot.append(words + ". Camera triggers, lights in turn and opto stimulation need an X Series board (63xx).")
        else:
            n.know.append(words + ".")
        return
    if b.own_clock is False and not opto and not follows:
        n.cannot.append("Its digital lines have no clock of their own (M Series): it can start the frames only together with galvos, whose clock they then use. "
                        "Without opto stimulation take an X Series board (63xx), or a camera that runs at its own rate.")
    if opto:
        n.need(b.ao, 2, "Galvo x and y need two analog outputs.")
        if b.ao == 2:
            n.know.append("Both analog outputs go to the galvos: none is left for the power of the laser.")
    if b.clocked and b.clocked < 32:
        n.know.append(f"Only port0/line0 to {b.clocked - 1} can be used for triggers, lights and shutters.")


def _inputs(b, cfg, n) -> None:
    n.need(b.ai, 1, "It has no analog inputs.")
    if b.ai and b.ai_all_hz and not b.ai_at_once:
        n.know.append(f"At most {b.ai} inputs, read one after the other. With all of them each gets at most {rate(b.ai_all_hz / b.ai)}.")


def _outputs(b, cfg, n) -> None:
    n.need(b.ao, 1, "It has no analog outputs.")
    if b.ao and b.ao < 4:
        n.know.append(f"It has {b.ao} analog outputs, so not more than {b.ao} of the signals of the VR controller.")
    if b.ao and b.ao_hz == 0:
        n.know.append("Its analog outputs have no clock: the playback of a recorded run is not possible.")


def _modulation(b, cfg, n) -> None:
    n.need(b.ao, 2, "Two lights in turn need two analog outputs.")
    if b.ao and b.ao_hz == 0:
        n.cannot.append("Its analog outputs have no clock, so it cannot switch lights in turn.")


def _stimulation(b, cfg, n) -> None:
    digital, analog = not (b.clocked == 0 or b.own_clock is False), not (b.ao == 0 or b.ao_hz is not None and b.ao_hz < 10e3)
    if not digital:
        words = "Its digital lines have no clock that the start trigger can start: no pulses on them. X Series boards (63xx) have one"
        n.know.append(words + ".") if analog else n.cannot.append(words + ", and its analog outputs are too slow.")
    elif b.clocked and b.clocked < 32:
        n.know.append(f"Only port0/line0 to {b.clocked - 1} can give pulses.")
    if not analog:
        n.know.append("It has no analog outputs that are fast enough: no waves, such as those for tTIS and tDCS.")
    elif b.ao_hz is not None and b.ao_hz < 100e3:
        n.know.append(f"Its analog outputs give {rate(b.ao_hz)}: too slow for steps of 10 µs.")


def _sound(b, cfg, n) -> None:
    n.need(b.ao, 1, "It has no analog output.")
    hz = float(cfg["sound_out"]["sample_rate_hz"]) if "sound_out" in cfg else 200e3
    if b.ao and b.ao_hz is not None and b.ao_hz < hz:
        n.cannot.append(f"Its analog outputs are too slow for sound: {rate(hz)} are needed.")


def _valves(b, cfg, n) -> None:
    if b.pulses == 0 and not (b.clocked and b.own_clock):
        n.cannot.append("It has no counter that gives pulses, and no clock for its digital lines: it cannot time the opening of a valve.")
    elif b.own_clock is False:
        n.know.append(f"Only its counters can open valves{f': at most {b.pulses}' if b.pulses else ''}.")


def _leds_of_main(b, cfg, n) -> None:
    n.need(b.pulses, 4, "Four counters that give pulses are needed, as X Series boards (63xx) have them.")


def _patch(b, cfg, n) -> None:
    n.need(b.ai, 1, "It has no analog inputs for the signals of the amplifier.")
    if b.ao == 0 or b.ao_hz == 0:
        n.cannot.append("The command needs an analog output with a clock.")
    if b.pulses == 0:
        n.know.append("Its counters give no pulses: no stimulation from this board.")
    if b.ai and b.ai_all_hz and not b.ai_at_once:
        n.know.append(f"All inputs together get at most {rate(b.ai_all_hz)}: divide it by the number of recorded signals.")


def _resonant(b, cfg, n) -> None:
    n.need(b.ao, 2, "The y galvo and the amplitude of the resonant scanner need two analog outputs.")
    if b.ao == 2:
        n.know.append("No analog output is left for a piezo, so there are no layers.")
    if b.ao and b.ao_hz == 0:
        n.cannot.append("Its analog outputs have no clock, so they cannot follow the line pulse.")
    if b.clocked == 0:
        n.know.append("Its digital lines have no clock: no monitor flicker and no opto pulses with the lines.")


def _galvos(b, cfg, n) -> None:
    n.need(b.ao, 2, "Galvo x and y need two analog outputs.")
    if b.ao == 2:
        n.know.append("No analog output is left for a piezo, so there are no layers.")
    if b.ao and b.ao_hz is not None and b.ao_hz < 100e3:
        n.cannot.append("Its analog outputs are too slow to give a sample for each pixel.")
    n.need(b.ai, 1, "The detectors need analog inputs of the same board.")
    if b.ai_all_hz and b.ai and not b.ai_at_once:
        n.know.append(f"Its inputs are shared: two detectors get at most {rate(b.ai_all_hz / 2)} each, so a pixel takes at least {2e6 / b.ai_all_hz:.3g} µs.")


def _mems(b, cfg, n) -> None:
    n.need(b.ao, 2, "The two axes of the mirror need two analog outputs.")
    if b.ao == 2:
        n.know.append("No analog output is left for a focus lens.")
    if b.ao and b.ao_hz is not None and b.ao_hz < 100e3:
        n.cannot.append("Its analog outputs are too slow for the mirror.")
    n.need(b.ai, 1, "The detectors need analog inputs of the same board.")
    if b.ai_all_hz and b.ai and not b.ai_at_once:
        n.know.append(f"Its inputs are shared: two detectors get at most {rate(b.ai_all_hz / 2)} each, which limits the pixels in a line.")


TASKS = {("board", "ni"): _imaging, ("analog_in", "ni"): _inputs, ("analog_out", "ni"): _outputs, ("modulation", "ni"): _modulation,
         ("pulse_out", "ni"): _stimulation, ("sound_out", "ni"): _sound, ("valves", "ni"): _valves, ("led_switch", "ni"): _leds_of_main, ("patch", "ni"): _patch,
         ("scanner", "ni_resonant"): _resonant, ("scanner", "ni_galvos"): _galvos, ("scanner", "ni_mems"): _mems}


def against(b: NiBoard, kind: str, driver: str, cfg: dict) -> Verdict:
    """What this board cannot do for the driver of this kind with these settings."""
    notes = _Notes()
    if (kind, driver) in TASKS:
        TASKS[kind, driver](b, cfg, notes)
    return Verdict(tuple(notes.cannot), tuple(notes.know))
