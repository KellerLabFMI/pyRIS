# Spinning disk and confocal imaging

For new setups. None of the setups in `rigs/` has any of this. **Nothing here was tried with a real unit yet**: the drivers were tested with imitated units
only, written from the makers' data and from the commands that Micro-Manager uses. What to check first is said in each driver file.

There are three ways, and each uses a window that is there already:

| Way | Light and detector | Window |
|---|---|---|
| Spinning disk with two photons | pulsed laser with high power, a disk with microlenses, a camera | Widefield |
| Spinning disk with one photon | laser diodes, a disk, a camera | Widefield |
| Scan head with a pinhole | laser, scan mirrors, a pinhole in front of a PMT (descanned) | Two-photon |

In the start window, press **New setup** and choose the devices. A setup is complete without a disk, a pulsed laser, a power control or a pinhole.

## Disk units

| Unit | What pyRIS does |
|---|---|
| Yokogawa CSU-X1, CSU-W1 | speed, motor, shutter, disk in and out of the light path, filters, dichroic, camera port, on a COM port |
| CrestOptics X-Light V3, X-Light V2, CARV II | motor, disk in and out, filters, dichroic, camera slider; CARV II also the shutter. The speed is fixed |
| Andor Diskovery | motor, choice of the disk, iris, filters. The speed is fixed |
| Yokogawa CSU-MP (two photons), CSU-10, CSU-22, any other or an own build | set by hand: you enter the speed and press **Disk stands** once it turns |

The X-Light units are made for light of 400 to 750 nm, so they are not for two photons.

Not built, because only the makers' closed libraries control them: Andor Dragonfly, VisiTech iSIM. Not built either: beamlet arrays that galvos
move over the camera, a tunable lens for volumes, and an image splitter as two channels of one camera.

## Panel "Spinning disk"

- A run is refused while the disk stands, is not at its speed yet, or its shutter is closed. Light on one place of a standing disk can damage it.
- While light is on, the disk cannot be stopped from pyRIS. If it stops by itself, pyRIS ends the run and switches the light off.
- **Scans per exposure**: how often the pinholes cover the image while one is taken. With 1.6 scans, some places get light twice and others once, which
  gives stripes. pyRIS warns when the stripes are more than 1 % of the brightness, and offers a speed that fits; if the speed is fixed, an exposure that
  fits. It needs the number of images in one turn, from the maker.
- Speed, filters and wavelength cannot be changed during a recording. The laser power can, and is then saved with its time.
- If the disk turns at a wrong speed during a recording, the recording goes on, and pyRIS says it at once and in the result.

At the end of the program the shutter closes first, then the disk stops.

## A laser as the light

Add **Laser as the light of a camera** to the light sources. It is a channel like an LED. If it has a TTL line, the board switches it with the frames: a
Pockels cell, an AOM or a fast shutter. Without a line it is on for the whole run.

The laser itself is a device of its own:

- a tuneable laser that the two-photon setups use, or
- **Laser of one wavelength** (fibre lasers near 920, 1030, 1040 or 1064 nm). pyRIS opens a shutter in its beam if you enter a line for it.

Its shutter is open only during a live view or a recording. It closes after Stop, after an error and at the end of the program, also if pyRIS crashes.

The power control is that of the two-photon setups. The highest power at the sample is 150 mW for all foci together, until you change it; it works once
the power at the sample was measured (`power.mw_at_full` in the rig file). In [Ataka 2024](https://doi.org/10.1364/BOE.514826), 160 mW through a two-photon
disk did no visible harm and 190 mW did. Find out what your preparation bears.

The Optics page does not calculate excitation and crosstalk of a laser above 700 nm, because its spectra are for one photon.

## Pinhole of a scan head

A pinhole works only for light that came back over the scan mirrors. Two-photon imaging does not need one: leave it wide open.

- **Thorlabs MPH16**: a wheel with 16 pinholes. pyRIS uses the library that comes with its program. Enter its folder, and the sizes in the order of the wheel.
- **Pinhole changed by hand**: you say which one is in.

With the emission wavelength, the magnification between sample and pinhole, and the NA, the panel shows the size in Airy units: pinhole / (1.22 λ M / NA).

## What is saved

In the `.wii` file of a camera setup: disk unit, speed, scans per exposure, filters, wavelength, laser power in % and in mW. In `_acq.json`, if it is switched
on, also each change during the recording. In the `.ini` file of a two-photon setup: `pinhole_um` and `pinhole_airy_units`.
