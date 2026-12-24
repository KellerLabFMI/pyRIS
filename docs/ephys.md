# ePhys

Electrophysiology in pyRIS. So far it has the patch clamp part; recording and stimulation with electrodes (XDAQ) and the EEG follow (issue #116). It
has only run with a simulated cell, never with a real board.

    uv run pyris --rig rig4-ephys --simulate

**On this page:** [Patch clamp](#patch-clamp) · [Recording](#recording) · [Events](#events) · [Spike sorting](#spike-sorting) ·
[Closed loop](#closed-loop) · [Files](#files) · [What comes from Open Ephys](#what-comes-from-open-ephys)

## Patch clamp

It needs an NI board and an amplifier with analog outputs and an input for an external command; no particular make. The program does not talk to the
amplifier, so its mode and its gains are entered as they are set there.

- **It listens all the time.** As soon as the board is there, the signals run through the window. Nothing is saved until a recording starts.
- **Holding** is given while the program listens. It is 0 when the program starts and after Stop.
- **Seal test:** a small pulse again and again. The resistance comes from its end, the series resistance from the peak at its start (voltage
  clamp only).
- **Protocol:** steps, ramps or trains of pulses, one sweep after the other, at once or some time after the next start trigger. The page
  *Sweeps* lays them over each other.
- **Limits:** a command beyond the limit (Settings, *Amplifier*) is refused, never cut off.
- **Not known yet:** a sensitivity that is empty is not guessed. A real board is only used once all are entered.

## Recording

Two ways, chosen in Settings, *General*:

| Recordings are started by | Then |
|---|---|
| another program | it records while "pyRIS start trigger in" is high, with some time before and after, and uses the stack ID of the program that gives the signal, as the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder) does |
| the Record button here | it takes a stack ID, writes it for the auxiliary recorder, and gives "pyRIS start trigger out" on `patch.start_line` |

## Events

A detector looks at one channel while the samples come in. There can be any number of them.

| Looks for | Finds |
|---|---|
| Threshold | a crossing upwards, downwards or both, of a fixed value or of a multiple of the noise: action potentials, the start of a perturbation |
| Strength of a frequency band | a band stronger than its mean by some standard deviations, for some time: ripples |
| Phase of an oscillation | any phase, for example the trough of theta, only while the oscillation is strong enough |
| Spikes | of extracellular electrodes, sorted into units |

Detectors that need to know what is usual learn it during the first seconds of listening.

## Spike sorting

The units are found by the program from the first spikes (500, *Learns from*); the user only says how many there may be at most. Each spike after
that gets the unit that it fits, or none. *Learn units again* starts anew, for example after the electrode was moved. The raw data are always
saved whole, so any other sorting is possible later.

## Closed loop

A rule says: when this detector finds something, give these pulses, on an output for light or as a command to the cell.

- **Only while:** a rule can wait for another channel to be above a value, and for a recording.
- **Control trials:** with a probability below 1, some events are left out by chance. They are written down as `sham`.
- **Virtual reality:** with the signals of the [VR controller](auxiliary-and-vr.md#vr-controller) on inputs of the board, a perturbation can
  start the light or a current.
- **Delay:** the pulses run on the clock of the board, but their start waits for the program: the block that is being read (5 ms) and the time to look
  at it. Measured with the simulated cell on a cloud computer: 376 answers, half of them within 2.5 ms, all within 5.4 ms. The time inside
  a real board comes on top and has not been measured. The window shows the delay; the recorded pulses tell the true one.
- It is off whenever the program starts.

## Files

For the stack ID 350012, the raw data in the save folder, the rest in the folder for the details of recordings:

| File | Content |
|---|---|
| `S1-T350012_patch.dat` | all channels as int16, side by side, little-endian. Times `bit_volts`: the unit of the channel |
| `S1-T350012_patch.npy` | the time of each sample in s |
| `S1-T350012_patch.oebin` | sample rate, and name, `bit_volts` and unit of each channel (JSON) |
| `S1-T350012_events.csv` | every event, spike, pulse and protocol: sample in the file, time, what it was. For a `rule`, `value` is the sample of the event that it answers |
| `S1-T350012_ephys.json` | all settings, the start trigger, the protocols with the sample at which each really began |

The first three have the format of Open Ephys and the names that the lab gives them, so `load_EEG.m` and other readers of that format can
be used. Before the stack ID is known, they are called `ephys_<date>_<time>_<number>`.

```python
from pyris.engine.ephys.oefile import read
r = read("S1-T350012_patch")  # data, times, rate, channels
vm = r["data"][:, 0] * r["channels"][0]["bit_volts"]
```

## What comes from Open Ephys

The detectors, the spike sorting and the file format do the work of its plugins Crossing Detector, Ripple Detector, Phase Detector, Spike
Detector, Spike Sorter and Record Node. The code is new. Differences: the phase is computed instead of guessed from peaks, all times are
counted in samples, and units are found by the program instead of drawn by hand.
