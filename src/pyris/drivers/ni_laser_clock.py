"""The pulses of the laser as the clock of the scan, on the NI board that moves two galvos and reads the detectors (digitizer.clock: laser).

A laser for three photons gives about one pulse per µs, and the light of a pulse is there for some nanoseconds only. Inputs that run on the clock of the board
would read the detector at another time after each pulse, and mostly when there is nothing. So here every pulse gives one sample:

  first counter    waits digitizer.clock_delay_us after each pulse at digitizer.clock_in and then gives a tick. The analog inputs and the outputs of the
                   mirrors both take their samples at these ticks. It starts last, so the first tick finds both of them ready, and sample n of the
                   inputs belongs to sample n of the mirrors for as long as the scan runs. Its steps are 10 ns, and the sample comes up to 10 ns earlier or later
  second counter   counts the pulses. Before a scan: are there as many as imaging_laser.pulse_mhz says? During the scan: do they go on?

Without pulses the mirrors stand still, with the laser perhaps still on. A thread asks the second counter every few milliseconds; when it stands still, the
shutter closes at once, not after scanner.no_frames_s. The computer has no part in the timing of the samples.

Not tried on hardware. CHECK with the laser blocked, on an oscilloscope:
- the tick (route the first counter's output to a terminal in NI MAX) and the signal of a detector: is the sample at its highest point (digitizer.clock_delay_us)?
- pull the cable of the clock during a scan: how long until the shutter is closed?
- does the output of the laser go on while its own shutter is closed, and does it follow the pulse picker? It has to give one pulse for each pulse of light
"""

import threading
import time

from ..engine.device import Wire
from ..engine.twophoton.scan import CLOCK_REST_US, GALVOS, by_laser

TICK_US = CLOCK_REST_US / 2  # length of a tick; as long again until the counter is ready for the next pulse


def applies(cfg) -> bool:
    return cfg["scan"]["mirrors"] == GALVOS and by_laser(cfg)


def wires(until="the sample", hint="Where the image is brightest") -> tuple:
    """until: what the tick starts."""
    return (
        Wire("digitizer.clock_in", "Pulses of the laser", "terminal", full=True, applies=applies,
             hint="A TTL output of the laser with one pulse for each pulse of light, also while its shutter is closed"),
        Wire("digitizer.clock_counters.*", "Free counter for the pulses of the laser", "counter", applies=applies),
        Wire("digitizer.clock_delay_us", f"From such a pulse to {until} (µs)", "number", start=True, applies=applies, hint=hint),
        Wire("imaging_laser.pulse_mhz", "Pulses of light at the sample (MHz)", "number", applies=applies, hint="Behind the pulse picker. 1 MHz is one per µs"),
        Wire("power.max_pulse_nj", "Highest energy of a pulse at the surface of the sample (nJ)", "number", applies=applies,
             hint="mW divided by MHz. Choose it for the shallowest depth that you image: there most of it reaches the focus"),
    )


def output(cfg) -> str:
    """Where the ticks are, for the clocks of the other tasks."""
    return f"/{cfg['scanner']['device']}/{str(cfg['digitizer']['clock_counters'][0]).capitalize()}InternalOutput"


def missing(cfg) -> list:
    """Settings that nobody has entered."""
    d = cfg["digitizer"]
    return [*(["digitizer.clock_in"] if not d["clock_in"] else []), *(["digitizer.clock_counters, two of them"] if len(d["clock_counters"]) < 2 or not all(d["clock_counters"]) else [])]


