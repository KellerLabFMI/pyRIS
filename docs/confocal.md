# Spinning disk and confocal

Three ways to make optical sections, each in a window that you know already:

| Way | Light and detector | Window |
|---|---|---|
| Spinning disk with one photon | laser diodes, a disk, a camera | [Widefield](widefield.md) |
| Spinning disk with two photons | pulsed laser with high power, a disk with microlenses, a camera | [Widefield](widefield.md) |
| Scan head with a pinhole | laser, scan mirrors, a pinhole in front of a PMT (descanned) | [Two-photon](two-photon.md) |

This page also has two parts that any camera setup can use: [volumes with a tunable lens or a piezo](#volumes-with-a-tunable-lens-or-a-piezo), and an [image splitter](#image-splitter).

> **Not tried with a real unit yet.** The drivers were written from the makers' data and from the commands that Micro-Manager uses. What to check first is in each driver file.

Choose the devices when you [make a setup](new-setup.md). It is complete without a disk, a pulsed laser, a power control or a pinhole.

## Disk units

| Unit | What pyRIS does |
|---|---|
| Yokogawa CSU-X1, CSU-W1 | speed, motor, shutter, disk in and out of the light path, filters, dichroic, camera port, on a COM port. The shutter opens at most 3 times a second, because more may break it: pyRIS waits |
| CrestOptics X-Light V3, X-Light V2, CARV II | motor, disk in and out, filters, dichroic, camera slider; CARV II also the shutter. The speed is fixed |
| Andor Diskovery | motor, choice of the disk, iris, filters. The speed is fixed |
| Yokogawa CSU-22 | speed, shutter, neutral filter, on a COM port. No command stops its motor; the filter cubes are changed by hand |
| Yokogawa CSU-MP (two photons), CSU-10, any other or an own build | set by hand: you enter the speed and press **Disk stands** once it turns |

The X-Light units are made for light of 400 to 750 nm, so they are not for two photons.

<details>
<summary>Not supported</summary>

Andor Dragonfly and VisiTech iSIM, because their commands are not public. Beamlet arrays that galvos move over the camera. Aurox Clarity, whose images need the maker's processing.

</details>

### The panel Spinning disk

> **Light on one place of a standing disk can damage it.** A run is refused while the disk stands, is not at its speed yet, or its shutter is closed. While light is on, it cannot be stopped from pyRIS. If it stops by itself, pyRIS ends the run and switches the light off.

**Scans per exposure** says how often the pinholes cover the image while one is taken. With 1.6 scans, some places get light twice and others once, which gives stripes. pyRIS warns when they are more than 1 % of the brightness, and offers a speed or an exposure that fits. For this enter the number of images in one turn, from the maker.

- Speed, filters and wavelength cannot be changed during a recording. The laser power can, and is then saved with its time.
- If the disk turns at a wrong speed during a recording, the recording goes on, and pyRIS says it at once and in the result.
- At the end of the program the shutter closes first, then the disk stops.

## A laser as the light

Add **Laser as the light of a camera** to the light sources. It is a channel like an LED. With a TTL line (a Pockels cell, an AOM or a fast shutter) the board switches it with the frames. Without a line it is on for the whole run.

The laser itself is a device of its own: a tuneable laser as on two-photon setups, or **Laser of one wavelength** (fibre lasers near 920, 1030, 1040 or 1064 nm). Its shutter is open only during a live view or a recording, and closes also if pyRIS crashes.

**Power:** 150 mW at the sample for all foci together is the highest, until you change it. It works once the power at the sample was measured (`power.mw_at_full` in the rig file). In [Ataka 2024](https://doi.org/10.1364/BOE.514826), 160 mW through a two-photon disk did no visible harm and 190 mW did. Find out what your preparation bears.

The *Optics* page does not calculate excitation and crosstalk of a laser above 700 nm, because its spectra are for one photon.

## Volumes with a tunable lens or a piezo

For every camera setup, with or without a disk. Any controller that follows a voltage fits, for example Optotune ICC-1C or Lens Driver 4i, or a piezo controller with an analog input.

1. **Wire** it to a free analog output of the board that gives the camera triggers. Wire the exposure output of the camera to the board, too: without it, a trigger that the camera misses shifts all planes after it.
2. **Enter** in *Settings, Focus steps*: the output, how far the focus moves for 1 V (measured at the sample), the voltage at 0 µm, and the time to settle. It has to be enough for the return from the last plane to the first.
3. **Set the lowest and the highest voltage.** Take what the controller bears, and less if the objective could touch the preparation. A plane outside is refused.
4. In the panel **Focus**, set the number of planes, the first and the last one.

One frame of every channel is taken in each plane. The focus moves after the last row of the last camera has ended, so no row sees it move. After a run, on *Stop* and after an error the output goes back to 0 µm.

> **A piezo moves when pyRIS starts,** if its voltage at 0 µm is not 0 V: a board has 0 V before that.

- Each channel is one file, plane after plane, with whole volumes. The `.wii` has `Focus_planes`, `Focus_um` and `Focus_V`. The Data viewer opens one plane at a time (*Layer*).
- Not possible with a camera that runs at its own rate, or a board without a clock for its outputs.
- A tunable lens changes the magnification with the depth, unless the optics are telecentric there. pyRIS does not correct it.

## Image splitter

Cairn OptoSplit, Hamamatsu W-VIEW GEMINI, Photometrics DualView and others put two colours beside each other on one sensor.

1. Align the two images at the splitter. pyRIS does not shift them.
2. Choose the layout in *Settings, Image splitter*, and enter where the second image begins if that is not the middle.

The file stays one, with the whole frame as the camera gave it. The Data viewer shows it as two channels, cut to the part that both have. A region without such a part is refused.

<details>
<summary>A setup that was not made with New setup</summary>

Enter `focus.analog_line` or `splitter.layout` in its `rig.yaml` once. *Settings* then has *Focus steps* and *Image splitter*.

</details>

## Pinhole of a scan head

A pinhole works only for light that came back over the scan mirrors. Two-photon imaging does not need one: leave it wide open.

- **Thorlabs MPH16:** a wheel with 16 pinholes. pyRIS uses the library that comes with its program. Enter its folder, and the sizes in the order of the wheel.
- **Pinhole changed by hand:** you say which one is in.

With the emission wavelength, the magnification M between sample and pinhole, and the NA, the panel shows the size in Airy units: pinhole / (1.22 λ M / NA).

## What is saved

- **Camera setups,** in the `.wii`: planes and voltages of the focus, layout of the image splitter, disk unit, speed, scans per exposure, filters, wavelength, laser power in % and in mW. In `_acq.json`, if it is switched on, also each change during the recording.
- **Two-photon setups,** in the `.ini`: `pinhole_um` and `pinhole_airy_units`.
