"""LEDs switched by the four counters of an NI X Series board (63xx, nidaqmx), with the exposure output of a camera that runs at its own rate.

  exposure --> counter 1: two short pulses for each exposure
               counter 2: its output changes at every second pulse, so it is high from exposure 0 to 1, low from 1 to 2, ...
               counter 3: its rising edge starts the pulse of the first LED     counter 4: its falling edge that of the second one

A counter cannot change its output at every single edge, two is the least (DAQmx, CO.Pulse.LowTicks): that is what the first counter is for. The LEDs could
also be played as samples, as NiBoard._hw_follow does, but a board has one clock for its digital outputs, and on a Listener the stimulation needs it
(pulse_out/ni.py). The analog outputs and inputs are free as well: the recorder and the VR controller use them.

The LEDs are on outputs of the counters (PFI). With NI's usual places PFI14 is counter 3 and PFI15 counter 4; PFI12 and PFI13 give the pulses of the
first two counters: nothing may be plugged in there. The exposure output goes to a PFI input, and for Watch, together with a copy of both
LED lines, to three lines of port0. These are sampled by the digital input part of the board, which needs neither a counter nor the clock of the outputs.

Not yet run on a board. CHECK there with an oscilloscope: exposure 0 lights the first LED and exposure 1 the second, after Start again too; the delay of the light
(START_S); dark after Stop, after the program was closed, and after it was ended by force.
"""

from __future__ import annotations

import re

import numpy as np

from ...engine.device import Wire
from ...engine.ledswitch import LedSwitch


