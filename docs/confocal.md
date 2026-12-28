# Spinning disk and confocal imaging

For new setups. None of the setups in `rigs/` has any of this. **Nothing here was tried with a real unit yet**: the drivers were tested with imitated units
only, written from the makers' data and from the commands that Micro-Manager uses. What to check first is said in each driver file.

There are three ways, and each uses a window that is there already:

| Way | Light and detector | Window |
|---|---|---|
| Spinning disk with two photons | pulsed laser with high power, a disk with microlenses, a camera | Widefield |
| Spinning disk with one photon | laser diodes, a disk, a camera | Widefield |
| Scan head with one photon, with a pinhole or without one | laser, scan mirrors, PMTs, and if you want a pinhole in front of them (descanned) | Two-photon |

In the start window, press **New setup** and choose the devices. A setup is complete without a disk, a pulsed laser, a power control or a pinhole.

## Disk units

| Unit | What pyRIS does |
|---|---|
| Yokogawa CSU-X1, CSU-W1 | speed, motor, shutter, disk in and out of the light path, filters, dichroic, camera port, on a COM port |
| CrestOptics X-Light V3, X-Light V2, CARV II | motor, disk in and out, filters, dichroic, camera slider; CARV II also the shutter. The speed is fixed |
| Andor Diskovery | motor, choice of the disk, iris, filters. The speed is fixed |
| Yokogawa CSU-22 | speed, shutter, neutral filter, on a COM port. No command stops its motor; the filter cubes are changed by hand |
| Yokogawa CSU-MP (two photons), CSU-10, any other or an own build | set by hand: you enter the speed and press **Disk stands** once it turns |

The X-Light units are made for light of 400 to 750 nm, so they are not for two photons.

Not built, because their commands are not public: Andor Dragonfly, VisiTech iSIM. Not built either: beamlet arrays that galvos move over the camera, and
Aurox Clarity, whose images need the maker's processing.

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

## Volumes with a tunable lens or a piezo

For every camera setup, with or without a disk. Any controller that follows a voltage fits, for example Optotune ICC-1C or Lens Driver 4i, or a piezo
controller with an analog input. Wire it to a free analog output of the board that gives the camera triggers, and enter in Settings, **Focus steps**:

- the output, how far the focus moves for 1 V (measured at the sample), and the voltage at 0 µm
- the lowest and the highest voltage. Take what the controller bears, and less if the objective could touch the preparation. A plane outside is refused
- the time to settle. It has to be enough for the return from the last plane to the first, the largest step

The panel **Focus** has the number of planes, the first and the last one, and the plane on the screen. One frame of every channel is taken in each plane. The
focus moves after the last row of the last camera has ended, so no row sees it move. After a run, on Stop and after an error the output goes back to 0 µm.

- The output goes to the voltage of 0 µm when pyRIS starts. A board has 0 V before that: with another value a piezo then moves.
- Each channel stays one file, plane after plane, with whole volumes. The `.wii` has `Focus_planes`, `Focus_um` and `Focus_V`. The Data viewer opens one plane at
  a time (**Layer**).
- Wire the exposure output of the camera to the board. Without it, a trigger that the camera misses shifts all planes after it; pyRIS warns.
- Not possible with a camera that runs at its own rate, or a board without a clock for its outputs.
- A tunable lens changes the magnification with the depth, unless the optics are telecentric there. pyRIS does not correct it.

## Image splitter

Cairn OptoSplit, Hamamatsu W-VIEW GEMINI, Photometrics DualView and others put two colours beside each other on one sensor. Choose the layout in Settings,
**Image splitter**, and enter where the second image begins if that is not the middle. The setting holds for all cameras of the setup.

The file stays one, with the whole frame as the camera gave it. The Data viewer shows it as two channels, cut to the part that both have. A region that has
no such part is refused. Align the two images at the splitter: pyRIS does not shift them.

The Settings show **Focus steps** and **Image splitter** for setups made with **New setup**. For another setup, enter `focus.analog_line` or `splitter.layout` in
its `rig.yaml` once; the Settings then have the section.

## One photon with a scan head

Choose **Two-photon** as the kind of setup: its window is for every scan head with PMTs. As the laser take **Laser of one wavelength, or run by hand**, enter its
wavelength, and choose that a molecule is excited by **one photon**. For another laser this is in Settings, **Imaging laser**.

| | With a pinhole | Without a pinhole |
|---|---|---|
| Images | optical sections (confocal) | no optical sections: light from all depths that the laser passes is collected |
| Light | less, the smaller the pinhole is | more |
| PMTs | behind the scan mirrors (descanned) | on either side of the scan mirrors |

