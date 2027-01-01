# Two-photon

For rig2-2p and rig4-2p: a resonant scanner, two PMTs read by an NI FPGA card, a tuneable laser, an MCM5000 stage, a piezo and
a 637 nm opto laser. It records 750 x 400 pixels in 2 channels at 60 Hz (this needs the 12 kHz scanner).

    uv run pyris --rig rig2-2p --simulate      # try it with simulated tissue

> **Not yet run on a microscope.** The drivers were written from the published version (2020) of the present LabVIEW program and
> tested against stand-ins. Both setups have `ready: false`, so they run simulated until the points in the to-do lists of
> [rig2-2p](../keller-lab-setups/rigs/rig2-2p/TODO.md) and [rig4-2p](../keller-lab-setups/rigs/rig4-2p/TODO.md) are checked.

What all windows share (top bar, contrast, profiles, data viewer, settings) is described in [The window](window.md). The files are
described in [Files](files.md#two-photon).

![Recording a time series](screenshots/twophoton_acquire.png)

**On this page:** [Viewer and Settings](#viewer-and-settings) · [Recording](#recording) · [Scan mirrors](#scan-mirrors) · [Laser and detectors](#laser-and-detectors) · [Images](#images) ·
[Stage and saved locations](#stage-and-saved-locations) · [Several locations](#recording-at-several-locations) ·
[Opto stimulation](#opto-stimulation) · [Monitor flicker](#monitor-flicker) · [Laser power at the sample](#laser-power-at-the-sample) ·
[PSF](#psf) · [Optics](#optics) · [Safety](#safety)

## Viewer and Settings

The first page has two parts. The two buttons at its upper right change between them, also during a recording.

**Viewer:** what is needed while the animal waits.

- *Light:* whether the shutter is open, laser power, one button for all PMTs, and their gains.
- *Next recording:* mouse ID, kind, duration, piezo layers, and which layer is shown.
- *Place:* x, y, z, the way to a saved location, *Save here*, and *Stop stage* where pyRIS may move the stage. *Stage and locations* opens everything else about the stage beside the images.
- *The images,* each with its colour scale below it: the histogram, the values that are black and white, *Auto* and *Full range*.
  *Auto* goes from the darkest to the brightest pixel, so one or two very bright pixels make the image dark. This shows at once that the PMTs are on. Without its tick the limits stay
  where they are, which helps to see a faint haze.
- *Traces* of the ROIs. *Hide traces* gives their room to the images.

**Settings:** what is chosen before, in one list. They apply at once.

| Section | What is in it |
|---|---|
| Recording | laser wavelength, longest file, save folder, which PMTs are saved, *Register*, *Overlay* |
| Scan | imaging region, resonant scanner, phase offset, flip of the view |
| Piezo layers | amplitude, offset, *Stand still at each layer* |
| Z series | order, pauses, what follows the depth |
| Averaging | of lines and frames in the files, and of the images on the screen only |
| Filters | emission filter of each channel, and that you have [confirmed](window.md#filters-and-illumination) them |
| Detectors | each PMT alone, colours of the images |
| Stage | how the image moves with the stage, size of a pixel |
| Monitor flicker | [see below](#monitor-flicker) |
| PSF | [see below](#psf) |

![Settings, section Scan](screenshots/twophoton_system_scan.png)

What belongs to the whole program or its wiring is under **Program settings**, the gear at the lower left.

## Recording

| Kind | What it records |
|---|---|
| Time series | the same plane, or 1 to 4 piezo layers, over time |
| Z series | a stack |
| Both | whole stacks repeated, or a time series at each depth |

- **Depths:** start, middle and stop each have a *set here* and a *go to* button. Laser power and PMT gain can follow the depth.
- **Long recordings** continue in a new file after 5 minutes, or after the time you enter. To record into one file however long it
  takes, switch the limit off in Program settings, Storage.
- **Which channels are saved:** the ticks in Settings, *Recording*. A channel without its tick stays on screen with "Not saving" above it,
  and gets no `.bin`, `.ini` or reference image. This does not depend on the on/off button of the PMT. More in
  [The window](window.md#which-channels-are-saved).
- **Recording comes first:** live images and traces pause when frames wait to be saved. Only the display skips frames. In the
  simulation, 40 s at 60 Hz with all processor cores busy lost no frame.

![Time + z with both channels in one image](screenshots/twophoton_z_series.png)

### Resonant scanner

The first scan turns the resonant scanner on, and it stays on until the program closes. It needs minutes to warm up, so turn it on early: Settings, *Scan*,
*Resonant scanner on*. There it can also be turned off, but not while images are taken or the monitor flickers.

### Piezo layers

- Set the number of piezo layers, the amplitude and the offset. The piezo begins at the offset and moves at one speed through all layers, as in the
  LabVIEW program. The amplitude is how far it would get in one whole round, so the layers are amplitude / layers apart. In the last 150 lines of
  the last layer (`piezo.retrace_lines`) it goes back: these lines are not at the depth of the layer. The images are slightly tilted in z.
- *Stand still at each layer* makes it stop at each layer instead, at the depth that the middle of the image has with the steady movement. It then
  moves in the first 150 lines of every image.
- With one layer the piezo is off and stands at the offset. Volts outside the limits of the setup are refused.
- **The piezo counts against the allowed travel of fine z**, once its µm per volt and its direction are entered (Program settings, *Scanner*) and the travel (Program settings,
  *Stage*). An offset, an amplitude or a test of the output that would bring the objective deeper is refused, and fine z stops that much earlier. pyRIS counts from the
  highest place of the piezo, because it does not know where it stood when the travel was measured. If less voltage is deeper, 0 V counts too: there the piezo
  goes when the computer loses its power. As long as something of this is missing, or the stage gives no position, nothing is counted, and the Piezo panel says so.

### Phase offset

*Phase offset (Line)*, in Settings, *Scan*, brings the two scan directions in line, by hand or with *Measure phase*. It also works during live view. Measure at the start of
each session: the offset can change between recordings, although no setting was changed.

- **During live view** pyRIS compares the lines about every 10 s. If they are more than half a pixel apart twice in a row, the viewer says so: press
  *Measure phase* there, which then uses what was found in these images. Nothing is changed by itself, and nothing is compared during a recording, with line averaging, or if the images show too little.
- **Files that are already recorded:** the Data viewer measures one shift for the whole recording, to a part of a pixel, and shows the lines of both
  directions in line. *Straight lines* above the images says by how many pixels they were apart; without its tick the images are shown as recorded. This is for the
  screen only: the file, the traces and what is computed from the file (ROIs of cells, 3D views) stay as recorded. Nothing is moved if the lines fit, if
  the images show too little to tell, or if the shift changed during the recording. It also works for files of Iris.

Two faults look similar, but one phase offset does not remove them. Hover over the *i* in the block for what to do with the mirrors of the setup:

- *Uneven zigzag:* stronger in some parts of the image than in others. The cause is not always known. Things to try: let a resonant scanner run for about
  half an hour and measure again, also after each change of its amplitude (zoom). Two galvos may need more time to turn, a MEMS mirror the right
  delay (*Program settings, Scanner*). Measure on something with edges: an evenly bright slide shows no zigzag.
- *Single lines jump:* rare. If you see it, with a resonant scanner check the cable, the plugs and the grounding of the line trigger, and its level at the
  digitizer. Two galvos and MEMS mirrors have no line trigger: check the cables of the mirrors and their amplifier.

If many lines in a row bend together, or the zigzag changes from image to image, the animal moves.

### Imaging region

Switched off on rig2-2p and rig4-2p, which always image and record the full field. With `scan.regions: true` in the `rig.yaml` the
region is drawn on the image, and a thumbnail shows it in the full field. Fewer lines are faster.

### Averaging and pixel dwell time

These fields are in Settings, *Averaging*. They hold for the live view and for recordings:

| Field | Shown with | What it does |
|---|---|---|
| **Pixel dwell time** | two galvos | How long the beam stays on each pixel. A resonant mirror has a fixed speed, so there is no such field |
| **Line averaging** | resonant x, galvo y | Each line is scanned up to 32 times in turn, and the mean is one line of the image |
| **Frame averaging** | both | Up to 200 frames, one after the other (of the same piezo layer), become one |

- The frame rate falls by as much: 60 Hz with 2 times for each line and 3 frames is 10 Hz. The rate on the page and in the `.ini` is that of the averaged frames.
- **The files hold the averaged frames. The single scans are not kept.** The `.ini` then has `pyris.scan.line_average` and `pyris.scan.frame_average`.
- *Frames per depth* counts averaged frames. *Frames left out after each move* counts them as the scanner makes them.
- With line averaging the image is the mean of both scan directions, so the phase offset cannot be measured meanwhile; pyRIS says so.
- *Images on the screen: mean of* (1 at the start) is something else: only the images on the screen, the files keep every frame.
- **The same section** has a tick box for line and one for frame averaging. Without it the field is not shown and nothing is averaged. On
  rig2-2p and rig4-2p both are off at first.

### Details of each frame

Program settings, *Storage*, **Save the details of each frame in a table**. On for setups made in pyRIS, off for those in `rigs/`. `S1-T350012_framelog.csv`, beside the
other tables of the recording, has a row for each frame of the `.bin`, and grows while the recording runs:

- begin and end by the scan rate, layer, blank or not, how many scans were averaged
- position of the stage, planned depth of a z series, voltage of the piezo
- laser power in % and mW, wavelength, shutter, mode lock and output of the laser
- gain of each PMT, on or off, pixels at the highest value
- light of the opto laser in this frame, in ms

**The devices are not asked for each frame**: stage and power up to 10 times a second, laser and PMTs twice. A frame gets the last answer before its end, and
the `..._age_s` columns say how old it is. Power and gain are what was set, not a measurement; mW is calculated from the last measurement with the power meter.
A stage that pyRIS may not read (`stage.shared_line`) leaves its columns empty.

With the switch on, the `.ini` always has `pyris.scan.line_average`, `frame_average` and, with a resonant mirror, `dwell_us`: the same time for each pixel. The
[NWB file](files.md#nwb-files) has the table as `twophoton_frames`. The recording never waits for it: if it cannot be written, a warning says so and the images go on.

## Scan mirrors

| Mirrors | Speed | State |
|---|---|---|
| Resonant x, galvo y | 750 x 400 pixels at 60 Hz | rig2-2p and rig4-2p |
| Two galvos | 750 x 400 pixels at about 1.5 Hz with 2 µs for a pixel; smaller fields are faster, in x too | for new setups. Simulated and tested against a stand-in for the NI board, never run on hardware |

A resonant mirror can also be read by an [AlazarTech digitizer](other-boards.md#alazartech) in place of the FPGA card; untested. With two galvos, the detectors can be read in step
with the pulses of a laser for three photons: see [Three-photon imaging](three-photon.md).

rig2-2p and rig4-2p have no other mirrors, so two galvos are grey there (Program settings, *Scanner*). `scan.mirror_types` in their `rig.yaml` says it.

**A new setup with two galvos:** in the start window choose *Two galvos on an NI board* as scanner and *Analog inputs of the scanner's NI board* as
digitizer. One NI board moves both mirrors and reads the PMTs, so it needs two analog outputs (a third one for a piezo) and one fast analog input
for each PMT. The FPGA card of the present setups cannot read such a scan, and pyRIS says so if the two are combined.

- **Enter for these galvos:** time for a pixel (the start value of *Pixel dwell time*), time to turn round at the end of a line, and how late the mirrors follow their voltage. The
  start values are only a guess that has to be checked with an oscilloscope, first with the laser blocked.
- **Shutter:** without a resonant mirror the beam stands still between scans. The shutter opens only when the mirrors move and closes before they stop.
  If the board fails, the scan ends, but for some tenths of a second the beam can stand on one place.
- **Piezo layers:** *Piezo moves within* (Program settings, *Scanner*) counts lines, and these are much slower here: 150 lines are 0.3 s. Lower it.
- **Monitor flicker** is not possible: its clock is the resonant mirror, and a galvo turns too rarely. The monitor can still be dark.
- **Files** are the same `.bin` and `.ini`. The `.ini` has in addition `pyris.scan.mirrors`, `pixel_us`, `turn_us`, `mirror_lag_us`, and `turn_recorded_us` if a part of the turns is recorded; a file without
  `pyris.scan.mirrors` is from a resonant and a galvo mirror.

## Miniscope with a MEMS mirror

For new setups only: no setup of the lab has one. Written for the MINI2P (Zong et al. 2022, [doi 10.1016/j.cell.2022.02.017](https://doi.org/10.1016/j.cell.2022.02.017))
and the UCLA 2P Miniscope (Madruga et al. 2025, [doi 10.1038/s41467-025-62534-y](https://doi.org/10.1038/s41467-025-62534-y)), and for others that are
built like them. Tested with simulated devices and stand-ins for the NI boards and the detector supplies, **never on hardware**.

**A new setup:** in the start window choose

| | MINI2P | UCLA 2P Miniscope | Another one |
|---|---|---|---|
| Scanner | *MINI2P with the large field* or *with the fast mirror* | *Mirror of the UCLA 2P Miniscope* | *MEMS mirror on an NI board* |
| Digitizer | *Analog inputs of the scanner's NI board*, or *of an NI PXIe-6386* | *Analog inputs of the scanner's NI board* | as MINI2P |
| Stage | *Focus lens of a miniscope* | *Varioptic lens of the UCLA 2P Miniscope* | either, or none |
| Detectors | *Hamamatsu H7422 PMTs* | *Silicon detectors on Hamamatsu C11204 supplies* | either |

One NI board moves the mirror and reads the detectors. How many pixels fit into a line depends on how fast its inputs are:

| Mirror | Images | Samples that each input needs |
|---|---|---|
| MINI2P MEMS-L, 2 kHz | 256 lines at 15 Hz | 1.9 MS/s for 256 pixels in a line; at most 142 pixels with 1 MS/s |
| MINI2P MEMS-F, 5.6 kHz | 256 lines at 43 Hz | 5 MS/s for 256 pixels; at most 174 pixels with 3.5 MS/s (NI PCIe-6374, 6376) |
| UCLA, 1.65 kHz | 512 lines at 6 Hz | 1.5 MS/s for 256 pixels; 3 MS/s for 512 |

For 256 pixels with the fast mirror take an **NI PXIe-6386** (14 MS/s for each input). It needs a PXI Express chassis with a link to the computer. pyRIS runs it at 12.5 MS/s.

- **Frequency and voltages** are on the data sheet of each single mirror. pyRIS refuses what lies outside the entered limits, because near its
  resonance a mirror that is driven too hard breaks. For the two MINI2P mirrors the range of the paper is there already.
- **Start and stop** are ramps (*Slow start and stop*), so that the mirror does not ring. The shutter opens after the first and closes before the second.
- **Pixels:** the mirror moves like a pendulum, so the samples are sorted into pixels of the same width. The ends of each line are left out
  (*Used share of each line*). *Phase offset (Line)*, or *Measure phase* beside it, brings both directions in line.
- **Focus lens:** it is *Fine z*, and *Planes* images several depths in turn. Enter a few measured points of its curve, volt and µm: *Program settings, Stage z*.
- **Lens of the UCLA 2P Miniscope:** an NI USB-8451 or 8452 sets it, not the board of the scanner. It does not move in step with the images, so there are no
  *Planes*: record a z series. Its curve is in volts: a step of the authors' control program (0 to 1000) is 0.0446 V, and 0 is 24.4 V. pyRIS refuses more than
  60 V, the limit on the data sheet of the lens; that is step 799.
- **Amplifier of the UCLA mirror:** the same NI USB-845x switches it on (DIO0 on the interface board of the authors), only while the scanner holds the mirror at
  0 V. If the adapter is unplugged or the amplifier goes off, pyRIS ends the scan and closes the shutter, because the beam would stand still on the brain.
- **Clocks of the amplifier's filters:** two counters of the NI board, on the two clock inputs of the interface board.
- **Silicon detectors:** 0 % is the breakdown voltage and 100 % the highest voltage that you allow; both are on the sheet of each detector. pyRIS keeps the gain the
  same when the temperature changes. **The supply switches the voltage on as soon as it has power**, until pyRIS connects and switches it off: room light off before.
- **Not possible** with such a mirror: averaging of lines and monitor flicker.

### Image distortion

The mirror stands at 45° to the beam, so a square on the sample is not a square in the image. The page *Image distortion* measures this with a
slide that has a grid, for example the 50 µm grid of a Thorlabs R1L3S3P on something fluorescent:

1. Put the slide under the microscope and enter the distance of its lines. It may lie turned.
2. *Show grid*, and focus.
3. *Take image*. pyRIS finds the crossings of the lines, and shows the image as it was scanned beside the corrected one. In that one all lines have to be
   straight. Drag a crossing that is wrong, delete it, or double click where one is missing.
4. *Use it*. With a focus lens repeat this at two or three other focuses; between them the correction is calculated.

The page says by how many µm places in the image are off, before and after. The correction holds until the voltages or the frequency of the mirror are changed; then it
has to be measured anew, and pyRIS says so.

- **Undistort** (above the live images and in the Data viewer) shows the images with or without the correction. ROIs stay on their cells.
- **The files** stay as they are scanned, and so do the traces: they are the mean of the same pixels. The `.ini` of each recording has the numbers of the correction,
  `pyris.scan.distortion_*`.

## Laser and detectors

- **Channels:** PMT 1 is ch525, PMT 2 is ch610. This is also how the file names end. Change both names in Program settings, *Detectors*;
  they apply after a restart.
- **Imaging laser:** the viewer shows whether the shutter of the microscope is open, and sets the power, with a half-wave plate on a rotation stage or a Pockels cell. The wavelength
  is in Settings, *Recording*. pyRIS shows a button for the shutter of the laser only if it is connected to the laser.
- **Emission filters:** Settings, [*Filters*](window.md#filters-and-illumination). Each user confirms them once.
- **PMTs:** gain for each. One press switches all PMTs on or off whose channels are recorded. In Settings, *Detectors*, each one is switched alone.
- **Opto laser:** its power.
- A button is green while its PMT, laser shutter or opto laser is on.
- Too much power or gain is refused, not reduced.

## Images

- **Overlay** (Settings, *Recording*) lays both channels on top of each other in one image, each with its own colour and contrast, in live
  view and while recording. Without its tick they are side by side. It is off while fewer than two channels are ticked.
- **Register** (Settings, *Recording*) takes the movement of the animal out of the images on screen, in live view and while recording. Each image is
  moved to lie on the mean of the first 60 after it was ticked; the line above the image says how far the animal has moved since.
  - **Display only.** The files, *Snapshot* and all other pages have the images as they come. An analysis still has to register the files.
  - The mean on the screen (Settings, *Averaging*) is taken after the images were moved, so it gets sharper. It is not needed for a steady image.
  - In dim images the place of a single one is uncertain, so the ones before it count too: noise does not make the image jump. Clear movement is followed at once.
  - ROIs lie on the registered image, and their live traces follow slow movement. Fast movement stays in the traces.
  - It begins anew when the stage has moved, with another layer, and when the images do not fit any more for about a second. With too little light it
    says "not registered: too little to see" and leaves the images where they are.
  - It waits while a reference lies over the images, because there you have to see how the image follows the stage.
  - It helps when the animal moves by several pixels. With less than about one, the images look the same with and without it.
  - Only shifts are corrected, no turns, no stretching, and not a change of depth.
- **Flip** (Settings, *Scan*) mirrors the images of both PMTs, left to right or top to bottom. **Only the view changes, never the
  saved files.** ROIs, thumbnail, data viewer, the map of the locations and the arrows of the stage follow the view, and "View flipped"
  stands above each image.
- **Proportions:** the scanned field is shown as a square, less the lines of the flyback, so the image is 3.5 % lower than wide.
  The files keep their pixels.
- **Flyback:** the lines in which the galvo flies back to the top (now 14 of 400) are in the `.bin` files, not in the reference images. The
  small button at the upper right of an image (Imaging and Data viewer) shows them above the image; it is off at every start. Display only.
  `pyris.flyback_lines` in the `.ini` says how many to leave out in an analysis.
- **Size:** the size above the images and in the data viewer is that of the raw frames as acquired, with the lines of the flyback, for example
  750 x 400 px.
- **ROIs** drawn on the images (Imaging and Data viewer) show the activity of cells. They are not saved. The button with four arrows (*Move*), beside the shapes, ends drawing: then drag
  an ROI to move it, or its handles to change its size. Click one to select it, move it with the mouse or the arrow keys (Shift: by 10 pixels), and delete it with the button or the Delete key. In the data viewer, a double
  click plots its trace alone.

## Stage and saved locations

### Moving the stage

> **Moving the stage with pyRIS is locked at first** (padlock). Use only the physical controller: both can move the stage, and
> what it does if both send at once is not known. At the MCM5000 of the lab the PC is connected with a USB cable, and the control box does not share that line.

While it is locked:

- the arrows, *Go to*, *Move there*, *Calibrate*, z series and recordings at several locations cannot move the stage
- a real stage is not connected at all, so its position is not shown

Once only one of the two can send, allow it in Program settings, Stage, *Move the stage with pyRIS*. It applies from the next start. Then:

- **The control box has the stage until you press *Take control*,** also after every start. Look at the microscope first: from this place pyRIS may then go 2.5 mm in
  x and y, 2 mm up, 0.5 mm down and turn by 10 degrees, not farther (Program settings, *Stage x, y, rotation* and *Stage z*). For more, press *Leave to box*, look, and press *Take control* again.
- *Move with pyRIS* opens arrows for x and y, the rotation beside them, and a pair for fine z. A step is 10 µm and 0.2 degrees at
  the start.
- **If the stage is told to move and its position does not change** for 1.5 s, or it stops before it is there, pyRIS stops it and shows a critical warning in front of all
  windows: something may be in its way, or its position is not read. Look at the microscope before you press *Take control* again. This needs no image, so it also works
  between two locations while the light is off. Small steps add up, so it is also noticed while you hold an arrow button. The time and the distance are in Program settings, *Stage*.
- **The images are compared as well,** the last ones before a move with the first ones after it (moves of at least 12 pixels in x and y, or 20 µm in z). If the position changed but the
  image is the same, the specimen may stick to the objective, or the position is wrong: a critical warning, and the stage is stopped. During a recording, or a series at several locations, pyRIS
  only warns, and you decide. It needs enough to see in the image, the full field on the screen, and *Register* off. Too dark or too empty: it says nothing.
- **Not every stage can notice an obstruction.** Some controllers only count the steps that they send: [which ones](moving-parts.md). The *Stage* panel says so. The images are then the only sign.
- If the stage moves without an order from pyRIS (control box, or a fault), pyRIS shows a [critical warning](moving-parts.md), stops it and moves it again only after *Take control*. The panel of
  the controller can do this too: another objective, or several axes at once.
- **A new zero.** The panel of the controller can also set a new zero. Then the allowed travel and the saved places are wrong. pyRIS cannot ask the controller about it, but it notices that the
  count jumps, stops, says so, and refuses *Take control* while the stage seems to be outside of its travel. Measure the travel again (below), and do not use places
  that were saved before. The room around the place where you pressed *Take control* is right in any case.

### Position and z

- The panel shows the position of every axis. *Set origin* makes the present place the origin.
- The button beside the relative z sets it to 0 anywhere, without changing the origin.
- **z is fine + coarse z.** Every *go to* moves x, y and fine z only, never the rotation. Coarse z is only shown here; move it at the
  microscope.
- Fine z may go at most 500 µm by itself.

**To put the objective back after adding water:** press *keep this z*, lift the objective with coarse z, add water, lower it roughly
with coarse z, then *go to* the kept z.

### Find motor, counts and travel by moving the stage by hand

pyRIS has to know for each axis which motor it is, how many counts of the encoder and how many steps of the motor make one µm (rotation: one degree), and how far it may go. The position is read in counts and a move is ordered in steps; they are not alike. *Measure by moving it by hand*
in Program settings, *Stage x, y, rotation* and *Stage z*, finds this. You move the stage with the control box; pyRIS only reads what the motors count and moves nothing.

> **Reading is sending too.** Close Iris first. The control box may stay connected: move with the box, take your hands off it, wait until the stage stands still, then
> read. While moving the stage with pyRIS is locked, each reading needs your tick that nobody touches the box. If pyRIS says again and again that the readings do not
> agree, unplug the box for each reading. All this is for reading only: moving with both connected is not safe.

**Counts**

1. Choose the axis and press *Measure counts*. This reads the start.
2. Move only this axis, with the control box and not at the knob of the motor, by a distance that you measure: with a dial gauge, a caliper, or the scale of a rotation. x and y: a few mm; fine z: 0.5 mm or more, **up**, away from
   the sample; rotation: 10 degrees or more. Enter the distance and press *Read*.
3. Go back to the start and press *Read*. If there and back differ by more than 2 %, measure again.
4. If pyRIS says *as entered*, your measurement confirms the numbers of the setup, and they stay, because they are more exact than a distance measured by hand. If not, compare with Iris
   and Thorlabs' own program: x and y 2 counts and 25.6 steps per µm, fine z 10 and 25.6. The rotation has 873 counts and 23,728.1 steps per degree (Thorlabs; Iris has 23,571 steps), coarse z 1 and 5 per µm (Iris only).
   If yours are far from these, do not enter them.
5. *Enter in the settings*. It holds from the next start.

**Travel:** press *Measure travel*, go to one end that is safe, *Read*, go to the other end, *Read*. An end is as far as nothing touches, not as far as the motor goes.
Where the motor goes no farther, the controller tells no position: move back a little, then *Read*. If the zero is set again at the touch panel of the controller, the travel and the saved
places are no longer true: measure again.
pyRIS takes control only if a new zero during a move would be noticed and harmless: for x and y the travel has to begin at least 2 mm from the zero of the controller, and for fine z the
zero has to lie at least 2 mm deeper than the travel, because the objective then goes up until it is stopped. If it does not, set the zero at one end of the axis (fine z: the deepest place that is
safe) and measure the travel again.

**Zero after power off:** the travel and the saved places are only right if the controller keeps its count. *Check the zero* reads it before and after you switch the
controller off and on. First raise the objective, because z may sink without power.

| | Found this way? |
| --- | --- |
| Motor of an axis, counts and steps per µm or degree | Yes. Not more exact than the distance that you measured |
| Direction | z: yes. x, y and rotation: pyRIS keeps what is entered, because either direction can be the positive one |
| Allowed travel | Yes, the ends that you choose |
| Zero kept when switched off | Yes |
| How the image moves with the stage | No: use *Calibrate* or [Size of a pixel](#measure-the-size-of-a-pixel) |
| Speed, acceleration, play | No |

### Measure the size of a pixel

The Stage panel always shows in one line how many µm a pixel is, along x and along y, for example *Size of a pixel: x 0.500, y 0.750 µm*, and where that comes from:
measured, entered, or an estimate (from the settings of the setup). x and y can differ.

**If you know the size,** click this line, enter *Pixel width (x)* and *Pixel height (y)*, one number each, and press *Save*.

**If not,** measure it there with moves of the stage. Choose a place with much to see, and enter how far the stage goes: *Move in x*, *Move in y* and *Move in z*.
A tenth to a third of the image is good for x and y, for example 50 µm.

- **Let pyRIS move:** if pyRIS has control of the stage, it goes along x and back, along y and back, takes an image at each place, and ends where it began.
- **Move by hand:** you make the same moves, with the control box or the arrows. pyRIS says which one comes next and shows how far the stage has gone. Press
  *Take image* at each place. The distance need not be exact, because the position of the stage is read. While moving the stage with pyRIS is locked, a real stage
  gives no position: enter how far you moved it.
- **Back at the start,** image and stage should agree. If they do not, the stage has play or the tissue moved, and pyRIS says so. Arrive from the same side
  each time.
- **z has no pixels:** there the position of the stage is the measure. The move in z shows how far the image slides sideways with depth, for example
  *Sideways shift: x +1.3, y -0.2 µm per 10 µm deeper*, because the objective is tilted against the stage. It cannot show whether the µm of the stage are right in z.
- **Use this size:** from then on it is saved with every recording, and used for the map of the locations. Files of Iris at the same zoom get it too
  (see [Size of a pixel](#size-of-a-pixel)). Recordings that exist are not changed.

### Mouse ID

Enter the mouse ID in Saved locations and press Enter. The origin, the saved locations and their reference images then come from the
folder of the mouse on the file server, and are saved there, for all setups. pyRIS finds the user's folder. For a new mouse it asks
first and then makes a folder.

- **The mouse was mounted again:** find one location with its reference image. pyRIS then shows how far it is off, and asks
  whether to update all locations by this. The files of earlier sessions stay as they are.
- **The mouse was not moved:** press *Not moved*.

### Saved locations

- *Save here* keeps the position of the stage together with an image of that place. pyRIS waits until the stage has come to rest and then takes
  this image from new frames, so it can be pressed right after a move.
- While the stage is at the chosen location, the button is *Replace reference* (*Add reference* if it has no image yet). The original
  reference image is always kept otherwise, also when positions are updated. This button and the one that deletes a location ask first.
- The list shows the chosen location. It opens to choose another one and closes again.
- On the map, a small arrow beside a location says that it is above or below the present plane.
- *Load* opens what was saved with a recording (`_rois.json` and `_ref_*.png`): its position, reference image and locations. It warns
  when the file belongs to another mouse than the chosen one, or when either mouse ID is missing.

### Find reference

This finds the chosen location again from its reference image.

1. **Once per setup:** press *Calibrate*, which measures how the image moves with the stage. Afterwards this button is in Settings,
   *Stage*.
2. Press *Measure shift*. It compares the live image with the reference at depths around the present one. It says how far x, y and z are
   off, how much the tissue is turned, how similar the images are, and which arrow buttons lead to the best match. If no place is
   clearly the right one, it says so.
3. Press *Move there* to make this move and measure again.

Once the reference is found, you can go directly to all other places of that file: its locations and the other recordings of that mouse
and day.

To compare by eye:

- *Show saved image* shows the image of the location in place of the live one.
- *Lay over live image* shows it on top, in the colour opposite to that of each channel, so it is white where they agree.
- *Then check*, beside *Go to*, does this after every *Go to*.

**Saved locations stay as they are.** If the location is where it was saved, only the stage was somewhere else. It is then the stage that moves: *Move there* brings it to the saved location, within its limits. Where pyRIS does
not move the stage, the values and arrows say how far to move it by hand.

**Unless they are outdated.** A saved location is an image and the numbers of the stage. The image shows the place in the tissue; the numbers
fit only as long as nothing has shifted. pyRIS therefore asks whether to update them. The question says what pyRIS recommends, why, and
what is kept. *Cancel* leaves all as it was.

- *Measure shift* found the location clearly, but not where it was saved: the tissue has drifted, or the mouse has slipped or was mounted again.
  It asks from 2 µm in x and y, 3 µm in z or 0.5° on; less may be the error of the measurement. After the mouse was mounted again it always asks.
- *Here it is* says that the location is where the stage is now, found by eye. If the images were not compared there, pyRIS recommends
  to press *Measure shift* first.

All locations of the list are updated by the same shift and turn. Only the positions change: the original reference images are kept. To replace one
as well, go to the location at its new position and press *Replace reference*. What is still off after the next *Move there*, up to 5 µm, is then corrected
without a second question.

![A reference found again, with the suggested move](screenshots/twophoton_find_reference.png)

### Find focus (experimental)

> **Tested with simulated tissue only.** The panel is not shown on the setups of the lab. A setup made with **New setup** switches it on in Settings,
> *Find focus (experimental)*; another one with `focus_finder: {offered: true}` in its `rig.yaml`.

*Find focus* goes through the depths around the present one while the laser scans, and stays at the best one. *Back* returns to the depth from before.
It needs no extra hardware. If the setup has a piezo (`scanner.piezo`), the piezo moves the focus; otherwise the motorized fine z of the stage does.

> **pyRIS cannot see the objective or the sample.** Nothing moves before you have looked and entered how much free space there is below the objective. If this number is
> too large, or the µm per volt of the piezo are wrong, no program can prevent a collision. Try the search first with nothing under the objective.

An image with an optical section is sharp at every depth, so choose what the best depth is:

| Look for | Goes to | Use it |
|---|---|---|
| Sharpest detail | the depth with the most fine structure | at a new place; also with one photon and no pinhole |
| Strongest signal | the brightest depth | with two photons, or with a pinhole. Without one the brightness hardly changes with the depth |
| Like the saved image | the depth that is most like the image of the chosen saved location | to come back to the same cells |

1. Start live view and set the laser power. The search does not change it.
2. Look at the objective and enter the *Free space below the objective*: at least so much, down to the glass or the sample.
3. Choose what to look for, and how far to look above and below (*Range*).
4. Press *Find focus*. The panel then says how much deeper or higher the focus is, or why it went back.

**It goes back to where it was** if no depth is clearly better than the others, if the best one lies at the end of the range, if the image there is not as good as
in the search, or if the stage was moved meanwhile. Active cells change the image within seconds: more *Images at each depth* (Settings) make the result
steadier.

- **A piezo at the end of its way can look to one side only.** The panel says which voltages it will look at.
- **Saved locations hold the place of the stage, not the offset of the piezo.** After a search with the piezo, *Go to* returns to the saved place only
  with the same offset. Each recording has its offset in the `.ini` (`pyris.piezo_offset_v`).

**To enter once for a piezo** (Program settings, *Scanner*), measured with nothing under the objective: how many µm the objective moves for one volt, and whether it goes deeper or
higher with more volts. Without both the search refuses. It also refuses without the allowed travel of fine z (Program settings, *Stage*).

<details>
<summary>What keeps the objective away from the sample</summary>

- **Free space:** the search refuses a range that needs more. What was used up by going deeper is taken off, also over several searches and by hand. It has to be entered
  again after a move of more than 500 µm, for another mouse and at every start. It is never saved.
- **Range:** at most ± 50 µm, whatever the settings say. A range that does not fit is refused.
- **Piezo and stage together** stay in the allowed travel of fine z. A quarter of the range is added, because a piezo can swing too far after a step. If the piezo
  goes deeper with *less* voltage, its whole way down to 0 V is added too: there it goes when the computer loses its power.
- **After a search with the piezo** the found offset is not kept in the profile: at the next start, with another mouse, it could be too deep.
- **The stage moves during a search with the piezo:** the search ends, and the piezo goes back.
- *Stop search*, *Stop* and errors: the piezo goes back to where it was, the stage stands still. If the way back fails, the scan ends, which brings it back too.
- *Back* is refused once the stage or the piezo has moved.
- The motorized fine z also keeps its own limits: allowed travel, room since *Take control*, first checks, and a stop if it moves without an order.
- No search during a recording or with several piezo layers. If there is a limit for the energy at the focus (`power.max_focus_nj`), it has to hold at the highest depth too.

</details>

## Recording at several locations

The table under the images has one line for each saved location.

1. Tick the locations to record at.
2. Give each its own recording: time series, z series, repeated stacks, or a time series at each depth. Enter its duration or its z start
   and stop, laser power and PMT gain. `15 to 25` follows the depth.
3. To set z start and z stop: *Go to* the location, move to the depth, press the button. If the stage is not at that location, the program
   says so and asks first.
4. Enter the number of rounds and press *Record*. The stage goes to one location after the other.

Each place gets its own stack ID and files. Its `.ini` (and `_acq.json`, if that is switched on) says which location it is and where it
lies.

**Follow drift.** The tissue moves by some µm in an hour. With this ticked, images are taken at some depths around each location in the first round, before
its recording. In every later round the live image is compared with them, and the stage goes to where the tissue is now, in x, y and z.

- Press *Calibrate* at *Find reference* once before: it measures how the image moves with the stage.
- The stage never goes farther than 15 µm from the first round. If the tissue has moved more, the series stops and says so.
- If a location is not recognised, for example because there is too little to see, it is recorded where it was the last time, with a warning.
- The saved locations stay as they are. The `_acq.json` says how far the stage followed.
- Each look takes some seconds, in which the imaging laser is on: about 7 times 30 images in the first round, up to 3 times 30 later. Number of images,
  depths and the limit are in the settings under *Drift correction*. A setup without it: `drift: {offered: false}` in its rig file.

**Uncaging at some of the locations by itself**, with a [scan head for the opto laser](#uncaging-and-stimulation-of-single-spines-or-cells):

1. *Go to* the location, and on the Stimulation page set its targets and events.
2. Select the location in the table and press *Take pulses*.
3. In the column *Pulses* enter the rounds in which they are played: `2`, or `2 to 4`. Clear the field to remove them.

As soon as one location has pulses of its own, those of the Stimulation page are not played at the others. With *Follow drift* the targets also
move with what is left of the drift. If the tissue is not recognised in a round with pulses, the series stops, because the light could hit something else.

## Check of every z series

The data viewer checks each z series as soon as it is opened. It takes some seconds, reads only, and waits while anything is recorded. A line above the images
says what was found:

- **The image moves with z:** evenly to one side if the axis of the stage is not exactly that of the light, in jumps if the animal or the stage moves.
  The animal also moves while a depth is recorded. This is **corrected**: all images are shown in line with each other, the ROIs stay on what they were
  drawn on, and the 3D view uses it too. Untick *Depths in line* to see the images as recorded. The files are never changed.
- **Some frames show the depth beside their own,** because the stage had not arrived yet, or the brain moved up or down. In 3D they are used at the depth
  that they show, and are moved onto its other frames, for the brain mostly moves sideways as well. A depth that hardly any frame shows gets what is
  between its neighbours. If it is more than a tenth of the frames, the line is orange: check how firmly the head and the window are held.
- **To look at** (orange): depths with hardly any light, depths with nearly the same image as the one before, lost frames, depths whose movement
  cannot be measured because there is too little to see, or images so dim that a jump of more than 1 µm could be missed.

An even movement is taken out only if all parts of the field show it. What the check cannot know: if most dendrites of a field run obliquely the same
way, they look like a tilted axis and would be made upright. Compare with other recordings of the setup: a tilted axis is the same in all of them. Shifts
below about 0.3 µm during a depth or from one depth to the next, or 0.5 µm through the whole stack, are left as they are, and larger ones too if the images
are so dim that it could be nothing but noise.

Files of Iris do not say the size of a pixel. Until it is known, the check counts in pixels; the button *Size of a pixel* beside it [finds it](#size-of-a-pixel).

## Averaging and deconvolving a z series

Tick **Average each depth** above the images in the data viewer to see the mean of all frames of each depth, lined up with each other, in all channels. The slider, the
arrow keys and the play button then go from depth to depth. Untick it to go through the single frames again.

Press **Deconvolve** to see these means sharpened with the measured [PSF](#psf); *Show without it*, the same button, shows the plain means again, so that both can be compared.
**The file, the traces and ΔF/F do not change.**

*Average*, the number of frames as in the live view, is for single frames: in a z series it stays within a depth and does not line them up.

- Without a measurement it says *No PSF found* and asks if a PSF **inferred from the data** may be used. Better measure the PSF once with beads: z series that were recorded
  before can then be deconvolved, too. A measured PSF always takes the place of an inferred one.
- The inferred PSF is the blur of the thinnest dendrites and axons in the z series, for each channel by itself; its widths are given below the check. It is no measurement: it
  includes the thickness of these processes and what moved while a depth was recorded. In made-up images of thin processes it was within 10 % in z and 20 to 30 % too wide at
  most sideways; if all processes are 1.5 µm thick or more, nearly half too wide. It works for confocal microscopes as well; the z series needs at least 5 depths and has to be
  1.5 times as deep as the blur is long. If there are fewer than 12 thin, bright ones, for example in a dim z series or one of cell bodies, there
  is no inferred PSF, and pyRIS says so. In real z series of the lab it was 7 to 9 µm in z and about 1 µm sideways;
  whether that is the PSF of the microscope, only beads can tell.
- It takes the PSF that the recording names, else the newest one of this setup from before the recording at about its wavelength, else a later one. The tooltip says which.
  To choose another one or to enter the widths, use the 3D window.
- Most of the time goes into reading and lining up all frames: 37 s for 30 depths of 200 frames (750 x 400 pixels) on a computer with 4 cores, of which 2 s for the deconvolution.
- Files of Iris do not say the size of a pixel: the button asks for it once, and can [find it](#size-of-a-pixel). It can be changed in the 3D window.
- Nothing is calculated while anything is recorded; it goes on by itself afterwards.
- A large stack needs a lot of memory: 1.4 GB for 176 million voxels, beside its images. If too little is free, pyRIS says so before it begins.

What it can and cannot do is the same as in [the 3D window](#sharpening-with-the-psf).

## Hologram of a z series

Press **Hologram** above the images in the data viewer to look at any z series in 3D, with all its channels in their colours. It opens in a window of its own and needs
no network and no graphics card. To look for spines use [Spine3D](#spine3d-dendrites-and-spines-of-a-z-series).

- **Turn it:** drag. Right button: move. Wheel: zoom. Double click: back to the first view. *Turn by itself* turns it slowly.
- **Movement in x and y:** *Corrected* takes out the movement of the animal during each depth, and what the [check](#check-of-every-z-series) has found from one depth to
  the next. *As recorded* shows the plain mean of the frames of each depth. If the check still runs, this one is there first.
  Once both were calculated you can switch at once, from the same side: a structure that is
  straight in one and jagged or blurred in the other shows what the movement does. The text at the lower left says how much was found.
- **Deconvolved** takes the blur of the microscope out of the images as far as the noise allows, in x, y and z together ([how](#averaging-and-deconvolving-a-z-series)). It uses the PSF that was measured on this
  setup, or infers one from the images if there is none; the text at the lower left says which one, and its widths. Some of the spread in z stays. The mean images are there first, and once both
  were calculated you can switch at once. It is ticked by itself if *Deconvolve* is on in the data viewer.
- **Downsampled, for a quick view** is on at first: only some frames of each depth are used (600 in all, at least 8 of each depth), evenly over its time. Untick it to use
  all of them, which gives less noise. The present picture stays until then. With 30 depths of 200 frames (750 x 400 pixels) and 4 cores, the first picture came after 2 s, the
  corrected one after 15 s (8 s of it for the check), and that of all frames took 43 s.
- **Show:** *Brightest points* (thin and dim structures), *See-through* (everything along a line of sight adds up) or *Solid* (surfaces under a lamp; the front hides what
  is behind it). What is farther away is darker.
- **Contrast and colours:** each channel has a strip with its histogram. Drag its two limits: what is darker than the lower one is left out, what is brighter than the upper one
  has full light. The curve over it sets the gamma. *Auto contrast* gives the limits that suit most z series; each way of showing has its own, and what you set is kept for it.
- **Colour by depth** gives each depth its colour, in place of those of the channels. **For red-cyan glasses** makes one picture for each eye.
- **Cut into it:** *From the front*, or Shift and wheel, takes away what is nearest to you. *Keep the cut where it is*, then turn the stack to look at the cut from the
  side. *From depth* and *To depth* show only a part of the depths.
- **Control the z-spread:** along z everything looks longer than it is, because the focus of the microscope is about ten times as long as it is wide. Tick this to draw
  z at 10.8 % of its length: then dendrites look round, and the stack can be looked at from the side. It is only for viewing: the data keep their larger spread in z. The value
  was chosen by eye on z series of the lab; it is not measured. The picture says it, with a bar in real µm for z, and a clicked place is the same one. Cells are drawn flat like this: they are thicker than the blur.
- Without it, thin structures are sharpest from above. In densely labelled tissue
  *Solid* shows little more than a crust; use *Brightest points* there, or move the lower limit up.
- **Click a place** to see where it is; the data viewer goes to its depth.
- **Save picture** writes what you see as a `.png` file.

It shows the mean image of each depth. Each channel is brightened by itself: do not compare the brightness of two channels, or measure any, in it. The scale bar holds for the middle of the stack:
what is nearer looks larger. Files of Iris do not say the size of a pixel: enter it on the left. Recordings are only read, and while anything is recorded nothing is
calculated or drawn.

### In a VR headset

**VR headset**, below the hologram, shows the same stack in a Meta Quest 3, on black or in the room around you. The browser of the headset draws it, so no app is needed, no graphics
card in the computer, and nothing is sent to a server elsewhere.

1. Open a z series as a hologram and press *VR headset*. A window shows an address and a code. The headset can load the stack only while this window is open.
2. Connect the headset, in one of these ways:
   - **Network:** headset and computer in the same network. It can also be a router of your own without internet, or a laptop outside the lab's network on which pyRIS opens a copy
     of the recording (*Data viewer* in the start window needs no setup). A computer in several networks lists the address of each: use the one that begins like that of the headset.
   - **USB cable:** press *Connect by USB cable*, then open `https://localhost:8443` in the headset. This needs no network, but the headset has to be in
     [developer mode](https://developers.meta.com/vr/documentation/native/android/mobile-device-setup-quest/), for which Meta asks for a registered developer, and the program `adb`
     (Android SDK Platform-Tools) on the PATH of the computer. Press the button again after the cable was unplugged.
3. Open the address in the browser of the headset. It warns that it does not know this computer, because pyRIS makes its certificate itself: choose *Advanced*, then *Proceed*.
4. Enter the code, then choose *Show it on black*. *Show it in the room* leaves the room visible, dimmed to a quarter; the panel in the headset has a slider for it.

| In the headset | |
|---|---|
| Hold and turn | trigger or grip of a controller, or pinch with a hand |
| Larger, smaller | hold with both and move them apart or together |
| Cut into it | stick up, or *Cut* on the panel; the cut faces you when it begins, then stays in the stack. Stick down takes it back |
| Look inside | lean your head into the stack. What is right in front of your eyes fades, because nobody can look at it with both eyes |
| Turn like a turntable | stick left, right |
| Contrast of a channel | point at the panel on the right and pull with the trigger or a pinch: lower and upper limit in the histogram, gamma, *Auto* |
| Move the panel, put it away | grip while you point at it, or trigger or pinch beside its buttons; *Hide* |
| Movement corrected, deconvolved, z-spread | the ticks on the panel. The computer calculates it, which the panel says; until then the stack stays as it is |
| Other way of showing | A or X, or the panel |
| Back to the start | B or Y, *Back to the start* on the panel, or the button of the headset that brings things in front of you |
| Help, leave | *Help* and *Leave* on the panel. The first time the help is there for a minute |

Contrast and way of showing are the same in the hologram and in the headset: what you set in one is set in the other, and pyRIS keeps it like any contrast that is set by hand. Channels, colours,
depths and a cut of the hologram are seen in the headset about a second later. It shows at most eight channels.
Large stacks are sent with at most 384 points along the longest side and 16 million in all, half as many with more than four channels. The headset shows
72 pictures a second. If it cannot keep up, the stack is drawn coarser until it is smooth, and finer again when there is time; words, panel and frame stay sharp. Fewer channels are faster.

If the address does not open: Windows asks once whether Python may be reached from the network, and somebody with administrator rights has to allow it. Some networks keep Wi-Fi and cable apart.
After ten wrong codes nobody is let in until you press *New code*. **While anything is recorded, nothing is calculated or sent**; the headset keeps what it has loaded,
and its contrast still works there. The hologram follows after the recording. It was tried in an emulated headset only, not yet in a real one.

## Size of a pixel

For a microscope that nobody has measured, or files that do not say the size of a pixel. The window opens with *Size of a pixel* beside the check of a z series, and with *Find the size of
a pixel* in the 3D window, the hologram and the question of *Deconvolve*. It says what is known and which recordings would help most, step by step.

- **From this z series:** an estimate, right within about 20 %. Only the step in z has to be right. The thinnest dendrites and axons show how long the focus is in z. Optics says how wide a
  focus of this length is, and the same dendrites show how many pixels that is. It needs at least 12 thin, bright pieces. How high a pixel is beside its width follows from
  *The scanned field is a square* (on at first; the lines of the flyback count). Turn it off for a field of another shape: then the dendrites have to tell this too, on pieces that run in several
  directions, and the result is right only within about 28 %.
- **From a known move of the stage:** exact to a few per cent. On a setup with pyRIS, [the Stage panel](#measure-the-size-of-a-pixel) does this directly. Else record the same place, then again after a move along x, and after one along y. If the stage was moved along one axis only, the shape
  of a pixel is taken from the estimate, or from what was entered.
- **Use this size** enters it. It is kept for all files that do not say it, for each zoom of Iris by itself (amplitude of the resonant scanner, that of the y galvo, pixels and lines). For a zoom
  without a size of its own it follows from the last one, because the field is as large as these voltages: check it with a move of the stage. *Spine by me* uses these sizes too.

Only beads tell the PSF exactly: page *PSF*.

## Spine3D: dendrites and spines of a z series

The data viewer shows the button **Spine3D** (experimental) above the images when the open recording is a z series. It opens a window of its own.

1. **Images:** the frames of each depth are averaged, after they were moved onto each other in parts of a pixel, and shown in 3D. In dim recordings the
   way of the animal is found from many frames together. Drag to turn, right button to move, wheel to zoom. This needs nothing else.
   *Control the z-spread* below the picture is on at first: z is drawn at 10.8 % of its length, which takes away how much longer everything looks in z
   ([more](#hologram-of-a-z-series)). It works for the whole field of view and for a region. Lengths and volumes in the table and the saved files do not change. Files of Iris do
   not say the size of a pixel: enter it or [find it](#size-of-a-pixel), and check the frames per depth (`FPGA.framesperlayer`) and the step.
2. **Movement with z:** *Move the depths into line* takes out what the [check](#check-of-every-z-series) has found, in parts of a pixel. Untick *Also an
   even shift* if most dendrites run obliquely the same way: then only the jumps are taken out. By how much each depth was moved is in `about.json`.
3. **Everything or chosen dendrites:** choose *Chosen dendrites*, then click on a dendrite in the view from above. It is followed from there to both ends, through all depths:
   straight on where others cross or branch off, until its light is gone. As many as you like. Where the line goes wrong, drag one of its points. A click on the line adds a
   point there, a right click on a point takes it away, a right click on the line all of it. Or draw over a dendrite with the mouse held down: the line then goes over to the
   dendrite beside it. The right button moves the picture, the wheel zooms. *Take back* undoes the last change. *Show them* shows only what is around these dendrites: *To
   each side* in the plane, and 4 µm more above and below, where the focus smears them out. Nothing in front hides them, and only they are sharpened and searched for spines,
   which is much quicker than everything: choose them as soon as the first picture is there. *Change the choice* goes back to add more, *Everything* brings all back.
   *Show them* also keeps the lines for the training of a network that is to find the right way where dendrites cross: what pyRIS had proposed, what you made of it, and the mean
   image of each depth, in `dendrites/` in [the shared folder of Quests](quests.md#the-shared-folder). No network learns from them yet.
4. **Background removed** takes away the light between the dendrites, which comes from other depths: what lies between the bright structures, blurred over 5 µm, is
   subtracted from each depth. Only the picture changes; the network and the saved images have it still.
5. **Images or Model:** *Images* shows the images in 3D with what was found over them. *Model* shows only what was found, as solid shapes: green dendrites and pink spines
   above a flat grey picture of the brightest value of all depths. Everything lies at its real depth there, and is as thick in z as it is wide: its real thickness in z cannot
   be seen, because the focus is longer. The shapes are drawn anew for each zoom, coarsely while you turn. The ticks below the picture hide the grey picture, the
   dendrites or the spines. The strip beside them sets the contrast, the gamma and the colours of the images in both.
6. **Region:** to look for spines choose a small region: draw an ROI in the data viewer, then choose it here. A whole field at the fine pixels that the
   network needs is too much.
7. **Dendrites and spines** are looked for by themselves as soon as the images are there, if there is a network: the one that you choose, or, while the
   field is empty, the newest one that was trained with the answers of the page [Quests](quests.md). Untick *By itself, when a z series is shown* if
   you do not want that; then *Find dendrites and spines* starts it. Click a spine, or its
   row in the table, to see which one it is. Other probabilities can be tried without waiting for the network again.
8. **VR headset** shows the same in a Meta Quest 3, connected [as for the hologram](#in-a-vr-headset): everything, or only the chosen dendrites, which are larger and finer there. A or X, or the
   panel, switches between *Images*, with the dendrites and spines in their colours over them, and *Model*. The window switches as well, and what you change in it is seen in the headset:
   the ticks below the picture, the contrast, *Control the z-spread*. Dendrites are chosen in the window. The model has no grey picture below it there. Of a whole field, thin spines
   are only a few points wide: choose dendrites to look at them. It was tried in an emulated headset only.
9. **Save results** writes a new folder `<recording>_<channel>_3d` (chosen dendrites: `..._3d_dendrites`) beside the other records of the recording: `stack.tif` (never sharpened),
   `stack_sharpened.tif` if the PSF was used, the tables `spines.csv` and
   `dendrites.csv` (spines per µm), and `training_*.tif`: images and masks that can be corrected and used for more training in DeepD3.

Recordings are only read. **While anything is recorded, nothing is calculated or saved**; it goes on by itself afterwards.

### Sharpening with the PSF

The images are sharpened with the [PSF](#psf) of the setup (Richardson-Lucy deconvolution) before they are shown. *PSF* offers the
measurement that the recording names in its `_acq.json`, then those of this setup, then *Inferred from the images*, or widths that you enter; *Not sharpened* shows the
plain images. The plain images are shown first in any case, until the sharpened ones are there.

If no PSF was measured, it is inferred from the thinnest structures, as *Deconvolve* in the data viewer does. That is rather too wide, because it includes
their own size: measure it with beads. The line above the picture says which widths were used.

- The fitted widths in x, y and z are used, as a Gaussian. It is repeated until the result, blurred again, fits the images to within their noise: a dim
  recording is sharpened less.
- Voxels have to be at most 0.6 times as large as the PSF: for a PSF of 3.5 µm in z, depths at most 2.1 µm apart; for 0.55 µm in the plane, pixels of
  at most 0.33 µm, so zoomed in. The window says along which axis nothing is done.
- **The network sees the plain images** unless *Also for the network* is ticked. With made-up dendrites and a small network that was not trained for it,
  more real spines were found in sharpened images, but also more that were none.
- Do not measure brightness in sharpened images. That of the spines in the table always comes from the plain ones.
- In tissue the PSF is wider than that of beads on a slide: then some blur stays. Widths that are too large do harm: they make structures that are not there.

**What to be careful about**

- With stacks of the lab (pixels of 0.27 x 0.54 µm, 2 µm from one depth to the next) the public network `DeepD3_32F` worked best with images brought to
  0.135 µm: roughly 8 of 10 clear spines on bright dendrites, but few of the dim dendrites, and swellings of axons among the spines. This was counted
  by eye in two recordings.
- *Spines from probability* is 0.4 at first. One person judged 147 places in 11 such stacks at which this network sees something: with 0.4, 9 of 10 marks
  were spines, and 8 of 10 of the spines had a mark. With 0.6 as many marks were right, but only 6 of 10 spines had one.
- The network decides what a spine is. Check its spines against the images, and compare only recordings that were treated in the same way.
- The image of a spine is several times longer in z than the spine. Volumes and lengths are those of the image.
- All sizes depend on the size of a pixel. The value of a setup may be an estimate until it was measured.
- Spines cannot be found in images whose pixels are much larger than those of the training: finer pixels calculated from them show nothing new.

### The network

pyRIS runs a network of [DeepD3](https://github.com/ankilab/DeepD3) (Fernholz et al., PLoS Comput. Biol. 2024) without TensorFlow, from an `.onnx` file:

1. On the computer with DeepD3, in its environment: `pip install tf2onnx onnx onnxruntime`.
2. `python tools/deepd3/export_model.py DeepD3_lab.h5 --um-per-px 0.094`, with the size of a pixel of the training (x and y if they
   differ; 0 if it was trained with several: the size in the window is used then). The tool compares the new file with the network.
3. On the computer with pyRIS: `uv sync --extra find-cells-spines` (with the other extras of the setup), then choose the file in the window.

A network that was trained further is exported in the same way and takes the place of the old one. pyRIS trains it further itself, with the answers of
"Spine by me" on the page [Quests](quests.md#the-networks-learn).

DeepD3 itself looks at one plane at a time. pyRIS then joins the planes in 3D: a spine needs a clear peak of probability, two peaks that touch are divided, and
what has no dendrite within 2 µm or does not stick out of it is left out and counted.

**A second look at each mark** is taken if one comes with the network, as with those that were trained with the answers of [Quests](quests.md#the-networks-learn).
The network is then asked again at each of its marks, also where it is only 0.3 sure: in the mirror images of the plane, and in the depths above and below. What it says
there, and how near a dendrite is, together tell how likely a person would call it a spine. *Spines from probability* is then the limit for that: 0.6 at first, and kept apart
from the limit of other networks. The text below the numbers says how many answers it was learned from.
With many marks the search takes about a third longer. One person judged 636 places in 27 z series of the lab. Learned from all tissue but one piece and tried on that piece, each
in turn: of a spine and a mark that is none, the second look was more sure of the spine in 79 of 100 cases, the network alone in 66.

## ROIs of cells, found by themselves (experimental)

The data viewer can look for the cells of a time series. They become ROIs named C1, C2, ... with traces like all others. Press **Auto ROIs (experimental)**
beside the ROI tools, then *Find cells*. Until then only the recording is shown, as it is. The search uses the network that you choose, or the newest one that
was trained with the answers of the page [Quests](quests.md). You can close the window meanwhile: the button says how far it is.

Several searches follow each other, because no single one finds all cells:

- A network of [Cellpose](https://github.com/MouseLand/cellpose) (Stringer et al., Nat. Methods 2021) looks at the mean image, where silent cells are seen
  too; then at the image of the activity, in which each pixel shows how much it goes up and down together with those around it; then at one image made of these
  two and of the brightest moment of each pixel. In that one each pixel is compared with its surroundings, so that dim cells stand out as much as bright ones.
  A network that has never learned from such images (one that comes with Cellpose) is not asked about the last one: it takes too much for a cell there.
- Without a network, pixels that become bright together over the recording are put together, as in [Suite2p](https://github.com/MouseLand/suite2p).

The settings:

- **Network:** the `.onnx` file, see below. While the field is empty, the newest one of Quests is used. If there is none either, only active cells are found.
- **Image:** what the network looks at. *As the network was trained*: as its file says (`--picture` below), or else the mean, then the activity.
- **Diameter of a cell:** in µm, or in pixels along a line if the file does not say how large they are (Iris). *Automatic*: as large as most cells that a
  first look finds.
- **From probability:** lower gives more and larger cells, and more that are none.
- **Also look for pixels that are active together** can be switched off.
- **Found by:** which finds count. What the network sees in the mean image needs no other search, nor does what it sees in the other two, if it is as
  large as a cell. All else that only one search shows is mostly something else (a bouton, a piece of a dendrite, noise), so a second one has to find it
  too. That also holds for most of what the edge of the image cuts. *Two searches*: fewer, but more of them are right. What is darker than its
  surroundings in all images, a cell without the indicator or a vessel, is left out, because its trace would only be that of the surroundings.
  *Any search*: all that was found, these too.
- **ROIs follow the movement of the animal:** see below. Switched off, they stay at one place, like drawn ones.
- **By itself, when a time series is opened:** once this is ticked, the search starts as soon as a recording is shown, if there is a network.

A search replaces the ROIs of the one before (C...); those that were drawn (R...) stay. Not every ROI is a cell: check them against the images before you use
their traces.

- **Show ROI image:** as soon as the cells are found, one image of the whole recording takes the place of the frame, in the channel that was searched: mean,
  maximum and activity together, the image in which cells stand out best. The movement of the animal is corrected in it, and lines that were not searched are
  black. The button hides it and shows it again; it also goes when you press *Play*, go to another frame or change *Average*.
- **Hide outlines:** this image, or the recording, without the ROIs on it. Their traces stay.
- **Click** an ROI to select it: then its corners can be dragged, and Delete removes it.
- **Double click** an ROI to plot its trace alone. While one is plotted alone, a click on another one shows that one. A second double click on it, or a click
  beside the ROIs, brings the other traces back (of more than 40 ROIs, the first 20).

All frames are used for these images, up to 15 GB of a file; of a larger one, as many as that, evenly spread. With fewer frames, cells are missed.

The movement of the animal is corrected for the search and for the traces of the cells that were found, never in the images on screen: the data viewer
shows the recording as it is. How far each frame lies beside the mean image is found out from the frames themselves (one at a time if there is enough
light, otherwise up to 1/8 s of them together; in whole pixels, for all channels alike), and the pixels of a cell are taken from where it was in that
frame. On the images, the outlines of these ROIs go with the animal, so you can see whether they stay on their cells. Drawn ROIs stay where they were
drawn. The cells are shown as soon as they are found, and their traces a little later, when the movement is known. With *Downsample to* 100 % that takes
longest, because every frame is read for it.
Cells that the edge of the image cuts are found too. What the animal moves out of the image does not count for their traces in that frame.
The first lines of a file of Iris, in which the y galvo is on its way back, are not searched.

Recording comes first: the search runs at low priority in a process of its own, which is ended as soon as anything is recorded and starts again afterwards.
Recordings are only read.

### The network for cells

pyRIS has no network in it, because those that come with Cellpose were trained with images under CC-BY-NC. On a computer with Cellpose 3, in its environment:

1. `pip install onnx onnxruntime onnxscript`
2. `python tools/cellpose/export_model.py cyto3 --out cyto3.onnx`, or with the file of a network that was trained further. The tool compares the new file
   with the network, and puts a `.pth` beside it, with which it can be trained further.
3. On the computer with pyRIS: `uv sync --extra find-cells-spines` (with the other extras of the setup), then choose the file in the window.

`tools/cellpose/training.py` trains a network further with the cells that people have marked on the page [Quests](quests.md), and compares the new one with the
old one at places that it was never trained with; with `--turns 4` each place is once kept apart, and the network that stays learns from all of them.

## Opto stimulation

On the page *Stimulation*, module *Opto*, together with [all other stimulation](stimulation.md). This section is for a laser line on the scanner's
board. If the line is on the auxiliary computer, there are no opto controls here, and the Stimulation page says so.

The table is the same as on the widefield setups. Each event has a start time, pulse width, frequency, number of pulses and power.
*Generate sequence* makes events from a list of times or a regular interval.

- **Timing:** the pulses run on the line clock of the scanner. By default there is light only while the scanner turns round, so the
  images stay free of it.
- **Field:** the 637 nm laser has no scan head and lights the whole field.
- **With a scan head** (next section) the page also has targets, drawn or taken from the ROIs, and sequences
  of targets.
  - *Calibrate...* bleaches a grid of spots into a fluorescent slide, finds them in the image and fits the scan head to them.
  - *Check aim* marks the centres of the targets and says how far off they are hit.
- **The image on this page** is the max projection of both channels, overlaid in their pseudocolours.
- **Saved:** pulse times, frames and lines are in `_stim.csv`.

![Opto stimulation of the whole field](screenshots/twophoton_opto.png)

### Uncaging and stimulation of single spines or cells

For new setups: the stimulation laser has two galvos of its own, beside the imaging scanner. It was tried with simulated devices only, so start with the laser
blocked and look at the signals on an oscilloscope.

- **What it needs:** a second NI board with analog outputs, on which the clock of the imaging scanner arrives over a cable or RTSI. The outputs of the
  scanner's own board already follow another clock.
- **Lasers:** one with a TTL input, or any laser behind a Pockels cell or AOM (device *Laser behind a Pockels cell or AOM*). With the latter each event can have
  its own power, and the pulses come from a TTL gate or from the modulator itself.
- **Power** is entered in mW at the sample. For a modulator enter its voltage with the least and the most light, and the power measured there. Power above
  the maximum in the settings is refused.
- **In the dark:** the modulator is at its voltage with the least light, and the galvos are parked, whenever no pulse is due, on Stop, after an error, and if the
  clock of the scanner stops.
- **Targets** are drawn on the image or taken from the ROIs. Several spots can be visited within one pulse.
- **By itself at saved locations:** see [Recording at several locations](#recording-at-several-locations).

Without a second laser, the [imaging beam itself](#stimulation-with-the-imaging-beam) can do it on a setup with two galvos.

Not included: holographic stimulation of many cells at once with a spatial light modulator.

## Imaging laser switched together with the mirrors

For new setups with a Pockels cell or an AOM. **Tried with simulated devices and an imitated NI board only:** block the laser first, and look at the mirrors and the modulator together on
an oscilloscope. In Program settings, **Laser power**: *The board switches it together with the mirrors*. The voltage of the modulator is then played by a board on the clock of the mirrors,
not set by the computer.

| Mirrors | Where the modulator is | How exact | What it allows |
|---|---|---|---|
| Two galvos | an output of the board that moves them | one pixel | dark while the mirrors turn, two lasers in turn, stimulation with the imaging beam |
| Resonant and galvo | a second NI board that gets the line pulse of the scanner | one line | dark while the galvo returns, two lasers in turn |
| MEMS | not possible yet | | |

- **Another power** set during a scan arrives 0.5 s later, during a time series 2 s later (both can be changed): the voltages wait in the board that long, so that a busy computer
  cannot interrupt them. *Stop* does not wait.
- **After an error**, on *Stop*, and when the clock stops, the modulator goes to its voltage with the least light. With two galvos the shutter closes, too.
- The voltages of the modulator are checked against the limits from its data sheet. What is outside is refused.

### The modulator

Named devices, with the numbers of their makers: Conoptics 302RM, other Conoptics amplifiers (302A, 275, 25A), and the AOM drivers of AA Opto-Electronic, Gooch & Housego, IntraAction and Isomet.
Anything else with a control voltage is *Pockels cell or AOM on an NI board*. Before you connect one:

- **Its input.** An output of an NI board gives 5 mA at most. That is 0.25 V into 50 Ω: too little for nearly all of them. Set the input to 1 kΩ if it can be switched, or put an amplifier
  between them.
- **Its voltages** with the least and the most light. Measure them behind the modulator: they depend on the wavelength, and for a Pockels cell on its bias.

### Two lasers in turn

For two wavelengths in one recording. Both lasers go through one scan path, each behind its own modulator on the same board. In Program settings, **Laser power**: *A second imaging laser on the same
path*. The panel Light then has *Two lasers in turn* and the power of the second one.

![Panel Light with the second laser](screenshots/twophoton_two_lasers.png)

- One frame with the first laser, the next with the second: each has half of the frames per second. With a piezo both lasers image a depth before it moves on.
- They are saved as layers in the same file. The layer list, live and in the Data viewer, has the wavelengths.
- pyRIS controls only the modulator of the second laser, not its wavelength or its shutter. Enter its wavelength and its power at the sample in Settings.
- The files say both wavelengths and powers.

What it is good for: two indicators that need different wavelengths, or [FRET without the directly excited acceptor](fret-frap.md#two-lasers-the-acceptor-that-is-excited-directly).

### Stimulation with the imaging beam

Uncaging, two-photon stimulation, or a bleach for [FRAP](fret-frap.md#frap-recovery-after-bleaching) with one laser and one pair of mirrors. It needs two galvos and a modulator as above. Choose
*The imaging laser itself* as the laser for stimulation.

![Page Stimulation with targets for the imaging beam](screenshots/twophoton_imaging_beam_stimulation.png)

- At the time of an event the beam goes dark, moves to the target, gives its pulses, and goes back to the place where the image is by then. Every frame keeps its time.
- **The lines meanwhile are dark in the images.** pyRIS says for how long in all, and saves the times of each pulse and of the dark lines in the `_stim.csv` file.
- **Wavelength:** the one of the images. It cannot be changed while such a recording runs. Uncaging of MNI-glutamate needs about 720 nm, where few indicators are bright: with one laser this is
  a choice between good images and good uncaging.
- **Power** of an event is entered in mW at the sample, so measure the power at this wavelength first. The limit for stimulation holds.
- There is nothing to calibrate: targets are places in the image, corrected for the delay of the mirrors.
- A resonant mirror cannot stop at a target. Such a setup needs a second laser path with its own galvos, as above.

### PMTs with a gate

A gate makes a PMT blind while the stimulation light is on. In Program settings, **Detectors**, give each such PMT the digital line of its gate and the level that closes it, both from its data sheet. The
lines are on the board that gives the light, so they switch with it.

- Closed 10 µs before the light until 10 µs after it. Both can be changed.
- *Closed at most*: enter it from the data sheet. The H11706 of Hamamatsu, for example, allows 10 ms. A longer pulse is refused.
- Some modules are open without a voltage, others closed. pyRIS cannot tell, and refuses a gate without this answer.
- PMTs without a gate stay on. pyRIS says so before a bleach.

## Many targets at once, with a light modulator

For new setups, not tried with a real one yet. A spatial light modulator (SLM) in the path of the stimulation laser splits its beam into one spot for each target (a hologram), so all targets of an
event get their light at the same time. *Hologram* in the Data viewer is something else: a 3D view of z series.

![Page Stimulation with holograms](screenshots/twophoton_holograms.png)

**What it needs:** a stimulation laser of its own (not the imaging beam), and an SLM that is imaged onto the back aperture of the objective. A
[modulator](#uncaging-and-stimulation-of-single-spines-or-cells) for this laser (Pockels cell or AOM) is needed for events with different numbers of targets or powers. Galvos behind the SLM are not
needed; if there are any (*scan head of its own*), they stand still or move all spots together in a small spiral during each pulse (Program settings, **Light modulator**).

| SLM | Connection |
|---|---|
| Meadowlark, 1024 x 1024 (HSP, UHSP) and others with the present Blink library | PCIe card, with the maker's library |
| Hamamatsu X15213 | USB with the maker's library, or DVI as a screen |
| Meadowlark 1920 x 1200, HOLOEYE PLUTO-2.1, and any other one that Windows shows as a screen | HDMI, DVI, DisplayPort |

Before the first use:

1. **Block the light that is not bent** (zero order) in the light path. It stays in the middle and is strong. pyRIS refuses targets nearer than 15 µm to it.
2. Ask the maker whether your laser is within what the SLM stands. pyRIS does not know its power or its pulses on the SLM.
3. Enter the settings in Program settings, **Light modulator**: above all the focal length of the objective divided by the magnification with which the SLM is imaged onto it.
4. Compare the power of one spot with a power meter under the objective, near the middle and at the edge. Far from the middle an SLM is weaker; pyRIS calculates how much from the size of its
   pixels, or uses measured values (`slm.efficiency` in the rig file).
5. Press *Calibrate…* on the Opto stimulation page, with a slide that bleaches. It finds which place of the hologram is which pixel of the image.
6. Go through its checklist on the page Devices (*Try untested devices…*). Until its first checks have worked, pyRIS refuses more than 10 % of the highest power of the laser.

Then draw targets or take them from the ROIs, and put several into one event.

- **Power** of an event is that of each target. pyRIS makes the spots equal, sets the laser so that no target gets more than you entered, and saves what each one got. Two limits hold: for each target
  (30 mW at first), and for all together, the maximum power of the laser.
- **One spot for each target**, at its middle. The size of a target does not count.
- **Depth:** targets above and below the imaging plane are possible once `Real depth / calculated depth` has been measured.
- **From one group of targets to the next** it takes about 1 s in the dark with the first settings; the SLM itself needs 2 to 150 ms. The pattern is changed only between pulses, and a pulse gets light
  only if its pattern is on the SLM. If the SLM is late, the pulse stays dark, pyRIS says so, and the `_stim.csv` file has `light` 0 for it.
- Pulses with the same targets can follow each other as fast as without an SLM.
- The `_stim.csv` file has one row for each target of a pulse.

## Monitor flicker

The monitor in front of the animal is dark while pixels are recorded and lit while the scanner turns round, so its light stays out of
the images.

- *Flicker* runs until you switch it off, also between scans. *Dark* turns the monitor dark.
- The four times (lit, dark, lit, dark) are set as in Iris, or with *Calculate*.
- It does not work together with opto pulses yet, and has not been tried with a monitor.

## Laser power at the sample

Usually measured once on a day of recordings:

1. Put a power meter under the objective.
2. Press *Measure* on the Laser power page. The power goes up in steps of 5 % (the first step can be 20 % at most, to protect the sensor).
3. A Thorlabs meter (the lab has a PM100D) is read directly. With another one, type each reading.

From then on the program shows mW, saves them with every recording, and refuses more than the limit for animals (`power.max_power_mw`,
now 75 mW). With a laser of few and strong pulses there is a limit in [nJ for each pulse](three-photon.md#energy-of-a-pulse) as well. The Imaging page says when the power
was not measured today. The log keeps every measurement with date, time, wavelength and meter.

Outside of the wavelengths that a sensor is made for it shows too little, so pyRIS refuses to measure there. Above 1,100 nm the page asks for these wavelengths, if the meter does not tell them.

## PSF

The point spread function, measured with fluorescent beads of a known size, for a later deconvolution.

It is the last section of the settings.

1. *Show beads* scans a field that is 8 times smaller.
2. *Measure PSF* takes a stack in fine z, finds the beads that lie alone, and fits their width in x, y and z. The size of the bead is
   taken out.

Each measurement is stored at once with its images, its settings and an averaged PSF, as TIFF (opens in ImageJ with its size in µm) and
as `.bin`: see [Files](files.md#psf-measurements). The page lists all measurements and says when the last one was made. The `_acq.json` of a
recording names the PSF that was valid for it.

## Optics

The filters of the microscope: primary dichroic, infrared blocker, splitter, and the emission filter of each PMT. The page shows the
two-photon spectra, a light path with what is lit now, and an assessment of

- excitation at the present wavelength, or at one to plan with
- collection and crosstalk
- how much of the imaging and the opto laser reaches the PMTs

The filters shown at first are an example and are marked as such.

*Ray diagram* is a small optics simulator, here with the laser, the scan mirrors, scan and tube lens, and the PMTs behind the filters of the light path: see
[Optics](widefield.md#optics) of the widefield page.

## Safety

The shutter closes and the scanner parks

- on stop
- on an error
- when no image comes for 3 s
- when the program closes or dies
