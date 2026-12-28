# Fibre photometry with a detector

For a fibre with two or more lasers that light it in turn, and one detector that sees the emission of all of them. rig1-wf-optostim has 405 nm as control and
561 nm. It has not run with a real board yet. Fibre photometry with a camera that looks at many fibres (rig8-fiber) is another engine.

    uv run pyris --rig "rig1-wf-optostim photometry" --simulate

It records like the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder): it is a listener, reads all the time, and saves from 1 s before the start trigger until 1 s after
it. In addition it switches the lights and shows one trace for each.

1. Enter how long each light is on and how long it is dark after each. The window says how many values per second that gives.
2. Press **Lights on** before the recording. The lights stay on between recordings, until **Lights off** or **Stop listening**.
3. The upper graphs show each light in volts, without the dark value, and ΔF/F corrected with the control light (baseline 1).

- **Files:** `.lvd` and `.ach` as always, with the detector and a copy of each light signal. Beside them `S1-T<stack ID>_photometry.csv` with one line for each pulse:
  light, time from the first sample, volts without the dark value, dark value.
- **ΔF/F is only shown, not saved.** The control is fitted to the trace over the time shown with a straight line, and the trace is divided by the fit. For a paper, do the
  correction in the analysis.
- **Afterwards** the page [Data viewer](ephys.md#in-line-with-the-images) of an imaging program shows each light, and its ΔF/F with the control fitted over the whole
  recording, in line with the images of the same stack ID. A recording without images is in its list too. The files alone do not say when the start trigger
  came: keep the `.csv` beside its `.lvd` and `.ach`.
- **In the [NWB file](files.md#photons-fibre-photometry-and-the-eeg-of-people)** each light has its trace, linked to its wavelength, power and detector.
- **The copies are needed:** by them the program knows which light was on. If one shows no pulses for 2 s, the lights go off with a message.
  The detector and the copies are always saved. If other channels are chosen on the page Channels, the lights go off and have to be switched on again.
- **Laser power** is set by hand, or by pyRIS if the light names a laser from `devices/`. A power above the limit is refused.

- **A laser behind a shutter,** such as the Cobolt 561, is slower than one that is switched directly. Measure how long after its output the light is full, and gone, and
  enter both times (Settings, Lights). They are left out of each value, and a timing that is too short for the shutter is refused. Look up how often per second the
  shutter may move all the time: most are not made for the 33 rounds per second of the start values.

## For another setup

Copy `keller-lab-setups/rigs/rig1-wf-optostim/photometry/rig.yaml`. Each light is one entry in `lights`: name, wavelength, output, channel of its copy, and whether it is the control.
There can be one light or as many as the board has outputs, with or without a control. All settings with their explanation: `src/pyris/engine/photometry/settings.py`.

To separate the lights of any recording that has the copies, also one of the LabVIEW programs:

```python
from pyris.engine.photometry.demultiplex import from_file
pulses = from_file("S1-T350001.lvd", detector=2, copies=[3, 4], threshold=2.5, settle=2)  # numbers of the channels, from 0
volts_561 = pulses.volts[pulses.light == 1]
```
