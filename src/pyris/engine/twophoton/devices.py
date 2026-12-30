"""What the drivers of the two-photon devices have in common (drivers/<kind>/).

Every limit is checked here, in the base class: a value outside is refused, never clipped. `world` is a small shared
array in which the simulated devices tell the simulated digitizer what it would see; real drivers ignore it.
"""

from __future__ import annotations

import math
import time

import numpy as np

from ..device import Driver
from ..follows import NOTHING_MOVES, Watch
from ..function_generator import TRAIN_S
from . import lens
from .scan import MIRRORS, RESONANT
from .settings import VISIBLE_NM, photons

WORLD = ("x", "y", "z_fine", "z_coarse", "rotation", "power", "gain0", "gain1", "on0", "on1", "shutter", "beam", "nm",
         "focus", "focus_at", "focus_live",  # of a focus lens: where it shall be, where it is, does the scanner move it?
         "mirror_zero", "mirror_on",  # MEMS mirror whose amplifier the lens driver switches (mems.enabled_by_lens): scanner at 0 V; amplifier on
         "power_at", "second", "power_live",  # timed modulator (beam.py): the power that the scanner plays now, that of the second laser, does it play at all?
         "slm_wanted", "slm_shown",  # numbers of the patterns of the light modulator (slm.py): which one the scan needs, which one is there; -1: none
         "grid")  # simulated: a slide with a grid is under the objective (distortion.py)
AXES = ("x", "y", "z_fine", "z_coarse", "rotation")


class Device(Driver):
    """open() raises with words that say what is wrong. close() leaves the device in a safe state."""

    label = ""
    mirrors = ()  # of scanners and digitizers: the scan.mirrors that they are made for

    def __init__(self, cfg: dict, world=None):
        self.cfg = cfg
        self.world = world
        self.connected = False
        self.watch = Watch()  # what was ordered and is not there yet

    def follow_up(self, status: dict) -> list[str]:
        """With each reading: what was told to move and is not there in time, and what moved without an order, in words. Each only once."""
        return []

    def open(self) -> None:
        self.connected = True

    def close(self) -> None:
        self.connected = False

    def _tell(self, **values) -> None:
        if self.world is not None:
            for k, v in values.items():
                self.world[WORLD.index(k)] = float(v)

    def _sim_open(self, kind: str) -> None:
        if kind in self.cfg["simulation"]["not_connected"]:
            raise RuntimeError(f"no {kind.replace('_', ' ')} (simulated)")
        self.connected = True

    def check_mirrors(self) -> None:
        wanted = self.cfg["scan"]["mirrors"]
        if wanted not in self.mirrors:
            raise RuntimeError(f"it is for {' or '.join(MIRRORS[m].lower() for m in self.mirrors)}, not for "
                               f"{MIRRORS.get(wanted, wanted).lower()} (scan.mirrors)")

    @staticmethod
    def need(section: dict, name: str, *keys) -> None:
        """Refuse to work with a setting that nobody has entered."""
        missing = [k for k in keys if section.get(k) in (None, "", [], {})]
        if missing:
            raise RuntimeError(f"not entered in the rig file: {', '.join(f'{name}.{k}' for k in missing)}")


def do_all(*steps) -> None:
    """Every step, also after one that failed: switching off must not end halfway. The first error is raised at the end."""
    first = None
    for step in steps:
        try:
            step()
        except Exception as error:
            first = first or error
    if first is not None:
        raise first


class Scanner(Device):
    """Mirrors, piezo and laser shutter: what follows the clock of the lines."""

    testing = ""  # the output that is tried by hand (hand_tests.py): its place in the settings, such as scanner.shutter_line
    test_problem = ""  # why its wave has ended
    _test_ends = 0.0

    mirrors = (RESONANT,)
    problem = ""  # why it cannot go on; the acquisition then ends
    keeper = None  # of the holograms in this run (slm.py)
    calm = False  # the next scan is a time series, during which nobody moves the focus
    flicker_problem = ""  # why the monitor flicker stopped; a scan goes on

    def start(self, plan, pulses=None) -> None:
        """Resonance on if it is not yet, galvo and piezo armed: they move with the first line of the digitizer. pulses (opto.Pulses): of the
        opto laser, counted from that line on; dark before, after, and without them."""
        raise NotImplementedError

    clock_mhz = None  # as counted before the scan, if the pulses of the laser are its clock

    def go(self) -> None:
        """After the digitizer has started: gives the clock, if neither of the two has one of its own."""

    is_open: bool | None = None  # its shutter, as pyRIS has switched it last. None: not known

    def set_shutter(self, is_open: bool) -> None:
        raise NotImplementedError

    @property
    def swings(self) -> bool:
        """Is the resonant scanner on?"""
        return False

    def rest(self) -> None:
        """Called again and again while nothing is scanned."""

    def moving(self) -> bool:
        """Only asked with two galvos or a MEMS mirror, after the digitizer has started: does the beam move, so that the shutter may open?"""
        return True

    def stop(self) -> None:
        """Shutter closed, opto laser dark, galvo parked. The resonance stays on until close(): the animal must not hear when
        a scan starts, and the scanner needs no time to warm up."""
        raise NotImplementedError

    def resonance(self, is_on: bool) -> None:
        raise NotImplementedError

    def set_flicker(self, mode: str, times=()) -> None:
        """Of the monitor (flicker.py): off (lit all the time), flicker or dark. It goes on between the scans, until close()."""
        raise NotImplementedError

    def test(self, key: str, wave: dict | None) -> None:
        """One output of its board by hand, while nothing is scanned: high, or up and down by itself (function_generator.py). The one before ends."""
        self.tests_off()
        self.testing, self.test_problem, self._test_ends = key, "", time.monotonic() + TRAIN_S
        try:
            self._test(key, wave)
        except Exception:
            self.tests_off()
            raise

    def tests_off(self) -> None:
        """Closed, dark, parked. Before each scan and before it closes."""
        key, self.testing = self.testing, ""
        if key:
            self._test_off(key)

    def test_over(self) -> bool:
        """Ends it when its time is over or its wave has failed: also if nobody asks for it."""
        if self.testing and (self.test_problem or time.monotonic() >= self._test_ends):
            self.tests_off()
            return True
        return False

    def _test(self, key, wave):
        raise NotImplementedError

    def _test_off(self, key):
        raise NotImplementedError

    def close(self) -> None:
        if self.connected:
            do_all(self.tests_off, self.stop, lambda: self.resonance(False))
        super().close()


