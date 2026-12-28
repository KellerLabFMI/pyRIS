"""What the NI boards can do, and what that means for a task that somebody has chosen one for.

MODELS: from NI's data sheets, for a board that is not there yet. A board of this computer that is not in it is asked itself (`ask`), which opens nothing and sets
no output. The tasks are the drivers for NI boards; `against` says what a board cannot do for one of them, or what to know. It only informs: the drivers
look for themselves when they connect.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..engine.config import camera_timed, plays_opto
from ..engine.twophoton import beam
from ..engine.twophoton.mems import PER_OUTPUT
from ..engine.twophoton.scan import GALVOS, MEMS, RESONANT, by_laser, input_mhz
from ..engine.twophoton.settings import with_piezo
from . import Device, as_chosen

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
    ao_together: tuple = ()  # rate of each of 1, 2, 3, 4 outputs at once, where they get less than one alone

    def outputs_hz(self, n: int) -> float | None:
        """Highest rate of each of n outputs at once."""
        return self.ao_together[min(n, len(self.ao_together)) - 1] if self.ao_together and n else self.ao_hz

    def inputs_hz(self, n: int) -> float | None:
        """Highest rate of each of n inputs at once."""
        return self.ai_hz if self.ai_at_once or n <= 1 or not self.ai_all_hz else self.ai_all_hz / n


FAST = (2.86e6, 2e6, 1.54e6, 1.25e6)


def _x(model, ai, ai_hz, ai_all_hz, ao, ao_hz, lines, do_hz, source) -> NiBoard:
    """X Series: 63xx."""
    return NiBoard(model, ai, ai_hz, ai_all_hz, False, ao, ao_hz, lines, do_hz, True, 4, 4, source=source,
                   ao_together=(900e3, 840e3, 775e3, 719e3) if ao_hz == 900e3 else FAST)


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
    NiBoard("PCI-6229", 32, 250e3, 250e3, False, 4, 833e3, 32, 1e6, False, 2, 2, source=SPECS + "pci-pxi-usb-6229-specs/page/specs.html",
            ao_together=(833e3, 740e3, 666e3, 625e3)),
    NiBoard("PCI-6259", 32, 1.25e6, 1e6, False, 4, 2.86e6, 32, 10e6, False, 2, 2, source=SPECS + "pci-pcie-pxi-pxie-usb-6259-specs/page/specs.html",
            ao_together=(2.86e6, 2.86e6, 1.54e6, 1.25e6)),
    NiBoard("USB-6211", 16, 250e3, 250e3, False, 2, 250e3, 0, 0, False, 2, 2, source=SPECS + "usb-6211-specs/page/specs.html"),
    _small("USB-6001", 20e3, 5e3, "https://download.ni.com/support/manuals/374369a_0112.pdf"),
    replace(_small("USB-6002", 50e3, 5e3, LOW_COST), counters=None, pulses=None),
    replace(_small("USB-6003", 100e3, 5e3, LOW_COST), counters=None, pulses=None),
    _small("USB-6009", 48e3, 0, "https://people.ece.cornell.edu/land/courses/ece5030/labs/s2014/NI6008manual.pdf",
           "Its analog outputs give 0 to 5 V only, and its digital lines are high until a program sets them."),
    NiBoard("PCIe-6374", 4, 3.571e6, 3.571e6, True, 2, 3.3e6, 8, 10e6, True, 4, 4, source=SPECS + "pcie-6374-specs/page/specs.html"),
    NiBoard("PCIe-6376", 8, 3.571e6, 3.571e6, True, 2, 3.3e6, 8, 10e6, True, 4, 4, source=SPECS + "pcie-6376-specs/page/specs.html"),
    NiBoard("PXIe-6386", 8, 14.29e6, 14.29e6, True, 2, 3.3e6, 8, 10e6, True, 4, 4, source=SPECS + "pxie-6386-specs/page/specs.html"),
    NiBoard("PCIe-6738", 0, 0, 0, False, 32, 1e6, 2, 10e6, None, 4, 4, source=SPECS + "pcie-6738-specs/page/specs.html"),
)}


def known(model: str) -> NiBoard | None:
    """The board with this product type, as NI-DAQmx says it ("PCIe-6363", "USB-6001")."""
    return next((b for name, b in MODELS.items() if name.lower() == model.lower().removeprefix("ni ").strip()), None)


def of_device(d: Device | None, cfg: dict | None = None) -> NiBoard | None:
    """The model that this file in devices/ is for, or the one that was chosen for it in the window for a new setup (cfg["_models"]: kind -> model). None: not known."""
    if d is None or (d.kind, d.driver) not in TASKS:
        return None
    if d.match:
        found = [b for b in MODELS.values() if d.match.lower() in b.model.lower()]
        return found[0] if len(found) == 1 else None
    return known(((cfg or {}).get("_models") or {}).get(d.kind) or "")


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


AIM = "scan head"  # not a driver: the second board of a scanner, with the galvos of the opto laser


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


def _has(cfg, kind: str) -> bool:
    return cfg["hardware"].get(kind) not in (None, "", "simulated", "none", False)


def _samples(b, n, signals: int, hz: float, what: str) -> None:
    """Inputs that are read together."""
    if b.ai and signals > b.ai:
        n.cannot.append(f"{signals} {what} are entered, and it has {b.ai} inputs.")
    elif b.ai and signals and (most := b.inputs_hz(signals)) and most < hz:
        n.cannot.append(f"Its inputs are too slow: {signals} {what} with {rate(hz)} each are wanted, and it gives each of them {rate(most)}.")


def _inputs(b, cfg, n) -> None:
    n.need(b.ai, 1, "It has no analog inputs.")
    _samples(b, n, len(cfg.get("channels") or []), float(cfg["analog_in"]["sample_rate_hz"]), "signals")
    if b.ai and b.ai_all_hz and not b.ai_at_once:
        n.know.append(f"At most {b.ai} inputs, read one after the other. With all of them each gets at most {rate(b.ai_all_hz / b.ai)}.")


def _outputs(b, cfg, n) -> None:
    n.need(b.ao, 1, "It has no analog outputs.")
    if b.ao and b.ao < 4:
        n.know.append(f"It has {b.ao} analog outputs, so not more than {b.ao} of the signals of the VR controller.")
    if b.ao and b.ao_hz == 0:
        n.know.append("Its analog outputs have no clock: the playback of a recorded run is not possible.")


def _plays(b, n, outputs: int, hz: float, why: str) -> None:
    most = b.outputs_hz(outputs)
    if most and most < hz:
        n.cannot.append(f"Its analog outputs are too slow {why}: {rate(hz)} are needed, and {outputs} at once get {rate(most)} each." if outputs > 1 else
                        f"Its analog output is too slow {why}: {rate(hz)} are needed, and it gives {rate(most)}.")


def _modulation(b, cfg, n) -> None:
    n.need(b.ao, 2, "Two lights in turn need two analog outputs.")
    if b.ao and b.ao_hz == 0:
        n.cannot.append("Its analog outputs have no clock, so it cannot switch lights in turn.")
    elif b.ao:
        _plays(b, n, 2, float(cfg["modulation"]["sample_rate_hz"]), "to switch lights in turn")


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
    _samples(b, n, len(cfg.get("channels") or []), float(cfg["patch"]["sample_rate_hz"]), "signals")
    if b.pulses == 0:
        n.know.append("Its counters give no pulses: no stimulation from this board.")
    if b.ai and b.ai_all_hz and not b.ai_at_once:
        n.know.append(f"All inputs together get at most {rate(b.ai_all_hz)}: divide it by the number of recorded signals.")


def _line_hz(cfg) -> float:
    """Lines per second of a resonant scanner."""
    return 2 * float(cfg["scan"]["resonance_hz"])


def _pixel_us(cfg) -> float:
    return float(cfg["acquisition"].get("pixel_us") or cfg["scan"]["pixel_us"])


def _opto_line(b, cfg, n, hz: float) -> bool:
    """The TTL input of the opto laser is at the board of the scanner, and played with its lines or pixels."""
    if not plays_opto(cfg) or not _has(cfg, "laser") or cfg["laser"].get("gate") == "modulator" or beam.same_beam(cfg):
        return False
    if b.clocked == 0:
        n.cannot.append("Its digital lines have no clock: no pulses for the opto laser.")
    elif b.do_hz is not None and b.do_hz < hz:
        n.cannot.append(f"Its digital lines are too slow for the pulses of the opto laser: {rate(hz)} are needed, and they give {rate(b.do_hz)}.")
    return True


def _resonant(b, cfg, n) -> None:
    n.need(b.ao, 2, "The y galvo and the amplitude of the resonant scanner need two analog outputs.")
    if b.ao == 2:
        n.know.append("No analog output is left for a piezo, so there are no layers.")
    if b.ao and b.ao_hz == 0:
        n.cannot.append("Its analog outputs have no clock, so they cannot follow the line pulse.")
    elif b.ao:
        _plays(b, n, 2, _line_hz(cfg), "to give a value for each line")
    opto = _opto_line(b, cfg, n, 2 * _line_hz(cfg))
    if opto and cfg["acquisition"]["opto_turn_round"]:
        n.need(b.pulses, 2, "Light of the opto laser only between the lines needs two counters that give pulses.")
    if b.clocked == 0:
        n.know.append("Its digital lines have no clock: no monitor flicker.")


def _reads(cfg) -> bool:
    """The detectors are at the board of the galvos, and not at a card of AlazarTech."""
    return cfg["hardware"].get("digitizer") not in ("alazar-pulses", "alazar_pulses")


def _galvos(b, cfg, n) -> None:
    least = 2 + (len(beam.modulators(cfg)) if beam.timed(cfg) else 0)  # Pockels cells and AOMs that are switched with the mirrors are on this board too
    outputs, pixel, detectors = least + bool(cfg["scanner"]["piezo"] or with_piezo(cfg)) * (b.ao is None or b.ao > least), _pixel_us(cfg), len(cfg["channels"])
    n.need(b.ao, least, "Galvo x and y need two analog outputs." if least == 2 else
           f"Galvo x and y and the modulator{'s' * (least > 3)} of the imaging laser{'s' * (least > 3)} need {least} analog outputs of the same board.")
    if b.ao == least:
        n.know.append("No analog output is left for a piezo, so there are no layers.")
    if _reads(cfg):
        n.need(b.ai, 1, "The detectors need analog inputs of the same board.")
    if b.ao and b.ao_hz == 0:
        n.cannot.append("Its analog outputs have no clock, so they cannot give a value for each pixel.")
        return
    if by_laser(cfg):
        _with_pulses(b, cfg, n, outputs, detectors)
        _opto_line(b, cfg, n, 1e6 / pixel)
        return
    slow = [(what, hz) for what, hz in ((f"{outputs} analog outputs", b.ao and b.outputs_hz(outputs)), (f"{detectors} detectors", b.ai and b.inputs_hz(detectors)))
            if hz and hz * pixel < 1e6 * (1 - 1e-9)]
    if slow:
        least = max(1e6 / hz for _, hz in slow)
        n.cannot.append(f"It is too slow for {pixel:g} µs a pixel, which takes {rate(1e6 / pixel)}: " + " and ".join(f"{what} get {rate(hz)} each" for what, hz in slow)
                        + (f". With {least:.3g} µs or more a pixel it would do." if least <= 20 else "."))
    elif b.ai and (most := b.inputs_hz(detectors)) and most < float(cfg["digitizer"]["input_rate_mhz"]) * 1e6:
        n.cannot.append(f"Its inputs give each of {detectors} detectors {rate(most)}, and {float(cfg['digitizer']['input_rate_mhz']):g} MS/s are set: enter {most / 1e6:.3g} or less "
                        "for the digitizer, with the lines.")
    _opto_line(b, cfg, n, 1e6 / pixel)


def _with_pulses(b, cfg, n, outputs: int, detectors: int) -> None:
    """One value of each output and one sample of each input for each pulse of the laser (ni_laser_clock.py)."""
    hz = 1e6 * input_mhz(cfg)
    n.need(b.pulses, 2, "The pulses of the laser as clock need two counters, one of which gives pulses.")
    if _reads(cfg) and detectors > 1 and b.ai and not b.ai_at_once:
        n.cannot.append("It reads its inputs one after the other, so only one detector would meet the light of a pulse. Two need a board that reads all inputs at once, such "
                        "as a PCIe-6374.")
    slow = [(what, most) for what, most in ((f"{outputs} analog outputs", b.ao and b.outputs_hz(outputs)), (f"{detectors} detectors", _reads(cfg) and b.ai and b.inputs_hz(detectors)))
            if most and most < hz]
    if slow:
        n.cannot.append(f"It is too slow for {hz / 1e6:g} million pulses per second: " + " and ".join(f"{what} get {rate(most)} each" for what, most in slow) + ".")


def _mems(b, cfg, n) -> None:
    lens = _has(cfg, "stage") and cfg["hardware"]["stage"] in ("focus-lens", "focus_lens")
    hz, detectors = float(cfg["digitizer"]["input_rate_mhz"]) * 1e6, len(cfg["channels"])
    n.need(b.ao, 2, "The two axes of the mirror need two analog outputs.")
    if b.ao == 2:
        n.know.append("No analog output is left for a focus lens.")
    if b.ao and b.ao_hz == 0:
        n.cannot.append("Its analog outputs have no clock, so they cannot move the mirror.")
    elif b.ao:
        _plays(b, n, 2 + (lens and b.ao > 2), max(100e3, hz / PER_OUTPUT), "for the mirror")
    n.need(b.ai, 1, "The detectors need analog inputs of the same board.")
    _samples(b, n, detectors, hz, "detectors")


def _mirrors(b, cfg, n) -> None:
    """The detectors are at the board that moves the mirrors."""
    {GALVOS: _galvos, MEMS: _mems}.get(cfg["scan"]["mirrors"], lambda *_: None)(b, cfg, n)


def _aim(b, cfg, n) -> None:
    """Galvos and modulator (Pockels cell, AOM) of the opto or uncaging laser: a value for each line of the scanner, or for each pixel with two galvos."""
    head = bool(cfg["hardware"].get("opto_scan_head"))
    outputs = 2 * head + (cfg["laser"].get("power_control") == "analog")
    if not outputs:
        return
    what = " and ".join(["galvo x and y"] * head + ["the modulator of the laser"] * (outputs % 2))
    n.need(b.ao, outputs, f"{what[0].upper()}{what[1:]} need{'s' * (outputs == 1)} {outputs} analog output{'s' * (outputs > 1)}.")
    hz = 1e6 / _pixel_us(cfg) if cfg["scan"]["mirrors"] == GALVOS else _line_hz(cfg)
    if b.ao and b.ao_hz == 0:
        n.cannot.append("Its analog outputs have no clock, so they cannot follow the scanner.")
    elif b.ao and b.ao >= outputs:
        _plays(b, n, outputs, hz, "to follow the scanner")


def _pockels(b, cfg, n) -> None:
    n.need(b.ao, 1, "It has no analog output for the control voltage of the Pockels cell.")
    if beam.timed(cfg) and cfg["scan"]["mirrors"] == RESONANT:  # a value for each line; with two galvos see _galvos
        lasers = len(beam.modulators(cfg))
        n.need(b.ao, lasers, f"The modulators of {lasers} lasers need {lasers} analog outputs.")
        if b.ao and b.ao_hz == 0:
            n.cannot.append("Its analog outputs have no clock, so they cannot switch the laser together with the mirrors.")
        elif b.ao:
            _plays(b, n, lasers, _line_hz(cfg), "to switch the laser together with the mirrors")
    elif b.ao_hz == 0 and b.ao and not beam.timed(cfg):
        n.know.append("Enough for the laser power, which pyRIS sets by software.")


def _encoder(b, cfg, n) -> None:
    if b.counters == 0 or b.pulses == 0:
        n.cannot.append("It has no counter for the two signals of an encoder. X, M and other series with 32 bit counters have them.")


TASKS = {("board", "ni"): _imaging, ("analog_in", "ni"): _inputs, ("analog_out", "ni"): _outputs, ("modulation", "ni"): _modulation,
         ("pulse_out", "ni"): _stimulation, ("sound_out", "ni"): _sound, ("valves", "ni"): _valves, ("led_switch", "ni"): _leds_of_main, ("patch", "ni"): _patch,
         ("scanner", "ni_resonant"): _resonant, ("scanner", "ni_galvos"): _galvos, ("scanner", "ni_mems"): _mems,
         ("digitizer", "ni_analog"): _mirrors, ("laser", "modulated"): _aim, ("laser", AIM): _aim, ("power", "pockels_cell"): _pockels,
         ("ball", "quadrature_encoder"): _encoder}


def against(b: NiBoard, kind: str, driver: str, cfg: dict) -> Verdict:
    """What this board cannot do for the driver of this kind with these settings."""
    notes = _Notes()
    if (kind, driver) in TASKS:
        TASKS[kind, driver](b, as_chosen(cfg), notes)
    return Verdict(tuple(notes.cannot), tuple(notes.know))
