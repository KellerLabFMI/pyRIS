# Two-photon

Images of a scanned laser beam, with one or more PMTs, a stage, and stimulation at single cells. The fastest scan with a resonant mirror gives 750 x 400 pixels in two channels at 60 Hz.

![Recording a time series](screenshots/twophoton_acquire.png)

> **Not yet run on a microscope.** The drivers were tested against stand-ins only. Try it with simulated tissue: `uv run pyris --rig rig2-2p --simulate`

New here? [Getting started](getting-started.md) shows the first steps. What all windows have in common is in [The window](window.md).

| I want to | |
|---|---|
| record a time or z series | [Recording](#recording) |
| see the images better | [Images](#images) |
| move the stage, find a place again, visit many places | [Stage and saved locations](stage.md) |
| stimulate cells or spines | [Two-photon stimulation](two-photon-stimulation.md) |
| know the power on the sample | [Laser power](#laser-power) |
| look at a z series, find spines | [z series](z-series.md) |
| find cells | [Cells](cells.md) |
| use other mirrors, a miniscope or two lasers | [Scanning](scanning.md) |
| measure lifetimes, FRET or FRAP | [Lifetimes](flim.md), [FRET and FRAP](fret-frap.md) |

## Before the first image

1. **Turn the resonant scanner on early.** It needs minutes to warm up. The first scan turns it on, or *Settings, Scanner, Resonant scanner*. It stays on until pyRIS closes, so that the animal does not hear it start each time.
2. **Panel Laser:** wavelength, open the shutter, raise the power from 0 %.
3. **PMTs:** switch them on and set the gain. **Room light off first.**
4. *Live*.

A button is green while its PMT, shutter or laser is on. Too much power or gain is refused, never just reduced.

**The shutter closes and the scanner parks** on *Stop*, on an error, when no image comes for 3 s, and when pyRIS closes or dies.

## Recording

| Kind | What it records |
|---|---|
| **Time series** | one plane, or 1 to 4 layers with a piezo, over time |
| **Z series** | a stack |
| **Both** | whole stacks repeated, or a time series at each depth |

- **Depths:** start, middle and stop each have a *set here* and a *go to* button. Laser power and PMT gain can follow the depth.
- **Long recordings** go on in a [new file after 5 minutes](window.md#long-recordings).
- **Which channels are saved:** the ticks above the images. This does not depend on whether the PMT is on. See [Choose what is saved](window.md#choose-what-is-saved).
- **A busy computer** loses no frames: live images and traces pause when frames wait to be saved.

![Time and z, both channels in one image](screenshots/twophoton_z_series.png)

### Average while scanning

Under *Acquisition* on the Imaging page, for less noise at a lower frame rate:

| Field | What it does |
|---|---|
| **Line averaging** (resonant mirror) | each line is scanned up to 32 times in turn |
| **Frame averaging** | up to 200 frames of the same layer become one |
| **Pixel dwell time** (two galvos) | how long the beam stays on each pixel |

> **The files hold the averaged frames. The single scans are not kept.** *Average* above the images is something else: it changes only what you see.

60 Hz with 2 times for each line and 3 frames gives 10 Hz. The fields are there only if they are ticked in *Settings, Averaging*.

<details>
<summary>How it counts, and what the files say</summary>

- The rate on the page and in the `.ini` is that of the averaged frames. The `.ini` has `pyris.scan.line_average` and `pyris.scan.frame_average`.
- *Frames per depth* counts averaged frames. *Frames left out after each move* counts them as the scanner makes them.
- With line averaging the image is the mean of both scan directions, so the phase offset cannot be measured meanwhile.

</details>

### Several layers with a piezo

Set the number of layers, the amplitude and the offset. The amplitude is how far the piezo would get in one whole round, so the layers lie amplitude / layers apart.

- **Usual movement:** the piezo moves at one speed through all layers, so the images are slightly tilted in z. In the last lines of the last layer it goes back; these are not at the depth of the layer. *Settings, Scanner* has their number (150 at first).
- ***Stand still at each layer*** makes it stop at each one. It then moves in the first lines of every image.
- With one layer the piezo is off and stands at the offset. Voltages outside the limits of the setup are refused.
- **The piezo counts against the allowed travel of fine z,** once you have entered its µm per volt and its direction (*Settings, Scanner*) and the travel (*Settings, Stage*). What would bring the objective deeper is refused, and fine z stops that much earlier. While one of these is missing, or the stage gives no position, nothing is counted, and the panel *Piezo* says so.

<details>
<summary>How the piezo is counted</summary>

pyRIS counts from the highest place of the piezo, because it does not know where the piezo stood when the travel was measured. If less voltage is deeper, 0 V counts too: there the piezo goes when the computer loses its power.

</details>

### Phase offset

If the edges of cells look like a comb, the two scan directions do not fit. Press *Measure phase*, or correct the *Phase offset (Line)* by hand. Both are in the block *Phase offset* of the Imaging page, above *Piezo*. They work during *Live*.

**Measure at the start of each session:** the offset can change between recordings, although no setting was changed.

**pyRIS looks too.** During *Live* it compares the lines about every 10 s. If they are more than half a pixel apart twice in a row, the block says so: press *Measure phase*. Nothing is changed by itself. It does not look during a recording, with line averaging, or if the images show too little.

**Already recorded?** The [Data viewer](data-viewer.md#straight-lines) shows the lines of such a recording in line.

Some faults look similar, but one phase offset does not remove them. Rest the mouse on the *i* in the block to see what to do with the mirrors of your setup.

| What you see | What to try |
|---|---|
| **Uneven zigzag,** stronger in some parts of the image | The cause is not always known. Let a resonant scanner run for about half an hour and measure again, also after each change of its amplitude (zoom). Two galvos may need more time to turn, a MEMS mirror the right delay (*Settings, Scanner*). Measure on something with edges: an evenly bright slide shows no zigzag |
| **Single lines jump** (rare) | Resonant scanner: check cable, plugs and grounding of the line trigger, and its level at the digitizer. Two galvos and MEMS mirrors have no line trigger: check the cables of the mirrors and their amplifier |
| **Many lines in a row bend together,** or the zigzag changes from image to image | The animal moves. See [Hold the images still](#hold-the-images-still) |

### Imaging region

If the setup allows it (`scan.regions: true` in `rig.yaml`), draw a smaller region on the image. Fewer lines are faster.

## Images

- **Overlay** lays both channels on top of each other, live and while recording. Press it again for side by side.
- **Flip** (*Settings, Image view*) mirrors the view, so that it fits what you see at the microscope. ROIs, map and arrows of the stage follow. **The files are never flipped.** "View flipped" stands above each image.
- **ROIs** drawn on the images show live traces. They are not saved. The button with four arrows ends drawing; then drag an ROI, change it at its handles, move it with the arrow keys (Shift: by 10 pixels), or delete it.
- **Shape and size:** the field is shown as a square, less the lines in which the mirror flies back. The size above the images is that of the raw frames, with these lines.

### Hold the images still

**Register**, above the images, takes the movement of the animal out of the images on screen. Each image is moved onto the mean of the first 60 after you pressed the button. The line above says how far the animal has moved since.

> **Only on the screen.** Files and snapshots have the images as they come. Your analysis still has to register them.

- It helps when the animal moves by several pixels. *Average* then gets sharper too, but a steady image does not need it.
- In dim images the place of a single one is uncertain, so the ones before it count too: noise does not make the image jump. Clear movement is followed at once.
- ROIs lie on the registered image, and their traces follow slow movement. Fast movement stays in the traces.
- It corrects shifts only: no turns, no stretching, no change of depth.
- It begins anew when the stage has moved, with another layer, or when the images do not fit for about a second. With too little light it says "not registered: too little to see".
- It waits while a reference lies over the images, because you then want to see the movement.

### Lines of the flyback

While the galvo flies back to the top, some lines are scanned that show nothing useful (now 14 of 400). They are in the `.bin` files but not in the reference images. The small button at the upper right of an image shows them. For your analysis, `pyris.flyback_lines` in the `.ini` says how many to leave out.

## Laser and detectors

- **Channels:** PMT 1 is ch525 and PMT 2 is ch610, on screen and in the file names. Change the names in *Settings, Detectors*.
- **Imaging laser:** wavelength, shutter and power. A half-wave plate, a Pockels cell or an AOM sets the power.
- **Two lasers in turn,** or a laser that is dark while the mirrors turn: see [Scanning](scanning.md#imaging-laser-switched-together-with-the-mirrors).

### Laser power

pyRIS sets percent. How many mW reach the sample, only a power meter knows. Measure once on each day of recordings:

1. Put the power meter under the objective.
2. Page *Laser power*, press *Measure*. The power goes up in steps of 5 %. The first step can be at most 20 %, to protect the sensor.
3. A Thorlabs meter (PM100D) is read directly. With another one, type each reading.

Outside of the wavelengths that a sensor is made for it shows too little, so pyRIS refuses to measure there. Above 1,100 nm the page asks for these wavelengths, if the meter does not tell them.

From then on pyRIS shows mW, saves them with every recording, and **refuses more than the limit for animals** (`power.max_power_mw`, 75 mW at the setups that come with pyRIS). The Imaging page says when the power was not measured today. A laser with few and strong pulses has a limit [for each pulse](three-photon.md#energy-of-a-pulse) as well.

## PSF

The point spread function says how blurred a point looks. pyRIS measures it with fluorescent beads of a known size, and uses it to [sharpen z series](z-series.md#sharpen-it).

![The PSF of six beads](screenshots/twophoton_psf.png)

1. Page *PSF*, *Show beads*: scans a field that is 8 times smaller.
2. *Measure PSF* takes a stack in fine z, finds the beads that lie alone, and fits their width in x, y and z. The size of the bead is taken out.

Each measurement is [saved](files.md#measurements) with its images and as TIFF for ImageJ. The page lists all of them and says when the last one was made.

## Monitor flicker

A monitor in front of the animal shines into the detectors. pyRIS can switch it so that it is dark while pixels are recorded, and lit only while the scanner turns round.

- *Flicker* runs until you switch it off, also between scans. *Dark* turns the monitor dark.
- Set the four times (lit, dark, lit, dark) by hand or with *Calculate*.
- It needs a resonant mirror, does not work together with opto pulses yet, and has not been tried with a monitor.

## Details of each frame

[`_framelog.csv`](files.md#details-of-each-frame) says for each frame where the stage was, how strong the laser and how high the gain of the PMTs.

<details>
<summary>How exact these values are</summary>

- **The devices are not asked for each frame:** stage and power up to 10 times a second, laser and PMTs twice. A frame gets the last answer before its end, and the `..._age_s` columns say how old it is.
- Power and gain are what was set, not a measurement. mW is calculated from the last measurement with the power meter.
- A stage that pyRIS may not read (`stage.shared_line`) leaves its columns empty.
- The `.ini` then always has `pyris.scan.line_average`, `frame_average` and, with a resonant mirror, `dwell_us`: the same time for each pixel. The [NWB file](nwb.md) has the table as `twophoton_frames`.
- If the table cannot be written, a warning says so and the images go on.

</details>