class Digitizer(Device):
    mirrors = (RESONANT,)
    reads_pulses = False  # can it take one value for each pulse of the laser (digitizer.clock)?
    line_offset = 0  # samples, on top of digitizer.start_delay
    pulses = None  # of the opto laser in this run: only the simulated one looks at them
    keeper = None

    def set_line_offset(self, samples: int) -> None:
        """Brings the two scan directions in line. Also while it runs."""
        self.line_offset = int(samples)

    def start(self, plan) -> None:
        raise NotImplementedError

    def read(self, timeout_s: float):
        """(number of the frame since start, int16 array [channel, line, pixel]) or None. Frames and lines as they are scanned
        (plan.swept_lines, scan_rate_hz): what is averaged is averaged later. Lines of the way back are
        already turned round. A number that is left out is a lost frame."""
        raise NotImplementedError

    def waiting(self) -> int:
        """Frames that are ready and not read."""
        return 0

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        if self.connected:
            self.stop()
        super().close()


def turn_lines(lines: np.ndarray, first_line: int = 0) -> np.ndarray:
    """Every second line was scanned from right to left."""
    out = lines.copy()
    k = 1 - first_line % 2
    out[..., k::2, :] = lines[..., k::2, ::-1]
    return out


class Detector(Device):
    """The PMTs, or silicon detectors. Gain in % of the highest control voltage, as the lab's present program gives it.

    by_hand: pyRIS can neither switch nor set them, nor see whether they are on. `gain` and `on` are empty then."""

    by_hand = False
    BY_HAND = "The detectors are switched and set by hand on this setup."

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["detectors"]
        self.max_percent = float(cfg["detector"]["max_percent"])
        self.gain = [0.0] * len(self.d)
        self.on = [False] * len(self.d)

    def check_gain(self, percent: float) -> None:
        if self.by_hand:
            raise RuntimeError(self.BY_HAND)
        if not 0 <= percent <= self.max_percent:
            raise ValueError(f"PMT gain {percent:g} % is outside 0 to {self.max_percent:g} % (detector.max_percent).")

    def set_gain(self, k: int, percent: float) -> None:
        self.check_gain(percent)
        self._write_gain(k, float(percent))
        self.gain[k] = float(percent)

    def set_on(self, k: int, on: bool) -> None:
        if self.by_hand:
            raise RuntimeError(self.BY_HAND)
        self._write_on(k, bool(on))
        self.on[k] = bool(on)

    def dark(self) -> None:
        """All off, the gains stay. Nothing with detectors that are switched by hand: who calls it has to say so."""
        if not self.by_hand:
            do_all(*(lambda k=k: self.set_on(k, False) for k in range(len(self.d))))

    def all_off(self) -> None:
        if self.by_hand:
            return
        do_all(self.dark,
               *(lambda k=k: self.set_gain(k, 0.0) for k in range(len(self.d))))

    def _write_gain(self, k, percent):
        raise NotImplementedError

    def _write_on(self, k, on):
        raise NotImplementedError

    def status(self) -> dict:
        return {"gain": list(self.gain), "on": list(self.on)}

    def close(self) -> None:
        try:
            if self.connected:
                self.all_off()
        finally:
            super().close()


class ImagingLaser(Device):
    """The tuneable laser: wavelength and its own shutter. It is not switched off when the program closes, because it
    needs long to warm up; its shutter is closed.

    talks: False for a laser that is run by hand, of which pyRIS knows only the wavelength that was entered."""

    SHUTTER_S = 5.0  # it has moved by then
    talks = True
    typed = False  # True: the user types its wavelength, and status() has none until then
    network = False  # it is reached over the network, not at a serial port

    @staticmethod
    def has_shutter(d: dict) -> bool:
        """Whether pyRIS can close a shutter of it, with these settings (imaging_laser)."""
        return True

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["imaging_laser"]

    def check_wavelength(self, nm: float) -> None:
        if not float(self.d["min_nm"]) <= nm <= float(self.d["max_nm"]):
            raise ValueError(f"{nm:g} nm is outside {self.d['min_nm']:g} to {self.d['max_nm']:g} nm.")

    def set_wavelength(self, nm: float) -> None:
        self.check_wavelength(nm)
        self._write_wavelength(float(nm))

    def _write_wavelength(self, nm):
        raise NotImplementedError

    def set_shutter(self, is_open: bool) -> None:
        self._write_shutter(bool(is_open))
        self.watch.order("shutter", bool(is_open), self.SHUTTER_S, f"The shutter was told to {'open' if is_open else 'close'}, but the laser says that it is "
                         + ("closed." if is_open else "still open. Block the beam, or switch the laser off."))

    def _write_shutter(self, is_open):
        raise NotImplementedError

    def follow_up(self, status):
        shutter = status.get("shutter")
        self.watch.look("shutter", None if shutter is None else bool(shutter), lambda was, now: f"The shutter {'opened' if now else 'closed'}")
        return [*self.watch.late(), *self.watch.moved()]

    # ---- dispersion compensation: only with imaging_laser.dispersion, and only if the laser has one
    def set_dispersion(self, value: float) -> None:
        d = self.dispersion()
        if d is None:
            raise RuntimeError("This laser has no dispersion compensation that pyRIS can set.")
        if not d["lo"] <= value <= d["hi"]:
            raise ValueError(f"{value:g} {d['unit']} is outside {d['lo']:g} to {d['hi']:g} {d['unit']}, what the laser allows at this wavelength.")
        self._write_dispersion(float(value))

    def follow_curve(self) -> None:
        """The laser sets its dispersion by itself again, from the curve that was made in its maker's program."""
        raise RuntimeError("This laser has no such curve.")

    def dispersion(self) -> dict | None:
        """value, lo and hi (what the laser allows at its present wavelength), unit, curve (number of the curve that it follows by itself; None: it stays at
        this value or, with a DeepSee, until the wavelength is changed), can_follow. None: it has no such compensation, or it is left alone."""
        return None

    def _write_dispersion(self, value):
        raise NotImplementedError

    def status(self) -> dict:
        """wavelength_nm, shutter (None: pyRIS cannot see it), ready (on, warm, mode-locked, tuned), output_w (None: not known), text, and dispersion if it is
        used."""
        raise NotImplementedError

    def close(self) -> None:
        try:
            if self.connected:
                self.set_shutter(False)
        finally:
            super().close()