class LaserClock:
    COUNT_S = 0.2  # before a scan
    OFF = 0.01  # share by which the pulses may differ from what was entered
    LOOK_S, STILL_S = 0.005, 0.03  # so often it looks, and after so long without a pulse the clock has stopped
    RATE_S = 2.0  # over so long the rate is measured during the scan

    def __init__(self, cfg, lost):
        """lost(): called in a thread when the clock has stopped. It has to keep the light from the sample."""
        self.device, self.d, self.wanted = cfg["scanner"]["device"], cfg["digitizer"], 1e6 * float(cfg["imaging_laser"]["pulse_mhz"])
        self.lost, self.mhz, self.problem = lost, None, ""
        self.ticks = self.count = self._thread = None
        self._ending = threading.Event()

    def arm(self):
        """Counts the pulses, and has the first counter ready. Nothing moves yet."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, TaskMode
        source = str(self.d["clock_in"])
        t = self.count = nidaqmx.Task()
        t.ci_channels.add_ci_count_edges_chan(f"{self.device}/{self.d['clock_counters'][1]}").ci_count_edges_term = source
        t.start()
        rate = self._rate(self.COUNT_S)
        if abs(rate / self.wanted - 1) > self.OFF:
            raise RuntimeError(f"{source} gives {rate / 1e6:.4g} MHz instead of {self.wanted / 1e6:.4g} MHz, one pulse for each pulse of the laser "
                               "(digitizer.clock_in, imaging_laser.pulse_mhz)." if rate else
                               f"No pulses of the laser come at {source} (digitizer.clock_in). Is the laser on, and does its output go on while its shutter is closed?")
        self.mhz = rate / 1e6
        t = self.ticks = nidaqmx.Task()
        c = t.co_channels.add_co_pulse_chan_time(f"{self.device}/{self.d['clock_counters'][0]}", initial_delay=float(self.d["clock_delay_us"]) * 1e-6,
                                                 low_time=TICK_US * 1e-6, high_time=TICK_US * 1e-6)
        c.co_enable_initial_delay_on_retrigger = True
        t.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=1)
        t.triggers.start_trigger.cfg_dig_edge_start_trig(source)
        t.triggers.start_trigger.retriggerable = True
        t.control(TaskMode.TASK_COMMIT)  # its output is at rest before others listen to it

    def _read(self):
        """(pulses so far, when). The counter begins anew after 2^32 of them, at 1 MHz after 72 minutes."""
        return int(self.count.read()), time.perf_counter()

    def _rate(self, seconds):
        first, begin = self._read()
        time.sleep(seconds)
        last, end = self._read()
        return (last - first) % 2 ** 32 / (end - begin)

    def start(self):
        """Everything moves from now on."""
        self.ticks.start()
        self._thread = threading.Thread(target=self._watch, name="clock of the laser", daemon=True)
        self._thread.start()

    def _watch(self):
        try:
            last, since = self._read()
            first, begin = last, since
            while not self._ending.wait(self.LOOK_S):
                before = time.perf_counter()
                n, now = self._read()
                if n != last:
                    last, since = n, now
                elif now - since > self.STILL_S:
                    raise RuntimeError("no more pulses of the laser come, so the mirrors stand still")
                self.ticks.is_task_done()  # raises what went wrong on the board
                if now - begin > self.RATE_S and now - before < 0.001 * self.RATE_S:  # not one that this thread had to wait for
                    rate, first, begin = (n - first) % 2 ** 32 / (now - begin), n, now
                    if abs(rate / self.wanted - 1) > 2 * self.OFF:
                        raise RuntimeError(f"the laser gives {rate / 1e6:.4g} MHz now instead of {self.wanted / 1e6:.4g} MHz")
        except Exception as error:
            if not self._ending.is_set():
                self.problem = f"The clock of the laser failed, the shutter was closed: {error}."
                try:
                    self.lost()
                except Exception as more:
                    self.problem = f"The clock of the laser failed ({error}), and the shutter could not be closed: {more}."

    def quiet(self):
        """Nobody watches it any more: the shutter closes now in any case. The ticks go on."""
        self._ending.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)

    def stop(self):
        """Once nothing listens to the ticks any more."""
        self.quiet()
        tasks, self.ticks, self.count = (self.ticks, self.count), None, None
        for t in tasks:
            if t is not None:
                try:
                    t.close()
                except Exception:  # one that failed: its counter is free all the same
                    pass