class NiLedSwitch(LedSwitch):
    driver, title = "ni", "NI board"
    wiring = (
        Wire("led_switch.device", "Name in NI MAX", "board"),
        Wire("led_switch.exposure_in", "Exposure output of the Main's camera", "terminal", hint="A PFI input of this board"),
        Wire("led_switch.leds.*", "TTL input of the light", "terminal", hint="An output of a counter: PFI14 or PFI15", gives=True),
        Wire("led_switch.watch.exposure", "Exposure output of the Main's camera, once more", "di", hint="A line of port0, to check every exposure"),
        Wire("led_switch.watch.leds.*", "Copy of the TTL signal of the light", "di", hint="A line of port0, to check every exposure"),
    )
    note = "All four counters of the board are used. PFI12 and PFI13 give pulses: nothing may be plugged in there."
    PULSE_S = 1e-6  # of the first counter: long enough for every input, short against any exposure
    START_S = 3 * PULSE_S  # from the exposure to the second pulse, which starts the delay of an LED
    BUFFER_S = 20.0

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.s = cfg["led_switch"]
        self.dev = str(self.s["device"]).strip()
        self.nidaqmx, self._tasks, self._in = None, [], None

    def open(self) -> str:
        import nidaqmx
        import nidaqmx.system
        lines = [self.s["exposure_in"], *self.lines.values()]
        watched = [self.s["watch"]["exposure"], *(self.s["watch"]["leds"].get(name) for name in self.lines)]
        if not self.dev or not all(re.fullmatch(r"PFI\d+", str(x)) for x in lines) or not all(re.fullmatch(r"port0/line\d+", str(x)) for x in watched):
            raise RuntimeError("its lines are not all entered: exposure_in and leds are PFI terminals, watch has lines of port0 (led_switch in the rig file).")
        if len(set(lines)) < len(lines) or len(set(watched)) < len(watched):
            raise RuntimeError("two signals have the same line (led_switch in the rig file).")
        board = nidaqmx.system.Device(self.dev)
        self.check_identity(board.product_type)
        counters = [c for c in board.co_physical_chans.channel_names if re.search(r"/ctr[0-3]$", c)]
        if len(counters) < 4:
            raise RuntimeError(f"NI {board.product_type} ({self.dev}) has {len(counters)} counters, and four are needed. X Series boards have them.")
        self.nidaqmx = nidaqmx
        self.off()
        self.label = f"NI {board.product_type} ({self.dev})"
        return self.label

    # -------------------------------------------------------------- outputs
    def _task(self, name):
        self._tasks.append(self.nidaqmx.Task(name))
        return self._tasks[-1]

    def _by_software(self, on=()) -> None:
        """Counters that are not in use leave their terminals alone, so these get a level of their own."""
        from nidaqmx.constants import LineGrouping
        values = [name in on for name in self.lines]
        with self.nidaqmx.Task() as do:
            for terminal in self.lines.values():
                k = int(terminal[3:])
                do.do_channels.add_do_chan(f"{self.dev}/port{1 + k // 8}/line{k % 8}", line_grouping=LineGrouping.CHAN_PER_LINE)
            do.write(values if len(values) > 1 else values[0], auto_start=True)

    def _pulse(self, counter: int, name: str, light, source: str, edge, after_s: float):
        """One pulse for an LED at every such edge."""
        from nidaqmx.constants import Level
        task = self._task(f"pyris_led{counter}")
        channel = task.co_channels.add_co_pulse_chan_time(f"{self.dev}/ctr{counter}", idle_state=Level.LOW, initial_delay=max(light.delay_s - after_s, self.PULSE_S),
                                                          low_time=self.PULSE_S, high_time=light.width_s)
        channel.co_pulse_term = f"/{self.dev}/{self.lines[name]}"
        channel.co_enable_initial_delay_on_retrigger = True
        task.triggers.start_trigger.cfg_dig_edge_start_trig(source, edge)
        task.triggers.start_trigger.retriggerable = True
        return task

    def _start(self, light) -> None:
        from nidaqmx.constants import AcquisitionType, Edge, Level
        exposure = f"/{self.dev}/{self.s['exposure_in']}"
        try:
            self._start_watching(light)
            if light.stays_on:
                self._by_software(light.leds)
                return
            if len(light.leds) == 1:
                self._pulse(2, light.leds[0], light, exposure, Edge.RISING, 0.0).start()
                return
            twice = self._task("pyris_twice")
            channel = twice.co_channels.add_co_pulse_chan_time(f"{self.dev}/ctr0", idle_state=Level.LOW, initial_delay=self.PULSE_S, low_time=self.PULSE_S,
                                                               high_time=self.PULSE_S)
            channel.co_enable_initial_delay_on_retrigger = True
            twice.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=2)
            twice.triggers.start_trigger.cfg_dig_edge_start_trig(exposure, Edge.RISING)
            twice.triggers.start_trigger.retriggerable = True
            turn = self._task("pyris_turn")
            turn.co_channels.add_co_pulse_chan_ticks(f"{self.dev}/ctr1", source_terminal=f"/{self.dev}/Ctr0InternalOutput", idle_state=Level.LOW, initial_delay=2,
                                                     low_ticks=2, high_ticks=2)
            turn.timing.cfg_implicit_timing(sample_mode=AcquisitionType.CONTINUOUS)
            for counter, name, edge in zip((2, 3), light.leds, (Edge.RISING, Edge.FALLING)):
                self._pulse(counter, name, light, f"/{self.dev}/Ctr1InternalOutput", edge, self.START_S).start()
            turn.start()
            twice.start()  # last: the first exposure finds the others waiting
        except Exception:
            self.off()
            raise

    # -------------------------------------------------------------- check
    def _start_watching(self, light) -> None:
        from nidaqmx.constants import AcquisitionType, LineGrouping
        w = self.s["watch"]
        self._in = self._task("pyris_led_watch")
        for line in (w["exposure"], *(w["leds"][name] for name in light.leds)):
            self._in.di_channels.add_di_chan(f"{self.dev}/{line}", line_grouping=LineGrouping.CHAN_PER_LINE)
        self._in.timing.cfg_samp_clk_timing(self.RATE, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=round(self.BUFFER_S * self.RATE))
        self._in.start()

    def _samples(self):
        n = self._in.in_stream.avail_samp_per_chan
        return np.asarray(self._in.read(number_of_samples_per_channel=n), dtype=bool) if n else None

    def off(self) -> None:
        tasks, self._tasks, self._in = self._tasks, [], None
        for task in reversed(tasks):  # the first counter first: no exposure starts anything any more
            try:
                task.close()
            except Exception:
                pass  # what counts is the level that is set now
        if self.nidaqmx is not None:
            self._by_software()