def shutter_words(laser: dict) -> str:
    """Of the laser's own shutter, from its status."""
    return "by hand" if laser.get("shutter", False) is None else "open" if laser.get("shutter") else "closed"


class Power(Device):
    """Laser power at the sample, in % of what the modulator lets through at most. light_while_opening: it passes full light when it connects, so the engine
    closes the light first.

    Both kinds in the lab follow a squared sine: a half-wave plate on a rotation stage in front of a polariser over its
    angle, a Pockels cell over its voltage."""

    ARRIVE_S = 15.0  # after this it is stuck: the slowest plate needs about 5 s
    ASTRAY = 1.0  # degrees of the plate, or % of an attenuator: farther from where it rested, something has moved it. It has arrived within 0.2
    light_while_opening = False
    least_percent = 0.0  # it cannot give less light than this, except none
    with_mirrors = False  # a voltage of a board says how much light there is, so it can be played together with the mirrors (power.timed)

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["power"]
        self.percent = self.second = 0.0

    def check(self, percent: float) -> None:
        if not 0 <= percent <= float(self.d["max_percent"]):
            raise ValueError(f"Laser power {percent:g} % is outside 0 to {float(self.d['max_percent']):g} % "
                             "(power.max_percent).")
        if self.first_use:
            self.first_use.check("Laser power", percent, "percent")

    def set_percent(self, percent: float) -> None:
        self.check(percent)
        self._write(float(percent) / 100)
        self.percent = float(percent)
        if self.position_is == NOTHING_MOVES:  # a cell, or a laser that takes its power by itself and says what is wrong with it
            return
        self.watch.order("power", True, self.ARRIVE_S, f"The power was set to {percent:g} %, but its motor did not get there. How much light there is now is not "
                         "known. Close the shutter if it could be too much, and look whether the motor is blocked.")

    def follow_up(self, status):
        arrived, says = bool(status.get("arrived", True)), None
        if not self.watch.on_its_way("power"):
            arrived = arrived or self.off() <= self.ASTRAY

            def says(was, now):
                return ("The motor that sets the laser power is back at its place" if now else
                        f"The motor that sets the laser power left its place. The light is not the {self.percent:g} % that were set any more. Close the shutter if it "
                        "could be too much. It moved")
        self.watch.look("power", arrived, says)
        late = [*self.watch.late(), *self.watch.moved()]
        if late:
            try:
                self._halt()
            except Exception as error:
                late.append(f"Stop of the motor was not confirmed ({error}).")
        return late

    def _halt(self) -> None:
        """Stops the motor, where the controller can."""

    def check_second(self, percent: float) -> None:
        """Of the second laser (second_laser)."""
        d = self.cfg["second_laser"]
        if not d["present"]:
            raise RuntimeError("This setup has no second imaging laser.")
        if not 0 <= percent <= 100:
            raise ValueError(f"Power {percent:g} % is outside 0 to 100 %.")
        if self.first_use:  # its modulator is switched by the same driver
            self.first_use.check("Power of the second laser", percent, "percent")
        if percent and not d["mw_at_full"]:
            raise ValueError("Measure the power of the second laser at the sample with the most light first, and enter it (second_laser.mw_at_full).")
        mw = percent / 100 * float(d["mw_at_full"] or 0)
        if mw > float(d["max_power_mw"]):
            raise ValueError(f"{percent:g} % are {mw:.3g} mW at the sample; {float(d['max_power_mw']):g} mW are allowed (second_laser.max_power_mw).")
        if percent and by_one_photon(self.cfg, d["nm"]) and mw > most_one_photon(self.cfg):
            raise ValueError(f"{percent:g} % are {mw:.3g} mW at the sample; {most_one_photon(self.cfg):g} mW are allowed for one-photon excitation "
                             "(power.max_one_photon_mw).")
        if percent and d["max_pulse_nj"] is not None:
            if not d["pulse_mhz"]:
                raise ValueError("Enter how many pulses per second the second laser gives (second_laser.pulse_mhz).")
            nj = mw / float(d["pulse_mhz"])
            if not nj <= float(d["max_pulse_nj"]):
                raise ValueError(f"{percent:g} % are {nj:.3g} nJ in each pulse; {float(d['max_pulse_nj']):g} nJ are allowed (second_laser.max_pulse_nj).")

    def set_second(self, percent: float) -> None:
        """The scanner plays its modulator: this is only what is wanted."""
        self.check_second(percent)
        self._tell(second=percent)
        self.second = float(percent)

    @staticmethod
    def phase(fraction: float) -> float:
        """0 to 1: how far from the least to the most light (45 degrees of the plate, or the voltage of the cell)."""
        return 2 / math.pi * math.asin(math.sqrt(fraction))

    def _write(self, fraction):
        raise NotImplementedError

    def arrived(self) -> bool:
        return True

    def off(self) -> float:
        """How far it is from where it was sent, as ASTRAY counts. Asked only if it stands and has not arrived."""
        return 0.0

    def still_dark(self) -> str:
        """Why there is no light yet although a power is set, or an empty text."""
        return ""

    def status(self) -> dict:
        return {"percent": self.percent, "arrived": self.arrived(), "second": self.second}

    def close(self) -> None:
        try:
            if self.connected:
                self._tell(second=0)
                self.set_percent(0.0)
        finally:
            super().close()


