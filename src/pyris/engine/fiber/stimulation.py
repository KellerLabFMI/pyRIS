"""From the trials of a protocol to what the board plays: one laser pulse in the dark gap of each stimulation frame.

A frame period holds exposure, readout, laser pulse and a small margin. The board plays camera triggers, pulses and mirrors on
one clock; the light of the laser never falls into an exposure.
"""

from __future__ import annotations

import numpy as np

from ..galvo_steps import Steps, divide
from ..laser import shortest_pulse_us, shutter_ms
from ..opto import PulseTable


def closing_ms(cfg) -> float:
    """How long light still comes out after the laser line has gone low: a shutter closes slowly. 0: no shutter, or not measured (see problems)."""
    try:
        return shutter_ms(cfg["laser"])[1]
    except ValueError:
        return 0.0


def gap(sched, cfg) -> tuple[int, int, int]:
    """(start of the pulse after the trigger, its length, what is left of the frame period after pulse, shutter and margin), in ticks."""
    rate = sched.sample_rate_hz
    margin, pulse, closing = (int(round(float(ms) * 1e-3 * rate))
                              for ms in (cfg["fiber"]["margin_ms"], cfg["fiber"]["pulse_ms"], closing_ms(cfg)))
    dark = sched.exposing_ticks
    return dark + margin // 2, pulse, sched.cycle_ticks - dark - pulse - closing - margin


def budget(sched, cfg) -> str:
    """How the frame period is used, in words."""
    r = sched.sample_rate_hz / 1000
    _, pulse, spare = gap(sched, cfg)
    closing = f"shutter closing {closing_ms(cfg):g} ms + " if closing_ms(cfg) else ""
    readout = (sched.exposing_ticks - sched.exposure_ticks) / r  # 0 with a global shutter: all rows end together
    used = (f"Exposure {sched.exposure_ticks / r:g} ms + {f'readout {readout:.1f} ms + ' if readout else ''}laser pulse {pulse / r:g} ms + "
            f"{closing}margin {float(cfg['fiber']['margin_ms']):g} ms")
    longest = (sched.exposure_ticks + spare) / r
    if spare < 0:
        return f"{used} is {-spare / r:.1f} ms longer than a frame of {sched.cycle_ticks / r:g} ms. Longest exposure that fits: {longest:.1f} ms."
    return f"{used} = {(sched.cycle_ticks - spare) / r:.1f} of {sched.cycle_ticks / r:g} ms. Longest exposure that fits: {longest:.1f} ms."


def problems(sched, cfg) -> list[str]:
    _, pulse, spare = gap(sched, cfg)
    out = []
    try:
        shortest = shortest_pulse_us(cfg["laser"])
        if pulse < max(1, shortest * 1e-6 * sched.sample_rate_hz):
            opening = " Its shutter has to open fully first." if shortest <= 1000 * shutter_ms(cfg["laser"])[0] else ""
            out.append(f"The laser pulse is shorter than the laser allows ({shortest / 1000:g} ms).{opening}")
    except ValueError as e:  # its light could fall into the frames
        out.append(str(e))
    if spare < 0:
        out.append(budget(sched, cfg))
    return out


def pulse_table(schedule, fiber_volts: dict, fiber_px: dict, sched, cfg) -> PulseTable:
    """schedule: of protocol.make_schedule. fiber_volts, fiber_px: {fiber number: (x, y)}. Ticks count from the first trigger.
    The mirrors go to the fiber at the start of the pre time and are parked after the last pulse."""
    start, pulse, spare = gap(sched, cfg)
    if spare < 0:
        raise ValueError(budget(sched, cfg))
    limit, cycle, park = float(cfg["galvo"]["limit_v"]), sched.cycle_ticks, tuple(float(v) for v in cfg["galvo"]["park_v"])
    on, move_t, move_v, power_t, power, log = [], [], [], [], [], []
    for trial in schedule.trials:
        c = trial.condition
        volts = tuple(float(v) for v in fiber_volts[c.fiber])
        if not all(abs(v) <= limit for v in volts):  # nor what is not a number
            raise ValueError(f"Fiber {c.fiber} needs {volts[0]:.2f}, {volts[1]:.2f} V, outside the galvo limits (±{limit:g} V).")
        move_t.append(trial.start_frame * cycle)
        move_v.append(volts)
        power_t.append(trial.start_frame * cycle)
        power.append(float(c.power_mw))
        for p in range(trial.stim_frames):
            t = (trial.stim_frame + p) * cycle + start
            on.append(t)
            log.append((t, t + pulse, f"trial {trial.number}", trial.block - 1, p, str(c.name).replace(",", " "), *fiber_px[c.fiber],
                        *volts, c.power_mw))
        for times, values, value in ((move_t, move_v, park), (power_t, power, 0.0)):
            times.append(on[-1] + pulse + 1)
            values.append(value)
    on = np.array(on, dtype=np.int64)
    table = PulseTable(on, on + pulse, np.array(move_t, dtype=np.int64), np.array(move_v, dtype=float).reshape(-1, 2),
                       np.array(power_t, dtype=np.int64), np.array(power, dtype=float), log,
                       sorted({float(t.condition.power_mw) for t in schedule.trials}))
    rate = sched.sample_rate_hz
    return divide(table, park, Steps.of(cfg["galvo"], cfg["laser"], rate), rate)
