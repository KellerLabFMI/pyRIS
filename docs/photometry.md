# Fibre photometry with a detector

One fibre, two or more lights that take turns, and one detector that sees the emission of all of them. pyRIS switches the lights, and shows one trace for each. For many fibres seen by a camera, see [Fiber photometry](fiber.md).

> Not run with a real board yet. Try it: `uv run pyris --rig "rig1-wf-optostim photometry" --simulate`

## Record

1. Enter how long each light is on, and how long it is dark after each. The window says how many values per second that gives.
2. Press **Lights on** before the recording. The lights stay on between recordings, until **Lights off** or **Stop listening**.
3. Record on the Main. This program is a [Listener](words.md) like the [auxiliary recorder](auxiliary-recorder.md): it saves from 1 s before the start signal until 1 s after it.

If the window crashes, a recording goes on until the start signal ends, with its lights, and its files are completed. Then the lights go off. [More](troubleshooting.md#a-recording-goes-on)

The upper graphs show each light in volts, without the dark value, and ΔF/F corrected with the control light (baseline 1).

In the [NWB file](nwb.md#photons-fibre-photometry-and-human-eeg) each light has its trace, linked to its wavelength, power and detector.

> **ΔF/F is only shown, not saved.** The control is fitted to the trace over the time shown with a straight line. For a paper, do the correction in your analysis.

## Wires

- **Copy each light signal to an input.** By these copies pyRIS knows which light was on. If one shows no pulses for 2 s, the lights go off with a message. Detector and copies are always saved.
- **Laser power** is set by hand, or by pyRIS if the light names a laser from `devices/`. A power above the limit is refused.
- **A laser behind a shutter,** such as the Cobolt 561, is slower than one that is switched directly. Measure how long after its output the light is full, and gone, and enter both times (*Settings, Lights*). They are left out of each value. **Look up how often the shutter may move:** most are not made for the 33 rounds per second of the start values.

## Files

| File | Content |
|---|---|
| `.lvd`, `.ach` | all signals and their settings, with the detector and a copy of each light |
| `S1-T<stack ID>_photometry.csv` | one line for each pulse: light, time from the first sample, volts without the dark value, dark value |

Keep them together: only the `.lvd` and `.ach` say when the start signal came.

The [Data viewer](data-viewer.md) shows each light and its ΔF/F, with the control fitted over the whole recording, in line with the images of the same stack ID.

## For another setup

Copy `keller-lab-setups/rigs/rig1-wf-optostim/photometry/rig.yaml`. Each light is one entry in `lights`: name, wavelength, output, channel of its copy, and whether it is the control. There can be one light or as many as the board has outputs, with or without a control. All settings are explained in `src/pyris/engine/photometry/settings.py`.

<details>
<summary>Separate the lights of any recording in Python, also one of the LabVIEW programs</summary>

```python
from pyris.engine.photometry.demultiplex import from_file
pulses = from_file("S1-T350001.lvd", detector=2, copies=[3, 4], threshold=2.5, settle=2)  # numbers of the channels, from 0
volts_561 = pulses.volts[pulses.light == 1]
```

</details>