LOCKED = ("Moving the stage with pyRIS is locked: use only the physical controller. What happens if both send at once is not "
          "known. To allow it: Settings, Stage.")


NOT_TAKEN = "Nobody has pressed Take control yet."  # at the start


ZERO_CLEAR_UM = 2000.0  # Thorlabs' program sets 580 full steps/s, which is 5.8 mm/s at 2 mm per turn, and pyRIS reads about every 0.3 s


def zero_too_near(axis: str, low: float, high: float) -> str:
    """Why this allowed travel does not fit to the zero of the controller; empty if it does.

    After a new zero during a move the count begins at 0 and goes on to the same number. So the first reading after it lies outside of the travel, and is
    noticed for certain, if the travel is farther from 0 than the axis gets until then. Until it is stopped the axis goes from 0 towards the travel: with the
    zero deeper than the travel of fine z that is up, away from the tissue.
    The rotation is left out: its zero is in the middle, and only single steps turn it, so what could be missed is at most one of them."""
    mm = f"{ZERO_CLEAR_UM / 1000:g} mm"
    if axis == "z_fine" and high > -ZERO_CLEAR_UM:
        return (f"The zero of the controller has to lie at least {mm} deeper than the allowed travel of fine z: if somebody sets a new zero during a move, the "
                "objective then goes up until it is stopped. With the control box set the zero at the deepest place that is safe, and measure the travel again.")
    if axis in ("x", "y") and low < ZERO_CLEAR_UM and high > -ZERO_CLEAR_UM:
        return (f"The zero of the controller lies in the allowed travel of {axis}, or less than {mm} from it, so pyRIS could miss that somebody sets a new one "
                f"during a move. Choose a travel that begins {mm} from it, or set the zero at one end and measure the travel again.")
    return ""


def locked(cfg: dict) -> bool:
    """Only if somebody has said that nothing else can send to the stage at the same time, it is moved from here."""
    return cfg["stage"]["shared_line"] is not False


def _way_words(axis: str, by: float) -> str:
    return {"z_fine": "deeper" if by > 0 else "up"}.get(axis, "to larger numbers" if by > 0 else "to smaller numbers")


class _Still:
    """What was ordered of one axis, against what its readings did: for an axis that is sent somewhere and does not move."""

    def __init__(self, at: float, now: float):
        self.start, self.first = at, now  # the readings have to leave this place
        self.anchor, self.moved_at, self.idle_until = at, now, now  # where it was seen to move last; since when it is under way
        self.asked, self.orders = 0.0, []  # all of it, and as (time, all until then)
        self.looks = 0  # readings since it was seen to move

    def order(self, by: float, now: float, rested: bool) -> None:
        self.asked += by
        self.orders = [*self.orders[-49:], (now, self.asked)]
        if rested:
            self.idle_until, self.looks = now, 0

    def look(self, at: float, seen: float, now: float) -> None:
        self.looks += 1
        if abs(at - self.anchor) > seen:
            self.anchor, self.moved_at, self.looks = at, now, 0

    def pause(self, now: float) -> None:
        """Nobody can say now where it is."""
        self.moved_at = self.idle_until = now
        self.looks = 0

    def follows(self, at: float) -> bool:
        """Its readings go where it is sent, not exactly."""
        return abs(at - self.start) >= SHARE * abs(self.asked)

    def due(self, before: float) -> float:
        """So far it was sent in all by orders that are older than this."""
        return next((asked for t, asked in reversed(self.orders) if t <= before), 0.0)


SHARE = 0.2  # of what was ordered: readings that change by less do not follow
LOOKS = 3  # so many readings at least, before it is said that an axis does not move


