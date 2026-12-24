<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/pyris-dark-background.svg">
    <img src="docs/logo/pyris-light-background.svg" alt="pyRIS" width="355">
  </picture>
</h1>

Acquisition and control software across all lab setups: two-photon, widefield, ePhys, fibre photometry and everything else.

One program for all of them. Every device has its own driver, every setup its own folder, and the program finds by
itself which setup it is on and which hardware is there. **Working now: the widefield and the two-photon engine.** The fibre
photometry and ePhys engines are not written yet. Everything has been tested with simulated devices only, on Windows and Linux; nothing on a
rig so far.

**[Screenshot library](https://claude.ai/artifact/5m3kWZwCQPbDZN8vHnHeM8)**: pictures of every page and feature, for widefield and two-photon.

## Setups

| Setup | What | Engine | State | To do |
|---|---|---|---|---|
| rig1-wf-2c | widefield, two pco.edge 4.2, two LEDs (opto laser and galvos taken out for now) | widefield | simulated only until it is rewired: still wired for LabVIEW | [list](rigs/rig1-wf-2c/TODO.md) |
| rig1-wf-optostim | widefield, one pco.edge 4.2 CLHS, 470 and 530 nm, Coherent OBIS with Thorlabs galvos | widefield | simulated only, wiring entered in part | [list](rigs/rig1-wf-optostim/TODO.md) |
| rig1-wf-1c-4x | four widefield setups A to D on one computer, each with a pco.panda, its own USB NI board and a 470 nm LED | widefield, four times | simulated only, wiring entered in part | [list](rigs/rig1-wf-1c-4x/TODO.md) |
| rig2-wf-1c | widefield, one pco.edge 4.2 CL, 470 and 405 nm | widefield | simulated only, planned wiring entered | [list](rigs/rig2-wf-1c/TODO.md) |
| rig2-2p | two-photon, resonant scanner, two PMTs, PXIe-7965R, MCM5000 stage | two-photon | simulated only, hardware to be checked | [list](rigs/rig2-2p/TODO.md) |
| rig4-2p | two-photon, resonant scanner, two PMTs, PXIe-7975R, MCM5000 stage | two-photon | simulated only, hardware to be checked | [list](rigs/rig4-2p/TODO.md) |
| rig8-wf-2c | widefield, two channels on one Photometrics Prime 95B | widefield | planned; simulated only | [list](rigs/rig8-wf-2c/TODO.md) |
| rig4-aux | auxiliary inputs beside rig4-2p, NI board | auxiliary recorder | simulated only, inputs to be checked | [list](rigs/rig4-aux/TODO.md) |
| rig4-vrcontrol | sensor at the ball and analog outputs beside rig4-2p, on the computer of rig4-aux | VR controller | simulated only, sensor and outputs to be checked | [list](rigs/rig4-vrcontrol/TODO.md) |
| rig8-fiber | fibre photometry | not written yet | cannot start | [list](rigs/rig8-fiber/TODO.md) |

## Start

```
uv sync                    # development PC (simulated devices)
uv sync --extra hardware   # rig PC: adds the pco package
uv sync --extra twophoton  # two-photon PC: adds nifpga
uv run pyris               # the program
uv run pyris --rig rig2-wf-1c --simulate   # a certain setup, without hardware
uv run pyris --debug       # every action and command also on the command line
uv run pytest              # tests
```

The command line shows in short what is done (`Stage: moving to a location`); with `--debug` it shows everything that goes into the log file.
Each start of the program writes one in `logs/` of the pyRIS folder: what was pressed, each command with its result or error, what was sent to
the devices, and all messages. Send it along when something went wrong. Old files are deleted.

Python packages come from PyPI through uv (no conda). On a pco setup you also need the pco.sdk with the Silicon Software
(Basler) ME4 Camera Link runtime, and on every setup the NI-DAQmx driver. A setup with a Photometrics camera needs
`uv sync --extra photometrics` and the PVCAM runtime.

A rig PC also needs the lab's private settings: clone the private repository [lab-config](https://github.com/KellerLabFMI/lab-config) beside
the pyRIS folder, or name its folder in the environment variable `LAB_CONFIG`. Its README says how to do that without a login.
Without it the program says so and only runs with simulated devices. See [Private settings](#private-settings).

On the PC of a setup (its Windows name is under `computers` in the setup's file in the lab's private settings) the program selects this setup and
its hardware. On any other PC it offers all setups, with simulated devices.

![Start](docs/screenshots/start.png)

## Setups, devices and drivers

| Where | What it says | Example |
|---|---|---|
| `rigs/<setup>/rig.yaml` | which kinds of devices the setup has, how they are wired, start values | LED 470 is on port0/line2 |
| `devices/<device>.yaml` | one device of the lab: its driver, how to recognise it, the settings that belong to it | pco.edge 4.2: 2048 x 2048, 9.76 µs per line |
| `src/pyris/drivers/<kind>/` | how to talk to a kind of hardware, one file each | `pco.py`, `photometrics.py`, `ni.py`, `obis.py` |
| `src/pyris/rigs.py` | which engine and window a setup type uses | widefield, two-photon |

**Swapping a camera, board or laser** for another one of the lab needs no change: with `hardware: {camera: auto, ...}` the
program tries the devices in `devices/` one after the other at the start, takes the first that answers with the right
name, and uses its settings. If none answers it says so; it never uses a simulated device instead. The highest laser power
is always the lower one of device and setup.

### Private settings

pyRIS holds nothing that could not be public. What belongs to the lab is in its private repository, which has a
`pyris/rigs/<setup>/rig.yaml` for each setup. It is merged over the file of the same name here and may have any of its settings:

| Goes into the private repository | Stays here |
|---|---|
| network folders (`stack_id_folder`, `current_stack_id_file`, `mouse_folder`), Windows names of the PCs (`rig.computers`), save folders | devices, wiring, ports, limits, `ready` |

- `stack_id_folder`, `current_stack_id_file` and `mouse_folder` cannot be changed on the Settings page, and no profile keeps them, once
  the private settings have them. So a new address there reaches every user.
- If the file of a setup is missing, its hardware is not used: the start dialog says what to do. `--simulate` works without it,
  and so does `--config`, which reads only the file it names.
- Passwords and tokens go into neither repository, but into environment variables of the PC. pyRIS needs none today.

`usual_camera` names the camera a setup normally has: it is tried first, and simulated when there is no hardware.

What cannot say who it is has to be entered in `rig.yaml` when it is swapped: LEDs, galvos, shutters and filters, and the
serial numbers of two equal cameras (otherwise nothing tells which one sees which channel).

- **New device of a known maker**: copy a file in `devices/`.
- **New maker**: one file in `src/pyris/drivers/<kind>/` with a class that has its own `driver` name and the methods of
  `engine/camera.py`, `engine/board.py` or `engine/laser.py`; then its file in `devices/`. Nothing else has to be changed.
- **Several setups on one computer** (rig1-wf-1c-4x): a folder for each in the setup's folder, `A/rig.yaml` and so on,
  that says only what is different: camera serial number, board, save folder. See below.
- **New setup**: a folder in `rigs/` with `rig.yaml` and `TODO.md`. With `ready: false` it only runs simulated, so outputs
  whose wiring nobody has entered are never switched.

Settings, profiles, session and galvo calibration made on a setup are kept in its folder and not in git. The filters entered on the
Optics page are in `optics.yaml` of the setup. This file is made at the first change and can be committed.

# The two-photon engine

For rig2-2p and rig4-2p: a resonant scanner, two PMTs read by an NI FPGA card, a tuneable laser, an MCM5000 stage, a piezo and a
637 nm opto laser. 750 x 400 pixels, 2 channels at 60 Hz (that needs the 12 kHz scanner).

`uv run pyris --rig rig2-2p --simulate` shows it with simulated tissue. The window is laid out like the widefield one: same
images with LUTs and pseudocolours, ROIs, ΔF/F or mean traces, live view during a recording, playback and the list of recordings.
What both windows share (top bar, problem strip, profiles, contrast) is described [below](#look).

**Not yet run on a microscope.** The drivers were written from the published version (2020) of the present LabVIEW
program and tested against stand-ins. Both setups have `ready: false`, so they run simulated until the points in the to-do lists of
[rig2-2p](rigs/rig2-2p/TODO.md) and [rig4-2p](rigs/rig4-2p/TODO.md) are checked.

![Recording a time series](docs/screenshots/twophoton_acquire.png)

What differs from the widefield window:

- **Laser and detectors**: PMT 1 (ch525) and PMT 2 (ch610). The channel in brackets also ends the file names; both names are in
  Settings, *Detectors*, and change after a restart. Wavelength and shutter of the tuneable laser, laser power (half-wave plate on a rotation stage, or
  a Pockels cell), gain and on/off of each PMT (its button is green while it is on, like those of the laser shutter and the opto laser), power of the opto laser. Too much power or gain is refused, not reduced.
- **Flip** (Settings, *Image view*): shows the images of both PMTs mirrored, left to right or top to bottom. **Only the view changes, never
  the saved files.** ROIs, thumbnail, playback, the map of the locations and the arrows of the stage follow the view, and "View flipped"
  stands above each image.
- **Optics**: the page of the widefield setups for this kind of microscope: primary dichroic, infrared blocker, splitter and emission
  filter of each PMT, two-photon spectra, a light path that shows what is lit now, and an assessment of excitation at the present
  wavelength (or one to plan with), collection, crosstalk, and what of the imaging and the opto laser reaches the PMTs. The filters
  shown at first are an example and are marked as such.
- **Opto stimulation**: the table of the widefield setups. Each event has a start time, pulse width, frequency, number of pulses and power;
  *Generate sequence* takes a list of times or a regular interval. The pulses run on the line clock of the scanner, by default with light
  only while the scanner turns round, so that the images stay free of it. The 637 nm laser has no scan head and lights the whole field; with
  one (Settings, General; simulated only so far) the page also has targets, drawn or taken from the ROIs, and sequences of targets.
  *Calibrate...* bleaches a grid of spots into a fluorescent slide, finds them in the image and fits the scan head to them; *Check aim* marks
  the centres of the targets and says how far off they are hit. Pulse times, frames and lines are in `_stim.csv`. The image on this page is the max projection of both channels, overlaid in their own
  pseudocolours.
- **Acquisition**: time series, z series, or both (whole stacks repeated, or a time series at each depth), with 1 to 4 piezo
  layers. Start, middle and stop each have a *set here* and a *go to* button. Laser power and PMT gain can follow the
  depth. Long recordings continue in a new file after 5 minutes, or the time you enter.
- **At several locations**: a table under the images with one line for each saved location. Tick those to record at and give each its own
  recording (time series, z series, repeated stacks, or a time series at each depth) with its duration or z start and stop, laser power and
  PMT gain; `15 to 25` follows the depth. z start and z stop are buttons: *Go to* the location, move to the depth, press the button. If the stage
  is not at that location, the program says so and asks first. *Record* sends the stage to one after the other, for as many rounds as you like. Each place gets
  its own stack ID and files, and its `.ini` (and `_acq.json`, if it is on) say which location it is and where it lies.
- **Piezo and lines**: number of piezo layers, amplitude (volts from the first to the last layer) and offset (volts of the first
  layer; with one layer the piezo is off and stands there). Volts outside the limits of the setup are refused. *Line offset* brings the
  two scan directions in line, by hand or with *Measure*, also during live view.
- **Monitor flicker**: the monitor in front of the animal is dark while pixels are recorded and lit while the scanner turns round, so that its
  light stays out of the images. *Flicker* runs until you switch it off, also between scans; *Dark* turns the monitor dark. The four times
  (lit, dark, lit, dark) are set as in Iris, or with *Calculate*. Not together with opto pulses yet. Not yet tried with a monitor.
- **Proportions**: the scanned field of 750 x 400 pixels is shown as a square, less the lines of the flyback: the image is 3.5 %
  lower than wide. The files keep their pixels.
- **Overlay** (above the images): both channels on top of each other in one image, each in its own colour and with its own contrast, in live view
  and while recording. Again: side by side. Off while fewer than two channels are ticked for the recording.
- **Record ticks** (above the images): only the ticked channels are saved. A channel without the tick stays on screen, with
  "Not saving" in grey above its image, and gets no `.bin`, `.ini` or reference image. It shows only what the scanner
  gives now; without live view or recording its image, histogram and traces are empty. The ticks cannot be changed during a
  recording, and all are set again when the program starts. Independent of the on/off button of the PMT.
- **Imaging region**: switched off on rig2-2p and rig4-2p, which always image and record the full field. With `scan.regions: true` in the
  `rig.yaml` it is drawn on the image, and a thumbnail shows it in the full field. Fewer lines are faster.
- **Flyback**: the lines in which the galvo flies back to the top (14 of 400 now) are only in the `.bin` files. They are not shown, and
  not in the reference images; `pyris.flyback_lines` in the `.ini` says how many to leave out in an analysis.
- **Stage**: position of every axis; a relative z that the button beside it sets to 0 anywhere without changing the origin; *Set origin*;
  and saved locations on a map. *Move with pyRIS* opens arrows as on a keyboard for x and y with the rotation beside them, and a pair for fine z
  (at the start 10 µm and 0.2 degrees a step). A small arrow beside a location
  says that it is above or below the present plane. **z is fine + coarse z.** Every *go to* moves x, y and fine z only, never the rotation; coarse z is
  only shown here and is moved at the microscope. To put the objective back after adding water: *keep this z*, lift with coarse z, lower it roughly,
  then *go to* the kept z. The distance that fine z may go by itself has a limit (500 µm).
  **Moving the stage with pyRIS is locked at first** (padlock): use only the physical controller, because both send on the same RS232 line and could garble
  each other's commands. This holds for the arrows, *Go to*, *Move there*, *Calibrate*, z series and recordings at several locations, and a real stage is then not
  connected at all, so its position is not shown. Settings, Stage, *Move the stage with pyRIS* allows it from the next start, once only one of the two can send.
  If the stage moves without an order from pyRIS (control box), it is stopped, and pyRIS moves it again only after *Take control*.
- **Mouse ID** (in Saved locations, then Enter): with it the origin, the saved locations and their reference images come from the folder of the mouse on the
  file server and are saved there, for all setups. pyRIS finds the user's folder; for a new mouse it asks first and then makes one. After the mouse
  was mounted again, find one location with its reference image: all others are then known too. If the mouse was not moved, press *Not moved*.
- **ROIs** drawn on the images (Acquire and Playback) show the activity of cells and are not saved. Click one to select it, move it with the mouse or
  the arrow keys (Shift: by 10 pixels) and delete it with the button or the Delete key.
- **Saved locations**: *Save here* keeps the position of the stage with the image on screen. The list shows the chosen location; it opens to choose another one
  and closes again. *Load* opens what was saved with a recording (`_rois.json` and `_ref_*.png`): its position, its reference image and its locations.
- **Find reference**, for the chosen location: *Measure shift* compares the live image with the reference at depths around the present
  one and says how far x, y and z are off, how much the tissue is turned, and how similar the images are. *Move there* makes
  this move and measures again. If no place is clearly the right one it says so. Once the reference is found, all other
  places of that file (its locations, the other recordings of that mouse and day) can be gone to directly.
  *Calibrate* is needed once: it measures how the image moves with the stage. The button is here only until that was done, later in Settings, *Stage*.
  *Show saved image* shows the image of the location in place of the live one, *Lay over live image* over it, in the colour opposite to that of each channel, so that it
  is white where they agree. *Measure shift* says how to move the stage from here to the best match, and which arrow button does it. With *Then check* beside *Go to*
  this is done after every one. The saved locations are not changed by it.
- **Laser power at the sample**: put a power meter under the objective and press *Measure* on the Laser power page, usually once on a day of
  recordings. The power goes up in steps of 5 % (the first step can be 20 % at most, to protect the sensor). A Thorlabs meter (the lab has a PM100D) is read directly, otherwise you type each reading. The log has every
  measurement with date, time, wavelength and meter. From then on the program shows mW, saves them with every recording and refuses more than the limit
  for animals (`power.max_power_mw`, now 75 mW). The Acquire page says when the power was not measured today.
- **PSF** (point spread function): with fluorescent beads of a known size, for a later deconvolution. *Show beads* scans a field that is 8 times
  smaller, *Measure PSF* takes a stack in fine z, finds the beads that lie alone and fits their width in x, y and z, with the size
  of the bead taken out. Each measurement is stored at once with its images, an averaged PSF as TIFF (opens in ImageJ with its size in µm) and as `.bin`, and all
  settings. The page lists all measurements and says when the last one was made; every recording names the PSF that was
  valid for it in its `_acq.json`.
- **Recording comes first**: live images and traces pause when frames wait to be saved; only the display skips frames. In the
  simulation 40 s at 60 Hz with all processor cores busy lost no frame.
- **Safety**: the shutter closes and the scanner parks on stop, on an error, when no image comes for 3 s, and when the program
  closes or dies.

![Time + z with both channels in one image](docs/screenshots/twophoton_z_series.png)
![Opto stimulation of the whole field](docs/screenshots/twophoton_opto.png)
![A reference found again, with the suggested move](docs/screenshots/twophoton_find_reference.png)

# The auxiliary recorder

For the signals that belong to a recording but are not images: running, visual flow, perturbations and so on. It takes the place of
the LabVIEW program AuxRec, and runs beside whatever starts the recordings (the leader: two-photon or widefield imaging, an EEG
or ephys recorder), on the same computer or on another one. Not yet run on a real board.

    uv run pyris --rig rig4-aux --simulate

![Auxiliary recorder](docs/screenshots/auxrec_record.png)

- It listens to all channels all the time. When "pyRIS start trigger in" rises it records, from 1 s before that moment until 1 s after the
  signal has fallen. Both times are set in the window. The channels are on the Channels page.
  In the `.ach` file the trigger channel keeps its name (`shutter`), because the analysis programs look for it.
- Files: `S1-T<stack ID>.lvd` and `.ach`, as AuxRec wrote them.
- The stack ID is the one of the leader, read from its file (`current_stack_id_file`, see [Stack IDs](#stack-ids)). If there is no
  new number, the recording is kept as `aux_<date>_<time>`, with a message that stays until it is acknowledged.
- Each rise of the signal is one recording, so each file of a long widefield recording gets its own auxiliary file. The seconds
  before and after overlap; nothing is missing between them.

# The VR controller

It takes the place of the LabVIEW program VR_controller: it reads the sensor at the ball and gives running, visual flow and
perturbations as voltages to the computer of the virtual reality and to the auxiliary recorder. It runs on the computer of the
auxiliary recorder. Nothing is saved here. Not yet run with a real sensor or board.

    uv run pyris --rig rig4-vrcontrol --simulate

![VR controller](docs/screenshots/vrcontrol.png)

- Feedback: what the animal runs moves the virtual reality, with perturbations if they are switched on.
- Arm playback: the visual flow of an earlier recording is shown, started by the trigger of the next recording. Feedback follows.
- Its settings go into the `.ach` file of each recording, through a small file that both programs name (`vr_controller_file`).

# The widefield engine

- one or two cameras (pco.edge 4.2, pco.panda or Photometrics Prime 95B): one channel per camera, or two channels on one camera
- TTL-controlled LEDs (up to 1 kHz)
- optional opto laser (Coherent OBIS, or any laser with a TTL input) aimed by a Thorlabs galvo scan head
- one NI board as the master clock for every camera trigger, LED, laser pulse and galvo sample
- LED current sources with USB (Thorlabs DC22) are put into TTL mode at a set current when the program starts

## Look

The window follows the Keller lab GUI guidelines v2.0.0 (KellerLabFMI/lab-standards); the look comes
only from the `labstyle/` folder, an unchanged copy from that repo. From top to bottom:

- **Top bar**: what the program is doing, in words: "Idle", "Live, not saving", "Recording" with the
  file name and a counter of saved frames that goes up, then "Saved" or "Saved with N frames lost".
  On the right how busy the computer is: CPU and RAM in %, each for pyRIS and in brackets for the whole computer,
  MB/s that all programs together write to the drive of the save folder, and the space left there. Drives of cameras with
  folders of their own stand in two rows, from the third on in two columns, at most four. A value turns red at 90 % of the whole
  computer, a drive when it is 90 % full or busy, or cannot be reached; then its name stands before it. Rest the mouse on a number to see
  which drive it is, and more. CPU is of all cores together, as in the Task Manager under Details.
- **Problem strip**: every error and every data problem (lost frames, a refused start, a device
  error, settings that could not be saved) appears here in red and stays until you press Acknowledge. Red always means that
  data are at risk.
- **Main buttons**: Record (the only highlighted button; also during Live, which it ends first), Live, Stop, Snapshot.
- **Pages**, chosen with the icons on the left (rest the mouse on one for its name; the button above them
  or Ctrl+B shows the names): Acquire, Playback, Opto stimulation, Calibration, Optics, Recordings, Devices,
  Settings.
- **Footer**: frames, rate, write queue, dropped frames (counted while recording) and free disk.

- **Acquire**: settings panels on the left (Imaging timing, Channels, Recording region, Recording), all in
  view on a 1080p screen; a text that ends in "…" is shown in full when the mouse rests on it;
  Record, Live, Stop and Snapshot; a tick per channel that decides whether a recording saves it; the
  images; and a strip with the mean intensity of each channel over the last minute (display only,
  from the preview frames). A channel without its tick stays on screen, with "Not saving" in grey above its image, and
  gets no file. It shows only what its camera gives now; without live view or recording its image, histogram and trace are
  empty. Its camera and LED run as before, so the frame rate stays the same; for more speed choose a single channel under
  Channels. The ticks cannot be changed during a recording, and all are set again when the program starts. Snapshot saves the frames on screen as 16-bit PNG in
  `snapshots` in the folder for the details of recordings.
- **Mouse ID** on the Acquire page, one for every setup, empty at every start. Saved, with the open user profile as
  experimenter, under `session` in the `_acq.json` of a recording, if that is switched on in Settings, *Storage*;
  two-photon recordings have the mouse in their `_rois.json` too. Recording without a mouse ID asks first.
- **Recordings**: today's recordings with their status. *Settings, Display, Session details and notes* (off by default) adds a form with
  experimenter, project, experiment, awake or anesthetized and notes, and a note for every recording on the Acquire page.
- **Copy button** beside every stack ID (top bar, overview of several setups, lists of recordings, open recording in Playback): copies the
  number alone, for your notes. For a recording in several files the top bar copies the IDs of all of them, "350012, 350013".
- **Files of another mouse**: loading a `_rois.json` warns when its mouse is not the chosen one or either is missing (two-photon).
- **Devices**: a card per camera, the board, galvos, laser, LEDs and shutters with address and
  status; Connect all; the log with INFO, WARN and ERROR. **Test outputs** switches every light
  source, shutter and trigger line by hand to check the wiring, and moves galvo X and galvo Y on a sine
  (amplitude and frequency beside them). All of them go off when you leave the page or start
  Live or a recording.
- **Rigs without opto stimulation or with one camera**: Settings, General ("Opto stimulation is on this rig") and
  Settings, Cameras ("Camera 1 is on this rig"), then restart. The pages and choices that need them disappear.
- **Opto line on the imaging board or on the auxiliary board**: Settings, General ("The opto stimulation line is on"), for all setups with
  opto stimulation, then restart. On the auxiliary board pyRIS leaves the laser alone, and its opto pages are grey and say so.
- **Settings**: a side list (General, Cameras, LEDs, Laser, Galvo, Board, Shutters, Storage,
  Display) with Restore defaults, Cancel and Apply. Applied sections are kept in
  `settings.yaml` in the setup's folder, which is read over `rig.yaml` at start (so the comments in
  `rig.yaml` stay). A setting that belongs to a device is grey: change it in `devices/`. Storage and Display apply at once; device settings after a restart.
- **Profiles**: at every start the program asks which user profile to open. A profile holds all settings
  (imaging, channels, folders, colours, devices, optics, experimenter), as one file in `profiles/` of the setup.
  The profile button in the top bar updates it, saves the present settings under a new name, or changes to
  another profile (the devices are then opened again). Closing asks when settings were changed. Mouse ID,
  notes and the stimulation plan are never part of a profile. `uv run pyris --profile NAME` skips the question.
- **Logo**: at the start the iris of the logo turns open for about a second, at the end it turns closed. A click skips it.
- **Starting**: once setup and profile are chosen, a checklist shows that every device has answered and every output is in its
  start state: lights and lasers off, shutters closed, LED drivers in TTL mode. It moves no stage and opens no shutter. If all is
  well it closes by itself after 2 s; if a step failed it stays, with what to check, and the main window can be used beside it.
- **Closing**: a checklist shows every step of the shutdown: settings kept, files closed, lights and lasers off, shutters
  closed, every device released. Green: done and confirmed. Red: failed, with what to check. If all is well it closes by
  itself after 2 s; if a step failed it stays until you close it.
- **Windows of their own**: a right click on an image, a plot or a panel offers Detach, and so does one on a page in
  the list on the left. Any number of them can be out, in any size, maximised or full screen (F11, Esc goes back), on any
  monitor. The arrow into the frame, or closing the window, returns it to its place. Windows that come close snap to each
  other or to the main window. The profile keeps which ones are out, where and on which monitor, and opens them there again.
  If that monitor is missing, they open on one that is there.
- **Long recordings** are split into files of 5 min (Settings, Storage), each with its own stack ID, without a gap
  between them. If a finished file has an error or more than 1 % lost frames, the recording ends. Finished files can
  be played while the next ones are recorded; playback pauses whenever the recording needs the time.
- **Disk speed**: this PC's drive D: writes 1.0 GB/s for as long as you like (measured with 20 GB files). Two full-frame
  cameras at 100 Hz make 1.67 GB/s; the rest waits in memory and is written after the end ("Writing to disk"). Fine for
  short recordings, but memory fills up in long ones, so Acquire warns. The 1200 x 1108 region at 100 Hz
  (530 MB/s) and both alternating modes are well below the limit. Settings, Storage, "Speed of one drive".
- **Contrast**: drag the two edges on the histogram for black and white, and the handle on the curve between them for the
  gamma (up brightens dark parts, double click for a straight curve). The histogram always shows all possible values; the
  magnifier beside "Full range" zooms it to the limits, which also makes room for the handle if they are close together. With "Auto contrast" (on at the start) the image follows its
  brightness all the time; the limits drawn in the histogram move only when they are off by more than 8 % of its axis. Dragging a limit switches it off. Display only.
- **ΔF/F images**: Playback, Images, "ΔF/F" shows every pixel divided by its median over the recording (baseline 1).
- Settings, Display: show playback when a recording has ended (off by default).
- Stop during a recording asks "Stop recording?" first (Keep recording, or Stop recording).

There is one look, the lab style (dark grey, sky-blue accent, Source Sans 3 and JetBrains Mono, which
come with `labstyle/`). To change it, change it in the lab-standards repo and copy the folder again;
never edit `labstyle/` here. Images are shown in the colour of their channel (ch525 green, ch610 red), chosen with the colour button beside the histogram.

![Acquire while recording](docs/screenshots/acquire_rec.png)
![Playback with regions and traces](docs/screenshots/playback.png)
![Playback as ΔF/F images](docs/screenshots/playback_dff.png)
![A problem stays until acknowledged](docs/screenshots/problem.png)
![Recordings](docs/screenshots/recordings.png)
![Devices](docs/screenshots/devices.png)
![Settings](docs/screenshots/settings_1_cameras.png)

`uv run python tools/screenshots.py` makes these and pictures of all other pages, with simulated devices (all in `data/screenshots`).
With a folder behind it, the pictures go only there; `--parts` takes some of them. The [screenshot library](https://claude.ai/artifact/5m3kWZwCQPbDZN8vHnHeM8)
shows them all.

### Several setups in one window

rig1-wf-1c-4x is four setups in one. "All setups" shows them side by side: tick the ones to use, then Record, Live or Stop
acts on all of them. Record starts all ticked setups or none, so a missing camera or a full disk is told before the first
one runs. Each setup also has its own page, the usual window, with its own settings, mouse, profile and playback, and can
be started and stopped there while the others run.

"Copy settings" gives the Acquire page of one setup (timing, channels, region, duration) to the other ticked
setups. Save folder, mouse ID, note and the other pages stay as they are, and the last copy can be undone.

If a region was copied, a box of its size appears on the image of every ticked setup: drag it to its place, then press "Use
these regions" (or Record). Live shows the whole sensor meanwhile. "Move regions" does the same at any time. The size of a
region is changed on the page of a setup. The contrast column beside each image is the one of the setup's own page.

The line at the bottom of each setup shows the progress of its recording: frames written, dropped frames (red as soon as
one is lost) and frames waiting to be written.

Below each image: the free space on the drive of that setup, how long it lasts, and the save folder. Setups that save to
the same drive share it, so the time counts all ticked setups. The line at the top is for all ticked setups together.

Each camera has its own files with its own stack ID, in its own folder (`data/A` to `data/D`).
Each setup has its own board, so they start within about a second of each other but do not share a clock.

![Four setups](docs/screenshots/four_setups.png)
![Moving the regions](docs/screenshots/four_setups_move.png)
![One of them](docs/screenshots/four_setups_one.png)

## What it does

| Feature | Where |
|---|---|
| Exposure, frame rate, binning 1x1 / 2x2 / 4x4 | left panel, "Imaging timing" |
| Enforce exposure or frame rate; the other one is set to its computed maximum | "Exposure" or "Frame rate" in "Imaging timing" |
| Simultaneous, minimal-crosstalk and sequential modes, with a to-scale timing diagram | "Mode" |
| Recording ROI drawn on the live image, snapped to what the camera accepts | "Recording region" |
| Live view with the real timing (board-triggered, LEDs alternating) | Live |
| Images keep updating while recording, or not | Acquire, Recording, "Live view" |
| Play a finished recording, plot the mean of drawn ROIs (rectangle, circle, polygon) | Playback (also opens older .wid files with Open file) |
| Recording to the lab `.wid` / `.wii` format, no frame drops, checked by the camera frame counter | Record |
| Compressed copy in the background (never slows acquisition; off unless chosen), or afterwards | Settings, Storage |
| Opto targets (point, circle, rectangle) drawn on the camera image on the Opto page: live frame, or a max / mean projection of the last seconds (Hold keeps it while placing) | "Opto stimulation" page |
| Stimulation sequence planned before the start: times, targets, pulses, power, repeats; sequence generator (sequential or random blocks) | "Opto stimulation" page |
| Digital output high while a recording acquires, low once it is complete (or stopped) | `board.acquisition_active_line` |
| pyRIS start trigger out, for the auxiliary computer: high during a recording, with a 10 ms drop before each new file | `board.recording_trigger_line` (port0/line6) |
| Every output switched by hand to test wiring and light sources | Devices page, "Test outputs" |
| Galvo calibration with a fluorescent slide: galvo volts ↔ camera pixels, plus camera-to-camera registration | "Calibration" page |
| Click on the image to aim the galvos; test pulse on a target | both pages |
| Channels: separate cameras (one channel each), a single channel, or one camera with LEDs multiplexed frame by frame (one .wid per channel, with a warning about the shared emission filter) | left panel, "Channels" |
| Optics: filters and dichroics of each microscope (bands, edges, blocking, or measured CSV), light paths per LED and camera, fluorophore / opsin spectra (built-in approximations, measured ones from FPbase, or an imported CSV) and an assessment of excitation, collection, crosstalk, excitation and laser bleed-through, and opsin activation | "Optics" page, `optics.yaml` of the setup |
| Light-path diagram of the microscope, drawn upright, with draggable elements saved per microscope (beams in the colour they carry, transmission curve on each element) and a spectrum explorer to overlay any dye, LED, filter, camera path or the laser, linear or log; "Find on FPbase…" searches the proteins and dyes of [fpbase.org](https://www.fpbase.org) and adds their measured spectra, which are kept in `config/spectra` for use without internet; a click on a name in a legend hides or shows its curve | "Optics" page, "Light path" and "Spectrum explorer" |
| The light path follows the hardware live: LEDs on or pulsed, laser armed or firing, shutters open or closed (optional automatic or manual shutters on board lines), cameras live or recording | "Light path", `shutters:` in `rig.yaml` |
| Lab GUI style (`labstyle/`), state in words in the top bar, problem strip | whole window |
| Pseudocolour for each channel (default ch525 green, ch610 red), the same in live, recording, playback and opto; the recording ROI fills the view, with one grey full-frame thumbnail for all channels at the bottom right | colour button beside the histogram |
| Mouse ID saved with every recording; today's recordings | Acquire page; Recordings page |
| Every frame matched to the trigger that started it, from the cameras' exposure outputs counted by the board: an ignored trigger or a lost frame gets a marked blank frame, so frames keep their time and multiplexed channels never swap | `board.camera_exposure_in` |
| Cameras without a trigger input: the camera runs at its own rate, and its exposure output switches the LEDs through the board, frame by frame. Not with sequential mode or opto stimulation | Settings, Cameras: Frames are started by (`board.frames_started_by`) |
| Device status and the log | Devices page |

## Imaging modes

Times are per camera; the frame rate is the rate of each channel.

- **Simultaneous**: both cameras exposed together, both LEDs on together. Fastest.
- **Minimal crosstalk**: cameras (or the two LEDs on one camera) alternate. The exposure you set is the
  time the LED is on and the light every row integrates: 9 ms means the sample is lit for 9 ms per
  frame. The LED fires while *all* rows of its camera are exposing, so the camera's own exposure time is
  set longer automatically (exposure + readout). A guard time (default 1 ms) separates one LED switching
  off from the next camera starting. No row of either camera sees the wrong LED and every row gets the
  same light. Cycle = 2 x (exposure + readout + guard): 9 ms on the 1200 x 1108 ROI gives 32.4 Hz per
  channel, full frame 25 Hz.
- **Sequential**: LED on, one guard later its camera exposes, LED off when the camera's last row has
  finished; at that moment the other LED switches on, and so on. The exposure you set is the camera
  exposure and the light every row integrates. Cycle = 2 x (guard + exposure + readout), so the frame rate
  is the same as in minimal crosstalk, but the sample is lit longer: 15.4 ms instead of 9 ms per frame
  on the 1200 x 1108 ROI. The LED must be steady while it is on.

Which one to use:

- **One channel**: Simultaneous with the LED on continuously. The alternating modes only cost frame rate.
- **Two channels**: Minimal crosstalk. It gives the least light on the sample for the same signal, and all rows
  see the same moment.
- **Two channels with a lot of stray light** (screens, room light): Sequential. The camera collects for a shorter
  time (9 instead of 14.4 ms on the 1200 x 1108 ROI), so less background. The sample is lit about 70 % longer.
- **Two channels faster than alternating allows**: Simultaneous, if a control with one LED at a time shows that the
  other channel stays dark.

The pco.edge 4.2 is a rolling-shutter camera: its rows start one after the other, over the readout time
(about 5.4 ms for 1108 rows, 10 ms for the full chip). All rows expose together only for
exposure − readout, so in minimal-crosstalk mode the LED is lit for that long. A shorter ROI height
reads out faster and gives more light. Full frame needs an exposure longer than 10 ms in this mode.

# Files of all setups

## Stack IDs

Every setup takes its numbers from one folder on the NAS, `stack_id_folder` in the setup's file in the lab's private settings:

```
<folder>/350/350000.json ... 350999.json
<folder>/351/351000.json ...
```

- Taking a number is creating its file, which the NAS allows only once per name. So no two setups get the same number, and
  no lock can be left behind. The file says which setup, computer and user took it, and when.
- The numbers start at 350000 (`stack_id_first`, the same for all setups) in an empty folder. **Never delete these files**, or numbers are given out
  again. All setups must use the same folder, not synchronised copies of it.
- pyRIS does not make the folder itself. If it cannot be reached, or does not answer within 15 s, no recording starts. There
  are no spare numbers on the computer for that case yet.
- A number that was taken but not used stays unused.
- Without a folder, and always with simulated devices, pyRIS uses **test numbers** from 1 on, only for that computer
  (`data/stackid_test`). The Acquire page then says "Test stack IDs".

**For an auxiliary program that records along** (`current_stack_id_file`, by default `data/current_stackid.json`, one per
setup): the stack IDs of the running recording, one for each of its files so far.

```
{"stack_ids": [350000, 350001], "recording": "S1-T350000", "setup": "rig1-wf-2c", "written": "2026-12-22T22:31:04.512+01:00"}
```

The first number is there before the start trigger rises for the first time, each next one before it rises again. So
the n-th rise belongs to the n-th number. `written` tells a new file from that of an earlier recording. An auxiliary
program should open the file only briefly. If it cannot be written, the recording goes on with a warning.

## Output files

All files of one recording share the name `S1-T<stackID>`. The save folder of the Acquire page gets only the movies with their settings
(`.wid` and `.wii`, or `.bin` and `.ini`), and what is switched on in Settings, *Storage*: a file with all details (`_acq.json`, off by default) and
the compressed copy. Everything else is in the folder for the details of recordings (`records_folder`; Settings, *General*),
by default `data/records` in the pyRIS folder, in subfolders of 1000 stack IDs: `data/records/350/S1-T350012_rois.json`. Playback finds it from
the name of the movie. Recordings from before keep these files beside the movies and are read as they are. The folder is on this
computer only: include it in the backup, or enter one on the file server.

Widefield:

| File | Content |
|---|---|
| `_ch525.wid`, `_ch610.wid` | movies, byte-for-byte the existing lab format (`load_wid_data` reads them); pco BCD time stamp in the first 14 pixels (pco cameras only; a Prime 95B has none) |
| `_ch525.wii`, `_ch610.wii` | settings, existing keys first, then mode, binning, LED, readout, trigger offset, frames saved |
| `_chXXX_frames.csv` | only when frames were lost. Per frame: camera counter (gaps = lost frames), arrival time, and whether it is a blank one in the place of a lost frame. A window warns of lost frames after the recording |
| `_acq.json` | only if switched on in Settings, *Storage*; beside the movies. Everything: schedule, ROI, board clock, devices, result of the frame checks |
| `_stim.csv` | every laser pulse: time, target, galvo volts, power, and the frame of each camera |
| `_opto.yaml`, `_galvo_calibration.yaml` | the stimulation plan and calibration used |
| `.h5` | lossless compressed copy beside the `.wid`, verified against it. Only if it is switched on in Settings, *Storage*; the Acquire page then says so |

Two-photon (one pair of `.bin` and `.ini` per channel, the format of the present program):

| File | Content |
|---|---|
| `_ch525.bin`, `_ch610.bin` | movies, with the lines of the flyback |
| `_ch525.ini`, `_ch610.ini` | settings, existing keys as before; those of pyRIS start with `pyris.`: also the stage position, the location if it was one of several, and whether the view was flipped (the pixels in the file never are). At the end a block with all settings of the scan, `pyris.scan.*`: region, rates, layers, gains, laser power, and for a z series its depths with the power and gain at each. In MATLAB: `ini = readini(file); ini.pyris.scan` |
| `_acq.json` | only if switched on in Settings, *Storage*; beside the movies. Everything: plan, changes during the recording, depths, laser power and gain, stage positions, devices, result of the frame checks |
| `_frames.csv` of each movie | only when frames were lost: which ones. A blank frame is in the place of each, so the times stay right. A window warns of it after the recording |
| `_rois.json`, `_ref_ch525.png`, `_ref_ch610.png` | saved locations and stage position; the mean image of each channel (and piezo layer) as 16-bit PNG |
| `_stim.csv`, `_opto.yaml` | only with opto stimulation: every pulse with its time, frame and line; the plan |

While a recording runs, two-photon or widefield, the numbers of lost frames are also in a temporary file, `data/lost_frames/S1-T<stackID>.txt` in the pyRIS
folder (widefield: one per camera, `..._camera0.txt`). It is deleted once the recording is complete. One that is still there is from a recording during which the program or the computer
was cut off; if it is empty, no frame had been lost until then.

A PSF measurement has a folder of its own, `data/psf/<date>_<time>` (Settings, *PSF*): `psf_measured.tif` (average of the beads, still with the
size of the bead in it), `psf_fitted.tif` (the fitted Gaussian, without it), `stack_<channel>.tif` (the raw images) and `psf.json`.
The two PSFs are also there as `.bin` with an `.ini`, one frame per depth, for `load_bin`: whole numbers, which divided by `pyris.scale` give the values of the TIFF. `psf_log.csv` beside
them has one line per measurement.

Measured laser powers are in `data/laser_power` (Settings, *Power meter*): one `.json` per measurement, and `laser_power_log.csv` with a line for every
reading: date and time, wavelength, percent, mW.

Compress widefield movies afterwards, or restore a `.wid`:

```
uv run pyris-compress D:\RawData\<user>\SM_260818_001 --codec zstd
uv run pyris-compress --to-wid file.h5
uv run pyris-compress --plugin-path     # folder for MATLAB's HDF5_PLUGIN_PATH (zstd codec)
```

Design notes and the rationale for each choice: [docs/specification.md](docs/specification.md).

# Licence

MIT, see [LICENSE](LICENSE). In `labstyle/` are the fonts Source Sans 3 and JetBrains Mono (SIL Open Font License 1.1) and icons of
Phosphor (MIT); their licences are beside them. PySide6 (LGPL v3) and the drivers of the devices are not part of this repository.