**Power.** The limit of 75 mW is meant for two photons. For one photon you have to enter a limit of your own (`power.max_one_photon_mw`), and measure the power
at the sample on the page **Laser power**. Until then pyRIS gives no light. The same holds for any light below 650 nm, also if the setup says two photons, and for a
second imaging laser. Stimulation with the imaging beam has the limit of the opto laser (`laser.max_power_mw`): choose it as carefully, because that beam stands still.

**Optics page.** It uses the usual excitation spectra and shows 350 to 800 nm. In the example filters the laser is reflected to the sample; enter your own. The ray
diagram says how wide the focus is, and how deep it is with a pinhole of about 1 Airy unit.

**Files.** `excitation_photons` is saved with the recording, and an NWB file has a `OnePhotonSeries`.

**Power over the cable of the laser.** These lasers need no modulator: pyRIS sets their power directly. Choose the device as **Laser power control**, beside
**Laser of one wavelength, or run by hand** as the imaging laser, and enter the COM port.

| Laser | Not possible |
|---|---|
| Coherent OBIS | less than the lowest power that the laser allows |
| Cobolt 06 with 12 V | those with 5 V: they start with constant light of up to their full power |
| Omicron LuxX, LuxX+, PhoxX | |

- 100 % is the highest power that the laser says it has. At 0 % its emission is off, and the laser has to confirm it.
- The laser gives constant light, and the shutter of the microscope opens and closes the beam. Without a shutter that pyRIS can close, the laser is not connected.
- The power is set and read back before the emission goes on. After 0 % the light of an OBIS takes about 5 s to come back, a rule for laser safety. Until then pyRIS
  says "still dark" beside the power, and starts no recording.
- If the laser measures clearly more light than was set, goes off by itself, or its interlock opens, pyRIS switches it off and says why. If pyRIS crashes, a small
  process of its own switches it off.
- Until its checks are done (page **Devices**, **Try untested devices**), at most 10 % is possible.
- Switch the auto-start of the laser off in its maker's program: else it shines as soon as it has power, without pyRIS.
- The beam is not dark while the mirrors turn round. For that, and for a Vortran Stradus, use a modulator: a Pockels cell, an AOM, or the input of the laser for a
  voltage (devices **Pockels cell** and **AOM**).

**Piezo.** It is a module of the setup: in **New setup** or **Change setup**, choose your piezo from the list (Physik Instrumente, Thorlabs, nPoint, Mad City Labs, piezosystem jena, Queensgate, Prior, ASI), **Piezo for the focus** for any other whose controller follows a voltage, or **None** to take it out.

| | With a piezo | Without a piezo |
|---|---|---|
| Moves the focus | the piezo for layers in turn, the stage for a z series | the motorized z of the stage alone |
| **Find focus** ([two-photon](two-photon.md)) | looks through the depths with the piezo | looks through them with the motorized fine z |
| Imaging page | panel **Piezo**: layers, amplitude, offset | no such fields, only the frame rate |

pyRIS needs the output of the board, and asks for how far the focus moves for 1 V, and whether more volts go deeper or higher. It suggests none of them, because the
objective could touch the sample if one were wrong. Check the lowest and highest voltage too: nothing outside is ever sent. If you take the piezo out, all of this is
emptied, and nothing is sent to its output any more. A setup from before there was this module keeps its piezo. The same module is there for two and three photons.

What is not certain about a piezo is in its entry in the list, for example what the maker's documents leave open. No piezo has been tried with pyRIS on a real setup yet. If you know the way per volt only
roughly, enter it as `piezo.um_per_v_estimate` in `rig.yaml`: the panel **Piezo** then shows the distance of the layers as an estimate, and recordings still say "not measured".

Not possible yet: several visible lasers that are on together or change with each line (two can take turns, frame by frame). The estimate of the size of a pixel from the blur of a z series is only for two and three photons.

## Pinhole of a scan head

A pinhole works only for light that came back over the scan mirrors. Two-photon imaging does not need one: leave it wide open.

- **Thorlabs MPH16**: a wheel with 16 pinholes. pyRIS uses the library that comes with its program. Enter its folder, and the sizes in the order of the wheel.
- **Pinhole changed by hand**: you say which one is in, or **No pinhole**.

A wheel with a place without a pinhole: enter 0 for its size.

With the emission wavelength, the magnification between sample and pinhole, and the NA, the panel shows the size in Airy units: pinhole / (1.22 λ M / NA).

## What is saved

In the `.wii` file of a camera setup: planes and voltages of the focus, layout of the image splitter, disk unit, speed, scans per exposure, filters, wavelength, laser power in % and in mW. In `_acq.json`, if it is switched
on, also each change during the recording. In the `.ini` file of a two-photon setup: `pinhole_um` (`none` without one) and `pinhole_airy_units`.