class Stage(Device):
    """Positions in µm (rotation: degrees) as the controller counts them. z is depth: larger is deeper.

    The control box beside the microscope moves the same stage. So each reading is compared with what was ordered here: an axis
    has to stay where it rests, or on its way to the target. If it does not, the stage is stopped and `released` says why; from then on
    nothing is moved from here until take(). A program cannot rule out a wrong movement, only notice it and stop.

    The controller can get a new zero at its own panel, and nothing in it tells. Then `min` and `max` of an axis are wrong, and so are saved places. So
    it is never moved from here without take(), which is pressed by somebody who looks at the microscope: it gives a room around the
    present place, whatever the controller counts there. A new zero after that is a jump of the count, which no order explains.

    And the readings have to follow the orders: an axis that is sent somewhere, and whose position does not change for `unmoved_s`, is blocked, or its position
    is not read any more. Both are dangerous, so it is stopped at once and `critical` is set (_check_moves). The same if it gives no position at all on its way, and
    if it moves without an order while it is moved from here (_moves_by_itself). While the control box has it, every movement is one of a person.

    While something else may send to the controller too (stage.shared_line is not false), the stage is locked: `released` from the start,
    and take() is refused. A driver of a real stage then does not open it at all, or, with stage.read_while_locked,
    only asks for the position.

    Drivers implement _move, position and _stop; _beyond and _busy where the controller goes past a target. All methods but check() are called in the
    thread of the device."""

    SETTLE_S = 2.0  # after Stop: the time to come to rest
    COUNTS = None  # per µm, where the maker's controller counts the same for all stages
    reads_while_locked = False  # can the driver be opened only to show the position (stage.read_while_locked)?
    at_end = ()  # axes at the end of their travel, where the controller gives no number: position() has the one before, or none
    below_um = 0.0  # so far the piezo can be below its highest place (piezo.py): fine z stops that much earlier
    can_be_lens = False  # drivers of a focus lens (lens.py): no control box moves it, it has no zero that could change, and it cannot touch anything.
    # So nobody has to take control of it, and it may use its whole travel. Never True for a stage with motors

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["stage"]
        lens.set_reach(cfg)
        self.axes = tuple(a for a in AXES if a in self.d["axes"])
        self.alone = self.can_be_lens and lens.present(cfg)
        self.released = LOCKED if locked(cfg) else "" if self.alone else NOT_TAKEN  # why the control box has the stage; empty: it is moved from here
        self.room = {}  # axis: (low, high), from take() until the control box has it again. Coarse z has none: it is never moved from here
        self._taken_at = {}
        self._before = {}  # the reading before this one
        self._ways = {}  # axis: (low, high, target), where it may be now
        self._settling = None  # since when it is coming to rest: where that is, is not known yet
        self._last = None  # reading before this one, while settling
        self._still: dict[str, _Still] = {}  # axis: what was ordered since its readings last followed
        self._silent = None  # since when it gives no position on its way
        self.critical = False  # `released` says that it may have hit something
        self.stuck_since = None  # then: when the first order was sent that it did not follow (time.monotonic())

    def _margin(self, a) -> float:
        return float(self.d["unexpected_deg" if a == "rotation" else "unexpected_um"])

    def _beyond(self, a) -> float:
        """How far the controller goes past a target, on either side, to come to it always from the same one (against backlash)."""
        return 0.0

    def _busy(self) -> bool:
        """Does the controller itself say that a move from here is still going on? Asked when an axis is at its target."""
        return False

    def _astray(self, at) -> list:
        return [a for a, (low, high, _) in self._ways.items() if not low - self._margin(a) <= at[a] <= high + self._margin(a)]

    def _travel(self, a) -> tuple:
        lo, hi = self.d["axes"][a].get("min"), self.d["axes"][a].get("max")
        return -math.inf if lo is None else float(lo), math.inf if hi is None else float(hi)

    def _outside(self, at, limits) -> list:
        """The axes that stand outside of limits(axis)."""
        return [a for a in at if not limits(a)[0] - self._margin(a) <= at[a] <= limits(a)[1] + self._margin(a)]

    def _new_zero(self, at) -> str:
        """What a place outside of the allowed travel means, in words; empty if there is none."""
        return " ".join(f"The controller now says {at[a]:,.0f} for {a.replace('_', ' ')}, outside of its allowed travel {self._travel(a)[0]:,.0f} to "
                        f"{self._travel(a)[1]:,.0f}. If nobody moved it there, the controller has a new zero: measure the travel again (Settings, "
                        "Stage), and do not use places that were saved before." for a in self._outside(at, self._travel))

    def read(self) -> dict:
        """The position, compared with what was ordered."""
        try:
            at = self._read()
        except Exception as error:
            if not self.released and not self.arrived:
                now = time.monotonic()
                self._silent = self._silent or now
                if now - self._silent >= float(self.d["unmoved_s"]):
                    self._alarm(f"It was on its way and gives no position any more ({error}).", self._silent)
            raise
        self._silent, self._before = None, at
        return at

    def _unread(self, a) -> bool:
        """Is what position() gives for this axis not a new reading, because the controller does not answer during a move?"""
        return False

    def _stalled(self) -> str:
        """The axis of which the controller itself says that it is blocked, or an empty text."""
        return ""

    def _alarm(self, why: str, since: float | None) -> None:
        """since: when the order was sent that it did not follow; None if it moved without one."""
        self.critical, self.stuck_since = True, since
        self.release(why)

    def _moves_by_itself(self, why: str) -> None:
        """Whether a person did it at the control box does not show in the readings. A lens cannot touch anything."""
        if self.can_be_lens and self.alone:
            self.release(why)
        else:
            self._alarm(f"{why} If nobody used the control box, something is wrong with the stage or its controller.", None)

    def _check_moves(self, at) -> None:
        """Stops all of it if an axis was sent somewhere and its position does not change. Not for a lens, which cannot touch anything."""
        if self.can_be_lens and self.alone:
            return
        now, wait = time.monotonic(), float(self.d["unmoved_s"])
        if (a := self._stalled()) in self._still:
            self._alarm(f"The controller says that {a.replace('_', ' ')} is blocked.", self._still[a].first)
            return
        for a, w in self._still.items():
            turn = a == "rotation"
            low, high, target = self._ways[a]
            if self._unread(a):
                w.pause(now)
                continue
            w.look(at[a], float(self.d["tolerance_deg" if turn else "tolerance"]), now)
            if w.looks < LOOKS or now - w.moved_at < wait:
                continue
            least, left, due = float(self.d["unmoved_deg" if turn else "unmoved_um"]), abs(target - at[a]), w.due(now - wait)
            name, unit = a.replace("_", " "), "°" if turn else " µm"
            digits = ".1f" if turn else ",.0f"
            if abs(due) > least and not abs(at[a] - w.start) >= SHARE * abs(due):
                self._alarm(f"{name} was sent {abs(due):{digits}}{unit} {_way_words(a, due)}, but its position does not change.", w.first)
                return
            if low != high and left > least and now - w.idle_until >= wait:
                self._alarm(f"{name} stopped {left:{digits}}{unit} before the place that it was sent to, on its way {_way_words(a, target - at[a])}.", w.moved_at)
                return

    def _read(self) -> dict:
        at = self.position()
        if self.released:
            return at
        if self._settling is None and not self._ways:
            self._settling = time.monotonic()
        if self._settling is not None:
            if self._last is not None and all(abs(at[a] - self._last[a]) <= self._margin(a) / 10 for a in at):
                self._rest(at)
                if self._outside(at, lambda a: self.room.get(a, (-math.inf, math.inf))):  # nothing that was ordered can end there
                    self.release(f"It stopped outside of the room that it had. {self._new_zero(at)}".strip())
            elif time.monotonic() - self._settling > self.SETTLE_S:
                self._moves_by_itself("It does not come to rest: it moves without an order from pyRIS.")
            else:
                self._last = at
            return at
        if self._astray(at):
            at = self.position()  # one garbled answer is no movement
            astray = self._astray(at)
            if astray:
                names = ", ".join(a.replace("_", " ") for a in astray)
                self._moves_by_itself(f"It moved without an order from pyRIS ({names}). {self._new_zero(at)}".strip())
                return at
        busy = None
        for a, (low, high, v) in self._ways.items():
            before = self._before.get(a, at[a])
            there = abs(at[a] - v) <= float(self.d["tolerance_deg" if a == "rotation" else "tolerance"])
            if there and low != high and busy is None:
                busy = self._busy()  # it may only be passing
            if there and not busy:
                self._ways[a] = (v, v, v)  # arrived: here it has to stay
            elif low < before < at[a] < v:  # on its way it does not go back: that would be a new zero
                self._ways[a] = (before, high, v)
            elif high > before > at[a] > v:
                self._ways[a] = (low, before, v)
        self._check_moves(at)
        return at

    def follow(self) -> dict:
        """As read(), for somebody who waits for a move: an error if the stage is no longer moved from here."""
        at = self.read()
        self._mine()
        return at

    @property
    def arrived(self) -> bool:
        """Nothing that was ordered from here is still under way. What the control box does is not known."""
        return self._settling is None and all(low == high for low, high, _ in self._ways.values())

    def _rest(self, at) -> None:
        self._ways, self._settling, self._last, self._still = {a: (v, v, v) for a, v in at.items()}, None, None, {}

    def _mine(self) -> None:
        if self.released == LOCKED:
            raise RuntimeError(LOCKED)
        if self.released:
            raise RuntimeError(f"The control box has the stage. {self.released} Look at the microscope, then press Take control.")

    def release(self, why: str) -> None:
        """Stops, and leaves the stage to the control box. Does not fail: that Stop was not confirmed is part of `released`."""
        self.released = why
        self.room, self._ways, self._settling, self._last, self._still, self._silent = {}, {}, None, None, {}, None
        try:
            self._stop()
        except Exception as error:
            self.released = f"{why} And {error}."

    def take(self) -> None:
        """Moved from here, within a room around the place where it is now. Refused while the stage moves, is locked, or stands outside of its travel."""
        if self.released == LOCKED:
            raise RuntimeError(LOCKED)
        first = self.position()
        time.sleep(0.15)
        at = self.position()
        if any(abs(at[a] - first[a]) > self._margin(a) / 10 for a in at):
            raise RuntimeError("The stage is moving: wait until it stands still, then take control.")
        if self._outside(at, self._travel):
            raise RuntimeError(self._new_zero(at))
        side, turn = float(self.d["room_xy_um"]), float(self.d["room_deg"])
        by = {"x": (side, side), "y": (side, side), "z_fine": (float(self.d["room_up_um"]), float(self.d["room_down_um"])), "rotation": (turn, turn)}
        self.room = {} if self.alone else {a: (at[a] - by[a][0], at[a] + by[a][1]) for a in at if a in by}
        self._taken_at = at
        self._rest(at)
        self.released, self.critical, self.stuck_since = "", False, None

    def check(self, target: dict) -> None:
        for a, v in target.items():
            lo, hi, past = self.d["axes"][a].get("min"), self.d["axes"][a].get("max"), self._beyond(a)
            why = f" The controller goes {past:g} µm past each target, against backlash." if past else ""
            if a == "z_fine" and self.below_um and hi is not None:
                hi = hi - self.below_um
                why += f" The piezo can bring the objective {self.below_um:.0f} µm deeper than the stage alone, so fine z ends that much earlier."
            if not math.isfinite(v) or (lo is not None and v - past < lo) or (hi is not None and v + past > hi):
                raise ValueError(f"Stage {a.replace('_', ' ')}: {v:g} is outside the allowed travel "
                                 f"{'' if lo is None else format(lo, 'g')} to {'' if hi is None else format(hi, 'g')}.{why}")
            low, high = self.room.get(a, (-math.inf, math.inf))
            if a == "z_fine":
                high -= self.below_um
            if not low - 1e-6 <= v - past or not v + past <= high + 1e-6:
                by, far = v - self._taken_at[a], (low if v - past < low else high) - self._taken_at[a]
                unit = "°" if a == "rotation" else " µm"
                way = {"z_fine": "deeper" if by > 0 else "higher"}.get(a, "away")
                raise ValueError(f"Stage {a.replace('_', ' ')}: that is {abs(by):,.0f}{unit} {way} than where Take control was pressed, and pyRIS may go "
                                 f"{abs(far):,.0f}{unit} from there. Look at the microscope. If there is space, press Leave to box, then Take control.{why}")

    def move_to(self, target: dict) -> None:
        """Starts the move and returns."""
        self.check(target)
        self._mine()
        at = self.follow()  # nothing is ordered to a stage that somebody else has just moved
        for a, v in target.items() if self.first_use else ():  # from where it is now, not from where it was sent: clicks add up
            self.first_use.check(f"Stage {a.replace('_', ' ')}", v - at[a], "deg" if a == "rotation" else "um")
        now = time.monotonic()
        for a, v in target.items():
            low, high, sent = self._ways.get(a, (at[a],) * 3)
            rested = low == high
            w = self._still.get(a)
            if w is None or rested and w.follows(at[a]):
                w = self._still[a] = _Still(at[a], now)
            w.order(v - (at[a] if rested else sent), now, rested)
            if rested:
                low = high = at[a]
            past = self._beyond(a)
            self._ways[a] = (min(low, at[a], v - past), max(high, at[a], v + past), v)
        for a in at:  # Stop was a moment ago
            self._ways.setdefault(a, (at[a],) * 3)
        self._settling = self._last = None
        try:
            self._move(target)
        except Exception:
            self.stop()  # one axis may be on its way already
            raise

    def _move(self, target):
        raise NotImplementedError

    def position(self) -> dict:
        raise NotImplementedError

    def of_axis(self, axis: str) -> Stage:
        """The controller of this axis: another one if fine z has its own (drivers/two_stages.py)."""
        return self

    def counts(self) -> dict:
        """What every motor of the controller counts, also one that is entered for no axis: motor -> (encoder, steps that were ordered, or None if it
        does not tell them). Moves nothing."""
        raise NotImplementedError("This stage does not tell what its motors count.")

    @classmethod
    def counts_once(cls, cfg) -> dict:
        """counts() of a stage that is not open, because it is locked or its axes are not entered yet (stagevalues.py). Opens it only for this."""
        raise NotImplementedError("This stage does not tell what its motors count.")

    def stop(self) -> None:
        self._ways, self._settling, self._last, self._still = {}, time.monotonic(), None, {}
        self._stop()

    def _stop(self) -> None:
        """Every axis. An error if the controller did not confirm it."""
        raise NotImplementedError

    def close(self) -> None:
        try:
            if self.connected:
                self.stop()
        finally:
            super().close()


class PowerMeter(Device):
    """Reads the laser power at the sample. Only connected while it is needed (powerlog.py)."""

    max_mw = None  # highest reading of the sensor, if it is known
    nm_range = None  # (lowest, highest) wavelength that the sensor measures, if it is known

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["power_meter"]

    def set_wavelength(self, nm: float) -> None:
        """The sensor is not equally sensitive at all wavelengths."""
        raise NotImplementedError

    def read_mw(self) -> float:
        raise NotImplementedError

    def status(self) -> dict:
        return {"mw": self.read_mw(), "max_mw": self.max_mw, "nm_range": self.nm_range}


NEAR_NM = 5.0  # a measurement counts for wavelengths this close to it


def measured_nm(power: dict, curves: dict | None = None) -> list[float]:
    """Wavelengths at which the power at the sample is known."""
    return sorted({*map(float, power.get("mw_at_full") or {}), *map(float, curves or {})})


def _mw(power: dict, curves: dict | None, nm: float, percent: float) -> float:
    """At one of those wavelengths. A measured curve [[percent, mW], ...] goes before mw_at_full, which is a straight line."""
    points = {float(k): v for k, v in (curves or {}).items()}.get(nm)
    if not points:
        return {float(k): float(v) for k, v in power["mw_at_full"].items()}[nm] * percent / 100
    x, y = zip(*sorted(points))
    if x[0] > 0:
        x, y = (0.0, *x), (0.0, *y)
    return float(np.interp(percent, x, y)) if percent <= x[-1] else y[-1] * percent / x[-1]


def mw_at(power: dict, percent: float, nm: float, curves: dict | None = None) -> float | None:
    """Power at the sample in mW; between two measured wavelengths a straight line. None outside what was measured."""
    known = measured_nm(power, curves)
    if not known:
        return None
    if not known[0] <= nm <= known[-1]:
        near = min(known, key=lambda v: abs(v - nm))
        return _mw(power, curves, near, percent) if abs(near - nm) <= NEAR_NM else None
    return float(np.interp(nm, known, [_mw(power, curves, v, percent) for v in known]))


def check_power(power: dict, percent: float, nm: float, curves: dict | None = None) -> None:
    """The limit in mW at the sample, where the power was measured. At a wavelength that was not measured (or is not
    known, because the laser does not answer) the highest measured value counts."""
    mw = mw_at(power, percent, nm, curves)
    if mw is None:
        mw = max((_mw(power, curves, v, percent) for v in measured_nm(power, curves)), default=0.0)
    if mw > float(power["max_power_mw"]) + 1e-9:
        raise ValueError(f"Laser power {percent:g} % is {mw:.1f} mW at {nm:g} nm, more than the "
                         f"allowed {float(power['max_power_mw']):g} mW (power.max_power_mw).")


def lit_share(cfg: dict) -> float:
    """Of the time in which there was light while the power was measured. Less than 1 if a modulator is dark in the turns of the mirrors (beam.py): then the mean
    power that the meter shows is less than that of the beam on a pixel. The least one of all wavelengths, so that no limit is ever too high."""
    return min((cfg.get("_power_lit") or {}).values(), default=1.0)


def pulse_nj(cfg: dict, mw: float | None) -> float | None:
    """Energy of a pulse at the surface of the sample, from the mean power that was measured there: mW / MHz are nJ. None: not measured, or nobody has entered
    how many pulses there are."""
    mhz = cfg["imaging_laser"].get("pulse_mhz")
    return None if mw is None or not mhz else mw / float(mhz) / lit_share(cfg)


def depth_um(cfg: dict, z_um: float | None = None) -> float | None:
    """How far below the surface of the sample the focus is, now or at z_um (fine + coarse, as the stage counts). None: nobody has said where the surface is."""
    surface, at = cfg.get("_surface_um"), cfg.get("_z_um") if z_um is None else z_um
    return None if surface is None or at is None else max(0.0, at - surface)


def reaches_focus(cfg: dict, z_um: float | None = None) -> float:
    """Share of the light at the surface that reaches the focus, estimated from the depth. All of it if the depth is not known: no limit may be too high."""
    length, deep = cfg["imaging_laser"].get("attenuation_um"), depth_um(cfg, z_um)
    return math.exp(-deep / float(length)) if length and deep else 1.0


def check_pulse(cfg: dict, percent: float, nm: float, z_um: float | None = None) -> None:
    """The limits on the energy of a pulse, at the surface (power.max_pulse_nj) and at the focus (power.max_focus_nj). Without a measured power, or the number
    of pulses, nobody knows it: then no light."""
    power, curves = cfg["power"], cfg.get("_power_curves")
    most, focus = power.get("max_pulse_nj"), power.get("max_focus_nj")
    if (most is None and focus is None) or percent <= 0:
        return
    if not cfg["imaging_laser"].get("pulse_mhz"):
        raise ValueError("The energy of a pulse is not known: enter how many pulses per second the laser gives (imaging_laser.pulse_mhz).")
    mw = mw_at(power, percent, nm, curves)
    if mw is None:
        mw = max((_mw(power, curves, v, percent) for v in measured_nm(power, curves)), default=None)
    if mw is None:
        raise ValueError("The energy of a pulse is not known, because the power at the sample was never measured: do that first (Laser power page).")
    nj = pulse_nj(cfg, mw)
    if most is not None and not nj <= float(most) + 1e-9:
        raise ValueError(f"Laser power {percent:g} % is {nj:.3g} nJ in each pulse at {nm:g} nm, more than the allowed {float(most):g} nJ (power.max_pulse_nj).")
    there = nj * reaches_focus(cfg, z_um)
    if focus is not None and not there <= float(focus) + 1e-9:
        deep = depth_um(cfg, z_um)
        raise ValueError(f"Laser power {percent:g} % is about {there:.3g} nJ in each pulse at the focus, more than the allowed {float(focus):g} nJ (power.max_focus_nj). "
                         + ("Say where the surface is (Surface, beside the laser power): until then pyRIS takes the focus to be there." if deep is None else
                            f"The focus is {deep:.0f} µm deep."))


def by_one_photon(cfg: dict, nm: float | None) -> bool:
    """Light of this wavelength (0: not known) excites with one photon on this setup."""
    return photons(cfg) == 1 or 0 < (nm or 0) < VISIBLE_NM


def most_one_photon(cfg: dict) -> float:
    """The limit for such light. Nobody can choose it but the user: the one for two photons is far too high for it."""
    most = cfg["power"].get("max_one_photon_mw")
    if most is None:
        raise ValueError("Enter the highest power at the sample for one-photon excitation first (Settings, Imaging laser): the usual limit is meant for two photons, "
                         "and far too much here (power.max_one_photon_mw).")
    return float(most)


def check_one_photon(cfg: dict, percent: float, nm: float) -> None:
    """The limit in mW for excitation with one photon. Without a measured power nobody knows how much it is: then no light."""
    if percent <= 0 or not by_one_photon(cfg, nm):
        return
    most, power, curves = most_one_photon(cfg), cfg["power"], cfg.get("_power_curves")
    mw, known = mw_at(power, percent, nm, curves), measured_nm(power, curves)
    alone = cfg["imaging_laser"].get("fixed_nm") == nm  # what lies between the measurements of two other lasers says nothing about this one
    if nm and known and (mw is None or alone and min(abs(v - nm) for v in known) > NEAR_NM):
        raise ValueError(f"The power at the sample was never measured at {nm:g} nm: do that first (Laser power page). What was measured at another wavelength "
                         "says nothing about it.")
    if mw is None:  # the wavelength is not known: the highest value counts
        mw = max((_mw(power, curves, v, percent) for v in known), default=None)
    if mw is None:
        raise ValueError("The power at the sample was never measured: do that first (Laser power page). With one photon a little light is already a lot.")
    if not mw <= most + 1e-9:
        raise ValueError(f"Laser power {percent:g} % is {mw:.3g} mW at {nm:g} nm, more than the {most:g} mW that are allowed for one-photon excitation "
                         "(power.max_one_photon_mw).")


def check_light(cfg: dict, percent: float, nm: float, z_um: float | None = None) -> None:
    """All limits of the imaging laser, in mW and in nJ. z_um: with the focus there, not where it is now."""
    check_power(cfg["power"], percent, nm, cfg.get("_power_curves"))
    check_one_photon(cfg, percent, nm)
    check_pulse(cfg, percent, nm, z_um)


def limit_mw(cfg: dict) -> float:
    """The mean power at which the first of the limits at the surface is reached."""
    most, one = float(cfg["power"]["max_power_mw"]), pulse_nj(cfg, 1.0)
    if photons(cfg) == 1:
        most = min(most, float(cfg["power"].get("max_one_photon_mw") or 0.0))
    return most if cfg["power"].get("max_pulse_nj") is None or not one else min(most, float(cfg["power"]["max_pulse_nj"]) / one)
