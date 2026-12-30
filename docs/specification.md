# pyRIS: design of the widefield engine

Version 0.1, 19 December 2026. Built from Shreyas's request; structure follows the lab's FiberQuest
(KellerLabFMI/i-fiberquest), which was used read-only as a reference.

Status: everything runs and is tested with simulated devices. Nothing has run on the rig yet; the
places to check there are marked `CHECK` in the code and listed in section 9.

## 1. Hardware

| Device | Role | Control |
|---|---|---|
| 2 x pco.edge 4.2 CL | one camera per emission channel (ch525, ch610) | `pco` Python package, fifo recorder, trigger mode "external exposure start & software trigger" |
| 2 x LED | excitation, one per camera | TTL from the board, high = on, up to 1 kHz |
| Opto laser (OBIS or other) | stimulation | TTL from the board; power over USB (OBIS) or analog output |
| Thorlabs galvo scan head | aims the laser | 2 analog outputs of the board |
| NI X-series board | master clock | `nidaqmx`; AO task + DO task (port0) on the AO sample clock |

## 2. Architecture

```
GUI process (PySide6, pyqtgraph)          engine/ has no Qt; usable from scripts
  └─ Engine: planning, laser over USB, job control, result files
       ├─ camera process 0: read thread → queue (≤4 GB) → write thread → .wid ; newest frame → shared memory
       ├─ camera process 1: same
       ├─ board process: streams the Generator to the board in chunks (no regeneration)
       └─ compression processes (optional, low priority): follow the growing .wid → .h5
```

- Raw data first: cameras and file writing are in their own high-priority processes; the display only
  reads the newest frame from shared memory and may skip frames. A busy GUI cannot cost frames.
- The pco driver FIFO (2000 frames, `sensor.fifo_frames`) and the write queue (4 GB per camera) absorb short disk stalls. Each of them is
  at most 15 % of the memory that is free when it is made, because pco's library takes all memory for its images at once (2000 full frames are 17 GB). The pco image counter in each frame's time stamp is checked for gaps; the result is in
  the `.wii` and `_acq.json`, and shown after the recording. `_frames.csv` is written only if frames were lost (`engine/lostframes.py`),
  also for a camera that runs at its own rate: the auxiliary recorder has its exposure output.
- The save folder gets only `.wid` + `.wii` or `.bin` + `.ini`, and what is chosen in Settings, *Storage*: `_acq.json` with all details
  (`storage.save_details`, off by default) and the `.h5` copy. **Wherever this document says that something is in `_acq.json`, it is only
  saved if that is on.** Without it the program still shows mouse (two-photon, from `_rois.json`), frame counts and blank frames; session details, devices, changes during
  a recording, the frames of each depth and the full result of the frame check are then kept nowhere.
- Everything else about a recording (`_frames.csv`, `_stim.csv`, `_opto.yaml`, calibration, `_rois.json` with its images, snapshots) is in
  `records_folder`, in subfolders of 1000 stack IDs (`engine/files.py`), so it is found from the name of a movie, also if the movie was moved.
- `_framelog.csv` (`storage.frame_details`, off by default, on in `newrig.empty`; `engine/framelog.py`): a row for each saved frame. Writer threads only append a note
  to a list; a thread of its own makes the rows and writes them every 0.5 s. Two-photon: the acquisition process sends number, end and lost scans of its frames in
  batches, and the engine joins them with the time-stamped answers of the devices (`Link.readings`, `twophoton/framedetails.py`). Widefield: in the camera
  process (`recorder.FrameDetails`). Fiber recordings have the times of every image in `_aux.h5`. `framelog.add_table` puts it into an open NWB file as `TimeIntervals`.
- While a recording runs, Python's search for unused objects is off in the camera processes, and online compression
  leaves the disk alone for 10 s whenever more than 4 frames wait.
- After Stop or at the end, a camera that still writes waiting frames says so four times a second. The engine gives up a
  camera only after 15 s without a word, and closing the program waits for the files.
- Only what a setup needs is loaded: the drivers of its devices, the opto and calibration pages with `hardware.opto`, the
  compression with online compression, the FPbase search when it is opened (`tests/test_recording_first.py`).
- Every device has a simulated version with the same interface.

## 2a. Setups, devices and drivers (rigs.py, drivers/)

- The setups of the Keller lab are in `keller-lab-setups/`, divided like the folder `pyris` of a lab-config. Their place for the program stays `rigs/<setup>/`: `config.shipped` gives the file
  that is read, `config.rig_files` lists both folders, a file in `rigs/` wins, and everything that is saved goes to `rigs/<setup>/`.
- Merged in this order, later wins: `DEFAULTS` → `rigs/<setup>/rig.yaml` → the lab's private settings, one file per computer with sections for its parts (`read_private`; see `setups-and-devices.md`) → `settings.yaml` and `session.yaml` (or the
  profile) → the settings of the device in use from `devices/`. Exception: `laser.max_power_mw` is the lower one.
- **Enforced settings** (`enforced.py`, section `enforce` of the lab-config): entered last, in `config.apply_lab`, listed in `cfg["_enforced"]` and in `cfg["_lab_formats"]`, by which
  `labformats.fixed` locks inputs and profiles leave them out. `enforced.allow` refuses every change in `save_overrides`, and before that wherever a change counts at once. A device file still says
  what its device is. Limits (`AT_MOST`, `AT_LEAST`, `RANGES`) are not locked: the stricter of two counts (`within`), so a new limit is entered there. What windows change by themselves is in `enforced.CHOSEN` and cannot be enforced: a new section of that kind is added there.
- **Signed lab-config** (optional, `signed-lab-config.md`): `lab_signing.py` (Ed25519, lists of admins that sign each other), `lab_trust.py` (the list that only an administrator of the computer
  can change; if it exists, signatures are checked), `lab_shared.py` (takes over only what is signed and not older) and `lab_admin.py` (what an admin does). `config.private_folder()` is then the last signed version,
  told to all processes by an environment variable. The same file fixes the folder of lab-config (`config.FIXED`): then `shared.json` and `LAB_CONFIG`, which every user can change, do not count, and a settings file outside
  `rigs/` opens only with simulated devices. The version in use is checked again before a setup opens (`lab_shared.look_again`). A missing or wrong signature never keeps a setup from recording: the administrator's file holds a whole signed version.
- `drivers.connect` opens a device where it lives (camera and board in their processes, the laser in the engine) and
  reports which one it is; the engine then applies the same settings, so both sides plan with the same numbers.
- `Driver.check_identity` compares the device's own name with `match` before anything is set on it.
- `auto` never ends in a simulated device. A laser that is missing is a `MissingLaser`, which refuses everything.
- The NI board is taken under another name than `board.device` only when its model is defined (`match`) and it is the only
  one of that model: the outputs of another board may belong to another program.
- An LED with `driver` in the rig file has a current source that is set over USB (`engine/led.py`, `drivers/led/dc22.py`). After
  the board has opened (its lines are low): output off, TTL mode, `current_percent` of the lower one of the LED's own limit
  and the limit set in the source, output on, everything read back. Not the DC22's MOD mode: there the voltage sets the
  current (2 A/V), so the board's 5 V would give the full limit.
- Before each live view and recording the source is read again. Another mode is put right; a current changed with the knob
  stays, with a warning. If it does not answer, that start is refused once; then it counts as set by hand. While something runs it is never
  asked. Its state is saved as `led_sources` in `_acq.json`. When the program closes, its output goes off.
- COM ports are not probed. Only a port whose USB description names the laser is opened.
- `hardware.usual_camera` (with `camera: auto`): tried first; its sensor is used for planning until a camera has answered,
  and for the simulated one. Every camera file sets the same keys (tested), or they go back to the defaults, so nothing of the last camera is left.
- The NI board is refused at the start if it cannot play digital lines from a hardware clock (`do_max_rate`).
- Two cameras of different models are reported as an error: the timing is computed for one sensor.
- `rig.engine` chooses engine and window (`ENGINES` in `rigs.py`), so another kind of setup does not touch this engine.
- Settings that a device brings along are not stored in profiles and do not make a profile "changed".
- **Untested devices** (`Device.words`, `drivers.untested`): without `tried: true` in its file a real device is called "untested" where it is chosen or listed. If a setup uses one, the
  startup checklist gets a line for it and the log a warning. The line stops nothing. Simulated devices are never in it.
- **First use of an untested device** (`engine/firstuse.py`, `drivers/checks.yaml`, `gui/firstuse_window.py`): `drivers.connect()` gives a stage, manipulator, laser or power control without `tried: true` a
  `first_use` limit before it is opened. The base classes ask it at each order and refuse, never clip, what is above `most` of the checks that have not worked yet. The answers count for one state of the driver:
  its code, its wiring and its scales. The window sends nothing to a device but Stop. See [Untested devices](setups-and-devices.md#untested-devices).
- **Stages on a COM port** (`drivers/serial_stage.py`): motor numbers, travel and counts per µm have to be entered, else the port is not opened. If a move is refused or an answer is missing, all axes
  are stopped. None is ever sent home from here. `ZERO_BY_HAND`: can somebody give the controller a new zero at its panel? Then the zero has to lie away from the travel, as with the MCM5000
  (`zero_too_near`). It is false only where the maker's manual rules it out (MPC-200, MCM3000, KDC101, Zaber).
- **Hamamatsu and Andor cameras** (`drivers/pylablib_camera.py`): each value is read back after it was set. A region, exposure or frame rate that the camera cannot do is refused instead of
  taking the nearest one, and so is a camera that reads more slowly than the settings say, because then the light of one channel would fall into the images of the other. The counter starts
  at 1 in each recording; with Hamamatsu it has the gaps that the stamp of the camera shows. Andor's driver does not say which images are gone when its memory is full: the recording ends with an error then.
- **Thorlabs cameras** (`drivers/camera/thorlabs.py`): own calls of the maker's library, because those of pylablib need numba. The same checks (`drivers/checked_camera.py`).
- **Basler and FLIR for imaging** (`drivers/camera/genicam.py`, on `drivers/genicam.py`, which the behaviour cameras use too): FLIR puts its 12 bits at the upper end of 16. They are moved down, and
  every image is checked for bits below them, so that nothing is lost and no calculation in the camera goes unseen.
- **`sensor.bits`**: how many bits of a pixel the camera uses, 16 for most. `pixel_bits(cfg)` takes the chosen modes into account. `Bits_per_pixel` is in the `.wii` only if there are fewer than 16.
- **Modes of a camera** (`sensor.modes` in its file, `sensor.chosen` in the settings): each mode is a set of sensor settings that takes the place of the usual ones (`config.sensor(cfg)`); planning, drivers,
  windows and files all read them there. A choice can also be a number with its limits (gain). The driver sets the mode, reads it back, and refuses to start if the camera did not take it.
  `OF_ONE_CAMERA` in `drivers/__init__.py` goes back to the defaults when another camera is applied.
- **Shutters** (`sensor.shutter`): `rolling`, `global`, `reset` (`engine/timing.py`). `Schedule.first_ticks` and `last_ticks` are the times from the first to the last row at the start and at the end of the
  exposure. The check of the light goes through every start and, with a global reset, every length of a row.
- **pco.edge 5.5 with Camera Link**: `raw_columns` refuses a region that would come compressed, and the driver looks for the table (`get_active_lookup_table`) after arming and after the start of the recording,
  because pco's driver may choose it only then.
- **Time per row of a pco camera**: the one that the camera says is taken only within 5 % of the one in its file. It is made for light sheets, and could be that of another speed.
- Camera, light sources and laser can be changed in Settings (from `drivers.choices` and `devices("led")`, never a list of its own). An LED
  is replaced at its place in `leds` and keeps its line, so that the length of the list never changes. What belonged to one camera or laser
  only (serial number, cooling, trigger delay, name, wavelength, port) is cleared with it.
- A setup made in the window for setups (`rig.made_in_pyris`) does not start its hardware when a device of the user's settings lacks an entry
  (`newrig.refusal`), and never falls back to simulated ones. One that is not the checked device is named in the log.
- **Details and limits** (`drivers/details.py`, `gui/device_details.py`): of every device, in the window for a new setup on hover, below the choice and in a window of
  their own. They come from its file in `devices/`, the `note` of its driver and, for NI boards, `drivers/ni_models.py`. Nothing is refused because of them.
  How they are written: [Details and limits of a device](setups-and-devices.md#details-and-limits-of-a-device).
- **What a device needs** (`drivers/needs.py`): other devices, settings and rates that a chosen device needs and the setup does not have, told in a window at the choice,
  below the device and on the last page. See [What a device needs from the others](setups-and-devices.md#what-a-device-needs-from-the-others).
- **Only hardware of this lab** (`drivers/lab_devices.py`): what the page Devices offers at first, from the lab-config. A filter only; nothing about a lab is in pyRIS.
  See [The hardware of your lab](setups-and-devices.md#the-hardware-of-your-lab).
- **Recommended computer** (`engine/computer.py`): cores, memory and disk for the chosen devices, shown on the page Devices of the window for a new setup beside what
  this computer has, and written into `TODO.md`. It never refuses anything. Rules and sources: [The computer](setups-and-devices.md#the-computer).

### Cameras

| | pco.edge 4.2 CL | pco.panda 4.2 | Prime 95B |
|---|---|---|---|
| Pixels | 2048 x 2048, 6.5 µm | 2048 x 2048, 6.5 µm | 1200 x 1200, 11 µm |
| Row time | 9.76 µs, two halves at once | 12.136 µs, one block | 20.56 µs (16 bit), one block |
| Readout, full frame | 10.0 ms | 24.9 ms | 24.7 ms |
| Next exposure during the readout | yes | yes | no (`readout_overlap: false`) |
| Region steps | 20 x 2, symmetric | 32 x 8 | 4 x 4 (to check) |
| Trigger delay | 50 to 150 ns | 2 rows (24 µs); the exact value depends on the settings | not known |
| Frame number from | time stamp in the pixels | time stamp in the pixels | metadata of the frame |
| Source | user manual | user manual, data sheet | FiberQuest's measurements |

pco.edge 4.2 CLHS (fibre optic): as the Camera Link version, with 9.68 µs per row, region steps 16 x 1, no symmetry needed,
274 instead of 272 MHz. The driver takes the pixel rate of the camera nearest to the one in `devices/`, within 2 %.

Prime 95B: rules from FiberQuest's tests: port 0, speed 1, gain 1 is the only 16 bit mode; speed 0 has 12 bit with three
gains (chosen as a mode, never tried; other models: the fastest entry of PyVCAM's table with these bits and this gain, the slowest one with `speed: slow`, and a run is
prepared at the start to ask for the time per row: a Kinetix has two readouts with 16 bit, one of them 16 times slower); clearing "Never"; ask the camera
nothing but frames while it runs (its readout time, asked then, ends the run); all filters in the camera off, or no start.

### Several setups on one computer (gui/units_window.py)

- `rigs/<setup>/<unit>/rig.yaml` is merged over `rigs/<setup>/rig.yaml`. Everything that a setup keeps (settings, session,
  profiles, optics) is in the unit's folder.
- One `Engine` and one `MainWindow` per unit, all in one program: with one unit that fails, the others run on. The engine
  knows nothing of units, except `other_needs`: the space that running recordings of the others will still take.
- Stack IDs come from the same folder as those of all other setups (section 4a).
- Record in the overview checks every ticked unit first (devices, timing, space on shared drives together) and starts all
  or none. The runs are started one after the other; the boards have no common clock.
- Copy settings: `MainWindow.acquire_settings` / `use_acquire_settings`. To all ticked units or none: refused if one is
  recording or has another sensor, camera or LEDs. One step can be undone.
- Moving regions (`MainWindow.begin_region_move`, `end_region_move`, `timing.move_roi`): meanwhile the region is the whole
  sensor and Live runs with the same light per row at the rate that is then possible. The box keeps its size and goes to
  the nearest place that the camera accepts. Recording, another page, another copy or closing ends it with the boxes
  where they are.
- The last line of a tile is the footer of the unit in short: progress bar, frames written, dropped, queue.
- Contrast (limits, gamma, auto) is handed over between the overview and the page of a unit when the tab changes.
- Optics and Settings are built when they are opened for the first time (`Later` in `gui/later.py`, the same in a window with one setup): every unit has
  them, and most are never looked at. `window.optics` and `window.settings` build them too, so code that runs while the window opens asks
  `optics_place.made` first. New pages that show nothing by themselves should be added in the same way.
- With hardware, the program does not start if two units have the same camera serial number (or none) or the same board.

### Several kinds of recording in one setup (gui/mixed_window.py, engine/lightpath.py)

- A further kind is a part of the setup: `rigs/<setup>/<engine>/rig.yaml`, not merged with that of the setup. The part says itself how it goes with it, so the
  rig file of the setup needs no change: `rig: {page: imaging|aux}`, a page of its window (`streams.named`), or `rig: {beside: shared|separate}`, a
  window beside it (`Rig.beside`, `Rig.programs`). `newrig.placing` decides which.
- What is beside has the stack ID folder, mouse folder and save folder of the setup (`config.read_rig`). On separate paths it writes its stack ID for listeners
  into a file of its own, `<name>-<part>.json`, so that nobody reads the number of the other recording.
- Shared path: each engine asks `other_light()` before anything shines, scans or detects (`_require_light`), and refuses with the reason. The other one
  answers with `light_in_use`. A light or PMT that was just switched on counts for `lightpath.ANSWER_S`, until its device has told. What is not said, or
  misspelt, is shared. Such a part cannot be opened alone, because then nothing would keep the other one dark.
- With hardware, the program does not start if two of them have the same line, port or camera (`catalogue.clashes`).
- Boards for cells and electrodes without imaging: the first one of the setup has `started_by: here`, the others `trigger` (`newrig.tell_boards_apart`, which also gives each its own
  `file_ending`). They read its stack ID in the file `current_stack_id_file` that they share. Simulated ones have no wire: `EphysEngine(main=...)` gives them level and stack ID
  of the first one. *Record* on the Overview presses only that of the Main.
- Which imaging a page follows: `ephys/host.Host` holds the engines of all of them (`among`) and the one it follows now. Each imaging calls `Host.begins` through
  `before_start`, before its start trigger rises, so the page never guesses from what is running. With `either` a page that is busy stays with its imaging. The
  choice is `follows: {<setup of the page>: either | <name>}` in the settings of the setup. `engine.told` says whether the newest stack ID was written: if
  not, the page gets none, rather than that of a recording it has not seen.
- A second one of a kind is the folder `<kind>-2` (to 9), `config.kind_of`; its name is `rig: {called: ...}` (`rigs.program_words`). `rigs.beside_problems` refuses
  the hardware of two that choose from the same cameras without serial numbers.

## 3. Timing (engine/timing.py)

All times are ticks of the board sample clock (default 100 kHz, 10 µs). One cycle = one frame per camera.

Rolling shutter: `readout = ceil(rows/2) x line_time` (the edge 4.2 reads both sensor halves in parallel,
outer rows first (manual 6.1); for a ROI that is not centred the larger half counts; line time 9.76 µs in
fast scan, read from the camera at start). The exposure starts on the camera's line clock, up to one line
time after the trigger. All rows expose together only in `[readout + one line, exposure]` after the trigger. A camera accepts the next trigger after
`max(exposure, readout) + overhead`, or after `exposure + readout + overhead` if it cannot expose while it reads out
(`sensor.readout_overlap: false`, Prime 95B); in the table below read max(exp, readout) that way.

| Mode | Camera B trigger | LED of each camera | Shortest cycle |
|---|---|---|---|
| simultaneous | with camera A | continuous, or only in the all-rows window | max(exp, readout) + overhead |
| minimal crosstalk | half a cycle after A | on for exactly exp, in the all-rows window; camera exposure = exp + readout + one line | 2 x (exp + readout + one line + guard) |
| sequential | when camera A's last row has finished, plus the guard | guard before its camera starts, until that camera's last row has finished; then the next LED at once; camera exposure = exp | 2 x (guard + exp + readout + one line) |

Sequential: one LED takes over from the other at the same clock tick, so the sample is never dark during a run.
No row of any camera exposes from that tick until the guard is over. The guard counts as at least
`led_limits.settle_us`. The first LED switches on one guard before the first trigger (the preroll is made long
enough), and no LED comes on again after the last frame. Same rate and same light per row as minimal crosstalk,
but the sample is lit for guard + exp + readout per frame instead of exp. `Illumination` in the .wii is
`full`. With `blank_laser_during_led` a stimulation plan is refused, because no laser pulse would come out.

No LED artifacts in the image, in any alternating mode. Minimal crosstalk ("global" in the .wii): the whole LED pulse, both
edges included, lies inside every row's exposure, so all rows integrate the identical pulse (a flash, as
the pco manual recommends for rolling shutter). Sequential ("full"): rows start one after
the other while the LED is on, so the LED is switched on one guard before the first
row starts and off after the last row ends; no row contains an LED edge (`timing.led_edges_inside_rows`,
checked for every schedule). This relies on the LED output being steady while on; minimal crosstalk does not.

Acquisition-active output (`board.acquisition_active_line`, default port0/line5): high from the
first camera trigger until the last frame of the last camera has been read out, then low. It is low
during Live (unless `acquisition_active_in_live`), calibration, after Stop and after any error.

pyRIS start trigger out (`board.recording_trigger_line`, default port0/line6), for an auxiliary program that records
along (the start signal on the line shared with the auxiliary computer; no other program may drive that line): up at the first camera
trigger of a recording, down when its last frame has been read out. In a recording of
several files it goes down `recording_trigger_gap_ms` (10 ms) before the first trigger of the next file and up again at
that trigger, so there is one rising edge per file. Frames continue through the gap: the last 10 ms of a file fall
in it. It is part of the board's sample-exact waveform, never up in Live, and down after Stop and after any error.
After Stop there is one file less than planned, so the auxiliary program should end on the falling edge, not on a
count. `_acq.json` keeps the line and the gap.

`exp` (the exposure setting, `acquisition.exposure_ms`) is the LED light every row integrates per frame.
In minimal crosstalk the LED is on for exactly `exp`, so the sample
is lit for 9 ms and every row integrates those 9 ms; the camera's own exposure time is derived
(`exp + readout + one line`) so that a window with all rows exposing exists for any ROI. In sequential mode
the camera exposure is `exp` and the LED stays on for guard + `exp` + readout. (Minimal crosstalk had a second setting
that worked like sequential; it was removed on 2026-12-22. `acquisition.illumination` in older settings is ignored.) The .wii `ExpTime` and `Exposure_ms` are
`exp`; `Camera_exposure_ms` is the camera setting. In minimal-crosstalk and sequential mode no row of a camera is
exposing while the other LED is on, and every row gets the same light. Every schedule is checked row by
row against the LED windows before it is played (`timing.row_light`), and refused if any row would
differ (also tested in `tests/test_timing.py` with the trigger jitter). Further limits: LED pulse rate ≤ `led_limits.max_rate_hz` (1 kHz), LED on and
off times ≥ 100 µs.

Enforce: with "exposure" the frame rate is set to the highest that fits; with "frame rate" the exposure
is set to the longest that fits. The cycle is a whole number of ticks, so the frame rate shown is the
exact rate played.

ROI: drawn in sensor pixels, then grown to the pco steps (x step 4, y step 2, times binning) and kept
symmetric about the sensor middle (dual readout on Camera Link). Binning does not shorten the readout.

### Cameras without a trigger input (`board.frames_started_by: camera`)

Everywhere except on rig1-wf-2c the cameras have no trigger cable and run at their own rate (told on 24 December 2026).
Two clocks that are not the same cannot be kept together by a plan, so here the camera starts each frame and the board follows
it. It is the exception to "the board is the only clock": the light within a frame is still timed by the board, in hardware.

- Each rising edge of the camera's exposure output (`board.camera_exposure_in`, a PFI input) starts a counter that gives as many
  ticks as the LED pattern of one frame has samples. They clock the digital lines; between two bursts the lines hold their state.
  No software is between an exposure and its light. Burst k has the pattern of the k-th frame (`waveforms.ExposureClocked`), so
  LEDs that take turns do so from exposure to exposure. A pattern ends at least 0.1 ms and 1 % of the period before the next exposure is due.
- The board gets ready first, then the camera starts (`Engine._start_run`): exposure 0 meets the pattern of channel 0.
- A second counter notes the time of every exposure on the board's 100 kHz clock. `exposure_log.ExposureFollower` says from it which
  LED each exposure of the camera had. An exposure that the board did not see is dark: its frame is left out and a blank one stands
  in its place. After it the LEDs are one frame late, and the log says so: the channels do not swap. The same for frames lost on the
  way (the image counter of the camera, which starts at 1) and for a pulse before the camera runs.
- The last column of the frames csv (written if frames were lost), `exposure_tick`, is the start of the exposure on the board's clock. The frame rate in the .wii is
  the one that the camera says it has; the planned, the told and the measured period are in `_acq.json` (`board.camera_period_s`).
- The run ends with an error if the camera is faster than the patterns, if patterns and exposures do not agree in number, or if frames
  come but no exposure signal does (then no LED was on).
- pco: auto sequence; the delay is set until the camera's own frame period is the planned one. Prime 95B: it cannot wait between
  frames, so its exposure fills the rest of the period, which does not change the light.
- One LED that stays on (simultaneous, continuous) also works without the exposure output. The time of a frame on the board's clock is
  then not known, and the drop of the start trigger between two files is only as exact as the two clocks agree. The start trigger rises before the
  first frame, because the board starts before the camera.
- Boards without a clock for their digital lines (USB-6001, USB-6009; `Board.clocked` is false, asked from the board when it opens) can do only that: one
  LED that stays on, and the start signal. The computer sets these lines (`Board._play_by_software`), so this is not "the board is the only clock"
  either, and no frame depends on it: the LED is on before the camera starts and stays on until it has all its frames. The start signal may move by
  some milliseconds; no drop of it is left out or shorter than planned. Only the lines that are entered become outputs. An LED that is switched
  with the frames is refused there, never set by software: a late change would put the light of the wrong LED into a frame.
- **The board of a Listener switches the LEDs** (`board.leds_by: listener`, only with frames started by the camera), if the board of the Main has no clock. No wire
  and no message between the computers decides about a light: the exposure output of the camera goes to the Listener's board, and its counters do the rest.
  - Settings of the Listener: `led_switch` (recorder and VR controller), device `hardware.led_switch`. A process of its own (`ledswitch.switch_worker`) holds the
    board, so neither the window nor the recorder can delay it.
  - Two LEDs take all four counters of an X Series board (`drivers/led_switch/ni.py`), because its only clock for digital outputs belongs to the stimulation. Counter 0
    makes two short pulses for each exposure, counter 1 counts them and turns its output over once per exposure, counter 2 lights the first LED when that rises and
    counter 3 the second when it falls. One LED that stays on is a static line.
  - The two computers talk through small files in the shared folder of the Main, beside the running stack ID (folder `..._leds`): what the Main asks for, and what the Listener answers. The Main asks
    before each run and starts the camera only after "armed". Without an answer imaging is refused with the reason, and nothing is written. During a recording
    nothing is sent that a light waits for: a slow or lost network changes nothing.
  - Frames go to their channels by the camera's own image counter (`FrameAssigner.by_count`): image k belongs to channel k % 2. The Listener samples the exposure output and
    copies of both LED signals at 20 kHz (`ledswitch.Watch`) and compares the light of every exposure with that rule. An exposure without its light is told once
    during the recording, and stands in the result and in `_acq.json` (`board.leds_seen_by_listener`). It changes no frame and ends no recording.
  - The Listener switches the LEDs off when the Main says so. An LED that stays on also goes off if no exposure came for 5 s (60 s before the first one).
    Its window asks before it closes while the LEDs are in use, and a restarted Listener never lights an LED for an old request.
  - With simulated devices the simulated board of the Main stands for both computers.
- Refused, with the reason: sequential (its LED must be on before the exposure starts), two cameras, a switched LED without the exposure
  output, opto stimulation and galvo calibration (timed by the board's triggers).

## 4. Files

See the tables in `files.md`. The `.wid` layout was checked on the existing recordings in
the lab's recordings `SM_*` and `MH_*` (read only): no file header; per frame `uint16 line_length,
uint16 n_lines` then the pixels line by line (1200, 1107 → 2,656,804 bytes per record); pco BCD time
stamp in the first 14 pixels (counter, date, time with µs). The `.wii` keeps the existing first lines
(`FrameRate`, `ExpTime (90% duty cycle)`, `ROI_Constant`, `ROI_height`, `ROI_width`, the last three
written as 0 as in the existing files) and adds new keys after them.

Other endings (issue #533, `engine/endings.py`): `raw_ending` in the settings of each program, empty for the usual one. The settings file beside the raw one keeps its
ending and says that of the raw file, only if it is not the usual one; `format_of` and `raw_beside` read it, and everything that asks for a kind of file asks them, never
`path.suffix`. For usual endings no file is opened. The `.wii` of a movie with another ending is written at its start too, because nothing else would say what it is
after a crash. The field is in Settings only for setups with `rig.made_in_pyris`: the lab's programs look for the usual endings.

Board time of a frame: `preroll + frame x cycle_ticks + camera trigger offset` (in `_acq.json`).

Exposure log (engine/exposure_log.py, optional, `board.camera_exposure_in`): each camera's
"Status Expos" output (pco.edge 4.2 CL: SMA #4, 3.3 V LVTTL; set by the program to timing "first
line", which rises at each frame's exposure start, 50-150 ns plus at most one line time after the
trigger edge on SMA #1; "global" timing would give no pulse when the exposure is shorter than the
readout) goes to a board counter input. The camera ignores a trigger that arrives while it is
busy (pco.edge user manual 7.1), which is why the log is needed; the counter is sampled on the AO clock, so
every exposure has a board tick and is matched to the trigger that started it (within
`exposure_match_us` after the trigger delay). The camera process then writes every frame to the
channel and frame number of its trigger. A trigger that started no exposure, or a frame lost on
the way (camera image counter), gets a blank frame (all zeros, status `blank` in
`*_frames.csv`, `Frames_blank` in the `.wii`), so frame n is always cycle n and multiplexed
channels never swap. Without the log the camera counter still shows lost frames, but an ignored
trigger is invisible and, when multiplexed, swaps the channels of every later frame. Exposures
without a trigger are reported. A log that is empty or runs short (output not wired) falls back
to arrival order and says so.

## 4a. Stack IDs (engine/stackid.py)

- One file per number, 1000 per subfolder, in a folder on the NAS. A number is taken with `open(name, "x")` (create, or fail if
  it exists), which the file server does in one step. Listing the highest subfolder only gives the first guess: an outdated
  list costs another try, never a number twice.
- The folder is never made by the program: a wrong path would start again at the first number.
- An empty folder starts at 350000 (`stack_id_first`). Georg gave the number, for all pyRIS setups; the LabVIEW setups, which count
  on their own, were at 290,668 on 2026-12-13. Setups that share the folder must have the same start: a higher one on one
  setup would move the count of all.
- `in_time`: a file server that is gone can hold a call for minutes, so the start of a recording gives up after 15 s.
- Simulated devices never touch the lab's folder or the file for the auxiliary program.
- Left for later: spare numbers on the computer for when the NAS is down.

## 4b. Backup (engine/calliopy_backup.py, engine/backup.py, engine/backup_links.py, engine/data_paths.py, engine/lab_config.py, gui/backup_panel.py)

- Calliopy makes the backup, with the ExpLog as the usual way. pyRIS only calls it: `engine/calliopy_call.py`, standard library only, is run by the Python that has Calliopy, and its log comes
  back line by line. If Calliopy or its functions are missing, pyRIS makes the backup itself (`calliopy_backup.really`) and says so on the page and in the log. With `enforce_calliopy` in
  Lab-Config it never does: the buttons then ask to check the configuration of Calliopy, and nothing is copied before it is found.
- While `helpers.recording()`, the whole process of Calliopy is suspended (Windows: `NtSuspendProcess`, else `SIGSTOP`), so Calliopy needs to know nothing about recordings. It ends
  when pyRIS ends.
- `data/recorded_data.json` is written in a thread, never while recording, by each window for its programs; what other computers save comes from `linked.py`.
- Before closing: a recording of the last 7 days counts as not backed up if no backup of this computer has finished it (`data/backed_up.json`) or a file of it is newer than that backup.

The following is the backup by pyRIS itself.

- After `primary_backup` and `check_backup` of the lab's MATLAB code. The experiment database that they ask for user and animal is replaced by the file of the
  stack ID (`experimenter`, `mouse`): all computers read the same, so their files come into one folder. If that folder cannot be reached, nothing is copied.
- One thread for each job. `Job._wait` is called before every piece of 4 MB: it waits while `helpers.recording()`, and ends the job after *Stop*.
- Copied as `<name>.<computer>.part`, compared by the kind of [checksum](files.md#checksums) that the user has chosen, then renamed. Never written over, except a combined file by a newer one that is not smaller, and `_check.log` by one that begins with the old one.
- Left out of the MATLAB code: the confirmation of the folders in a dialog, emails, data that should have been deleted, folders that are not in the
  database, and the archive. The sizes of `.bin` and `.lvd` are compared within a mouse and day, not an experiment. "Three copies" is only told if they are in the same backup folder.
- Other computers of the setup (`streams.linked`: what the rig files name, from any side) are asked by a file in `.pyris_backup` of the first folder of `storage_path`, or of the Main's shared folder if Lab-Config has none, and answer
  there with their log. Nothing is read from another computer, because it may be recording. While a computer records it neither looks for requests nor answers, except once
  that it waits. The window looks every 5 s, in a thread.
- `S1-T<number>.nwb` is always copied: it may be the only copy left on the computer. `COMBINED_IN_USE` unlocks `S1-T<number>.h5`. Both are copied beside the original files, never in their place.

## 5. Compression

The `.wid` is always written, unless images go straight into NWB (5a), which has no compressed copy. Online compression (off by default, switched on in Settings, *Storage*; the Imaging page only says that it is on) is a separate low-priority process that reads the
growing file from disk; if the CPU cannot keep up it simply finishes later, so it can never drop
frames. Output HDF5, one chunk per frame, Blosc2-zstd with bit shuffle (about 2x on simulated data;
real data will differ) or gzip (readable by plain MATLAB). Each copy is verified byte for byte
against the `.wid` before the raw file may be deleted (off by default).

## 5a. Notes, and one file of all computers (engine/notes.py, engine/combine.py)

- The raw formats stay. An `.h5` that is being written the usual way cannot be opened any more if the program is killed, a `.wid` can. So the HDF5 library is never at work
  while images are recorded: see the next part.
- An engine calls `notes.sign_in` once a recording runs and `notes.sign_out` when its files are closed. Both only put it into a list and never raise. The thread first
  writes to `data/recording_notes/waiting`, then the checksums (it gives up as soon as `helpers.recording()`), then to the shared folder.
- A listener signs in as soon as it knows the stack ID. A recording without one has no notes.
- `combine` reads each large file once as numbers and "the rest" (`Layout`: what is before, between and after the numbers), so an original is the two put together again. A file that
  does not fit, because it is damaged or of an unknown kind, is kept as bytes.
- `.wid` and `.bin` are left out by default (`LEFT`, wish of the lab): only their name, checksum, times and the way to them from the `.h5` are in it.
- The times come from `recorded.everything`, as in the data viewer. If the auxiliary recorder has the exposures of the camera (`CamExp`), their distance gives its clock, not
  the length of the start trigger, which is right only to one image (`lineup.by_exposures`). The time of every single exposure is not used.
- Files of the older programs say less, and `engine/lineup.py` finds it: the times of the images of Iris in the galvo signal of the auxiliary recorder (read as calliope's
  `get_frame_times` does it), the start of an EEG of Open Ephys by the pattern of the sync pulses (`ADC1` and `EEGsync`), and lost widefield images by the counter in the pco
  time stamp. What does not fit is not used, and `clocks/<name>` says so.
- What NWB has no type for (`engine/nwbtypes/`, issue #705): photons and their decays (`PhotonArrivals`, `LifetimeDecays`) and the EEG of people (`ScalpElectricalSeries`) have types
  of ours in `ndx-pyris.extensions.yaml`; fibre photometry has those of the published ndx-fiber-photometry. In December 2026 the catalogue of extensions had none for lifetimes. A type that
  is out only gets optional fields; anything else needs a new version. A `.ptu` is not kept twice: photons and markers are rows, the head, the tail and the overflows of the
  counter are beside them in `general/pyris/originals`, and the file comes out again byte for byte. `ptu.read_records` also takes a path inside an NWB file (`S1-T5.nwb/S1-T5_photons.ptu`).
- NWB: the lab's part is in `general/pyris`. pynwb does not read a file with a group of its own in `/scratch`.
- Every engine test that looks at its files with `found_of` also combines them, and compares what is restored (tests/test_recorded.py).

### Images straight into NWB (engine/nwbmovie.py)

- `storage.record_nwb`, on for setups made in the start window (`newrig.empty`), off everywhere else, not for fibers.
- pynwb makes the file with room for the planned images (one chunk per image, allocated at once, never filled) and closes it. The writer thread then writes each image as plain bytes
  at its place, as into a `.wid`. At the end h5py shortens the data set. The list of the places is in front of the images, so that the room behind the last one is given back.
- Making a file takes 0.04 to 0.15 s, so the next file of a recording is made in a thread when its stack ID is known (`Ahead`), and deleted if it is not needed.
- More images than planned (no stack ID for the next file) go into `_2.nwb`.
- Another thread notes about once a second how many images there are. After a kill, `recover` looks for the last image that is not empty and closes the file.
- Images are not turned to [image, x, y] during a recording: that cost a third of the speed at the disk. `combine.py` turns them.
- The data viewer reads the images as plain bytes too (`Images`). HDF5 is only asked once where they are.
- Free space: on Windows the planned files have their room already (`takes_all_room`), so it is not counted twice.
- `tools/performance.py` measures the data viewer, the live view and the live tracking for both kinds of file.

### NWB file of each recording (engine/nwb.py)

- `nwb: true` is written into the `rig.yaml` of a setup made in the start window (`newrig.empty`). Everywhere else the default is false: setups of the lab, and those
  made before this was there.
- One program makes the file: that of the window with the images (`nwb.can`), not a page in it, not a Listener. It asks when its own notes are written.
- What is to be made is a small file in `data/nwb`. A process of its own with low priority makes it, one at a time on a computer (`busy`), with `combine(..., images=True)`.
- It stops between two pieces of 32 MB while anything is recorded here (`helpers.recording`). Measured on Linux with 4 cores: at most 0.2 s after the start.
- Chunks are compressed with several cores (`combine._put`) and written as they are; HDF5 itself uses one. What is read back is what decides, not how it was written.

- `combine.examine` compares: each original as it comes out of the file, its checksums from before, and the separate file beside it if there is one. Every check goes
  into `<base>_check.log`, which is itself no part of the recording (`_is_combined`).
- The separate files are deleted only by the user (`nwb.delete_separate`), only with `nwb: true`, after a check of this very file (size and time) in which all was right, if the
  file is complete and a copy of it on another drive (`same_drive`) was compared in the same check. Each one must still have the size and time that it had when it was compared.

### Checksums (engine/checksums.py)

- The kind is that of the user (`users/<user>/user.yaml`), BLAKE3 without a user. It stands as the name of the value, in a note (`"blake3": "..."`) as in the attributes of an original.
- `combine` checks a file with the kinds of its note, and keeps them beside the chosen ones. The compressed copy of a `.wid` compares two files with BLAKE2b and keeps nothing.

## 6. Opto stimulation (engine/opto.py)

- Targets: point, circle or rectangle in sensor pixels of the calibration camera. Circles and
  rectangles are filled with points (spiral or serpentine grid, set spacing).
- Events: start time, targets, pulse width, frequency, number of pulses, power, repeats and interval,
  dwell per point. A generator makes one event per target per block, in order or shuffled (seeded).
- With several points in one pulse the galvos hop from point to point; the laser is blanked for the
  galvo settle time (300 µs) at each hop.
- Largest step (`galvo.max_step_v`, `engine/galvo_steps.py`): see section 8.
- Checks before the start: targets exist, galvo volts within limits, power ≤ `laser.max_power_mw`,
  pulses fit the train, events do not overlap and end inside the recording, a calibration exists.
  Different powers per event need analog power control (`laser.power_control: analog`); over USB one power is set per recording.
- `laser.input` names the input of the laser at which the TTL line is plugged in. The drivers of `drivers/serial_laser.py` set the laser to it, read it back, and look for light
  while the line is low. With an analog power the laser itself is set to the highest power allowed.
- Option `blank_laser_during_led`: laser pulses only while no LED is on.
- The pulses are part of the board stream, so every pulse is at a known tick and frame (`_stim.csv`).

## 7. Galvo calibration (engine/calibration.py)

A fluorescent slide in the imaging plane. Frame 0 with the laser closed is the background; then one
frame per grid point (default 7 x 7, ±2 V), the laser open from the trigger until the last row has
finished, the galvos moving after that. Each camera finds the spot (box blur, peak, centroid, SNR).
Fit volts → sensor pixels and back (2nd order polynomial by default, takes up scan lens distortion;
affine with fewer than 8 points), plus an affine map camera B → camera A from the same spots. Saved to
`config/galvo_calibration.yaml` and copied with every recording that stimulates.
Simulated test: 25 points, 0.04 px rms error.

## 6a. Channels (engine/timing.py, engine/engine.py)

A channel is one camera plus one LED and is saved as one `.wid`/`.wii` pair.
`acquisition.channel_mode`:

- `separate`: one channel per camera (the original dual-camera set-up), file suffix from the camera.
- `single`: one camera and one LED.
- `multiplexed`: one camera, two LEDs alternating frame by frame. The board triggers the camera
  once per channel per cycle (`cycle / n` apart) and the LEDs follow the chosen mode
  (minimal crosstalk; simultaneous is refused). The camera process sends frame `i`
  to channel `i % n`, each into its own file named by the LED's `suffix`. This relies on the
  camera being armed before the first trigger, so the engine waits for "armed" in live view too.
  A dropped frame shows as a gap in the camera counter (`_frames.csv`) and would shift the
  assignment, so check the counters after a multiplexed recording. The rate limit adds
  `n x (max(exposure, readout) + overhead)` for the one camera. Both channels go through the
  same emission filter: it must pass both emissions, and each channel also collects what its LED
  excites in the other fluorophore; the Optics tab quantifies this.

## 6c. Rigs without opto stimulation or a second camera

- `hardware.opto: false`: no laser is opened (`NoLaser`), the stimulation plan is ignored, the module Opto of the Stimulation page
  and the page Calibration are hidden, and the board uses no analog output: the digital outputs run on their own sample clock
  (`do/SampleClock`), which the exposure counters then use too. A board without analog outputs is enough.
- `hardware.opto_from`: where the stimulation line of the laser is. `imaging` (preset): on the board that runs the imaging, played by pyRIS. `aux`:
  on the board of the auxiliary computer. pyRIS then does the same as with `opto: false`, also in the two-photon engine: it opens neither
  laser nor galvos, drives no line of theirs, and plays no pulses. The controls of the laser are hidden and only the Stimulation page says where to control it; the Optics page
  still counts the laser. `opto_from` is in `_acq.json`; the times of the pulses are only in the file of the auxiliary recorder. The
  other modules have the same choice in `stim_lines` (6d).
- **More than two cameras** (`newrig.set_cameras`): `cameras`, `board.camera_trigger_lines` and `board.camera_exposure_in` get as many entries, `exposure_counters`
  up to four. Nothing in the engine or the timing counts to two; more wired exposure outputs than counters are refused at the start. The state of LEDs beyond the
  second one is behind the places of the cameras in `engine.static_state` (`config.light_places`). In the optics a camera path has its first splitter as before and
  those behind it in `more`; `optics.splitters` gives all, `splitter_order` the order for the drawing. From four images on they are in two rows.
- `cameras[i].installed: false`: no process is started for that camera and no channel offers it. Camera numbers stay
  as they are. One camera can still record two LEDs multiplexed; there is one display per LED at least.
- An installed device that does not open is not fatal: it is reported, the rest is usable, Connect all on the Devices
  page tries again, and a run that needs it is refused with its name.

## 6d. The Stimulation page and its modules (engine/stim/, gui/stim_page.py)

- One page for all stimulation. A module (`modules.py`) knows its lines, its settings and the pulses they give, as (on, off) in samples after the start
  trigger. `Timing` (`pattern.py`) makes pulses, bursts and trains, and refuses what does not fit.
- `engine.stim` (`control.py`) knows what is chosen, where the lines are (`stim_lines.<module>.from`: imaging or aux; opto: `hardware.opto_from`) and what
  is armed. Only modules whose line is on this computer are controlled here. Lines are kept for the next start; what is armed is not.
- `StimPage.make()` makes the contents of the page when it is opened for the first time, or when one of its parts was left in a window of its own. Made with
  the window, it made a setup with four windows open a third slower. New parts are announced to the Detacher (`parts_made`).
- The page shows the modules of `stim.added`: those of the setup (`rig.yaml`), then what the user adds or takes off (kept in the profile). `keys()` is everything that this setup can have and is
  the list of *Add module*. What is used is always shown. Views are made when a module is looked at for the first time.
- **Two pages, one `engine.stim`:** `Module.sensory` says whether a module is on *Sensory stimuli* (sound, and own modules with `sensory: true` in `stim_modules`, set by the page on which they are
  made) or on *Stimulation*. `StimPage(sensory=True)` lists only those, and always the ones of pyRIS; both draw the pulses of everything that is used. Messages name the page (`Module.page`).
- **The page Sensory stimuli** (`gui/sensory_page.py`) is called `VR` in the code and the settings, as before it had the sound. Its views are `VRPlace` and that `StimPage`; the first belongs to the module `vr` of a
  setup, the second to `stim`, the third to `training` (`engine/machines.py`). Where the recorder is a page of the imaging program, the sound and the air puff are those of the recorder's engine.
- **Its view Air puff** is `EventsView(engine, only="puff")` (`gui/auxrec/events_view.py`), a second view of the behaviour event `puff` that the page *Training* has too. There is one event with one line, so it
  cannot be given twice; each view follows what is changed in the other, and arming it here adds it to the list there.
- Looking and using are apart: the button with the name (`StimPage.buttons`) only shows a module, the one beside it (`use_btns`) uses it or leaves it out.
- A line without a value is a placeholder: the module cannot be armed and nothing is driven. The same line twice, or one of a camera, LED, laser or
  shutter, is refused.
- **Widefield** (`ImagingStim`): the pulses are bits of the digital waveform that carries the triggers of the cameras, so they are locked to the frames.
  A recording is refused if a chosen module is not armed or would not end within the recording. Refused with a camera at its own rate (issue 52).
- **Two-photon** (`NoBoardStim`): only opto, by its own plan (6). The other modules have to be on the auxiliary computer.
- **Auxiliary computer** (`auxrec/stim.py`, `drivers/pulse_out/`): the pulses of all armed modules are loaded into the board, which waits for the edge at
  `pulse_out.start_in` and plays them on its own clock. The program only watches the start trigger to know what was given: it loads the board again once
  the signal has been low for more than 1 s, so the next file of the same recording (10 ms low) does not start the pulses anew. Lines are port0 (digital) or
  ao (0 or 5 V) of the board with the start trigger. At most 4 h.
- **Steps** (`precision.py`, `gui/stim_timing.py`): `precision(key)` of every `StimControl` says the step, the delay after the start trigger and after an event, and the requirements
  (`Need`: met, not met, not known). On the auxiliary computer `set_step` chooses 10 µs (preset) or 0.1 ms for all modules of the board (`pulse_out.sample_rate_hz`), and
  `PulseOut.limits()` is what the connected board says it can do; what is not met refuses to be armed. Digital lines need a board with a clock and a start trigger for them (NI X Series).
- The samples are made in pieces of 1 s (`PulseOut.samples`, `volts`), at 10 µs an hour of them would be gigabytes. The board has 20 s in advance, before the start trigger as well, and does not play its
  buffer twice (no regeneration). A piece ends where all lines are low (`PulseOut.whole`): a board that runs dry holds its last sample, so it stops between two pulses. The thread that supplies it then sets
  the lines low and `problem()` becomes an error; the recording goes on.
- The tip about recording at such steps (`engine/sampling.py`, `gui/limit_tip.py`) is worked out from the board's own limits (`AnalogIn.limits`), the number of channels and the rate.
- ECT is armed for one recording, has no preset for the duration of the shock, and gives one pulse. Its relay disconnects the EEG 200 ms before and after.
- Opto on the auxiliary computer (`opto.py`): trains, or trials by chance. The trials are drawn before the recording (`Opto.plan`), so they are ordinary pulses for the board. How many trials have
  the laser, and how often each kind and value comes, is exact; only the order and the intervals are by chance. So whether the settings can be played does not depend on the draw.
  `Module.draws`: the auxiliary recorder adds `drawn_with` to the settings, another number after each recording, and it is written into the `.ach` file. Lines: laser (`trigger`), `control`, and
  `mismatch`, 100 ms to `outputs.start` of the VR controller. Power needs an analog output; a digital one is refused, never rounded.
- Photoconversion (`photoconversion.py`) is offered only on setups that name it in `stim_lines` (`Module.everywhere`). At fixed times it is played like the others.
  At events it has the fields of its own (`own_start`), and otherwise works like every module that waits for a trigger (6f). `events.py` finds the events: speed is the way in 100 ms; presets from
  O'Toole, Oyibo and Keller 2023. Unknown inputs (`events`) or an unknown calibration (`cm_per_v`) are refused.
- Currents (`current.py`: tTIS, tDCS): one block of current is one pulse whose shape is a text (`Block`: sine or steady, length, ramps), so that a block of an hour is computed a piece at a
  time and the files say what it was. What is connected to the lines (`Module.device`: mA for 1 V, highest current) is kept in `stim_lines`, with the setup and not with the experiment or the
  user, and is a part of `settings(key)`. `Module.refused` holds back the arming while something is not entered or too much; the plot shows the module nevertheless. tDCS is armed for one recording.
- `auxrec/last_resort.py`: an NI output keeps its last level when its program ends. A process of its own, started when lines are armed, waits for the end of its input and then sets them low, for all modules of the
  NI board. On a normal close the program does it itself and says so to that process.
- Sound (`sound.py`, `auxrec/sound_out.py`, `drivers/sound_out/`): a second device of the auxiliary recorder with its own clock (200 kHz) and start trigger; `Module.board` says which
  device plays a module. Its times are in samples of `pulse_out`, so all modules have the same time axis. The samples are computed while it plays,
  0.5 s at a time into a buffer of 4 s that is never played twice; if it runs empty, the board stops and that is an error.
- Perturbations of the VR controller are read from the recorder's input `events.mismatch.channel` and written to `_estim.csv` as module `vr`. Nothing here controls them.
- An error, stop or close ends the pulses and sets the lines low.
- Own modules (`own.py`, `gui/stim_generator.py`): name, output and limits in `stim_modules`, the steps in `stim.<key>.steps`. A step is a `Timing` with
  a shape and volts. Volts beyond the limits, a wave of too few samples and squares that touch each other are refused. The key of a deleted module stays in
  the settings as `null`, so that it is not used again: files name it. Not on the scanner's board, not with a camera at its own rate, and no analog
  output on the widefield board.
- `_estim.csv`: the pulses that began in this file, cut off where the board was stopped, with shape and volts.
- In line with the traces (`rows.py`, `gui/stim_trace.py`): `rows_of_run` of the running recording, `rows_of_files` of a saved one. A `StimStrip` follows
  the x axis of the plot above it, in s from the start of the recording, and draws only what is seen. The live widefield trace takes its times from
  the frame numbers, not from when an image was displayed. One `StimSwitch` per window, kept in `display.stim_trace`. The data viewer has a second strip with
  `EventSwitch` (`display.event_trace`) for digital inputs, events and spikes.

## 6f. Triggers and behaviour events (engine/triggers/, engine/events/, gui/triggers/)

For users: [Triggers](triggers.md).

- **Where:** only the program with the auxiliary recorder finds triggers (`StimControl.finds_triggers`). In an imaging program a trigger is refused with these words, not ignored. A board that
  plays the triggers of the cameras could not start a pulse in between either.
- **A trigger** (`settings.py`) is a dict: what starts it, a trace with a level, after_s, gap_s, most, or the text of a script. `stim.triggers.<module>` and `behaviour_events.set.<event>.trigger`
  have the same one, the panel `TriggerFields` the same fields.
- **Way of a trigger:** reader thread → `Watch.feed(block)` → finder (`finders.py`) → `AuxStim._give` → `fire(name)` of the board, all in the reader thread, without a disk or a lock that a disk
  holds. A finder keeps its state from block to block, so the result does not depend on their size. The state before a recording counts: what is high already gives nothing.
- **Small blocks:** while something waits for a trigger (or another computer takes the traces) the inputs are read every `analog_in.trigger_block_ms` (5 ms). They are put together to the usual blocks for the
  file and the display, so the files are the same.
- **The board** has the pulses of each waiting module loaded under its name (`on_call`), and plays them on its own clock once it is told. One part of a board (port0, or its analog outputs) has one
  clock: modules that wait for triggers take turns on it, and one that starts with the recording cannot share it (`_clash`, refused when arming).
- **Scripts** (`script.py`) run in a process of their own, spawned when the module is armed. The reader lays each block into a queue and never waits. Samples that a slow script has not
  fetched come in one piece, so none is missed; no answer for 5 s ends the script, disarms the module and is an error. `look_at` checks names and brackets without running it;
  `tried` runs it on the last seconds, in a process as well. The script is written beside each recording that it was used in.
- **Everything else that is recorded** (`live.py`, `sources.py`): each window offers its engine to the `Hub` of the program. For each kind of engine a `Source` says which signals there are, and takes
  what is new from what the engine keeps for its display. This happens in a thread of its own, every 5 ms, and only while somebody asks (`want`): a trigger that is armed, a window, another computer. No
  engine waits for it, and none of it comes from a file. A `Series` keeps the values with the time at which they came, and how old they were. `Beside` lays them over the next block of the recorder in
  their order, so none is missed; the last one stays. So finders and scripts have one kind of block, and the clock of the recorder counts. nan until there is a value; nothing begins with nan.
  ROIs and fibers are computed in the process that reads the device. They come from there through a small queue of their own (`quick.py`), only while they are wanted, because the window asks its processes
  only 30 times a second. A full queue leaves values out; it never waits.
- **Data of other computers** (`link.py`): a TCP connection. A program gives (`traces.give`, off by default), the one with the auxiliary recorder takes (`traces.from`, several names). Up to three programs of
  a computer give, each at its own port; of two givers in one program only the first has the live values. Values are sent only while the other side wants them for itself, so two programs that give
  to each other do not keep each other awake, and a program does not take its own. Messages are JSON and raw float32, nothing
  is unpickled, and the giver only answers pings: nothing can be changed through it. The reader lays blocks into a queue; who is more than 2 s behind is let go. Both sides count from the start
  trigger, which each sees at its own input. The delay that is shown is the age of the sample at the other computer, plus half of the way there and back, measured every second; a live value brings its age in the same way.
- **Behaviour events** (`engine/events/control.py`): lines of `valves` (air puff, water) and of `own_events`, opened by a `Valves` driver of their own for a time that the board counts. A line that
  the training, a module or another output has is refused. The reader puts an event into a queue; a thread of its own opens the valve. The file is written with those of the recording, by the thread that ends them.
- **From outside of pyRIS** (`outside.py`, `engine/auxrec/outside.py`; issue #605): another program (`drivers/exchange/`, [Bonsai](bonsai.md)) and a board with a clock of its own (`drivers/behaviour_board/`,
  [Harp Behavior board](harp.md)). Only setups with `hardware.exchange` or `hardware.behaviour_board` have them or show their settings; both are `none` by default. What comes is a `Series` of the `Hub` (`Inlet`), so it can only
  start what the user has armed; an event is a pulse of 5 for 20 ms, because a trigger looks for a level. nan as long as there is no connection. The reader of the board only notes how many samples there are and lays messages
  into a queue. A thread of `Outside` sends, and `SideFile` (`auxrec/sidefile.py`) writes the rows in a thread per file, under a temporary name like the `.lvd`; a full queue or a disk that fails costs rows, which is told
  as a problem of the recording. The stack ID follows the start as a message of its own, because the start must not wait for it. OSC (`osc.py`) is written from its specification. pyRIS is the server, so that the computers that may
  connect are chosen here. The exchange is not simulated together with the devices: a workflow can be tried without hardware.
- **Harp** (`drivers/harp_behavior.py`; settings, limits and what fits together: `engine/licks/harpboard.py`): one connection for valves and inputs. An output only opens as a pulse of the board, after the board has said back the length and that the pulse is on.
  That holds for lights and tones (PWM) too. A servo motor is the exception: the board cannot time its way back, so a timer of the driver sends it, and Stop at once. Camera triggers begin and end with the recording, in the thread
  of the driver: the reader of the recorder only sets a flag. What the board does by itself (camera triggers, motors, copies) is switched off at the connection and at the end. Nothing here is used for imaging: its clock is the board of the setup.
- **Microcontrollers** (`firmware/pyris_io`, `drivers/microcontroller.py`; settings: `engine/licks/mcu.py`; issue #613): one firmware for all chips, `core.cpp`, with one small `hal_*.cpp` for each family. It speaks the Harp protocol, so the messages, their check
  sums and the time in each of them come from harp-serial. Firmata was left out because its pulses are timed by the computer. A pulse is ended by a timer of the chip, and once more by the loop 20 ms later; the board holds the longest opening of each line,
  confirms each length, sets everything low without a word from pyRIS, and has a watchdog. `PYRIS_INTERFACE` in `core.h` and `INTERFACE` in the driver change together. The tests compile `core.cpp` for the computer and run the driver against it.
- **LabJack, Measurement Computing, Bpod** (`drivers/labjack.py`, `drivers/mcc.py`, `drivers/valves/bpod.py`): lines have the name of the maker in place of an NI device, `OTHERS` in `engine/licks/valves.py`. Only outputs that the board times are
  taken. Not as a clock for imaging: a LabJack refills its output from the computer too slowly, and a USB-1808X has four digital lines.
- **CED 1401** (`drivers/analog_in/ced.py`): ADCMEM round a ring in the memory of the 1401, asked for its place with text commands. Inputs only: timed pulses (DIGTIM) differ between the models and were not checked, so it is not in `OTHERS`.
- **Not run on a board.** What to check: `keller-lab-setups/rigs/rig4-2p-aux/TODO.md`.

## 6b. Optics (engine/optics.py, gui/optics_tab.py)

Microscope set-ups live in `optics.yaml` in the folder of the setup, which is made at the first change: components (band-pass, multi-band, long-pass,
short-pass, dichroic with an edge, or measured transmission from a CSV), the excitation filter
for each LED, the primary dichroic, and for each camera an optional splitter dichroic (transmit or
reflect) and an emission filter. LED spectra are Gaussians from `leds[].center_nm` / `fwhm_nm`.
For each channel the tab plots the delivered LED light, the detection band, and the chosen
fluorophore's excitation and emission, plus the opsin's activation and the laser line, and
scores: excitation (fraction of peak), collection (fraction of emission reaching the camera),
crosstalk from each other fluorophore (equal brightness assumed), excitation-light and laser
bleed-through (OD), and opsin activation by the imaging LEDs and by the laser. The built-in
spectra are approximations from published peaks; import measured spectra (FPbase spectra viewer
CSV export, or vendor filter curves) into `config/spectra/` for exact numbers.

FPbase (engine/fpbase.py, gui/fpbase_dialog.py): GraphQL API without account. Asked only when the search window is used, in a
thread, and never needed for a recording. One request gets the list of all spectra (kept in
`config/spectra/fpbase_index.json`, asked again after 30 days or with "Update list"); the search runs in that list, so what
is typed is not sent. "Add spectra" loads excitation (absorption if there is none) and emission of one state of a protein,
or of a dye, as a CSV into `config/spectra/`, listed in `imported_spectra` of `optics.yaml`. The names end in "FPbase", so
that they are not mixed up with the built-in ones. Proteins without a spectrum there are not found (jGCaMP8, December
2026). The few opsins there (ChR2, Chrimson, Chronos, ChRmine) stand among its dyes; they are known by name
(`fpbase.OPSIN`) and added as opsins, with the absorption or excitation as activation.

Legends (gui/legend.py): a click on a name hides its curve and shows it again. Hidden names stay hidden when the plot is
drawn again, until the program is closed. Only the display changes, not the assessment.

Three more views in the Optics tab (gui/lightpath.py, gui/spectrum_view.py):

- Light path: a diagram drawn from the current set-up (LEDs and excitation filters, combiner,
  primary dichroic, objective and sample, laser and galvo scan head, camera splitter, emission
  filters, cameras). Beams are drawn in the colour of the light they carry (solid when used by the
  current channels, dashed otherwise) and every element shows its transmission curve. Clicking
  an element opens it in the spectrum explorer. The diagram is drawn upright (all lab microscopes
  are upright): cameras at the top, the objective looking down at the sample at the bottom. Every
  element can be dragged to match the real set-up; positions are saved per microscope in
  optics.yaml under `layout` (element key -> [x, y]) and the beams are re-routed to follow.
  "Reset layout" removes them. The LED combiner and the laser coupling optic are
  drawn but not modelled.
- Live state (default on): the diagram shows the configuration of the current run: which LEDs are
  on (static) or pulsed by the board, whether the laser is off, on or armed (a stimulation plan will
  fire), each shutter's state, and which cameras are live, recording or calibrating. It is
  refreshed only when that configuration changes (a run starts or stops, a source or shutter is
  switched by hand), never per frame or per pulse: a 5 s recording redraws it twice (start, stop).
  It runs in the GUI process only and cannot slow the camera or board processes. Fluorescence to each camera is drawn only when a lit source
  excites a chosen fluorophore whose emission reaches that camera (`optics.emission_at_cameras`).
  Off: the plan view (what the chosen channels would use).
- Shutters (`shutters:` in rig.yaml, none by default): a board DO line each, high =
  open, covering `led:<index>` and/or `laser`. `auto` shutters are open for the whole board run
  (live, recording, calibration; the first trigger waits `open_ms`) and when a covered source is
  switched on by hand (aiming), closed otherwise. `manual` shutters are opened and closed from the
  Light path view (button or click on the blade), also during a run: the change reaches the
  outputs with the next chunk written to the board (within `board.buffer_s` on the NI board).
  A normal Stop keeps manual shutters as set; a board error and closing the program close them.
  The simulated board blocks the covered light, so closed shutters give dark simulated frames.
- A laser can also be **switched by a shutter** (`laser.switched_by: shutter`, Cobolt 561): the laser line moves it, so the light comes `shutter_open_ms` after
  the TTL and goes `shutter_close_ms` after it. Both are measured at the setup; without them no opto plan runs. A pulse is at least as long as the opening, the
  mirrors wait for the closing before they move, and several points in one event are refused.
- Ray diagram (engine/rays.py, gui/ray_view.py): elements in space (x, y the table, z the height), kept per microscope in optics.yaml under
  `rays`; without it the layout follows the light path (engine/ray_start.py, see below). `trace()` follows rays in space for the drawing and for the light lost at the edge; `Path` unfolds the
  axis of each source and calculates planes, magnification, focus and aperture with ray transfer matrices. Thin lenses, ideal for `surface: aspherical`; a spherical one
  bends each ray at both surfaces (Snell's law, N-BK7, no thickness, no dispersion) in `trace()`, while the planes stay those close to the axis. The slope at the
  sample stands for n·sin(angle), so that the pupil of an objective has the radius f·NA. Each source has one wavelength, and a dichroic either
  reflects or passes it. XY scan head, beam expander and beam condenser are two elements
  with the same `group` number: they move, turn and are deleted together. The view *Laid out flat* is the one from the side with the
  depth (y) added to x (`VIEWS` in gui/ray_view.py). Image planes are conjugate to the sample, pupil planes to the back focus of the objective. A two-photon focus is
  given by the formulas of Zipfel et al. 2003, for an evenly filled pupil. Calculated only while the view is open, and when something is changed.
  engine/ray_start.py makes the layout from the light path: LEDs, filters, dichroics (`bands`: what passes, where one edge does not say it), splitters, cameras or
  PMTs, scan mirrors and laser of the setup, and one sample for each colour, at the middle of what reaches its detector. All other values (places, focal lengths,
  objective, how LEDs are combined) are assumed so that everything is in focus. They stand in `assumed` of the element until the user types in another one.
- Spectrum explorer: tick any fluorophore, opsin, LED (bare or as delivered at the sample), filter,
  dichroic (T and R), camera detection path or the laser; linear or log scale (blocking), with a
  readout of every ticked curve at the cursor (values below 1 % also as OD).

## 7a. Look and layout (labstyle/, gui/theme.py)

The GUI follows the Keller lab GUI guidelines v2.0.0 (KellerLabFMI/lab-standards, see `AGENTS.md`).
`labstyle/` in the project root is an unchanged copy of the guidelines' style folder; `pyris.main`
calls `apply_style(app)` and `apply_plot_style()` once, before any window exists. GUI code holds no
colour codes, font names or `setStyleSheet` calls (tested in `tests/test_gui_guidelines.py`); painted
items (plots, the light path) read colours and sizes from labstyle's tokens. `gui/theme.py` only adds
small helpers on top: forms with the label above the field, `Status` (the lab status dot plus words
that wrap) and `StatusList`. A user can choose a theme for the colours (`gui/themes.yaml`, section on users).

Whatever can take longer than 3 s shows that the program works (`tests/test_busy.py`): a progress bar where it is known how far it is (`theme.Working`), otherwise the
loading symbol. `Status` and `StateDot` show it in place of the dot for the state "busy", which the engines can give too; "active" stays for what runs without
making anybody wait, such as a recording. The work itself is done in a thread or process of its own. Only the windows of a setup have to be made in the thread that also
draws: `gui/opening.py` shows a bar meanwhile that goes on with each step, or with each setup if a computer has several.

Two habits of PySide6 (it replaced PyQt6 on 2026-12-23):

- Python must not look for unused objects while Qt makes a graphics item, or the program crashes now and then while ROIs are
  drawn. `free_memory_between_events()` (gui/base_window.py) turns the automatic search off and does it from a timer. While something is recorded, only
  what was made lately is looked through: the search through everything holds all threads of the program for 20 to 30 ms (measured on Linux, 100,000 to
  150,000 objects), up to a third longer with *Quests* open.
- A closed window stays in memory for ever if a signal is connected to a `lambda` or `partial` that uses it. Call `deleteLater()`
  on every window that is closed while the program goes on; `tests/conftest.py` does it for the tests.

Window, top to bottom (guidelines 5.4):

| Part | Content |
|---|---|
| Top bar | `StatusDot` and words: Idle (grey), "Live, not saving" (grey), "Recording" (blue) with the file name and "n of N frames saved", "Calibrating, not saving", then "Saved" (green) or "Saved with N frames lost" / "Saved with problems" (red) |
| Top bar, right | `ResourcesBar` (`gui/resources_bar.py`, values from `engine/resources.py`): what pyRIS uses, in brackets the whole computer. pyRIS is the process of the window with all that it started; memory that these share (images) counts once. Read every 2 s in a thread of its own, one for the program, and only while a window asks. CPU is time, not the "utility" of the first page of the Task Manager, which is higher while the cores run faster than their nominal clock. Disk free, and below it disk write (all programs together): a column for each drive, at most four, then the fullest; the name of a drive only in the tooltip of its number, and before it while it is red. Red from 90 % on: CPU and RAM in all, a drive 90 % full or 90 % of the time busy. With several setups in one window it is above their pages |
| Problem strip | every engine message of level ERROR, every problem of a finished recording, every refused command; stays until acknowledged |
| Main buttons | Record (the window's only primary button; from Live, too, which then stops first), Live, Stop, Snapshot, a tick per channel: save it or not |
| Program icon | the pyRIS logo, for every window and the taskbar: `theme.set_program_icon`, picture in `gui/logo/pyris.ico` (its small sizes are drawn with fewer, thicker lines). The logo for documents is in `docs/logo/`. All in the violet of the theme Carbon (`theme.LOGO`), whatever theme is worn |
| Opening and closing film | the logo as an iris (`gui/iris.py`, about 1.3 s): its lines are straight, stiff blades, each on a pin on a ring. Before the first window they swing aside from the closed pupil until they are the logo, while the ring turns counter-clockwise; after the shutdown checklist has been closed the same film runs backwards, clockwise. Not when only the profile is changed. It opens in the violet of the logo, because no user is chosen yet (with `--profile USER` in the accent of that user's theme), and closes in the accent of the theme that is worn. A click ends it. **The program is loaded while the logo opens** (`loader.py`, a thread of its own): first what the choice of user and setup needs, then, also during that choice, the modules of the selected setup. The logo stays open until the first part is done, and while the dialog is made. That thread only loads modules and makes no Qt object. So whatever comes before the logo in `main.py`, `gui/iris.py` and `gui/theme.py` must not load pyqtgraph or numpy. No device is open while it plays. The guidelines (5.6) want no animations: this is the only one, a deliberate exception (2026-12-24) |
| Pages | `PageList` (gui/page_list.py) next to the page stack: icons only (names as tooltips), or icons with names; the button on top or Ctrl+B switches, kept as `display.page_names`. The usual order is that of `MODULES` there, on every computer of every setup, then what else a window has, then Quests; Channels, Devices and Settings stand apart at the lower border (`AT_THE_BORDER`). The pages that a program does not make itself come from `gui/all_pages.py`. Quests and Optics can be on every machine of a setup, switched in *Settings, Pages* (`engine/page_switch.py`, kept in `pages.yaml` beside the rig file). Names that users give the machines: `engine/aliases.py`. An entry can be dragged, or moved with its menu; `display.page_order` keeps the order, empty for the usual one. A page that belongs to another computer is not in the list (`hide_page`), nor is one that this setup has nothing for; one that is locked for the moment stays, below the others, and an entry is moved only among those of its kind (`in_order`). A page keeps its name in `PAGES` in code and settings; `TITLES` has what the screen says (Acquire: Imaging, ephys: Electrophysiology, Stim: Stimulation). So the row in the list is not the number of the page: `show_page(name)`, `page_list.item(name)`. Icons that labstyle does not have are in `gui/icons/`, drawn for this program in the same line style |
| Footer | frame count and thin progress bar, rate, write queue, dropped frames (missing in the camera counter or blank, counted while writing), free disk |

Colour meaning (guidelines 4): blue = main action, selection, an activity running; green = as
expected; yellow = works but needs attention; red = error, data at risk or a destructive action
(the Stop button in the stop dialog), and the button that stops a stage or a manipulator
(`theme.stop_motion_button`, red whenever it can be pressed), and nothing else; grey = off or no information. Plot lines,
opto targets use the style's plot colours. **Whatever stands for a wavelength has the colour of that wavelength** (data, not style): LEDs in the
timing diagram, beams, spectra, laser lines. It comes from one function, `engine/optics.py: wavelength_color` (CIE 1931, scaled to the screen;
`curve_color` for a spectrum). Without a known wavelength it is grey. The pseudocolours of the images are a choice of the user.

Nothing slow runs in the GUI thread: Record pressed during Live stops Live and starts from the
display timer once the engine is idle; snapshots and the laser connection are engine calls
(`save_snapshot`, `connect_laser`). On closing the engine ends in a thread of its own while the
shutdown panel shows its checklist (section 8).

Settings of the Imaging page: all in view without scrolling in a window of 1920 x 1010 px (a maximised
window on a 1080p screen), in every mode and with messages shown (`tests/test_acquire_layout.py`). Short
fields share a row; the button above Exposure or Frame rate chooses which one is set by hand; fields that
do not apply to the mode are hidden. Long texts end in an ellipsis with the whole text as tooltip
(`theme.ElidedLabel`, `ShortCombo`, `PathEdit`, `Status(short=True)`); errors are always shown in full.
The timing diagram gives way first when height is short (`_SettingsColumn`, 130 down to 72 px) and is
hidden while the schedule is refused. Below about 940 px window height the column can still scroll.

**No text on a page takes more than two lines** (`tests/test_short_texts.py`). `theme.label(…, wrap=True)` and `Status` are a `ShortText`: it shows the whole sentences that fit
into two lines at its present width, or as many words, then the symbol "i"; the whole text is seen while the mouse is over it, and after a click. So the first sentence
of a text has to say what matters. Errors are always shown whole, and what somebody has to read before going on (`whole=True`): the steps of the checklists, the question whose mouse
it is. Titles of panels and tick boxes are a few words; what else there is to say is their tooltip.
Everything that can be clicked or changed says on hover what it does, in at most 200 letters (`tests/test_hover_texts.py`). For settings the texts are in `gui/settings_tips.py`.

**Every window fits on a small screen** (gui/pages.py; `tests/test_small_screen.py` checks 1536 x 864 px, which is a 1080p screen at 125 %).

- Qt never makes a window smaller than the largest of its pages needs, also of those that are not open. So the pages are in a `Room`, a scroll
  area that asks for nothing: only the open page gets scroll bars, and only if it needs more than there is. Top bar, buttons, list of pages
  and footer stay in view. The sections of Settings have a `Room` of their own above their buttons.
- At full size on a 1080p screen (1920 x 1010 px) no page of the setups scrolls. Keep it so: a new page or panel should need no more than that.
- A panel with nothing but texts and fields is a `theme.TextPanel`: it asks for all the lines that its texts need. Qt counts one for a text that
  wraps, and cuts the others off in a low window.
- `Wheel`, for all fields in the pages and in windows of their own: Qt alone changes the value of any field that comes under the mouse while
  somebody scrolls, also the power of a laser or a holding current. So wherever something can be scrolled, only the field that was clicked last
  takes the wheel, and not within the same turn of the wheel (pauses below 0.5 s). Where nothing can be scrolled every field takes it, as before.

Panels that several windows have are one class with one title: the list of recordings (gui/recording_list.py: Recordings page, data viewer,
auxiliary recorder; each shows the columns it knows, and `part_kind` keeps the names under which profiles store detached windows), the log
(gui/log_panel.py) and the row for a folder (`theme.folder_row`). The data viewer shows when a file was written ("Saved"), not when the recording
started: only the folder is read for its list. The page Recordings asks the engine for what was recorded since the start of the program; the files in the save folder are
looked at in a thread (`Lister` in gui/recording_list.py) when the page is opened, never while something is recorded. Every table is set up by `tables.set_up` (gui/tables.py): no grid, text under its
header, numbers at the right; rows are numbered only where messages name them by number.

Pages (gui/main_window.py): Imaging, Electrophysiology (gui/ephys/page.py), Stimulation (gui/stim_page.py), Data viewer
(gui/playback_page.py, `Playback` in the code and in the profiles), Calibration, Optics, Recordings (gui/session_page.py), Devices (gui/devices_page.py), Settings (gui/settings_page.py). The
intensity strip and Snapshot on Imaging use only the preview frames the
display already gets; they never touch the camera queues or the files.
The channel ticks set `Engine.unsaved` (suffixes), which `start_recording` reads once. The board runs the same plan whatever is
ticked. A camera of which nothing is saved (`job["shown"]`) runs as in the live view until the recording ends, and an error of it does
not end the recording. A multiplexed camera with one unsaved channel writes the frames of the others (`record["saved"]`); the counters of
all its frames are still checked for losses. `_acq.json` names what was not saved in `channels_not_recorded`. No channel ticked: a recording
without images (`job["saved"]` empty). It has one file, so one stack ID, whatever its length, needs no space on the disk, and ends as planned with its
board plan, or by the clock if the board follows the images. Without the live view during recordings (`job["dark"]`) the cameras are not
started, and their lines, those of the LEDs, marker and acquisition active stay low; start trigger, stimulation and stack ID are given on the
board's own clock. Engine messages carry a
level (INFO, WARN, ERROR) for the Devices log. The mouse ID of the Imaging page goes into
`_acq.json` under `session`; it is empty at every start. Experimenter, project, experiment, state and notes (`session_info`) go there
too when `display.session_details` is on; off (the default), the form and the note field are hidden, what was entered stays in the
settings but is not saved with recordings, and the experimenter is the name of the open user profile (also in the stack ID files and
the logs of PSF and laser power). Which mouse a stack ID belongs to is kept by ExpLog, not by pyRIS. A `_rois.json` whose mouse is missing or not the chosen one is loaded only after a warning; without a
mouse ID it never offers the other recordings of its day, because they could be of another animal. Settings writes changed sections to `settings.yaml` of the setup, merged
after `rig.yaml` and before `session.yaml` in `load_config`; device sections take effect
after a restart because devices are opened at start.

## 8. Safety

- All TTLs low and galvos parked on stop, on errors (board thread `finally`), and on close.
- Laser emission off at stop and close. Power above `laser.max_power_mw` is refused, never clipped.
- Emission is switched on only after every check of a run has passed, and off again if its start fails. A laser that
  does not confirm "off" is reported as an error (its TTL line is low all the same).
- Manual laser in the calibration tab is off by default and marked CAUTION; it uses the power set there.
- Page Channels (`gui/in_out.py`): the tabs Inputs and Outputs (Shreyas, 2026-12-27), filled when the page is first seen, because that loads the drivers. `catalogue.in_and_out`
  makes the lists from the `wiring` of the drivers and `Engine.outputs`; a terminal or counter that gives a signal has `gives` in its `Wire`. `catalogue.device_of` names the board.
- Test outputs (page Channels, `Engine.outputs`, `set_output`; also of the ephys, there through `Core.test`): every digital output by hand, only while idle. They go
  off when the tab or the page is left and before every run. The button shows the state the board has confirmed.
- Outputs with a `risk` (`engine/auxrec/hand_tests.py`, `engine/twophoton/hand_tests.py`, those that a user has added): `set_output` refuses them without `sure`, which the panel gives only
  after both dialogs of `gui/risk_dialog.py` (Shreyas, 2026-12-27). One at a time, 60 s at most (`TRAIN_S`). The auxiliary recorder plays them from the memory of its board. Those of the scanner's board
  belong to its driver in the acquisition process, which also ends the time.
- Table of the outputs (`gui/in_out.py`, `engine/line_edits.py`): names and descriptions are in `line_notes`, lines at their place in the settings, outputs that a user has added in `extra_outputs` (one that was
  removed is None), signals of the function generator in `test_signals`, filters in `channels_shown`. All go through `save_overrides`, so into the profile of the user on this setup. Changes of a device wait
  in `_pending` for a restart.
- Function generator (same panel, `engine/function_generator.py`): each output that is on can have a wave. The board plays them all from its sample clock
  (`HandWaves`), not a timer; exceptions, for a look at a wire only: boards without a clock for their digital lines, and the start trigger and sync pulse of the
  ephys, which software sets (up to 5 Hz). `limits()` has a highest frequency and a shortest time high or low for each kind of output; beyond them a wave
  is refused, by the engine and again by the board. The pulse outputs of the ephys play a finite train of 60 s from their counters.
- Every change of an output meanwhile stops the waves and starts them again, so a light switched off is off at once. A light that pulses keeps its automatic
  shutter open. A manual shutter that a wave moved is closed at the end.
- Galvos: each axis with its own shape, frequency, amplitude and offset (default `calibration.center_v`), refused beyond `galvo.limit_v`; square and ramps
  up to 20 Hz (a choice, not from a data sheet) and with jumps up to `galvo.max_step_v`. An axis without a wave waits at the centre. The laser stays as it is, so off
  unless it is switched on by hand. Afterwards the galvos are parked.
- Largest step of the galvos (`galvo.max_step_v`, widefield and fiber photometry): no mirror is moved further than this at once. A longer way is made in equal
  steps, each followed by `galvo.settle_us`, and the laser is off from the first step until the mirrors stand still at the end. In a run the steps are samples of
  the board: a move begins earlier if the next pulse needs it, and a plan without enough dark time for it is refused before the start. While nothing runs (aiming, parking,
  after Stop) the steps are timed by software. Twice `galvo.limit_v` or more (the default, 20 V) divides nothing. Two moves can still be longer: the first one
  after the program opens and the one after Stop, if the board cannot measure its own analog outputs (`_hw_galvos`), because then the place of the mirrors is not
  known, or only as of the last samples counted. The two-photon scan heads do not have this setting.
- Test inputs (`gui/input_tests.py`, Channels pages of the auxiliary recorder and of the ephys): only looks at what is read anyway, four times per second and only while the page is
  seen; with a closed loop that needs the computer as rarely as the other plots (`live_view.due`). The outputs of the ephys are on the other tab.
- The test pulse of the Opto page is a board waveform (`pulse_generator`), so its length does not depend on the window.
- **If the program crashes or is killed, a recording goes on to its planned end** (`engine/alone.py`, `tests/test_alone.py`), because the cameras, the board and the two-photon
  scan have processes of their own. They notice within a second that the window is gone. A small window (`gui/alone_panel.py`) then tells until when it records, and has a
  button that stops it. Afterwards, and at once if nothing was recorded, the processes close the files, switch the outputs off and end. A pyRIS that is started meanwhile waits for it.
  Not without the window: a two-photon z series (the program moves the stage) and the stack ID of a next file, so the recording goes on in the present file. `_acq.json` and
  the reference image are then missing; the pulses of the stimulation are written as planned when each file begins. The ephys core ends with its window, because its currents
  need somebody who looks. A camera that gives no image for 10 s ends by itself. The auxiliary recorder and the photometry with a detector go on until the start signal has ended.
- PMTs, laser power, imaging
  laser and opto laser belong to the process of the window, the lights of the fibre photometry to the one that records. `engine/guard.py` starts a small process that waits for the end
  of the program, and of a recording that goes on. If the program did not say that all of them are off, it opens each with its driver and closes it again, which leaves it in its safe state, and
  tries again for 30 s if a device does not answer. It never touches a stage. What it did is told at the next start. Nothing is started for simulated devices.
- **One device that fails does not end what the others record** (`tests/test_one_failure.py`). A camera that is lost, whose process dies or whose disk is full ends its own files;
  the other cameras go on to the planned end, and `_acq.json` names in `channels_not_recorded` what is missing in a file. When no camera is left, the recording ends. If the
  process of the board dies, it is started again (three times at most), and that switches all its lines off; a recording cannot go on without it.
  *Connect all* starts the process of a lost camera again.
- **Windows signs out or restarts:** it is asked to wait (`gui/session_end.py`), while something is recorded until the user has stopped it, otherwise until the
  window has gone through its shutdown checklist.
- **A crash leaves a trace:** `logs/pyris_….crash` says where every thread was, and the next start tells that the program had not been closed.
  Windows cuts nothing off by itself: when the PC loses power, the board's power-up state decides, so set all lines
  low in NI MAX.
- **Shutdown checklist** (Shreyas, 2026-12-23; `engine/shutdown.py`, `gui/shutdown_panel.py`). Closing the main window hides it and shows
  what is being done, step by step: settings or profile kept, recording stopped and its files closed, lights, shutters and board, opto
  laser, LED drivers, each camera, data viewer, compression, no process left behind; two-photon: scan, imaging laser shutter, laser power 0,
  PMTs, opto laser, files, stage, scanner and digitizer. If nothing failed the panel closes by itself after 2 s. If a step failed it stays,
  with what to check, until somebody closes it; the program ends with it.
  - Green means confirmed: a process says that its device closed without an error, a driver raised none. Grey ("Not used") is a device that was
    never connected; it does not keep the panel open. A device that was lost during the session is red: nobody knows what it does now.
  - A step that fails does not keep the others from being done. Light goes off first, waiting for files and compression comes later.
  - A process that does not answer for 10 s is ended, which is red. Files are waited for as long as they are being written.
  - A recording that is shorter than planned because of the closing is no failure; lost frames and write errors are.
  - Closing waits for the compression of the last recordings. When only the profile is changed it goes on in the background.
  - Several setups in one window end at the same time, each with its own list.
  - The panel says what the devices have reported. It does not measure light: an LED switched to CW by hand is not seen, for example.
  - Every engine has `shutdown(checklist)`; its steps go through `Checklist.work`.
- **Startup checklist** (`engine/startup.py`, `gui/startup_panel.py`). After a setup and a profile were opened, also when only the
  profile is changed, the same kind of panel shows that every device is there and every output in its start state. Widefield: line
  assignments, lights, shutters and board, LED drivers (TTL mode at their set current), opto laser off, each camera. Two-photon: scanner
  (shutter closed, galvo parked, resonance off), imaging laser shutter, laser power 0, PMTs off, opto laser off, digitizer, stage.
  Auxiliary recorder: its board; its stimulation lines are not touched before a module is armed or somebody tries one by hand.
  - The devices open by themselves when the engine is made, and their drivers switch off what they can while they open. The steps wait
    for that (60 s at most), switch off once more and take only a confirmed answer as done.
  - It never moves a stage, never homes one and never opens a shutter. (A Thorlabs rotation mount for the laser power turns once while it opens, because it cannot know its angle; the laser's shutter is closed before.) The check itself sends nothing to the stage;
    its position is read all the time, as before.
  - The gain of the PMTs goes to the start value of the profile (`default_percent`), as before; the PMTs stay off.
  - An opto laser on the auxiliary board is not in the list: pyRIS does not connect to it, and only the Stimulation page speaks of it.
  - The main window takes no clicks until the check is over; "Stop checking" goes on without it. If a step failed the panel stays, and the
    main window can be used beside it: Connect all on its Devices page tries the missing devices again (auxiliary recorder: Connect).
  - Closing the program ends the check first, so that two checklists never switch the same devices.
  - Every engine has `startup(checklist)` from `StartsUp`; it gives `_startup_steps()`.
- The board process ending, or a camera that gets no frames for 3 s, is reported during the run, not after it.
- Windows does not go to sleep during a recording.

## 9. To check on the rig

1. pco: ROI coordinates with binning 2 and 4 (`PcoCamera.configure`), that `image(0)` in fifo mode
   removes the oldest image, the real line time and trigger delay (`sensor.trigger_delay_us`), and the
   minimum time between triggers (`sensor.frame_overhead_us`).
2. NI board: model, port0 width, line wiring (`board.*`), and that 100 kHz streaming has no underflow
   with the PC busy (raise `board.buffer_s` if needed).
3. LED rise/fall times against `led_limits.min_on_us` and the guard time.
4. OBIS: digital modulation mode and the commands in `ObisLaser.COMMANDS`.
5. Galvo scale and limits (`galvo.limit_v`, `galvo.park_v`, `galvo.settle_us`, `galvo.max_step_v`).
6. Write speed of the data disk (`storage.disk_mb_per_s`; 1.0 GB/s measured on the PC this was written on, a RAID
   behind a PERC H730P; Windows takes more for a while by keeping it in memory): 2 cameras x 1200 x 1108 x 2 bytes x 100 Hz = 530 MB/s.
7. Meaning of `ROI_Constant`, `ROI_height`, `ROI_width` in the existing `.wii` files.
8. Exposure outputs: the PFI wiring from each camera's SMA #4, that `configureHWIO_4_statusExpos`
   works with the rig's firmware, and whether counter sample 0 is board tick 0 or 1
   (`NiBoard._hw_play`).
9. pyRIS start trigger out: that the auxiliary program sees the 10 ms drop between files (otherwise raise
   `board.recording_trigger_gap_ms`).
10. Without opto: digital outputs on their own clock (needs a board whose port0 is hardware timed, M or X series).
11. Test outputs on the page Channels: go through all of them once with a scope or by eye. A camera trigger switched by
    hand starts no picture, because the cameras are armed only for a run. Function generator: frequency and pulse length of each kind
    of output with a scope. Galvos: start with a small amplitude and check amplitude and frequency against the manual of the scan head.
12. Prime 95B: frames started by the board (edge trigger), the shortest time between two triggers, region steps, and what
    PyVCAM reports while it waits for a trigger (`drivers/camera/photometrics.py`).
13. pco.panda: its name as the camera gives it, trigger delay, shortest time between triggers for small regions.
14. NI boards on USB: that `do_max_rate` is given, and that streaming on four of them at once has no underflow.
15. Cameras that run at their own rate, with an oscilloscope on the exposure output and the LED line: the LED goes on after the readout and
    off before the exposure of the first row ends; it keeps its state between the bursts and at the start; no pulse comes out of the camera
    before its first exposure; the first image has the number 1; the frame period that the pco says is the one on the oscilloscope.

## Live view during a recording, and the data viewer

- The images keep updating while recording. The camera process hands every frame to the writer first; a
  separate thread then copies the newest frame to shared memory for the
  window. While recording the live view runs at `display.live_rate_hz` (default 10) at most. It pauses at once when more than
  6 frames wait in the camera driver, and when more than 6 wait for the disk and the oldest of them for more than 0.5 s: a disk that
  is late for a moment is no reason. The pause is 0.5 s, twice as long each time that it was too short, 5 s at most (`PreviewFeeder` in
  `engine/workers.py`). It continues at half the rate (0.5 per second at least), then speeds up again after 10 s without delay. An error in the display copy only
  ends the live view. `display.live_during_recording` (Imaging, Recording) switches it off, also
  during a recording.
- Camera and board processes run at Windows high priority, compression below normal.
- Measured with two simulated cameras (not the rig), full frame, 99.8 Hz each, window in heavy use: all
  frames saved with the live view on and off. With every processor core kept busy by other programs the
  reader fell behind by up to 1.7 s, with the live view on or off; the driver buffer (2,000 frames) holds 20 s.
- The data viewer (`engine/playback.py`, `gui/playback_page.py`) opens files read-only and reads in its own threads. It
  waits while a recording or calibration runs. Traces are the mean raw pixel value of a region in every
  frame, without the 14 time-stamp pixels; blank frames have no value.
  What else there is of a recording is looked for by its name, in threads (`engine/recorded.py`): `Look` finds the signals (`Source` in
  `engine/ephys/trace.py`, a class for each kind of file), the pulses of all programs, digital inputs, events, and all files; `Reader` reads the samples,
  first the lowest and highest value of each 256. Neither begins anything while this program or one of its pages records (`EphysTraces.waits`).
  A new kind of file gets a line in `recorded.WHAT`, and if it has signals a `Source` in `trace.KINDS`; `tests/test_recorded.py: found_of` fails for a file
  that a program writes and the data viewer does not know. A recording without movies has positions at 100 Hz (`RATE_HZ`) from its first to its last signal or pulse.
  A table in which every line has a time of its own is a `Timed`: photometry (`Lights`) and behaviour camera (`Camera` in `engine/behaviour/film.py`). It is in memory,
  and a gap in it is a gap in the trace. Folders of other computers (`ephys_folders`) are listed in a thread too, so that one that does not answer never holds the window.
- **Shared folder of the Main** (`engine/shared.py`, `gui/shared_part.py`; issue #489): `data/shared/<setup>/` on the Main has the running stack ID, the save folders
  (`linked.py`) and `setups/`, the section `rig` of each machine. `config.apply_lab` works out `current_stack_id_file` from it, only from settings: no server is asked while
  a program starts. A Listener finds the folder from what was entered (`rigs/shared_folders.yaml`), from `rig.shared_folder` in the private settings of the Main, or from the name of its
  computer. Only the Main makes it. An imaging program always uses its own. A path for `current_stack_id_file` in a rig file or its private file comes before all this; profiles never count.
- **Recordings on the linked computers** (`engine/linked.py`; issue #383): each window (`BaseWindow._say_where`) writes where it saves into a small file beside
  the one with the running stack ID, in the shared folder of the Main, so nothing else has to be entered or linked. The path for the others comes from the shared folders
  in the registry of Windows, or from the network folder behind a drive letter. pyRIS shares no folder and opens no port. The data viewer takes only folders that
  have answered, each tried in a thread of its own. The same file says that the computer records, at once when Record is pressed (`helpers.when_one_begins`)
  and then every 2 s: `EphysTraces.waits` and `Player.hold` are true then, and nothing is read from any linked computer. No news for 10 s counts as recording.
  Only a recording that was clicked is read (`PlaybackPage._open_newest`, `_by_itself`).
  The viewer looks every 0.2 s, so a read that is under way ends within a few tenths of a second. Programs with simulated devices take no part.
- **Without a setup** (`engine/viewer.py`, `gui/viewer_window.py`; issue #386): `ViewerWindow` has one page, `FolderPage`, a `PlaybackPage` that keeps its folder and has no folders of a setup. What
  the page asks of an engine (`cfg`, `player`, `state`, `sensor`, `stim`, `recordings`, `finished_files`) `Viewer` gives, without devices: what is added to the page
  and needs more of the engine has to be added there, too. `Listing` (`engine/listing.py`), on every setup, looks through a chosen folder in a thread and tells what it has after 1, 3, 7, ... s. `add`
  puts entries of `find_recordings` together that have the same stack ID and no file of the same kind; otherwise both are listed. `places` and `records` in an entry
  say where its other files are, so that opening one does not search all folders again. `helpers.recording` holds the search and the player: unlike in an imaging
  program nobody here knows whether cameras and disk of the program that records keep up. Kept: folder and look of the window in `data/viewer/<user>.yaml`, not on the NAS.
- **The same on every setup** (`engine/viewing.py`; issue #420): `stack3d`, `hologram`, `cells`, `saved_lifetimes` and what the page keeps in `display` (`viewing.DISPLAY`) belong to the user, not to a
  setup. `PlaybackPage` puts them into the settings of any engine with `viewing.take`, from `users/<user>/viewer/choices.yaml`, which goes to the NAS with the profiles;
  `viewing.keep` writes what was changed, when the page is shown and at the end. Profiles do not hold them (`viewing.without`): each profile had a copy of the defaults of
  the version that saved it, and a size of a pixel that was entered in one program was unknown in the others. A new choice of the page goes into one of these places, never into
  the settings of one kind of engine. The files of Iris do not say which microscope they are from: the size of a pixel is kept by the voltages of the scanners, their
  pixels and lines alone.
- **Files that were not made by pyRIS** (`engine/formats/`; issue #415). `formats.KINDS` says which module reads an ending; it is imported, with its package, when the
  first such file is opened, so neither the start nor a recording depends on it. A module has a class made from `other.File`: `parts` (`other.Part`, images of one
  size with times, depths and channels) and `plane()`, which reads one image, or some lines of it if `by_lines`. `other.OtherMovie` makes a `playback.Movie` of each
  channel. One file is a whole recording with all its channels, so what goes to another process as text is `Movie.source`: the path, "|" and the number of the
  channel. `Movie.layout` gives the z series, `Movie.whole_frames` says that a strip costs as much as a whole image. Signals: `signals_of()` of a module in `WITH_SIGNALS`,
  asked by `trace.find`. Files with lifetimes (`lifetimes.LifetimeFile`: `ptu.py`, `sdt.py`, `flimage.py`; issue #675) give `summed()`, the photons of each pixel and step of time, and `clock_of()`;
  `twophoton/flim/saved.py` makes of them the same `View` as of live photons, and `offline.py` of the photons of pyRIS. Recordings of Trodes (`trodes.py`) have only signals: they are read piece by piece, and missing samples are found from the numbers of the samples by halves,
  so a file of many gigabytes opens at once. `find_recordings` does not know these files: the list of a setup shows only its own recordings until a folder is chosen, and `listing.Listing` asks
  `formats.found_in`. The packages (czifile, nd2, liffile, oiffile, ptufile, sdtfile, imagecodecs) are BSD-3-Clause; nd2 is installed without dask and ome-types, which reading does not need
  (`tool.uv.dependency-metadata` in pyproject.toml).
- **Filters for the signals of electrodes and of a cell** (`engine/ephys/filters.py`, `gui/signal_filter.py`; issue #345), only for the view: each frequency of the
  signal is multiplied by 1 / (1 + q⁴), with q = 1 at the limits and the frequencies scaled as in a digital filter. That is `filtfilt(butter(2, ...))`, compared in
  `tests/test_ephys_filters.py`. What is farther away than `Filter.lead_s` does not count, so `Reader` filters any piece by itself: first those on the screen,
  and at most `FILTERED` samples (about 0.1 s) before it looks whether a recording has begun or something else is wanted. Of a filtered signal it keeps the
  lowest and highest value of each 256 samples, too. `Source.signals` says which channels can be filtered; the choice is `display.ephys_traces.filters`. The reference (issue #372) is a part of the same choice:
  `Filter.taken` reads the samples less the mean of the channels `less`, for `Reader` and for `responses.py`.
- **Mean response around each trigger** in the data viewer (`engine/responses.py`, `gui/responses.py`; issue #369): the triggers are the pulses of a `Row` (stimulation, digital
  inputs, events) that begin at least `interval_s` after the end of the one before. Each trigger has its own baseline: (F - F0) / F0 for light (`Source.light`, and all ROIs), as in
  `fiber/aligned.py`, else the difference. The traces read the frames around the triggers beside every step-th one (`Player.set_also`). `SignalResponses` reads the samples in a
  thread, waits like `Reader`, and filters each piece with `Filter.lead_s` around it. No mean of samples has some from before and some from after the trigger. The choices are in
  `display.responses`.
- The images of the behaviour camera in the data viewer (`film.py`, `gui/behaviour/film.py`): the last one that was taken until the time of the cursor. While it plays,
  they follow the time and not the frames, so all of them are shown, whatever *Downsample to* leaves out of the others. One thread for each camera reads the newest
  wish; 1 to 3 ms for an image. The file is closed after 2 s without
  a wish, so that it can be deleted or copied. A video without an index (after a crash) stays open instead: to count its images all of it has to be read.
  "Downsample to" sets the share of the frame rate used for the images and the traces (default 1 %, every
  100th frame); the frames in between are skipped, not averaged, so faster signals can alias.
- "Average" (`engine/runningmean.py`, 1 to 200 frames): the images on screen are the mean of the frames before the wanted one and itself, without blank ones, before they are
  divided for ΔF/F; the time stamp of the pco stays that of the wanted frame. It is kept as a sum in whole numbers, so that the next frame costs two reads. An average is
  left when a frame far away is wanted, but not twice in a row, so that something is seen while the slider is drawn. In a z series only frames of one depth.
- **Registered live images** (`engine/registration.py`, button *Register*, `display.register`; issue #419), for the screen only. `OnlineRegistration` runs in one thread of the
  window, not in a process that acquires, and keeps only the newest image of each group (all channels of a scan, or one camera), so nothing waits for it. It gets the
  copies that the window has anyway: when the recording is behind, no images come, and it rests too. `Reference.find` is the comparison of the cell search
  (`zstack.Aligner`), without waves longer than `SLOW` pixels, which are light and activity; images above 768 pixels are compared 2 or 4 times smaller. A channel in which
  nothing stands out is left out. Measured on 4 cores without a graphics card: about 6 ms per channel of 386 x 750 pixels, 26 ms for 2048 x 2048.
  **Dim images:** the best place of one image with few photons is wrong by a pixel or two, so an image moved by it jumps although the animal is still. The median of three
  (as it was at first) hid only part of that, and came one image late for fast movement. Now each frequency counts by how far the reference stands out of the noise there,
  and how likely each place is is carried on from image to image (`Reference._go`): `COST` for each pixel the animal goes on, `FAR` at most. A bright image decides alone, of
  dim ones several count together. The whole pixels on screen change only when the place is clearly another one (`STAYS`). Measured with a dim two-photon recording, 15
  images per second, single images: with simulated photons and no movement 72 % of the images were shown 1 pixel off before, none now. In its real movement (off by 2.4 and
  1.6 pixels rms without registration) they lie 0.6 and 0.5 pixels off, before 0.9 and 1.2; that is measured against the same comparison with a better reference. The mean of 4
  images as they come would be steady too, but lies 1.3 and 1.4 pixels off, because it lags behind.
  Two-photon: while it is on, the acquisition process averages only the frames between two images on screen, the window the rest after they were moved
  (`TwoPhotonEngine._display`). `set_registered` tells the engine the median of the shifts on screen over the last second, at most twice per second; `regions_now` are the ROIs where
  their cells are in the frames as they come, for the live traces and for opto targets made from ROIs. `simulation.moves_px` makes the simulated animal move.
- `simulation.lose_frames: [40, 41]` makes the simulated cameras lose these images, to test the counting.
- `simulation.prerendered: true` lets the simulated cameras keep up with the full data rate for such tests.
- Images start with Auto contrast on and the histogram over all possible values (ΔF/F images with fixed limits, see below).
  The histogram lies in a 92 px strip under the image; colour, Full range and Auto contrast are stacked to its right in a
  column of the same height. In the data viewer, in the overview of several units and for the behaviour camera it is a vertical column to the
  right of the image (`ImagePanel(vertical_lut=True)`), so that a low panel keeps its height for the image.
  The histogram shows all possible values (counts 0 to 65,535, two-photon -4,000 to 32,767, ΔF/F 0 to 3, behaviour camera 0 to 255), or with the zoom
  button the part around the limits. Its bins are fixed, so that the curve does not jump from frame to frame.
- The live images of the two-photon (`ScanPanel.PLAIN`) have a plain strip instead: a histogram 46 px high, below it the values of black and white, and *Auto*, which goes from the
  darkest to the brightest pixel (issue #850), so that a few very bright pixels show that a PMT is on. Everything else about the limits is as below.
- "Auto contrast": 0.5 and 99.8 percentile of the image, averaged over about 0.5 s; the image always has these limits. Those drawn in the
  histogram stay until they are off by more than 8 % of its present axis, then they glide there (`_Follower` in `gui/image_panel.py`).
  They do not move while the mouse is on one of them; dragging one switches Auto contrast off. "Full range" goes back.
- The data viewer opens with the ΔF/F traces; "Traces" also offers the mean, or both. The panel that holds them (`below`; issue #421) is there while `_wants_traces()`: ROIs on
  images with a time series (`Layout.timed` for a z series), or no images at all. `_fold` is what the user wants instead; opened by hand holds for one recording, closed until
  it is opened again. *Average* and *Images* are above the images, because they belong to them.
- **Estimated spikes** (`engine/spikes.py`, `gui/spikes.py`, `display.spikes`): the trace divided by its median, less a slow baseline (smoothed with 0.5 s, of it the lowest value
  within 60 s, and of these the highest), then the best fit by jumps that are never negative and decay exponentially (OASIS, Friedrich et al. 2017). No penalty, no rise time
  and no fit of the decay for each cell, because none of them helped with recorded spikes (Pachitariu et al. 2018). It equals non-negative least squares (tested) and takes 16 ms for
  12 min at 60 Hz. It is made when a trace has been read to its end, at most 50 ms at a time in the window. Only the button "Estimate spikes" makes them, for the open recording; it is not kept in the profile. Likeness to the true
  spikes of made-up cells (60 Hz, decay 0.7 s, in steps of about 0.1 s): 0.88 with noise of 10 % of a frame's light, against 0.39 for ΔF/F itself; 0.60 against 0.34 with 30 %.
- ΔF/F in the data viewer is the mean of a region divided by its own median over the shown (downsampled) frames, so
  baseline is 1, as `act` in the metafiles. The camera's dark offset (about 100 counts) is not subtracted.
- Data viewer, Images "ΔF/F" (off by default): every pixel divided by its own median over the recording, baseline 1. The
  median image comes from 101 frames spread evenly over the recording (blank ones left out), whatever the downsampling;
  the traces use all shown frames, so the two baselines can differ slightly. It is computed once per recording in its
  own thread, in strips of lines, on all cores (see below), and waits during a recording like all reading. Until then the images stay in counts. The time stamp pixels are shown as baseline. Limits start at 0.9 to
  1.1 and are kept apart from those of the counts.
- **All cores, but never during a recording** (`engine/helpers.py`): the median images, the traces beyond the first about 500 frames, and the search
  for a reference image are computed by processes of their own with a low priority, one per core. While this program or another pyRIS on the
  same computer records, shows a virtual reality or has a closed loop switched on, the data viewer ends these processes and reads with one thread, at most 80 MB/s; the search tries one angle
  after the other. Every window says what it does (`helpers.tell`), other programs see a file in the folder for temporary files that has to be new.
  Results are the same, bit by bit, with and without these processes (tested). Lossless copies (.h5) can only be read in whole frames: their
  median images are computed by one thread.
- Gamma: the curve over the histogram is the brightness between black and white, `((v - lo) / (hi - lo)) ^ gamma`; its
  handle sets 0.1 to 5, a double click goes back to 1. Display only: files, snapshots and traces keep the counts.
- `camera_folders` gives each camera its own folder for movies and .wii ("" = the save folder); `_acq.json` lists every movie's path.
  Free space is checked per drive. The data viewer puts the channels together again.
- Channel colours: `display.channel_colors` (default ch525 green, ch610 red, both grey on two-photon setups; other names from the wavelength in
  them, else grey), black to that colour, also in the bar under the histogram. One choice for every page. Files
  and snapshot PNGs keep the grey counts. An own colour is kept as "#rrggbb"; its code is typed in the list of the colour button (`ImagePanel.hex_edit`).
- The recording region fills the view. One thumbnail for all channels, in grey because the region is common, shows it
  on the whole sensor: at the bottom right of Imaging and Data viewer, beside the traces, with the first channel shown and
  the last full-frame image since the program was started dimmed around it, if there is one. While a region is drawn the whole
  sensor is shown. The data viewer takes the place from the .wii file; older recordings without it have no thumbnail.
- Only as many image pixels as the screen can show are coloured and drawn (every n-th; all of them when zoomed
  in), so that drawing does not take processor time from a recording.
- Under the save folder, or under each camera's folder, Imaging shows the free space of its drive and how long it
  lasts at the present data rate (less the `min_free_disk_gb` reserve). Cameras on one drive are added up. Red when
  the planned recording does not fit.
- After a zoom or pan by the user, every image and graph shows the same small button in its upper left corner, which brings the first view
  back (`gui/reset_view.py`). A graph that the mouse can zoom gets it with `ResetView(home).add(plot)`; `tests/test_reset_view.py` finds
  those without. pyqtgraph's own "A" button is hidden there.
- ROIs of the data viewer: rectangle and circle by dragging, polygon by clicking its corners (double click finishes, right
  click takes back a corner). A pixel belongs to an ROI when its centre is inside; a polygon that crosses itself
  follows the even-odd rule. The ROI row stands under the images, as on the two-photon Imaging page. *Move*, an icon without the word like the shapes and never in the accent colour, is on while
  nothing is drawn (`shape_buttons`, key None).
- ROIs are a view for the moment, on Imaging and in the data viewer, and are never saved (`gui/regions.py`). A click selects the ROI under the mouse, the smallest if
  there are several; its line is thicker. The arrow keys move it by a pixel, with Shift by ten, to where they point on the screen, also in a flipped view; Delete
  deletes it. The keys belong to the image that was clicked last, so they do nothing while something is typed. An ROI cannot be moved off the image.
- In the data viewer, a double click plots the trace of one ROI alone (`PlaybackPage.alone`; pyqtgraph sends a click before it, which selects), and
  *Hide outlines* takes the ROIs off the images. The search for cells also gives one image of the whole recording (`celljob.py`, `picture.npy`, made in its own
  process), which is shown in place of the frame of that channel until somebody plays or goes to another frame.
- The Opto page has a single image and keeps the (grey) thumbnail in its corner; there it hides while something is
  drawn and when the mouse is over it.

## Aligning the channels of several cameras (engine/coregister.py, gui/align_window.py, gui/lay_window.py)

A wish of the lab, 2026-12-28: channels with different light paths have to be aligned before ROIs are compared. Two points by hand, as before, were not enough.

- Only blood vessels are compared, dark or bright, as wavelengths and filters change all else. `find` tries every quarter turn, each also mirrored, and says whether it is sure: the vessels have to agree, and clearly
  better than in any other position. It never moves anything if it is not. `improve` stays near where the user has put it. It looks
  roughly at all places there first and closely at the best ones: from the start alone it ended at places where a few vessels happened to agree. It says that it found one only if that is clearly better than the others.
- `finer` is its last step, only if it is sure: in larger images it looks how far off the vessels still are in each part, and takes the one move that fits all. On 53 recordings of the lab with two cameras `find` was sure in 51,
  all right, and 1 pixel off without this step (0.01 mm), about half a pixel with it: better in 30 recordings, the same or not to be told in the others, at most 0.6 px worse in two hazy ones. Stretch and shear were 0.1 %, so shift, turn, size and mirror are enough. Between days cameras moved by 0.05 mm, at most 0.2 mm:
  align each day again. The head plate lies at another height than the brain, so its edges may stay apart.
- Five numbers, as for a template, in pixels of the sensor. So they hold for another region or binning. They are kept beside the recording and, as a beginning for the next one, per setup on this computer.
- `Movie.placed` moves the ROIs, not the data: raw pixels are averaged, nothing is interpolated. Only on the screen the image of each channel is laid as the first one lies (`ImagePanel.lay`), so an ROI has the same outline in all.
- *Before anybody has aligned them* all cameras open the same way round (`orientation.py`): only left to right and top to bottom, from the last alignment of the setup, else by `find` in a thread, once per setup. ROIs do not
  use that, because nobody has checked it. The buttons are highlighted if the image differs from what the camera saw.
- *Aligned copy* (`aligned.py`, a `Copying` as that of a miniscope): a recording of its own, never in place of the recorded one. The time stamp of the camera stays in the first pixels. Its name has no digit at the end,
  as that would be a stack ID, and it is no part of the `.h5` of the recording.
- `LayWindow` is what this window and *Auto ROIs* share: moving by hand around a place that was put right first, work in a thread that ends when something is recorded.

## Brain areas (engine/brainmap.py, engine/brainalign.py, gui/brain_window.py)

Widefield only. It replaces the ROI templates of the LabVIEW program and its call of MATLAB (`imregtform`); pyRIS needs no MATLAB.

- *Places* are in mm on the brain seen from above: to the right of the midline, and in front of lambda. `Placement` puts them on the sensor from two points on the
  midline, lambda and bregma (4.2 mm) or the inferior cerebral vein (7.35 mm). Whether the image is mirrored cannot be known from them, so the user says it once
  (`brain.mirrored`); until then there is no map.
- *The map* is an image of lines with 25 µm per pixel, in the private settings (`brain-map/cortex_outlines.csv`): the terms of the Allen Institute allow
  research only, which the GPL does not. Lambda is at line 371 and pixel 228, as in calliopy, bregma at line 203 and the ICV at line 77. The LabVIEW program had
  lambda at line 361 and the ICV at line 72; with these, 86 % of the 818 regions of the lab's grid template lie in the area whose name they have, with the
  points used here 98 %.
- *Alignment.* Both images are averaged to at most 512 pixels, at places in sensor pixels, so region and binning may differ. `register.coarse` finds the shift
  over angles of ±20°, then the correlation of the images without their slow background is made as high as possible over shift, angle and zoom (±10 %). It counts only
  if the likeness is at least 0.2, the place is 1.4 times as good as the next one, and 30 % overlap. The LabVIEW program looked at the likeness alone, of images with
  their background, which another animal can reach as well.
- *First day:* a `_brain.json` with the points and an image, in the folder of the mouse (`mousefolder.py`, see "Places of a mouse"). One for each setup; saving again
  makes a new file, and the newest counts. Later days are always compared with the first one, not with the day before, so errors do not add up.
- *With a recording:* `BrainMap.record` gives what was made when the map last changed, so the start waits for nothing. It is written in a thread of its own; if
  that fails there is a warning, and the recording goes on. A map of another mouse than the present one is not saved.
- The outlines and regions are drawn once, in mm. A move of the points only changes the transform of the two items.
- *Not taken over from LabVIEW:* the mean of every region during the recording, which it could calculate; the traces are in the data viewer afterwards.

## Recordings of people (engine/human/, gui/human/)

Issue #665; for users: `docs/human-recordings.md`. Only the data viewer reads such files, and pyRIS never controls a scanner.

- *Files.* nibabel reads the images, MNE-Python the EEG. Both are loaded with the first such file, by `human.library`, which says what to install. MNE's list of packages is without matplotlib
  (`pyproject.toml`), because that needs Pillow; `tests/test_human.py` reads a file with both blocked. A `.h5` of DeepLabCut is read with h5py; the names in it are pickled, and the reader allows no classes, so nothing in it is run.
- *What belongs together* is in `together.json` beside the choices of the data viewer, one entry for each recording with a list of files. Without an entry, the names of BIDS count (`together.beside`, `events_beside`).
- *Clocks.* The time is that of the images. `by_pulses` fits a line through all pulses of the scanner, which gives the offset and the speed of the EEG's clock, and says how far the pulses are from it.
- *Artefacts.* The mean of the 25 volumes around each one is taken off it, without itself, scaled to fit; then the same with 21 heartbeats. Beats are found relative to the seconds around them, because the ECG in the scanner changes its size.
- *The map* is a linear model for each voxel with the expected response, its slow drifts (cosines below 1/128 Hz) and noise that follows the volume before (AR(1), one number for the brain). The limit is Bonferroni's for the
  voxels of the brain: strict, and right without assumptions about smoothness.
- *Movement of the head* (`movement.py`): six numbers for each volume, by least squares against the mean of all volumes, both smoothed by 5 mm, with 15,000 voxels in and around the brain. For the map they are further
  columns of the linear model; the images are never resampled. The step from volume to volume counts turns on a ball of 50 mm.
- *The surface* is drawn in NumPy (`surface.draw`), as the 3D view of spines, because the computers of the setups have no graphics card: about 0.15 s for the 327,000 corners of the template. While it is turned, at half size. A corner shows
  the strongest voxel within 10 mm below it.
- *The template* is fitted to the outline of the brain by turning, moving and stretching along three axes (9 numbers), only where the images have the brain. `template.fit` returns how far both are apart, and the window shows it.
- *Sources.* The model of the head (three layers, from fsaverage) is made in a process of its own, so that it can be stopped, and kept in `data/heads/models` for the same electrodes. The noise is what was before the events.
- *Threads.* `gui/human/work.py` does one thing after the other for each window. The newest wish of a kind counts, and `wait()` inside the calculations holds while anything is recorded.

## Files that are written anew, and unexpected errors

- Settings, profiles, optics, calibrations, the map of the stage, the logs of power and PSF and the file for auxiliary programs go through
  `engine/savefile.py`: written beside the old file, which is then replaced as a whole. Windows refuses that while another program has the old one
  open, so it is tried for half a second; after that the old file is still complete and the window says that it could not be saved.
- An error that no code expected goes to the log and the problem strip of every open window (`tell_unexpected_errors` in
  `gui/base_window.py`), because a program that is not started from a console shows it nowhere else. The program goes on.
- An empty save folder is refused at Record: it would be the folder of the program.
- Save folders (`engine/files.py`, the same for all engines): `raw_folder` gives the folder of a source (its own in
  the optional section `save_folders`, source: folder, otherwise `save_folder`), `check_folders` writes a test file in
  each folder before the stack ID is taken (also in `records_folder`), and gives up on a file server after 15 s. `FolderWatch` does the same for
  the windows in a thread, without making the folder. While a
  recording runs, nothing waits for a file server: free space is asked in threads (`SPACE`), and starting one of four units looks after the
  others meanwhile (`in_time(meanwhile=)`). The auxiliary recorder keeps the folder that was checked when it began to listen.

## What is in the pyRIS folder (engine/cleanup.py, gui/clean_up.py)

- `look` counts the files of each kind (`KINDS`); a folder with no line of its own is counted under *Recordings and other files*. It takes seconds, so it runs in a thread.
- `delete` takes only what has the name of a log file of pyRIS, or of a folder made by `helpers.scratch`, and only of a process that has ended. So a new kind of data is
  safe without a line in this file. Every folder for temporary files has to be made with `helpers.scratch`, whose name holds the number of the process.
- Links are neither followed nor counted. Both stop at the next file when a recording begins, here, in another pyRIS or after a crash of its program (`alone.running`).
- Nothing is deleted without a press of the button. `tell` looks once, a minute after the start, and says so above `MUCH_GB`.

## Log file and command line (engine/journal.py, engine/words.py, gui/actions.py)

- Each start of the program writes one file, `logs/pyris_<date>_<time>_<process>.log` in the pyRIS folder (not in git), in every mode.
  A file goes on in a next one at 20 MB; files over 90 days, or beyond 500 MB together, are deleted at the start.
- Kinds of lines: ACTION (pressed, chosen, typed), COMMAND, then DONE or REFUSED (a method of an engine that a window or a job calls, with
  the result or the error and how long it took), DEVICE (what is sent to the board, a camera or a driver), CHECK (steps of the checklist), INFO, WARN and ERROR
  (messages of the engines), TIME (see below), TRACE (an error that no code expected).
- TIME (engine/pace.py) says how quickly the program runs. At the start: each step, and the sum without the logo and without waiting for the
  user. For each window, once a minute during live and recording, every 10 minutes when idle, and when it begins to do something else: how
  long its updates (planned every 33 ms) took, the longest time from one to the next, the most frames that waited to be written, dropped
  frames, and the memory of the program. At once: a window that stood still for over half a second. To compare two versions, use
  `tools/performance.py`.
- Command line: with `--debug` the lines of the file, else one in short words per command (`words.py`) and the messages.
- `@commands(but=...)` on a class writes all its public methods, new ones too. A method that only answers, or that a timer calls, goes into
  `but`. Put a new command into `words.WORDS`; without that it is shown by its name.
- The same command again within half a second (a slider) leaves only the last one. Nothing is written per frame.
- The caller only puts a line into a queue. A thread each writes the file and the command line, so that neither a slow disk nor a Windows
  command line in which text is marked holds up the program. The camera and scan processes write no log; their messages come from the engine.

## Reports of errors (engine/report.py, gui/report_window.py, gui/problem_strip.py)

- Shreyas, 2026-12-26: after a crash or an error there is a way to make an issue on GitHub directly. It is a link to GitHub's form with the text filled in, so the
  person sends it with their own account, and no token lies on the computers.
- `gui/problem_strip.py` is the strip of `labstyle` with the button; use it in every window. An error that nobody expected keeps its traceback (`report.remember`).
  Where no window with a strip is open, a box asks.
- A crash (`journal.crashes`: a `.running` file without its program) is offered once at the next start. An error that ends the program, or its shutdown, is kept
  the same way (`journal.ended_by`): at that moment the devices come first, so no window holds up the end.
- **Nothing private:** a report is made only of what `report.py` chooses. From the log file it takes names of buttons and commands, never values. `clean()` then takes out
  paths, servers, addresses, computers, recordings, numbers of six digits and more, and the names that the settings, the users, the private settings and the
  typed fields of the log have. What the person writes goes through it as well before the link is opened. Rather too much is taken out than too little.
- **Length:** GitHub refuses links over about 8,200 characters, and forgets the text of those over about 5,500 if the person has to sign in first
  (tried on 2026-12-26). The oldest steps are left out first. Windows Server 2022 opens links of 12,000 characters.
- **The last 100 lines of the log** (Shreyas, 2026-12-27) do not fit into a link. They are shown below the report, copied to the clipboard when GitHub opens, and pasted by the
  person in the place of a marked line. They are the lines of the file up to the error, without what was typed, chosen or given to a command, and cleaned like the rest.
- **Requests for a feature** (Shreyas, 2026-12-27: pyRIS is for other laboratories too) go the same way: `RequestButton` in the bar of every window, in the start window and in
  the window for a new setup. A new window needs it as well.
- **Issues in the person's own words** (Shreyas, 2026-12-29) are made with the same button: the person chooses *Feature request* or *Issue* at the top of the window. An issue
  (`report.of_issue`) has what the report of an error has, except what pyRIS says. What was written for the one choice comes back when the person returns to it.
- The text is made in a thread, the window blocks nothing, and no browser is started while anything is recorded on the computer.

## Speed (tools/performance.py)

- Compares two versions on one computer, in turns, with simulated devices: the start of the program (logo, choice of user, window), opening the windows, live images, Find reference, writing files,
  data viewer, and memory. Times of different computers cannot be compared, only the versions that were measured in one run.
- A time is the shortest of three rounds. Much slower means by over a quarter and by over 0.15 s, 1 ms or 25 MB; it is measured six
  more times before it is reported.
- `--since` measures a fixed older version too (`SINCE`), so that small losses which add up over many merges are seen.
- GitHub runs it in the merge queue, with `--since`. If something is much slower than `master` the merge waits for a person (CLAUDE.md). A loss
  against the fixed version is only reported.
- After the merge, `.github/workflows/speed-note.yml` writes the table as a comment on the pull request and adds it to the branch
  `speed-history` (`tools/speed_note.py`): all values in `history.csv`, and in its `README.md` the change of each merge against the fixed version.

## Test coverage (.github/workflows/coverage.yml)

- Once a night, if `master` has changed, GitHub runs all tests on Windows and Linux with coverage.py and joins both: a line counts as covered
  if a test ran it on one of the two. It is a workflow of its own, so that the merge queue does not get slower. No merge depends on the result.
- The branch `coverage` has the result (`tools/coverage_note.py`): the percentage per folder and the files with most lines left in its `README.md`,
  every night in `history.csv`. The page of the run has a report with every line (`coverage-lines`).
- Lines in processes that pyRIS starts count too. A process that is killed writes nothing, so the true value is a little higher.
- Linux draws the virtual reality without a graphics card (extra `vr-screen`). `engine/vr/scene.py` is left out: it runs only on the card, never in Python.
- Low values are expected for `drivers/`: the tests have only simulated devices. A covered line was run, which does not mean that its result was checked.
- By hand: `uv run --group coverage --extra digitizer-ni-flexrio --extra behaviour-camera coverage run tools/part_of_tests.py 1/1`, then `coverage combine` and `coverage report`.

## User profiles

- `engine/users.py`, `engine/profiles.py`, `gui/profile_dialog.py`. `users/<user>/user.yaml` has what belongs to the user on every setup (the
  theme), `users/<user>/<setup>/<profile>.yaml` the whole configuration and the optics of that user on that setup. The full name of a
  profile is `Anna` (its file is `Standard.yaml`) or `Anna/opto`. Loading: defaults, then `rig.yaml`, then the profile. "No user" is
  the configuration as before: `rig.yaml`, `settings.yaml`, `session.yaml`, `optics.yaml`; an open profile never
  changes these files.
- The first profile of a user on a setup is made from `rig.yaml` and `settings.yaml`, not from `session.yaml`: that is what somebody else used last.
- In a setup of several units each unit is a setup of its own (`<setup> A`), and all open with the profiles of the chosen user.
- A settings file outside `rigs/` (`--config`) has a folder `users` beside it, which is not copied to the NAS.
- *NAS.* `user_folder` is in `rigs/lab.yaml`, not in a `rig.yaml`, because the user is chosen before the setup. A relative path is a dummy and is
  made; a real folder never is, because a wrong path would look like a lab without users. A thread compares both places at the start and after each save;
  every 30 s while the NAS does not answer. `on_server.json` has the hash of each file when both places had the same: so it is known
  which side changed, whatever the clocks say. If both did, the later `saved` wins and the other goes to `users/<user>/.replaced`.
  A deleted file goes to `users/<user>/.deleted` in both places; only if it is found there is it deleted on the next computer, so a NAS that was emptied deletes nothing.
  A damaged file never replaces a good one.
- *Who may change what* (`engine/rights.py`, 2026-12-28). `rights.why_not(user, root)` is asked in one place each: `users.save`, `users.delete`, `profiles.save`,
  `profiles.update`, `viewing.keep`. The one reason: the file server refuses this Windows account: `Sync` opens one file of each
  user there for writing and closes it again, which changes nothing, and keeps the answer in `on_server.json` for a start without the server.
- A profile that may not be changed opens as usual. `profiles.update` (Apply in Settings and the like) then keeps the sections in memory (`_only_here`), never raises, and
  so never disturbs a recording. Closing asks nothing. `profiles.rewrite`, by which profiles follow a changed setup, changes nobody's choice. The PIN of a user was taken out on 2026-12-28; an old
  one in `user.yaml` is not looked at.
- What the server refuses for one user does not stop the files of the others. For a user who may only be read, the file on the server counts; a change made here goes to
  `.replaced`. Everything of a user is in one folder, so that the rights can be set there (`docs/file-server.md`).
- *A user as a zip* (`engine/userzip.py`, `gui/zip_dialog.py`). The file is treated as coming from a stranger: fixed names, sizes, no aliases, nothing unpacked to the disk, no
  path on another computer is even looked at. An import never changes wiring, devices or limits, also not after a question (decided 2026-12-28). So a profile is not copied but
  made anew: it begins as that of a new user on the setup here and takes over what `FREE` names, and what `WIRED` names if all device settings other than limits are the same.
  A setting that is in neither list, such as one of a later version, stays as it is here. `tests/test_userzip.py` changes every value of a profile of every setup and looks at
  what comes through.
- *Setups as a zip for another laboratory* (`engine/setupzip.py`, `gui/share_dialog.py`). Two lists, `SHARED` and `STAYS`, name every section of the settings; a new one stays here until it
  is in the first (`tests/test_setupzip.py` fails until it is in one of them). Within a shared section, ports, serial numbers, folders and measured values are taken out by name, and
  every text by what an address looks like. The same is done again with a file that comes in. It becomes a setup made in the start window that nobody has confirmed, so with simulated devices.
- *Several Windows accounts on one computer* (`engine/accounts.py`): the temporary folder belongs to one account, so the marks "records now", "goes on alone" and "has this
  setup open" are in `%ProgramData%\pyRIS`. Each account writes its own files there. Calibrations stay in the folder of each installation.
- *Themes.* `gui/themes.yaml` gives other values to the colour roles of labstyle, which stays an unchanged copy. `theme.wear` puts them
  into its `COLOR` and applies the style again. Painted items keep the colours they were made with, so an open window is made anew.
  Sizes, fonts, plot lines and image colours are the same in all, and so is the meaning of each colour (tested).
  This departs from the lab's guidelines, which have one look: decided for pyRIS on 2026-12-24.
  Whoever has chosen none gets `theme.default()`: `default_theme` of the lab's `lab.yaml`, else Carbon (`theme.DEFAULT`). A name that no theme has is told in the log.
- *Themes of a user* are in `user.yaml` (`themes`: name, the theme it began with, only the changed colours) and go where that file goes. `theme.own` makes
  themes of them: codes that are damaged count as not changed, and the roles that nobody chooses (hover, disabled, text on a fill) follow from the chosen
  ones. `own_theme.problem` holds the rules of the editor: least contrast, and the hue of OK, warning and error. `users.save` keeps what it does not know in the file.
- Saved at once: Apply in Settings, Save session, changes on the Optics page. Everything else with Update, or
  when closing (asked if something changed). Device settings applied but waiting for a restart are included.
- Not kept: mouse ID and notes (a recording must not get the last animal's ID by mistake) and the stimulation plan
  (its events would switch on the laser in the next recording; it has its own Save plan and Load plan). The galvo
  calibration file stays the rig's.
- The dialog lists device settings that differ from the rig's own (wiring, serials, laser limit), because a profile
  may be older than a change on the rig.
- Changing the profile closes the engine and starts it again; not possible during a recording. `_acq.json` names the profile.

## Borders between panels

- `gui/borders.py`: panels beside or above each other stand in a `Borders` (a `QSplitter`), on every page. `add(widget, 440)` is a column of
  440 px that keeps its size (and is never narrower), `add(widget, share=2)` gets two shares of the rest.
- All sizes are worked out from these numbers, from what was dragged, and from what is on the screen, never from the sizes before. So a
  panel that was hidden or in its own window comes back to its old place and size, also if the window was resized meanwhile.
- `display.borders` lists only the borders that were dragged: px of a column, share of what fills. The profile keeps it. Entries of a page
  that this setup has not stay as they are.

## Parts in windows of their own

- `gui/detach.py`: a right click on an image, a plot or a panel offers Detach. A part is every `Panel` and `ImagePanel` of the
  pages, and what `mark()` names (traces, region, ROI bar). `detachable = False` is for an image or a panel that is only a piece of a part around it.
  Everything on every page can be detached: `tests/test_detach_everywhere.py` opens all pages of each kind of program and fails if a panel,
  plot, image or table is in no part. A new engine needs a setup in its list.
- The light tests on Devices go off when nobody sees them any more: their page is left, or their own window closes while another page is open.
- What is made after the start, such as the setups in the view VR controller, calls `restore()` when it is there and `leave()` before it is deleted.
  `add()` gives the Detacher parts that are on none of its pages: the page that several setups have together, and with `join()` Spine3D and
  Hologram. When such a window closes, its parts go back, and they come out again at the same place with it.
- A window that belongs to no setup (`FewPages`: Train models, the overview of several setups) keeps its parts with its place (`OwnPlace.display`),
  for each user on this computer.
- A whole page: right click in the list of pages. A note takes its number in the page stack; choosing the page in the list
  brings its window to the front. A part of a page that is outside can still have a window of its own.
- The widget itself moves into a `PartWindow`, so signals, live images and drawing go on as before; a note with a button to
  put it back keeps its place in the layout. Closing the window puts it back, with the size limits it had, unless the page has set others meanwhile. A part that is hidden (a channel that is not
  shown) takes its window along.
- Every such window says in words what the program is doing and shows the newest unacknowledged problem, because it may
  cover the main window. It stays above the main window and is minimised with it.
- A page with a part outside counts as seen (`detach.seen`): what it only does while it is open goes on.
- `gui/snapping.py`: while a window is dragged or resized its edges snap (12 px at 100 %) to those of the other windows of
  this program, the main one included, but not to the edges of the screen. It changes the rectangle in Windows' own
  WM_MOVING and WM_SIZING messages. The invisible border that Windows adds is taken into account.
  Windows side by side overlap by 2 px, because the line around each is see-through and looked like a gap.
- `display.windows` lists which parts are out, where (screen coordinates without the frame, for normal, maximised or full
  screen) and, if there are any, where the main window is. So the profile keeps the whole arrangement; moving a window is a
  change of the profile that is saved with Update or when closing. With several setups in one window each has its own list,
  without the main window.
- The monitor of each window is saved too (maker, model, serial number, and where its corner was). The window opens on that
  monitor, also when Windows has given it another place. If it is missing, or has no name (remote desktop), its
  windows stay where they are as long as a monitor is there; otherwise they all move onto the nearest one by the same amount, so
  that those side by side stay so. The saved place stays until the user moves the window.

## Long recordings in several files

- `storage.limit_file` (on) and `storage.max_file_min` (5 min), read through `file_minutes()` in `engine/files.py`, for all engines. The
  fields in Settings come from `file_limit()` in `gui/settings_page.py`. With the limit off, or a time of 0, a recording is one file.
- With the limit on, a longer recording continues in a new file with the next stack ID. The board plays one waveform and the cameras run once for the whole recording; only the writer
  thread of each camera changes files, at the same frame number in every channel (`engine/recorder.py`), so no
  frame, LED pulse or laser pulse is touched. A second thread flushes and describes the old file meanwhile.
- The engine takes the next stack ID 60 s (or half a file) before it is needed, in a thread, because the file
  server can be slow, and tries again every second. If there is none at the change, the frames wait for 1 s in memory,
  and then the recording goes on in the same file until the next change (`_stay_in_file`): it never ends because of a stack ID.
  The engine decides this for all cameras; the writer asks for it, and goes on in its file if it hears nothing. .wii, .ini,
  `_config.h5` and `_acq.json` have the true number of frames then. Files that were closed before still say how many files were
  planned. The start signal has its short drop at each change all the same, so the auxiliary programs are told the number of the
  running file once more. Two auxiliary files cannot have one name: the second keeps its temporary one, with the stack ID inside. An ID taken
  for a file that was not needed (stop just before the change) stays unused; the log says so. IDs whose files
  already exist are passed over.
- A recording that is started by an ephys setup is divided by it (`engine/ephys/series.py`), see "Files of a long recording" in the section ephys.
  If that runs on the other computer, the imaging takes the length of the files and their stack IDs from its file (`stackid.Led`). If no number comes until half of the
  time before the change is over, it takes one itself.
- Every file is like that of a recording started by hand: .wid, .wii, frames csv (frame from 0), `_acq.json`, and the
  stimulation log with times from its own first trigger. `_acq.json` "recording" and the .wii say which file of which
  recording it is and its first frame. `arrival_s` and the camera counter run on over all files, so a loss between two
  files is seen. The acquisition-active output stays high from the first to the last file.
- When a file is finished the frames are checked. More than `storage.max_lost_percent` (1 %) lost
  ends the recording; the few frames already in the next file are kept. Camera, board and write errors end it at once.
- What is not raw data never ends or holds it. The details of a finished file (`_acq.json`, stimulation log, reference images) are saved once their
  folders have answered (`files.SavedLater`): with a full system disk or a file server that hangs they are tried again every 10 s and at the end.
  Tables beside the images (`growing.LinesBeside`, list of lost frames) are written by threads of their own.
- Online compression: one process per channel takes the files one after the other.
- The data viewer offers during a recording only its finished files and never opens one by itself. It reads at most 80 MB/s,
  and pauses for 10 s when more than 4 frames wait in a camera or for the disk (`Engine._playback_waits`).
  `display.playback_after_recording` shows the data viewer when a recording has ended (off by default).
- Finished files are closed without forcing them to disk while the recording goes on: doing so made up to 57 frames wait
  in the write queue (2 x 99.8 Hz, full frame); without it the change of file is not visible in the arrival times.
- Measured on this PC, simulated cameras: drive D: writes about 1 GB/s. 2 x 99.8 Hz full frame needs 1.7 GB/s; the
  difference collects in memory, and between 90 and 135 s the write queue (4 GB per camera) was full. Use a drive
  per camera, an ROI or binning for longer recordings at that rate. 330 s in minimal crosstalk (2 x 25 Hz full frame,
  0.42 GB/s, file change at 300 s, data viewer open): at most 1 frame waiting, none lost.

## Two-photon engine (engine/twophoton/, gui/twophoton/)

**Processes.** The scanner and the digitizer are in a process of their own (`worker.py`): digitizer, queue, writer thread, file.
The display gets copies, and gives way in steps when the computer falls behind (`Display` in `twophoton/worker.py`, the timer in
`gui/twophoton/window.py`): first the traces of the ROIs stop, then the images, never the saving. The traces have a gap where they
stopped. The means of the ROIs are still worked out for a trigger that waits for them. The log says which of the two paused and for how long. Slow devices (PMTs, imaging laser, laser power, stage, opto laser) have a thread each (`link.py`).

**The recording comes first.** The loop of that process only reads a frame, puts it into the queue of the writer and hands a reference to the
display thread; it waits for neither. When more than 0.5 s of frames (and more than 6) wait to be read or written, live images and traces pause until this
has been over for 0.5 s, and go on at half the rate (`Display.offer`). If it happens again within 10 s the pause is twice as long, up to 5 s. A disk that takes
0.1 to 0.2 s for a write now and then no longer stops them: until 28 December 2026 more than 6 frames, 0.1 s at 60 Hz, stopped them for 5 s. The log file
notes each pause and the most frames that waited (`TIME`), and the traces have a gap where values are missing. The data viewer waits too. Python's search for unused memory is off while a recording runs. Up to 4 GB may
wait for the disk. After Stop, and when the program is closed, all frames that wait are written first. 750 x 400 pixels, 2 channels at 60 Hz
are 72 MB/s. Time per frame on 1 core of a server, of 16.7 ms: conversion of the FPGA data 0.8 ms, writing 0.3 ms, reference sum 0.4 ms.
Tested in the simulation in real time for 40 s with 40 ROIs, overlay, changing pages with the data viewer, and all cores busy: no frame lost, at
most 2 waited, and every 7th frame compared bit by bit with what the digitizer had given. A slow disk and Stop with frames waiting:
`tests/test_twophoton_faults.py`. Not tested: the FPGA card, whose buffer holds `digitizer.buffer_s` (2 s; rig4: 13.5 s).
The card writes into that buffer by DMA (`FIFO 5772` of the bitfile, target to host), and a loop does nothing but read it frame by frame and
pass the frame on, as in the LabVIEW program. While a scan runs nothing slow may be done in that loop: an image test that turned the PMTs on
between two reads ended with a full buffer (rig4, 2026-12-23). The reason is not proven: the PMTs answered within 10 ms in the next run. The NI board is
now asked for problems 10 times a second, not for every frame.

**Clock.** The resonant scanner gives the line, the FPGA counts lines and gives one pulse per line, and this clocks the y galvo
and the piezo. Lines are recorded in both directions: lines/s = 2 x resonance. 750 x 400 pixels are 60 Hz at 12 kHz (both
setups; 15 Hz for each of 4 piezo layers) and 40 Hz at 8 kHz. `scan.resonance_hz` is the only value to change for the other scanner.

**MEMS mirror** (`scan.mirrors: mems`; `mems.py`, `lens.py`, `drivers/scanner/ni_mems.py`; for new setups only, never run on hardware). Also lines in both
directions, so files, display and ROIs are the same.

- *Clock.* The board plays the sine of the fast axis and samples the PMTs from one clock; there is no line pulse. Half a period is a whole number of samples,
  so the real frequency is the next one that the clock can do, and it must lie in `mems.min_hz` to `max_hz`.
- *Pixels.* Samples are sorted into pixels of equal width by the cosine of the mirror (`mems.edges`) and averaged. `mems.fill` is the used share of a line.
- *No jumps.* A thread writes the samples `mems.ahead_s` ahead, so that start and stop are ramps and the lens can move during a scan. It has no part in the timing.
- *Lens.* `lens.curve` turns µm into volts. It is the axis z_fine, and `acquisition.plane_um` apart are the planes.
  Nobody has to take control of it (`Stage.can_be_lens`): no control box moves it, and it has no zero that could change.
- *Lens that the board does not play* (`lens.played: false`, `drivers/stage/varioptic_lens.py`, UCLA 2P Miniscope): only the axis z_fine, one plane. The same adapter
  switches the amplifier of the mirror (`mems.enabled_by_lens`). Two places of the array that the devices share keep the beam from standing still: `mirror_zero`
  (scanner at 0 V, no scan) must be there before the amplifier goes on or off, and without `mirror_on` no scan starts and a running one ends, shutter first.
- *Silicon detectors* (`drivers/detector/hamamatsu_c11204.py`): the gain in % is a voltage between `detectors.*.lowest_v` and `highest_v` at 25 °C. It is sent for the
  present temperature with every reading of the state, because the supply corrects only a voltage that it stores.
- *Rate of the inputs.* The outputs have a quarter of it (`mems.PER_OUTPUT`) and can do 3.33 MS/s. So 12.5 MS/s is the most, also with an NI PXIe-6386.
- *Distortion* (`distortion.py`, `gridslide.py`, `gui/twophoton/distortion_page.py`). `find_crossings` looks for the grid at any turn, `fit` gives µm as a polynomial of
  the place in the image; between two focuses the coefficients are interpolated. Only copies for the screen are corrected (`Correction.image`), in the
  GUI process. `engine.regions` are on the image that is shown; `regions_now` gives the pixels of the raw image, so traces never use corrected images.
  Kept in `distortion.yaml` beside the rig file, with the settings of the mirror for which it holds; `Distortion.block` goes into the `.ini`.

**Two galvos** (`scan.mirrors: galvo_galvo`; no setup of the lab has them, `scan.mirror_types` refuses them on rig2-2p and rig4-2p). `ScanPlan` stays one of lines
in both directions, so files, display, ROIs and data viewer are the same. Never run on hardware.

- *Clock.* The board is the clock: one sample of the outputs per pixel (`scan.pixel_waveforms`, `ni_galvos`), and a whole number of samples of
  the inputs per pixel (`ni_analog`), both divided from the same clock of the board. The outputs wait for the start trigger of the inputs. A rate that
  the board can only come near to is refused, because the image would drift.
- *Waveforms.* x is even while pixels are recorded and turns with an even acceleration in `scan.turn_us`; it goes beyond the field by a quarter of the
  turn, in pixels. y moves to the next line during the turn. The number of lines played is always even, so that the loop has no jump.
- *Lag.* `scan.mirror_lag_us` takes the place of `digitizer.start_delay`, and `samples_per_pixel` and `sample_rate_mhz` follow from the time for a pixel
  (`acquisition.pixel_us`, or `scan.pixel_us` until one is chosen; the engine sends them with each scan to the acquisition process)
  (`scan.set_timing`). Line offset, turn-round light of the opto laser and calibration of its scan head then work as with a resonant mirror.
- *Shutter.* It opens once the board has given samples (`Scanner.moving`), during the first frame. The frames that began before are left out like those of
  `dark_ms`, and the opto pulses are moved by as many lines.
- *Opto pulses* have one sample per pixel on the clock of the outputs (`PixelPulseOutput`), without counters.
- *Numbers in the file* are the mean of the samples of a pixel in steps of the board (16 bit), with the sign of `digitizer.polarity`.
- *Recorded turns* (`scan.turn_recorded_percent`, 80 at most). `edge_px` of the plan is the part of a turn on each side that is recorded. The outer pixels then lie on the parabola of the turn (`pixel_at`): the samples are
  put where the mirror was, each pixel is the mean of its own. The mirror and `pixel_at` use the same curve, so no image is straightened afterwards.

**Lasers for three photons** (`docs/three-photon.md`; for new setups, never run on hardware).

- *The laser as clock* (`digitizer.clock: laser`, `ni_laser_clock.py`). The first counter makes one tick after each pulse (`clock_delay_us`, retriggerable, steps of 10 ns). It is the sample clock of the outputs, one sample for
  each pulse, and of the inputs (`ni_analog`) or the trigger of the card (`alazar_pulses`). It is started last (`Scanner.go`), so its first tick finds everything armed, and sample n belongs to place n of the mirrors. The second counter counts the pulses:
  0.2 s before the scan (1 % off: refused), then every 5 ms in a thread. After 30 ms without a pulse it calls `lost`, which closes the shutter at once.
- *AlazarTech* (`alazar_pulses.py`). A record for each tick. A pulse is the mean of the samples with the light minus the mean of those before it, and full scale if one of them is at the end of the range. A record that does not fit
  between two pulses is refused. `samples.py` makes images of the numbers, for the NI inputs as well.
- *Energy of a pulse* (`devices.pulse_nj`, `check_pulse`). mW / MHz, divided by the share of the time with light while the power was measured (`lit_share`: a modulator that is dark in the turns makes the mean smaller than what a pixel gets). The limits
  `power.max_pulse_nj` and `max_focus_nj` hold wherever `max_power_mw` does (`check_light`), and for stimulation with the imaging beam. Without a measured power there is no light. With the laser as clock, `max_pulse_nj` has to be entered.
- *At the focus*: times exp(-depth / `imaging_laser.attenuation_um`), with the surface as somebody set it (`engine.set_surface`; not saved). Unknown surface: depth 0. If the stage goes up and the limit is passed by a tenth, the scan stops.

**Two stage controllers** (`drivers/two_stages.py`, `stage.z_device`). `TwoStages` is one `Stage` made of two: fine z goes to the second. Stop goes to both, z first. If one of them moves without an order, both are stopped. Each part keeps its own checks for *Take control*,
and of the limits for the first use the stricter one holds for both.

**AlazarTech digitizer** (`drivers/digitizer/alazar.py`; for new setups, never run on hardware). The card has no program of its own, so the line clock comes from the scanner's board: `ticks`
of `ni_resonant.py`, two per pulse of the resonant scanner, 0.495 of its measured period apart, because the counter has to be ready again before the next pulse. It starts after the card is armed, so record 0 and the first
sample of the galvo belong together. One record holds both lines of a period; the pixels are cut out in `_pixels`, half a (measured) period apart. Refused: another `line_clock_in` than that counter, an odd number of lines, and a record
that leaves less than `alazar.rearm_samples` until the next trigger. If the card cannot be stopped, its buffers stay in memory, because it may still write into them. `flicker.calculated` adds `alazar.delay_us`.

**Averaging of lines and frames** (`scan.averages`, `worker.Averager`). `ScanPlan.line_average` scans are one line of the image, `frame_average` frames of a layer
one frame. Files, display, traces, opto log and all numbers of frames count what is saved; `swept_lines`, `scan_rate_hz` and `look_rate_hz` what the scanner
makes. The digitizer reads frames of `swept_lines` lines, so the program of the FPGA card stays the same; y galvo and piezo get one value for each swept
line. The loop adds in whole numbers (int32) and rounds once. If the digitizer lost some scans, their frame is the mean of the others and the program says how
many such frames there are; a frame of which nothing came is a lost one. Find reference and the size of a pixel use frames before they are averaged; the PSF section and the
calibration of the opto scan head average nothing. `averaging.lines` and `averaging.frames` switch it off for a setup, whatever `acquisition` says; then plan,
waveforms and `.ini` are the same as without this function. Never run on hardware.

**The resonant scanner stays on.** The first scan turns it on; it goes off when the program closes, not between scans. So the animal does not
hear when a scan starts, and the scanner is warm. Its exact frequency depends on the temperature and changes for minutes after it was turned on. *Resonant
scanner* in Settings, Scanner, below its amplitude, turns it on before the first scan, and off (not while images are taken or the monitor flickers), and says for
how long it has been on.

**Start of a scan.** The first frame has come 1.94 s after the start of the FPGA card (rig4, 2026-12-23, two bitfiles), and until then the y galvo most likely gets
no line pulse. The beam must not stand on one line of the sample, so the shutter opens when the first frame has come. A
recording saves every frame from the first one on, so its first image belongs to the first movement of the y galvo in the auxiliary file, which is where the analysis takes the images to begin. The
two or three frames that began before the shutter was open are therefore dark; they are not shown, and `recording.dark_at_start` in `_acq.json` has their number. In a live view the
frames of the first `digitizer.dark_ms` (rig4: 100 ms, in whole rounds of layers) are left out, and the opto pulses are
moved by as many lines. (Iris opens the shutter 1.5 s after the start, before the first line.) How to shorten the 1.9 s is open: a smaller `startup_delay`, or a card that runs on between scans.

**A scan for each file** (`scanner.restart_for_each_file`, on for rig2-2p and rig4-2p; `worker.Run`). The shutter line is the start signal of the auxiliary recorder, so it cannot fall between two files while images are taken.
A time series in several files therefore stops after each file: shutter closed, galvo parked, card stopped, the resonant scanner stays on. Then the scan starts as at the beginning, which takes about 2 s with the FPGA card. The galvo
rests for `Run.REST_S` (1.2 s) at least, because the auxiliary file begins 1 s before the shutter opens, and a movement of the galvo in that second would be taken for the first images. Once the shutter is closed, the file with the running
stack ID names the next file as a recording of its own. If the next stack ID is not known when a file ends, the scan goes on in the same file; one that comes later is not used. A start that fails is tried once more.
Without a pause stay z series, recordings with opto pulses of this computer or with lifetimes (their times count from the start of the scan), and those that another program divides into files. Never run on hardware.

**Full field only.** With `scan.regions: false` (rig2-2p and rig4-2p) `make_plan` gives the full field whatever `acquisition.roi` says, so an old
region in a user profile has no effect, and the Imaging page has no Region panel. Everything below about regions holds for
`scan.regions: true`. ROIs drawn for the traces, and older recordings of a region in the data viewer, do not depend on it.

**Flyback.** In the first `scan.flyback_lines` lines of every frame the y galvo returns. The `.bin` has them, as in the present
program; display, data viewer, ROI files and reference images do not (`ScanPlan.shown`, `BinMovie.skip`). Files without
`pyris.flyback_lines` are shown whole. The galvo follows its voltage late (rig4: 4 lines), so the voltage of every line is given `scanner.galvo_delay_lines`
earlier; otherwise the first lines after the flyback still show the way back.

The user can show them above the image (`ImagePanel.offer_flyback`, off at every start, on Imaging and Data viewer): only the frame that is drawn and the
field of the view change (`ScanPanel.place`, `PlaybackPage._place`). Places keep their coordinates, contrast and thumbnail follow the image
without these lines (`show_frame(skip=...)`). Sizes that are named (`750 x 400 px`) are those of the raw frames, never those of the image shown.

**Proportions of the image.** The scanned field (750 x 400 pixels) is taken as a square. The lines of the flyback are not shown, so the
full image (750 x 386) is lower than wide by their share: 3.5 % for 14 of 400 lines. This holds in live view, data viewer, thumbnails and
the overlay of the reference; a smaller region keeps the same proportions (`ScanPlan.aspect`, `ImagePanel.set_aspect`). It is
only how it looks: files, snapshots and ROI coordinates stay in pixels. A circle is drawn round on the screen, so in pixels it is
wider than high (`Region.aspect`).

**Channels that are recorded.** The ticks in Settings, Recording, set `TwoPhotonEngine.saved_channels`. `start_recording` copies it into the job, so all
files of a recording have the same channels; the digitizer always reads all, and `Writer` writes those of `part["channels"]`. A channel
without the tick is shown with words above its image (`ImagePanel.set_mark`), side by side with the others also if *Overlay* is on, without the last frame, its histogram and the traces once no new ones come (`_clear_unsaved`), and has no `.bin`, no `.ini` and no reference image; `_acq.json` names it in
`channels_not_recorded`. *Find reference* then compares only the channels that the reference has. No channel ticked: a recording without images. The
scan runs all the same, since the shutter line of the FPGA is the start trigger.

**Viewer and Settings (issue #850).** The first page of the two-photon window (`gui/twophoton/window.py`) has two views on top of each other: the viewer with what is used while
the animal waits, and `SystemSettings` (`gui/system.py`, with `System` and `ViewSwitch`), one list of nine sections with nothing below them. What applies at once and is chosen before an experiment is there;
wiring, limits and what needs a restart stay under Program settings (the gear). The sections Averaging, Z series and Image view of the gear page moved there as `LiveFields`, with the
same keys of the configuration, so profiles did not change. The panels Stage and Saved locations are beside the images only while *Stage and locations* is pressed
(`display.places`), and the traces only until *Hide traces* (`display.traces`). The PSF page became a section; it is built when it is first opened.

**Flip of the view.** `display.flip_x` and `flip_y` (Settings, Scan) mirror how the images of all PMTs are shown, for a microscope whose
image comes out mirrored. Both PMTs flip together, as they come from the same scan. It is done in the view alone (`ImagePanel.set_flip` turns the
axes of the view round), so ROIs, imaging region, opto targets and clicks keep their pixels of the scan, and a go-to or the laser goes to the same
place as before. Thumbnail and data viewer are flipped with it, and so are the map of the saved locations and the
arrows for x, y and rotation: "right" is to the right on the screen. The curves and sections of the PSF keep the axes of the scan.
Nothing that is saved is flipped: `.bin`, ROI and reference files, snapshots. The words "View flipped" stand above each image, and the
`.ini` notes it (`pyris.view_only_flip_x`, `pyris.view_only_flip_y`).

**Piezo.** 1 to 4 layers (n). `acquisition.piezo_movement: steady` (default, decided 2026-12-26: less vibration and distortion, and the tilt is smaller
than that of the cortical surface): it moves from the offset at a speed of amplitude per round, and goes back in the last `piezo.retrace_lines`
lines of the last layer, as Iris does on rig4 (`AO_LineFrame.vi`). It gets to offset + amplitude x (1 - retrace_lines / lines of the round), which has
to be inside `piezo.limit_v`. `steps`: it stands still at each layer and moves there in the first `retrace_lines` lines of each frame. Both have layer k (from 0) at
offset + amplitude x (k + 0.5) / n, for the steady movement in the middle of the frame, so they can be compared at the same depths. With one
layer it is off and stands at the offset; it also goes back there after a stop. `piezo.um_per_v`, measured, gives the distance of the
layers in µm and, with `piezo.more_volts`, counts against the travel of fine z. `piezo.um_per_v_estimate` is only shown in the Piezo panel, as an estimate; the files then say "not measured". The movement is saved
(`pyris.piezo_movement` in the `.ini`, `_acq.json`). That the piezo follows its voltage a little late is not corrected.

**FPGA card.** The values that belong to a bitfile are in `devices/ni5772-*.yaml` with its signature; another bitfile is refused. They
were read from the source of Iris (r289, June 2020; for rig4 the files of its PC). On the card of rig4, dark frames came at 60.12 per
second (2026-12-23, 60 expected); no image was taken yet. The numbers of the FIFO are divided by `digitizer.data_scaling` (1000, as in
Iris) and rounded to 16 bit; larger ones become 32767. In those dark frames most numbers were 2000 to 30000 before the division, so
without it even noise is cut off. The program counts in cycles of the 200 MHz
data clock of the 5772, each with 4 values of the 800 MS/s; these cycles are the "samples" of `start_delay`, `samples_per_pixel` and
the line offset. 4 of them are a pixel, so 750 pixels take 15.0 µs. That fits the start delay of 2512 (12.6 µs): the image is then in
the middle of the 41.7 µs of a line. Both channels are always sent, one 32 bit number each, in turn. `tests/test_twophoton_fpga.py`
compares the driver with the real bitfiles if `PYRIS_BITFILES` names their folder (they are not in this repository).

**Line offset.** Samples added to `digitizer.start_delay`. One sample more moves the lines of one direction to the left and those
of the other to the right, so the two are 2 / `samples_per_pixel` pixels further apart. *Measure phase* compares every second line
with the mean of its neighbours (`scan.line_shift`) and refuses if they are not alike. Before that the lines are smoothed over 5 pixels and their mean over 51 is
taken away: with brightness that changes slowly along the lines, and is not quite the same in both directions, the shift came out wrong by some tenths of a pixel. It can change in live view, not during a
recording. The `.ini` has the sum in `CRS.startdelay` and the offset in `pyris.line_offset`.

`twophoton/lines.py` uses the same comparison twice more, for the screen only. In live view `PhaseWatch` adds up 15 images every 10 s and compares their lines in
a thread of its own; the window says so after two measurements above 0.5 pixels that agree, and never while something is recorded. In the Data viewer the
`Player` measures one shift per recording in the thread that also calculates the medians (20 moments of 30 images; the first and the second half must agree within
0.4 pixels, otherwise nothing is moved), gives way to a recording, and moves each direction by half of it in the thread that reads the images. A
file is left alone if its lines were averaged or if its frames have an odd number of lines, because the directions then change places in every frame.

**What is recorded** (`acquisition.py`). A list of segments, each a number of rounds at one depth (a round: one frame of each piezo
layer). A thread moves the stage and sets power and gain; then the acquisition process saves the wanted number of frames,
counted by frame number, after `zseries.settle_frames` frames. Nothing is timed by a sleep. Compensation: power exponential
between start and stop, gain linear. Power and gain that would leave their limits are refused before the start.

**Opto stimulation** (`opto.py`, `gui/twophoton/opto_page.py`). The table and the plan files are those of the widefield setups (6): start
time, pulse width, frequency, number of pulses, power, repeats. Time series only; during a z series the stage moves. Every time
is a line number of the scanner, counted from the first line of the recording (42 µs at 12 kHz).

- The gate is one digital line of the scanner's board, clocked by the same line pulses as the galvo (`ni_resonant.PulseOutput`).
  A long recording does not fit into the buffer of the board; a thread fills it 8 s ahead. If it fails, the line goes low
  and the recording ends.
- *Light only while the scanner turns round* (on by default, as in the lab's papers, for example
  [eLife 85111](https://doi.org/10.7554/eLife.85111)): in each line the light is on from the last pixel to the first one of the next line, less
  `scanner.turn_margin_us` on both sides. At 12 kHz the image takes 15.0 of 41.7 µs, so 24.7 µs or 59 % remain, and the mean power
  during a pulse is 59 % of the set one. The window is computed from `digitizer.start_delay`, `samples_per_pixel` and
  `sample_rate_mhz`; it has not been measured. Two counters place it, because it lasts beyond the next line pulse.
- One power per recording, set over USB before the start; more than `laser.max_power_mw` is refused. Emission goes on before the start,
  with the gate low, and off when the run has ended.
- The image is the max projection of the last 3 s (or the mean, or the live frame) of both channels on top of each other: their
  pseudocolours add up, and each has its own contrast (`ImagePanel.lay_over`). One channel alone can be chosen.
- *Test event* plays one event 1 s after the start of a live view. Nothing is saved.
- Files: `_stim.csv` (each pulse: times from the first line of that file, frame and line from 0, as they are in the `.bin`),
  `_opto.yaml` (the plan), and `opto` in `_acq.json`. A recording of several files has a `_stim.csv` for each.
- The plan is not kept for the next start, nor in a profile.

**Monitor flicker** (`flicker.py`, `ni_resonant.MonitorOutput`, `gui/twophoton/flicker_panel.py`), the successor of the plugin `MonitorFlickerer` of
Iris (r289). The light of the monitor in front of the animal reaches the PMTs, so the monitor is dark while pixels are recorded and lit
while the resonant scanner turns round.

- One period of the resonant scanner has two lines. After its pulse the monitor is lit, dark, lit, dark for the four times in
  `flicker.timing_us` (whole µs), then lit until the next pulse. Times that do not end 2 µs before it are refused, because the counter would
  miss the pulse.
- How it is played: a counter, started anew by every pulse on `flicker.clock_in`, gives one tick per µs; a digital output takes the next
  sample of the pattern at each tick, from the memory of the board. Before the first start the pulses are counted for 0.2 s and
  refused when they are not one per period.
- What is known of Iris: the names of its controls, its help text and its settings files; the block diagram was not read. That high is lit, and
  the order of the times, follow from these: 0, 9, 18, 23, 20 µs of rig 2 (the first one, a shift, was always 0 and is left out) put
  both dark times on the pixels that `digitizer.start_delay` gives (12.6 to 27.6 µs, and 41.7 µs later).
- *Calculate* takes the times from the start delay, with `flicker.margin_us` on both sides, and takes for granted that the pulse of the period
  comes together with the one of its first line. Used as long as none were entered. New times are kept with the setup (`settings.yaml`).
- It is off at every start and is switched on by hand. It goes on between the scans, so that the animal sees no change of brightness when one
  starts; therefore it turns the resonant scanner on. The monitor is lit when the program closes. If it fails during a recording, the
  recording goes on, with a message.
- *Dark* keeps the monitor dark all the time. Mode and times are in `at_start.monitor_flicker` of `_acq.json`, later changes in `changes`.
- **Second line** (`flicker.second_line`), as `monitor.flickerer.DO2` of Iris: it flickers with the monitor and goes on when the monitor is *Dark*, so
  that a gate behind it keeps the light of the opto laser out of the pixels when the auxiliary computer gives the pulses (`opto_from: aux`). The gate works
  only while *Flicker* or *Dark* is on: with the monitor lit all the time the line is high. *Dark* then needs the resonant scanner as well.
- Not together with opto pulses of pyRIS: an X series board has one timing engine for digital outputs, and `PulseOutput` uses it.

**A scan head for the opto laser** (`hardware.opto_scan_head`, none now). Without it the laser lights the whole field and an event with
targets is refused. With it the page has the targets of the widefield setups, on the two-photon image or made from the ROIs, in pixels
of the full field, and sequences of them. Expansion and checks are `engine/opto.expand`, with lines as ticks. This works in the
simulation. On a real one two analog outputs (`drivers/ni_aim.py`) follow `Pulses.galvo_t`, `galvo_v` on the line clock. They are on a second board
(`galvo.device`), because all analog outputs of a board share one clock; with galvos for imaging the clock is that of the pixels (`scanner.pixel_clock_out`).
A third output sets a Pockels cell or AOM (`laser.power_control: analog`, driver `modulated`), so each event has its own power (`Pulses.mw`). `laser.gate`
says what makes the pulses: the TTL line, with the modulator at its level at most 1 ms before, or the modulator alone, in whole lines, and then without light only in the
turn-round. A thread fills the buffer 4 s ahead; if it falls behind or no clock comes for 0.3 s, the outputs are written directly: no light, parked. No
hardware has been tried.

**The imaging laser switched with the mirrors** (`power.timed`, `beam.py`; no hardware tried). Two galvos: the modulator is one more channel of the analog output
task of the scanner, one sample per pixel (`beam.Waves`). Resonant: one sample per line on a second board, clocked by the line pulse at `power.clock_in`
(`drivers/ni_light.py`, `beam.lit`). `ni_light.Fed` gives the samples `power.ahead_s` (time series: `ahead_recording_s`) before they are played, takes power and
second power from the shared world, and says as `power_at` from which sample on a new power holds. If it falls behind, all outputs go dark.

- *Two lasers in turn* (`second_laser`, `acquisition.lasers`): `ScanPlan.lasers` is 2, and `layers` counts each depth twice; `depths` is the number of piezo layers.
- *Imaging beam as stimulation laser* (`laser.beam: imaging`, driver `imaging_beam`): `Pulses.visit` has the times in pixels: leave, light, back. The scan position
  goes on counting, and the beam comes back to where the scan is. `on` and `off` are the lines that the light touches. `_stim.csv` has `dark_from_s` and `dark_to_s` besides.
- *Gates of PMTs* (`gate.py`): lines in the digital output task of the opto line, closed `gate_before_us` before each pulse until `gate_after_us` after it.

**Holographic stimulation** (`hardware.slm`, `slm.py`, `drivers/slm/`; no hardware tried). `Pulses.patterns` has one `Pattern` for each different group of targets, `which` says the pattern of each
pulse. The phase comes from the weighted Gerchberg-Saxton method on 40,000 of the pixels, in smaller and smaller steps (whole ones do not converge for two or three spots of different strength);
the places are µm that follow from the wavelength, `slm.focal_mm` and `pitch_um`. The power of the laser is chosen so that the strongest target gets what was entered.

- *Changes*: the SLM has no part in the timing. The scan process (`Keeper`) says in the shared world as `slm_wanted` which pattern is next, 10 ms after the last light of the one before. A thread of the
  main process (`Shower`) writes it and says so in `slm_shown` after `slm.settle_ms`. When the board gets the samples of a pulse (`slm.ahead_s` before they are played), the Keeper lets it through only if its own pattern
  is in `slm_shown`; what was decided once holds for the whole pulse. So a slow or lost SLM, or a program that hangs, gives dark pulses, never light at wrong places.
- *Dark time*: at least `ahead_s` + 0.21 s + `write_ms` + `settle_ms` between two different patterns, else the plan is refused.
- *An SLM as a screen* (`monitor.py`): a process of its own draws with GLFW and OpenGL over its screen, reads the framebuffer back and compares every pixel. The packages are those of the VR.
- *Calibration*: as below, with µm of the hologram in place of volts, in `slm.calibration_file`; each mark is a pattern of its own.

Its calibration (`head.py`, *Calibrate...* on the page) gives volts for pixels of the full two-photon field. The method of 7 does not work
here: a PMT has no image of where the opto beam is, it sees its light at every pixel. So the opto laser writes marks:

1. A thin fluorescent slide is in focus. In one live run the opto laser bleaches `galvo.grid` x `galvo.grid` spots, one after the other
   (`mark_ms`, `mark_power_mw`), and before and after each the mean of `mark_average` frames is taken. All of it is on the line clock.
2. The spot is the centroid of what became darker between the two means. Spots that the edge of the image cuts, or that are lost in the
   noise, are left out. At least 6 are needed.
3. Volts are fitted to places (`engine/calibration.py`). The error is that of each spot when the others predict it. More than
   `tolerance_um`: refused, the earlier calibration stays.
4. Five more spots at other places are aimed at with the new calibration. How far off they are is what the page shows.

*Check aim* bleaches a spot at the centre of every target (without targets at five places) and shows how far each is off, as crosses on the
image. The file `galvo.calibration_file` lies beside the rig file (`..._simulated` for the simulation) and says which scan settings it was
made with; after a change of these, targets are refused until the next calibration. In the simulation the spots are 0.1 µm off with 5 x 5
spots and 30 frames. On a microscope it has not been tried. It holds for one depth, one wavelength and one objective. For a two-photon
laser on a scan head the same spots work; beams of different wavelengths need not have the same focus in z, which this does not measure.

**Optics** (`optics.py`, `gui/twophoton/optics_page.py`, `lightpath.py`). Spectra, filters, FPbase and `optics.yaml` are those of 6b.
The light path is its own: the laser passes the primary dichroic, which reflects the emission (`main_use: transmit` for the other way
round); then the infrared blocker, the splitter and one emission filter per PMT (`camera_paths`, numbered like the PMTs). Excitation is
read from the two-photon spectrum at the wavelength of the laser, or at `imaging_nm` to plan with; this never sets the laser. Crosstalk
assumes equal brightness and expression. Built in are only two-photon peaks that were found published (EGFP, tdTomato, mCherry:
[Drobizhev 2011](https://doi.org/10.1038/nmeth.1596); YFP: [Ricard 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC6119111); red calcium
indicators, about 1040 nm: [Dana 2016](https://elifesciences.org/articles/12727); GCaMP6: the 940 nm it is imaged at) with a rough width;
others say that there is no spectrum until one comes from FPbase or a CSV with a column `2p`. With `imaging_laser.photons: 3` the page takes the column `3p`, else it says at which wavelengths papers
have used the dye (`_THREEPHOTON` in `engine/optics.py`): a guessed width would be wrong there. More than OD 8 is not promised for filters
in a row. The filters of the example set-up are not those of the microscopes.

**Names of the PMTs.** `detectors[k].name` and in brackets `channels[k].suffix`, which ends the file names: letters, digits and `-`, and
every PMT its own (`settings.check_channels`), or two files would have the same name.

**Files** (`binfile.py`). `.bin`: two int16 (lines, pixels), then the frames as int16, little endian, line by line; one file per
channel, piezo layers in turn. `.ini`: the keys of the present program, plus `pyris.*`, then the
settings of the scan as a block `pyris.scan.*` (`binfile.scan_block`). It has no `[section]` line, because `readini.m` stops at a line without `=`;
what was there before is unchanged. A z series has `FPGA.framesperzstep` and `FPGA.framesperlayer`: calliope needs both (`docs/files.md`). A lost frame is written as a blank one, noted at once in a temporary file in `lost_frames_folder`, and
listed in `_frames.csv` when the file is complete; then the temporary file is deleted, also if there was none. If the acquisition process ends
unexpectedly, the engine makes `_frames.csv` from it. After a recording with lost frames a window warns of it, without holding up the next one. `_acq.json` has all settings, which frames were recorded at which depth, and every change of power
or gain. `_rois.json` has the position of the stage and its saved locations (its `rois` are empty since the drawn ones are only for the screen; those in older files are passed over); `_ref_*.png` are
the mean of the file (z series: of its middle depth), 16 bit, negative values 0.

**z.** A depth is fine + coarse z, for saved locations, the depths of a z series, and the kept z. Only fine z is moved by a go-to
(`engine.go_to`, `stage.moves`); the rotation moves only with its own arrows, and coarse z only at the microscope:
the window shows it but has no button for it. A place that was saved with another rotation (by more
than 0.5 degrees) is refused. A way goes up first, then sideways, then down, and
always ends downwards by `stage.backlash_um`. Farther than `stage.max_goto_um` (x, y: `max_goto_xy_um`): refused.

**The control box moves the same stage** (`devices.Stage`). Every reading is compared with what pyRIS ordered: an axis stays where it rests or on
its way to the target, within `stage.unexpected_um`. If two readings in a row say otherwise, or a move does not arrive in `timeout_s`, the stage is
stopped and left to the box: pyRIS moves nothing until *Take control*, which is refused while the stage moves. The box also has it after every start and every new connection. *Leave to box* does the same by
hand. **The readings have to follow the orders** (`Stage._check_moves`): an axis that was sent farther than `stage.unmoved_um` and whose position does not change for `unmoved_s`, that stops before its
target, or that gives no position on its way, is stopped, left to the box, and `critical` is set. Orders that count as arrived at once (within `tolerance`) are added up, and an order that comes
meanwhile does not start the time anew. An MPC-200 says nothing during a move, so its time begins at the end of the move (`_unread`). `engine/twophoton/imagewatch.py` compares small copies of the images on screen
before and after each move, in a thread of its own: "the same" is a correlation above 0.9 of that between two halves of the images of one place, "another" below 0.6, and nothing is said in between or where the halves are
not alike (0.3). It tells after such a stop whether the stage did stand still, and warns if the position changed and the image did not; an image alone ends no recording and no series. Critical warnings go through
`engine.alarms` to a window in front of all others (`base_window._show_alarm`), also those of everything else that moves (below). The piezo and a focus lens give no position, so nothing of this can see them. Jobs and z series that are under way end with an error. Stop goes before everything that waits, drops the moves that wait, and has to be
confirmed by the controller (three tries); z is stopped first. All this lowers the risk; it cannot rule out a collision. The PC is connected to the MCM5000 with
a USB cable, and the control box does not share that line (corrected 2026-12-29; one shared RS232 line was assumed before, hence the name of the setting). Both
can still order moves, and what the controller does if both do so at once is not known. So as long as `stage.shared_line` is not `false`, moving the stage with pyRIS is locked (`devices.locked`), and that is how every setup starts. It is one lock for everything that moves the stage
(arrows, *Go to*, *Move there*, *Calibrate*, a search in depth, z series, recordings at several locations): their buttons are grey and say on hover to use only
the physical controller, and the engine and the device refuse too. A real stage is not even opened, because asking for the position is sending as well; it
then gives no positions. The simulated stage shows them. What moves nothing still works: *Set origin*, the relative z, the reference images, and *Measure shift* in x and y.
Settings, Stage, *Move the stage with pyRIS* sets `shared_line: false`, after a window that says why it is dangerous, for the next start; taking the tick away
stops and locks the stage at once. pyRIS never sends home (`Z`, through the whole travel) and never sets a new zero (`z`).

**A new zero.** The panel of the MCM5000 can set one (`z`), and no command tells that it happened; then `min` and `max` and all saved places are wrong. So:
- **Everything else that moves** (`engine/follows.py`): a device notes each order in its `watch` once it has taken it, and `follow_up(status)` compares it with each reading in the thread of the device (`Link`). What is
  not there in time, a driver that raises `Blocked`, and a device that falls silent on its way go to `Link.take_alarms` and from there to `engine.critical`. What was there once
  is followed on (`watch.moved`): a change at rest that two readings one after the other show is the same warning. A motor of the laser power has to be more than `Power.ASTRAY` away. Stage and
  micromanipulator warn only while they are moved from here (Shreyas, 2026-12-28): what a hand at the control box does looks the same in the readings. It covers laser power, disk units, pinhole wheels and the shutter of an imaging laser. It ends no recording. The micromanipulator (`Stuck`) and the commutator do the same in their own threads.
  Every driver of a kind that moves says in `position_is` what its position is worth (measured, counted, unknown, ordered); a test asks for it, and the windows show it.
- `take` gives a room around the place where the stage stands (`Stage.room`; `stage.room_xy_um`, `room_up_um`, `room_down_um`, `room_deg`), while somebody looks at the
  microscope. It is counted from there, so a new zero from before cannot shift it. `check` refuses a target outside of it or outside of `min` and `max`. It ends when the
  box gets the stage.
- `take` is refused while an axis stands outside of its travel, and says that this can be a new zero.
- While pyRIS has the stage, a new zero is a jump. At rest it is seen at once. During a move the count begins at 0 and goes on to the same number, so the first
  reading after it, about 0.3 s later, has to lie outside of the travel: the MCM5000 is taken only if the travel of x and y begins 2 mm from 0, and the zero lies 2 mm deeper than the
  travel of fine z (`zero_too_near`). Until it is stopped, fine z then goes up. Thorlabs' program lets these axes run at 5.8 mm/s; the speed on the rigs is to be checked.
- An axis under way may not go back behind an earlier reading.
- The rotation is left out, because its zero is in the middle: a new zero during one of its single steps can shift its room by at most that step.
- x and y go on for one or two readings, until they are stopped. Only a switch that disconnects everything else while pyRIS has the stage prevents this.

**Size of a pixel, from moves of the stage** (`pixelsize.py`, `gui/twophoton/pixel_size.py`, in the Stage panel). Images at the start, after x, back, after y,
back, and after z if wanted: by pyRIS (`alone`, only while it may move the stage; fine z goes up) or one by one while the user moves (`begin`, `image`), which moves
nothing and so also works while the stage is locked. Each move is compared with the middle of the two images at the start around it, so an even drift does not
count. What is left at the start is shown; an error above 5 % is a warning. With positions the result is the same matrix that *Calibrate* gives, kept with the
rotation. Without them the user enters the distance, the direction is not known, and only the size is kept (`calibration.um_per_px`): Find reference keeps its
matrix. The shift with depth is kept too (`calibration.sideways`, µm per µm), until it is measured again. The size holds at every rotation. With a real resonant scanner it is also kept for files of Iris at the zoom of pyRIS (`zlayout.keep_for_zoom`): Iris
writes the volts of the resonant scanner and the whole range of the y galvo. `enter` takes the size from the user, width and height apart
(`calibration.size_entered`), and leaves that matrix alone too; a later measurement replaces it. The Stage panel shows the size in use, with where it
comes from, in the heading of this part, which is a line that is there anyway: Saved locations has to stay in view on a screen of 1080 lines. The page PSF does not, because it measures at a zoom of its own.

**Values of the axes, found by hand** (`stagevalues.py`, `gui/twophoton/stage_values.py`, in Settings, Stage x, y, rotation and Stage z). The user moves one axis, pyRIS
reads the counts of all five motors (`Stage.counts`; `counts_once` if the stage is not open, which opens the port for this reading alone). It sends only `?8` (encoder)
and `?0` (steps that were ordered), with at least 50 ms for each command, as Iris and Thorlabs' own program do. At the very end of its travel a motor answers `LL` or `UL` instead of a number: the user moves it back a little and reads again. While the stage is
locked, `begin` and `read` need `hands_off` for each reading: the user says that nobody touches the control box and that Iris is closed. The box may stay connected, its display and Iris read side by side too; the tick goes out after each. The lock stays as it is.
Two readings in a row, of at most four, have to agree within 3 counts, encoders and steps: a single wrong answer is not taken. The motor is the one that counted most; if another moved by more than 5 % of it, the measurement is refused. The counts are the mean
of the way there and the way back; more than 2 % between them is a warning. z has to be moved up, which gives its direction. The travel is what lies between the two ends that the
user went to. pyRIS reads the encoder and orders steps, and one µm is not the same number of both (Iris: x 2 counts, 25.6 steps), so an axis has `counts` and `steps`, both from
the same move (`steps_of`). Before a move the driver asks for both. If they put the axis at places that differ by more than `unexpected_um`, it refuses, because wrong numbers or a lost zero would send the stage somewhere else. A measurement within 5 % of the entered counts, and with the same steps for each count, confirms the entered numbers instead of replacing them. New counts take out a travel that was entered for others, and without one the real stage is not opened. *Enter in the settings* saves for the next start.

**Finding a reference again** (`register.py`, `finder.py`).

1. *Calibrate* (Settings, Stage; in Find reference only while there is no calibration for the present rotation): the stage moves by -30, 0
   and +30 µm in x, then in y. The shifts of the image give the 2 x 2 matrix from µm of the stage to pixels. It is refused if the two halves differ by more than 6 %. It is kept in `stage.yaml` with the rotation of the
   stage at which it was measured, and holds only there.
2. Depth: mean images every 3 µm over the chosen range, then every 1 µm around the best one. The similarity is the normalised
   cross-correlation of what overlaps, over all shifts and angles from -10 to 10 degrees, after taking away the slow
   background. A parabola through the best five depths gives z. For the last step the similarity is divided by the square root of how alike the even and
   the odd frames of that depth are (`register.likeness`): noise lowers a correlation, and a depth with dimmer or fewer cells has more of it.
   Without this the result was up to 3 µm beside the true depth (#65).
3. Shift and angle at that depth: least squares at full size, for fractions of a pixel. The even and the odd frames are measured
   apart as well; half their difference is shown as the error (tooltip). This is the effect of noise only.
4. The result counts only if it is at least 1.4 times as good as any other place. Otherwise nothing is suggested. If the best depth
   is the first or the last one, the panel says that the reference is probably farther.
5. After the move x and y are measured once more.

The other places of the file are turned by the angle around the reference and shifted with it. An angle that is wrong by 0.1
degree is 1.7 µm at 1 mm, and a tilt of the tissue is not corrected: measure again at the new place with its own reference.
On simulated tissue x and y are right to about 0.2 µm and z to within 0.7 µm (6 places, 4 runs each; before the noise was taken into account 1.8 µm).
The error in the tooltip is smaller, because it knows only the noise and not the activity of the cells.
In a mouse it also depends on movement, brightness and how much the cells have changed; this has not been tested.

**The chosen location is the reference** (`gui/twophoton/locations_panel.py`, `find_panel.py`). There is one place to choose it: the list of Saved locations. It is as
high as the chosen row, opens with the arrow beside it or a click, and closes when a row was clicked, after the time of a double click, so that the second click does
not hit the button that comes in its place. Its image is what *Find reference*, a part of that panel, compares with; neither the stage nor the drawn ROIs change.

- *Save here* saves the location with the images of the running live view: in the folder of the mouse, or without a mouse as a `_rois.json` in the folder for
  records, whose path is in `stage.yaml` (`kept`). Without Live a location of the setup is saved without an image. While the stage is at the chosen location
  (within 5 µm) the button is *Replace reference* (without an image yet: *Add reference*) and
  replaces only its image and its position. It asks first, as deleting a
  location does. Each of these questions says in a few lines what pyRIS recommends and why.
- *Load* shows everything that was saved with a recording; its cross goes back to the own list. In it only recordings have an image of their own: for the other
  places that of the file stays the reference.
- *Here it is* moves all locations of the list, also those of the setup without a mouse. A warning says before by how much (`Finder.here`), and Cancel is
  the default. Without a mouse the old positions are replaced in `stage.yaml`; with one the files of earlier sessions stay.
- *Then check* beside *Go to* starts the comparison on arrival; not if the way ended elsewhere.

- *Values*: always the change from the present position of the stage to the best match, so they get smaller on the way there. The sign is that of the
  position on the Stage panel; the word beside it (right, down, deeper) is the arrow button that does it, also in a flipped view. The direction comes from
  *Calibrate*, so it does not matter which way an axis counts. The turn of the tissue is shown and never corrected.
- *Saved locations stay* when one of them is checked. No measurement changes them by itself. If the place was found clearly, but not where it was saved
  (more than `DRIFT`, 2 µm in x and y, 3 µm in z, or 0.5 degrees; always while they are held back, after the mouse was mounted again), the change is in
  `Finder.proposed`; the window asks, and only `Finder.change_places` updates them. A depth that was not measured is not changed. After a no it is not asked
  again on *Move there*; after a yes, what is left then is corrected without asking again, up to 5 µm (`LEFT_UM`). If it is seen by eye that the mouse has slipped: *Move there*, then *Here it is* moves all of them.
- *Preview*: *Show saved image* shows it in place of the live one, *Lay over live image* over it. Every
  channel keeps its colour and the reference gets the opposite one (magenta over green, cyan over red), so that it is white where they agree; for grey, magma and
  pale or dark colours it is magenta over green. The channels are side by side meanwhile. It works while the stage is moved by hand. Display only.

**Places of a mouse** (`engine/mousefolder.py`, `mouse.py`, `irislist.py`, `gui/twophoton/mouse_field.py`). Origin, saved locations and
reference images belong to the mouse, not to the setup. With a mouse ID in the field *Mouse ID* of Saved locations they come from the folder of
the mouse and are saved there. Without one everything is as before: the locations are those of the setup, in its `stage.yaml`. The field is empty
at every start, so that no mouse is taken over from the last user.

```
<mouse_folder>/<user>/<mouse>/pyRIS/          what is beside pyRIS/ belongs to other programs and is never changed
    20261224_101500_rig2-2p_rois.json         all places, the origin is the first. One file per session, the newest one counts
    stage_rig2-2p.yaml                        of this setup: position of the origin as its controller counts, calibration, kept z
    images/20261224_101502_rig2-2p_V1_ch525.png   16 bit, never written over
```

- *One file per session*: the first change after the mouse was opened makes a new file, later changes of that session rewrite it. Nothing
  of an earlier session changes, so each of these files says how it was then.
- *A place* is so many µm from the origin (z: fine + coarse, one number), with its images of all channels, its settings for a
  recording, the angle of its images (`turned`) and `site_id`, the first stack ID recorded there. It has no positions of a controller: these are only in
  `stage_<setup>.yaml`, which is why every setup has its own.
- *Mounted again*: all positions are off by the same shift and turn. Go to, kept z, new places and recording at several locations are refused until one
  place was found, with *Measure shift*, *Here it is*, or *Not moved* if the mouse was not taken out. Then all places move with it (`MousePlaces.found`),
  once the user said yes to the warning.
  *Set origin* asks in this state whether this is the old origin (all places move with it) or a new one (the list begins again).
- *Another setup*: ways are converted with the calibrations of both (`between`), images are scaled to its pixels (`rescaled`). So it has to be
  calibrated first. This assumes that no setup shows the tissue as a mirror image of the other. Power and gain are not taken over.
  An image saved before its own setup was calibrated has pixels of unknown size: it is shown, for finding the place by eye, but *Measure shift* refuses it.
  It gets the size as soon as its setup is calibrated with this subject.
- *Images*: a place is saved with an image of its own (`placeimage.py`), so Live has to run. Not the one on screen: that is a running average, which shows the
  place before for a while after a move. The frames are taken after the stage came to rest, at least a quarter of a second of them or as many as the
  average has, and the stage has to be at the same place after the last one. The engine refuses images that were taken elsewhere.
  Drawn ROIs are not saved with it; those of older files are kept in the file and not shown.

*Whose mouse?* The folder says it: the user in whose folder there is one with this ID. Only for a new mouse pyRIS asks before it makes the folder,
which also catches typing errors. The ID begins with the first and the fifth letter of the user name. One user with these initials: suggested. Several:
nobody is preselected, and the last mouse of each is shown to tell them apart. None: the name of a new user can be typed; its letters have to fit. If
two users have a folder of the same mouse, it asks which one is meant.

*Server and this computer.* Every save goes to `mouse_folder_local` first; a thread copies it to `mouse_folder`, the images before the file that names
them. Nothing waits for the server, and a recording never does. If it does not answer, a line under the mouse ID says so and the files are copied later, also after a
restart. Files that were not used for `mouse_folder_keep_days` (30) are deleted on this computer, but only if the server has them with the same content,
and never those of the mouse that is open. `mouse_folder` itself is never made: a wrong path would look like an empty lab. Until the folder on the server is
known, rig2-2p and rig4-2p have a dummy: a relative path (`data/mice_dummy_server`), so a folder of pyRIS on this computer. That one is made, nothing is
deleted from `mouse_folder_local` meanwhile, and a line under the mouse ID warns of it. With another `mouse_folder` everything in
`mouse_folder_local` is copied again, to the new one. Simulated devices use
`test_mouse_folder`. If another setup saves the same mouse meanwhile, that line says so; both files stay.

*Lists of Iris.* A mouse without places of pyRIS, but with lists of the POI navigator in its folder, can start with the newest one. Only the absolute
positions are used: the relative ones of a row count from an origin that may have been set later. Its images have one
channel. *Measure shift* compares it with the first PMT; this was not tried with a real image of Iris. If nothing is found, find the first
place by eye, then *Here it is*. Whether x, y and z count in the same direction in both programs is a setting (`iris`), empty until somebody
compared them; until then no list is read.

**Several locations** (`tour.py`, `gui/twophoton/tour_panel.py`). Each saved location has a `record` in `stage.yaml`: whether it is ticked, the
kind of recording, duration or depths, laser power and gains. A new location gets the settings of the Imaging page; if its depth lies outside
the z range, the range is moved so that this depth is its middle. Imaging region, piezo layers, line offset and the drawn ROIs are the same for all.

z start and z stop of a place are taken from the present depth with a button, not typed. If the stage is more than 5 µm away from the place in x and y, or
turned by more than 0.5 degrees, a warning says that this may be a different ROI, names the one it is at, and offers to set it anyway or to go there.

1. Before the first move everything is checked for all places: the way there and back, depths, power (also in mW), gains, disk space. One
   problem refuses the whole series and names the place.
2. The stage goes there like a go-to: x, y and fine z only, never coarse z or rotation. Meanwhile the scanner stands and the shutter is closed.
   Power and gains are set on arrival. The recording starts when the devices report them, so that they are in its `.ini`.
3. Each place is a normal recording with its own stack ID and files (a long one continues in further files, each with an ID of its own).
   `.ini`: `pyris.location`, `location_number`, `location_round`, `location_first_stack_id` (of the series), `location_x_um`, `location_y_um`,
   `location_z_um` (fine + coarse, as saved) and, in every recording, the real position `pyris.stage_*`. `_acq.json`: `location`, with all settings.
4. Stop ends the series, also on the way. It ends by itself with an error if the stage does not arrive or a recording is not complete, because the
   next one would most likely fail as well. Power and gains go back to what they were, and only then the next recording can begin.
5. The wavelength cannot be changed during the series, power and gain not on the way.
6. *Follow drift* (`drift.py`; `drift.offered`, off on rig2-2p and rig4-2p): in round 1 a live view at each place, with its power and gains, gives images at
   `drift.range_um` above and below. Later the depth with the highest similarity and the shift there (`register.py`) say where the tissue is; the stage follows
   until less than 0.4 µm in x and y and 0.7 µm in z is left, at most three times. More than `drift.most_um` from round 1 ends the series. `_acq.json`: `location.drift`.
7. A place can have a plan of its own for the opto laser, only with a scan head: `record["opto"]`, the plan and the first and last round. What is left of the drift
   is added to its targets. *Same for all* and *Take present* leave it alone, since targets belong to one place.

*Keep* in the list of a loaded file copies its places into the saved locations, with what was recorded there if the file says so.

**Laser power at the sample** (`powerlog.py`, `gui/twophoton/power_page.py`, `drivers/power_meter/`). Measured about once on a day of recordings.

1. The user puts the sensor under the objective and confirms it for each measurement. `power_meter.sensor_max_mw` has to be entered (500 mW on both rigs, for
   the S121C). If the connected sensor reports a lower range, that one counts. The S121C also takes at most 20 W/cm², so it stays out of focus,
   with the light spread over 2 mm or more. The limit
   for animals (`power.max_power_mw`) does not hold meanwhile: the measurement usually goes to 100 %.
2. Power 0, PMTs off. With a meter: its wavelength is set, and the light of the room is read with the shutter closed and later subtracted.
3. The scan starts as in live view, so the reading is the mean power of a scanned beam. At each step (0 to 100 % in steps of 5 %): set, wait
   (`settle_s`), mean of `readings`; without a meter the program waits for the typed value. *Back* repeats the step before.
4. Before each step the reading is predicted from the last two (after one step in proportion to it, before that from the last measurement). The
   measurement ends before a step above what the sensor takes. While nothing is known at this wavelength the first step above 0 can be 20 % at most.
   A wavelength outside of what the sensor measures (`nm_range` of the meter, else `power_meter.sensor_nm`) is refused, and above 1,100 nm one of the two has to be known.
5. Power 0, shutter closed, then the PMTs on again and the power back, if the limit allows it. The same after Stop and after an error; then nothing is stored.

The newest usable measurement of a wavelength counts within 5 nm, whatever its age; between two measured wavelengths a straight line, outside none.
Between two steps a straight line, above the last one the same share. `mw_at` and `check_power` (`devices.py`) use it for the display, the files and the limit. Readings more than 3 %
of the highest off a straight line give a warning: the percentages are those of the light, so the angle or voltage with the least light has changed. A
measurement without light on the sensor is kept, but not used. `.ini`: `pyris.laser_power_mw`, `pyris.laser_power_measured`; `_acq.json`: `laser_power_measured`, with all steps.

The Thorlabs driver uses their library TLPM (from Optical Power Monitor) and has not been tried with a meter. The meter is only connected while the
page uses it, since one program at a time can have it. In the simulation 180 mW and the light of the room are recovered within 2 %.

**Point spread function** (`psf.py`, `beads.py`, `gui/twophoton/psf_page.py`). Measured with fluorescent beads of a known diameter.

1. *Zoom.* A pixel of the full field (0.5 to 0.75 µm) is as large as the PSF is wide. `ScanPlan.zoom` divides the amplitude of the resonant
   scanner and the way of the y galvo around its middle; pixels, lines and times stay. Only this page uses it, recordings are never zoomed.
   ROIs, regions and *Find reference* do not work in this small field, and it ends when the page is left.
2. *Size of a pixel.* The stage moves by 8 % of the field to both sides in x and y, as in *Calibrate*, and the shift of the middle part of the
   images gives µm per pixel at this zoom. Without this step it is the size in the full field divided by the zoom, and the log says so.
3. *Stack.* Mean images (`psf.average` frames) at every depth, from above, with fine z only. The depth of each image is the one that the stage reports
   when it has come to rest. If the steps come out uneven, the measurement ends with an error. The stage returns.
4. *Beads.* Local maxima that stand out from the noise. Left out, with the reason in the log: at the edge, outside the middle part of the
   lines (`psf.middle`: a resonant scanner is slower near the ends, so pixels are narrower there), another bead within 4 µm, brighter than 70 % of
   the range, not inside the depth range, a fit that explains less than 80 % of the spot, and a width more than 20 % off the median (two beads that touch).
5. *Fit.* A 3D Gaussian blurred by a sphere with the diameter of the bead, by least squares to each bead. The width of the Gaussian is the PSF
   without the bead. Reported: the median of the beads and half of the range that holds the middle 68 %.
6. *Average.* All beads moved to the middle of one grid (cubic interpolation), background taken away, the same weight each, sum 1.

Both PSFs are stored as TIFF (decimal numbers, with the size of a voxel) and as `.bin` with an `.ini` (whole numbers times `pyris.scale`). For a
deconvolution they have to be brought to the pixels and the z step of the recording, and a time series at one depth has no information on the light from above and below.

The real PSF is not exactly a Gaussian; `psf_measured.tif` shows its shape, `psf_fitted.tif` is free of noise. With beads made by other code the
fit gives the true widths back to 2 % for beads of 0.1 to 0.5 µm (`tests/test_twophoton_psf.py`), and the whole measurement with simulated devices to 4 %. It
was not tried on a microscope. A recording of the full field has pixels too large to win anything in x and y by a deconvolution; it is useful for z series.
The PSF gets wider with depth in tissue, which beads on a slide do not show.

Each measurement is a folder with `psf.json`; the log is read from these files, `psf_log.csv` is only written. One that went wrong is marked *Do not use*
and stays. `_acq.json` names the newest usable one within 20 nm of the wavelength of the recording, else the newest one, with its age in days.

**z series in the data viewer.** Each is checked as soon as it is opened (`engine/twophoton/stackcheck.py`), in a thread that waits while anything is recorded (large ones: with up to four processes of low priority, on at most half of the processor, that give up then), and
in seconds: it reads 48 frames of every depth, three from each of 16 pieces of its time. What calculates (`stacklook.py`, `zstack.py`, with scipy) is loaded by
that thread for the first z series, and the 3D window when it is first opened: scipy would make every start of the program 0.3 s longer, and take 50 MB.

- *Movement with z.* The square root of the mean image of a depth is compared with that of the depth before; if that is not clear, with the two before
  it. The field is divided into 15 parts that overlap and count alike: compared as a whole, one bright dendrite that runs obliquely decides, and gave
  jumps of 4 to 5 µm that were none. The even part is the median of all steps. It is taken out only if the parts agree to 0.03 µm per µm of z, or to a third of it.
- *Noise is not corrected.* Thin dendrites show their place in fine and coarse waves of an image, cell bodies in the coarse ones only: what is finer is noise, and
  would move them. So the waves of each length count as much as two halves of the frames have in common there, against what differs (`zstack.Fineness`, a
  generalised cross-correlation). How far the parts lie from the whole says by how much a step can be wrong (`_wrong`). A step is a jump if it is three times as
  large; of the smaller ones only that part is taken out by which they are larger, all together, than the error alone would make them (`_kept`). What cannot be
  seen is said if it is more than 1 µm.
- *Movement in z during a depth.* In real recordings a depth showed the one before for up to 80 of 200 frames, or changed for some seconds and came
  back, so it is not only a stage that arrives late. Each of the 16 pieces is compared with the images of the depths up to 3 beside its own. Which one it is more
  like is measured against how much the pieces of a depth differ from each other, by noise and because cells are active, and pieces one after the other are
  judged together (`_path`). Those that clearly show another depth count there, and the images of the depths are made again from the pieces that show them, until
  nothing changes. A piece is never part of the image it is compared with: its own noise would decide. The 3D images use the frames where
  they belong (`read_stack(elsewhere=...)`), moved sideways like the depth at which they were recorded. With made-up tissue the images of such depths then
  agreed to 0.93 to 0.99 with the true planes, and to 0.88 to 0.94 without this. At the end, pieces one after the other stay where they were recorded unless they
  look, all together, more like the other depth than like their own and than like the one on the other side of it (`_really`): beside a dim depth, frames
  that show both would else be put there, and in real recordings four of six runs of pieces were. If nearly all depths move all the time, only a part of it is
  found: there is nothing that stands still to compare with. Cell bodies look so much alike 2 µm further that it is found only in bright images.
- *Light* is measured by the noise between frames, for the level alone does not say where zero is.
- With made-up tissue (20 depths, 2 µm apart, 60 frames, a tenth of the usual light and more) the depths lay within 0.35 µm of the truth. A
  field whose dendrites all run obliquely the same way is made upright: the images alone cannot tell this from a tilted axis. Made-up cell bodies that stood still
  were left alone in all of 28 series (12 depths, 12 frames, a third of the usual light and more), and a jump of 2.5 µm was found to 0.2 µm in all of 12.
- `Player.set_moved` moves the regions, so that a trace stays on what it was drawn on; the page moves the images. Both leave the files alone.
- *Deconvolve* (`engine/twophoton/deconvolve.py`, `gui/deconvolve.py`) runs the first two steps of the 3D view (`Plan.scene=False`: no volume) for each channel and
  puts the result in place of the frames, as whole numbers. "Average each depth" stops after the first step; the page then goes by depths. Its mean images are kept while the
  deconvolution runs, so that both can be compared at once. Its timer runs also while another page is shown, so that a recording ends the process.
- Without a measured PSF it asks, and `psf_guess.py` estimates one in the same process from the depths in line: a blurred line is fitted in 3D to up to 600 places on thin
  processes, with its depth, direction, slope and both widths; until 100 fit well; the median of the thinnest 40 % counts. It is Gaussian, as wide in x as in y, is never stored among the
  measurements, and gives way to one. It is used for 15 rounds at most, a measured one for 40: further ones only drew dark lines beside
  the dendrites. Rather too wide than too narrow: 20 % too narrow brought much less in made-up images, 40 % too wide did no harm to them as a whole.
  On 42 real z series (2 µm steps, no beads to compare with) 35 gave one, 7.1 to 9.4 µm in z and 0.9 to 1.2 µm sideways; the others had 6 to 11 good fits of the 12 that are needed.
- Large stacks: `sharpen.py` holds two copies of the stack beside its images, and `psf_guess.py` looks at more than 100 million voxels in parts. `sharpen.room_for` asks for the free memory
  before any is taken, and leaves 1.5 GB, because a computer without free memory gets slow for a recording, too. The program that shows the images reads them depth by depth.
- What a file of another microscope does not say about its depths is asked (`Layout.step_known`), never assumed. `OtherMovie.as_depths` makes a z series of images that the file calls nothing or times.
- *A second look at each mark* (`secondlook.py`). In the lab's z series the public network is as sure of many an edge of a dendrite as of a spine. What tells them apart is what it says
  there in mirror images and in the depths above and below, and how near a dendrite is: five numbers, weighed by a logistic regression, because a few hundred answers bear no
  more. How bright, round or wide the mark is in the image, and whether it stands apart, added nothing. In 200 places of recordings that it had not learned from, it put the spine before
  the mark that is none in 86 of 100 pairs (77 to 94 in nine of ten repetitions with other places), the network alone in 72. That was the public network for the spines, and for the
  dendrites also one trained with z series of the lab. A second look is learned for one network and lies in its .onnx file (`metadata_props`), so it is copied, used and taken back
  with it. The network still decides where a spine may be: only marks of at least 0.3 are looked at again, once each, and only those with the size of a spine and a dendrite beside them.
  It is asked about a piece of 64 × 64 pixels around the mark. Pieces of 128 × 128 told spines no better (82 against 81 of 100 pairs, 312 marks) and took 3.4 times as long.
- The 3D view (`reconstruct.py`, a process of its own) takes over what the check has found, or does it first. The process is ended when a recording begins,
  not only held: some of its steps take seconds and gigabytes. Afterwards it goes on with the step that it was at. Results are not saved meanwhile either.
- **Chosen dendrites** (`engine/twophoton/dendrite.py`, `Plan.ways`): a second job with a folder of its own cuts them out of the images of the first one, so both stay and nothing is read
  again. A click is followed in pieces of 6 µm: the cheapest way to a place so far ahead, not more than 41 degrees off the direction so far, with at least 0.45 and at most 2.5
  times the light so far; 3 µm are tried before it ends. A point is kept every 12 µm. The way between two points is the cheapest one through all depths, where a µm in the dark costs 20 times as much as one in the light of the dimmer end; a µm in z costs
  0.3, because the focus is long. They are sharpened with 6 µm of what is around them, whose light reaches into them. The mask (3 µm to the sides, 4 µm more in z) is laid over the picture and
  over the probabilities of the network, never over the saved images.
- **Lines for training** (`engine/twophoton/corrected.py`): with *Show them* a thread writes the chosen lines, each with the click or stroke that began it and the way that was
  proposed from it, and once the images (16 bit, about 10 MB for 25 depths of 400 x 750 pixels). It holds between two depths while anything is recorded. Without the shared folder the files wait
  in `data/quest_answers`.
- **Size of a pixel** (`engine/twophoton/infer.py`, in a process of its own: `scale_job.py`): from a z series, the length of the focus is measured on the thinnest lines, its width follows from optics, and
  the width of lines of all directions in pixels gives the size, in up to 6 rounds, because what counts as thin depends on the size. The ratio of x and y is that of a square field (`Movie.aspect`), unless the user
  says otherwise. Measured on the lines it was wrong by 23 % in the median of 34 z series, and it scattered by 10 %. From moves of the stage, the shift between two averaged
  images; what stays within 3 pixels of its place is left out, because dirt does not move with the stage. The image may be turned against the stage. Each value has its error and what it came from, and
  `infer.RECORD` has the words on what to record, for all windows.
- **Model** (`engine/twophoton/solid.py`): the middle of each run of voxels along z gives the depth, the distance to the edge within the plane the thickness; balls along these
  middles, smoothed over 0.8 µm, are drawn for the place, zoom and size of the window in the thread that draws the pictures (`View.asked`). While the view turns, with a quarter
  of a million pixels at most, 0.25 s after it stood still with all. The balls are made in the process that finds the spines, and nothing of them is saved.
- The background (`sideviews.background`) is taken away only for the picture. If only this is changed, nothing is sharpened or searched for again.
- *Hologram* (`engine/twophoton/hologram.py`, `gui/twophoton/hologram_window.py`) runs the same first two steps for each channel, one after the other, then draws the
  points in a thread. *Deconvolved* runs only the second step again: the jobs that have read the images are kept until the window shows another stack (`HologramWindow._read`), and so are
  the scenes. The channels have no common PSF if it is inferred. No graphics card is used, because the computers of the setups have none of their own. Two channels with 1.8 million points each took 0.03 to 0.06 s
  for a picture on 4 cores. A picture is drawn only after the one before, and none while anything is recorded.
- *VR headset* (`engine/twophoton/headset.py`, `headset.html`, `gui/twophoton/headset_window.py`): a small HTTPS server in threads of its own, only while its window is open. The page loads
  the points of all channels once, as they are (up to four channels in one volume, with 1, 2 or 4 bytes a point, and the largest value of each block of 4 points, so that empty blocks are skipped), and draws them on the
  graphics chip of the headset with WebXR; it puts contrast and colours on them itself, so a limit that is moved there is seen at once. After that it asks once a second for the look, a few hundred
  bytes, and for the tables of colours if they are others. What is set in the headset comes back as a numbered wish (`/wish`, `Offer.take_wishes`): the hologram window does it as if it had been set
  there and tells the number with the next look (`Shown.done`); until then the headset keeps its own values, so that nothing jumps back. Ticks for how the images are made (`Shown.choices`) go the same way, and `Shown.words` says what is calculated. HTTPS because browsers give a page the headset only then. The certificate is made with `cryptography` and kept for
  the user on this computer, never on the file server. Port 8443, so that headset and firewall ask only once. `Offer.waits` is set in the timer of the hologram: while anything is recorded a
  calculation or a transfer that has begun is broken off. By USB cable the same page is reached with `adb reverse`.
  - *Spine3D* sends its images, and dendrites and spines as two more channels (`solid.scenes`, made in a thread), all in one box. So *Images* and *Model* (`Shown.ways`) are switched in the headset without
    loading anything: over the images they add their colour, as solid shapes the images are left out.
  - *Speed.* A headset that misses pictures makes people sick, so it asks for an even 72 a second. The stack is drawn first, into a picture of its own; panel, words and frame are drawn sharp above
    it. `LEVELS` limits how many points a picture may look at, whatever is in view: first the steps get longer, then the pixels fewer. `judge` goes a level down when pictures are missing and up again
    when there is time. Each way of showing has a program of its own, made before it is needed; textures are sent in small pieces, and only the part of the panel that has changed is painted again.
  - *Comfort.* Both eyes sample the stack at the same planes and with the same light, so that no grain differs between them. What is nearer than `CLOSE` fades. Hands and controllers are drawn on
    black, where nothing else shows them. The stack never moves unless it is held, a hand that is lost and found again does not make it jump, and all that a controller can do is on the panel too,
    except size, which takes both hands.
- **Contrast in 3D** (`gui/lut_strip.py`): the strip of the image panels without an image. Its histogram is that of the points of the stack, its table of 256 colours goes to the thread that
  draws. In the hologram each channel has one; what was set by hand is kept in `hologram.own` for each channel and way of showing. *Auto contrast* takes the limits of `hologram.low` and `hologram.high`.

**Safety.** On stop, error and close: shutter closed first; the beam moves on until the blade is closed (`scanner.shutter_open_ms`), then
the y galvo is parked; the resonant scanner goes off only on close. A step that fails does not keep the others from being done (`devices.do_all`). On close also: laser shutter closed, power 0, PMTs off
with gain 0, opto laser off, stage stopped. PMTs stay off at the start.

What can fail, and what then happens (`tests/test_twophoton_faults.py`):

| Fault | What happens |
|---|---|
| No image for `scanner.no_frames_s` (3 s), for example because the resonance or its trigger stopped | the scan ends, shutter closed, files valid |
| The galvo task or the pulses of the opto laser stop on the board | the same |
| The buffer of the FPGA card is full | the same: later pixels would be at wrong places |
| Lost frames | written as blank ones, and left out of the reference image of their layer |
| The acquisition process dies | laser shutter closed, scanner parked by the program; `_acq.json` is written from what is in the files |
| The program dies | a recording goes on to its planned end (section 8), a live view or a z series ends within 1 s with the shutter closed. Then PMTs, power, imaging laser and opto laser are switched off by `engine/guard.py` |
| The live images fail | the recording goes on without them |
| A device does not answer for 2 s | it counts as not connected; *Connect all* on the Devices page opens it again |
| The opto laser does not answer at the start | no recording, no stack ID is used up |
| The disk hangs at the end of the program | light, power and PMTs are switched off first; after 30 s without a sign the process is ended |

The highest power in mW holds for the present wavelength, for the one the laser is tuning to, and for the measured ones between them. A
recording does not start while a go-to is still under way, and a z series is over only when the stage is back.

**To check on the rig**: `keller-lab-setups/rigs/rig2-2p/TODO.md`, `keller-lab-setups/rigs/rig4-2p/TODO.md`.

## Fiber photometry (engine/fiber/, gui/fiber/)

From FiberQuest (KellerLabFMI/i-fiberquest, 591887d). `FiberEngine` is the widefield `Engine` and `FiberWindow` the widefield `MainWindow`, with one
camera; only what is different is written there. What the user sees: [fiber.md](fiber.md).

- **Fibers** are circles in sensor pixels (`traces.Roi`). The camera process computes their means with every frame (`tap.RoiTap`), so no frame is
  left out for the screen. Messages carry the version of the fibers: values from before a change are dropped.
- **Files:** `.tif`, `_config.h5`, `_aux.h5` exactly as FiberQuest wrote them, instead of `.wid`, because the lab's scripts for fiber
  recordings read them and the fibers, trials and settings belong to the movie. Written by the recorder like the other formats
  (`fiberfile.py`). No online compression. A long recording goes on in a new movie (storage.limit_file).
- **Protocols** (`protocol.py`: file, checks, order of the trials; `stimulation.py`: from trials to a `PulseTable` for the board) know nothing of the window.
  A frame holds exposure, readout, laser pulse and margin; the pulse starts half a margin after the end of the readout. The mirrors go to
  the fiber at the start of the pre time.
- **Power** is set over USB before each trial. Without a confirmation in time the board blocks the laser line for the rest of the recording
  (`stim_error`, also in the files); at most `board.buffer_s` passes until then.
- **Stim page:** the protocols are its module opto (`_opto_view()`). If opto is left out there, the window records without a protocol and
  `start_protocol` refuses. The other modules play on the board as on every widefield setup. The strip below the traces counts frames, like their plot.
- **Fiber scan** (`scan.py`): the board steps the mirrors, one frame per point; the answer of each fiber is its brightness above the background.
- **Frames started by the camera:** the engine sends the mirrors to a point, and takes the third frame after they arrived, because the first can have
  begun before and the second is on its way. 925 points took 48 s with simulated devices. Protocols are refused (`FiberEngine.NO_PULSES`).

## Miniscope (engine/miniscope/, gui/miniscope/, drivers/camera/miniscope.py, drivers/commutator/)

`MiniscopeEngine` is the widefield `Engine` with one camera that starts its frames itself; its window is the widefield `MainWindow`. What the user sees: [miniscope.md](miniscope.md).
For new setups only. Nothing of it has met a real device.

- **Images:** the DAQ is a USB camera. Its YUY2 stream carries the 8-bit image as brightness. The raw bytes are asked for (Media Foundation, no conversion), because DirectShow converts to
  colours, which changes values. One thread of the camera process keeps the connection, since the DAQ passes on commands only while images come.
- **Commands** are I2C packets, written to three properties of the USB camera (`protocol.py`); what a model needs is in `devices/miniscope-*.yaml`: another model on the same DAQ is another file. The number of an image and
  the quaternion are read back from other properties.
- **What a camera says about each frame** (`Camera.values`) goes with the row of the frame through the recorder into a table (`framevalues.py`), and also to the engine
  in small groups (`ValueFeed`). The movie comes first: a table that cannot be written is told once.
- **Bits:** `sensor.bits` (8 here, else 16) says at which count a pixel is full; `Bits_per_pixel` in the `.wii` follows from it.
- **Registration** (`registration.py`, `wide`): what is much wider than a neuron is taken out before the correlation. With simulated recordings 90 % of the errors were below 0.12 pixels.
- **Commutator** (`engine/commutator.py`): a thread of its own, so that a serial port holds nothing up. `Turned` counts the turns about the vertical from the heading, and
  adds up small turns where the head points so steeply (65°) that a heading has no meaning. It never turns unasked, and stands still after a failure until somebody presses *Follow the head* again.
- **Arena** (`engine/behaviour/arena.py`): 19 ms per image of 372 x 240 pixels.
- **Start without a wire** (`drivers/trigger_in/program.py`): the engine tells the behaviour camera when the first and the last image of a file came. `board` is not needed.

## Cooling of the cameras (engine/camera.py, gui/cooling_panel.py)

`Camera.cooling()` says what the camera has and can (`fans`, `range_c` or `setpoints_c`); what it does not answer is left out and not shown.
`cool()` applies `fan_speed` and `temperature_c` of `cameras` when the camera is opened; a refusal is told and never stops a recording.
The camera is only asked between runs: with PVCAM a question during an acquisition can end it. The temperature at the start of a fiber recording is in
its `_config.h5`.

## Auxiliary recorder (engine/auxrec/, gui/auxrec/, drivers/analog_in/)

Port of AuxRec (LabVIEW, `recorder2.vi`, revision 687). Georg's constraints, 2026-12-23: a running buffer so that 1 s before the shutter
signal is recorded; 1 s after it, both adjustable; no knowledge of what gives the signal; it can be a listener, with the stack ID from a file of the
main program; files as before (`.lvd`). Song detection, playback, error handling and automatic restart of AuxRec are left out on purpose.

- **Way of the data**: the board samples on its own clock into the memory of its driver (`buffer_s`, 60 s) → reader thread → queue (30 s) →
  writer thread, which cuts and writes: all this in a process of its own (`core.py`, `tests/test_recorder_alone.py`). The program with the window gets the samples through shared memory
  (`board.py`, up to 30 s) for the stimulation, the training and the live traces, about 0.1 ms after they were read, and its finisher thread names and describes the file. Unread samples are never overwritten: the
  driver reports an error, listening ends, and what was read before is saved. The display has its own copy, above 2 kHz only the lowest and the highest value of each
  millisecond (`SHOWN_HZ`): at 100 kHz and 7 channels drawing all samples took half a second at a time and 450 MB.
- **Highest rate** (`engine/sampling.py`): `limits` of the driver after `open()`, on an NI board `ai_max_single_chan_rate`, `ai_max_multi_chan_rate` (shared by all channels) and
  `ai_simultaneous_sampling_supported`. `fastest(n)` is shown on the Channels page, for the table as it is, and in the settings. `use_channels` and Apply refuse what is above it;
  at the start of listening the driver decides, so that a wrong number of a board never keeps a setup from recording.
- **If the program with the window ends without a word**, a recording goes on in `core.py` until the start signal has ended, with its next files and their stack IDs (`Follower.resume`), and is
  completed there; the `.ach` file says so. Stimulation and training end, their lines are set low. If the program only stands still for longer than the shared memory lasts, the
  recording goes on, stimulation and training end, and listening begins anew after it. If the process ends, it is started again and what it had written is kept. A LabJack or a board of Measurement
  Computing that has the valves as well can be opened by one program only: there `core.run` is a thread of the window's program (`board.apart`), as in tests with `PROCESS = False`.
- **Trigger channel**: the window calls it "pyRIS start trigger in". Its name in the `.ach` file stays (`shutter`): the analysis programs of the
  lab look for the channel by that name.
- **Channels**: `show` and `save` of each channel (Shreyas, 2026-12-24). In the window, ticking Save also ticks Show (Shreyas, 2026-12-27). All are sampled; the writer picks the columns to save, as they were
  when the recording began, and the `.ach` file numbers only those. The trigger channel is always saved. `use_channels` changes them without a
  restart: listening stops and starts again, and if the board refuses, the old channels are used again. Names come from `keller-lab-setups/devices/signal-*.yaml`; others
  are kept in `own_signals`. Playback in the VR controller needs its channels in the file.
- **Cutting** (`splitter.py`) counts samples only, no clock of the computer. First sample: `rise - pre`, last one: `fall + post - 1`. If the signal
  rises again within `post`, both recordings get all their samples and overlap.
- **Names** (`follower.py`): written as `aux_<date>_<time>.lvd` and renamed at the end; never over an existing file. The n-th rise of a
  recording gets its n-th number. A rise less than 1 s after the last fall belongs to the same recording (widefield makes a gap of 10 ms). The file
  of the main program still names the last recording if it could not be written, so a recording that was seen before, also when
  listening started, gives no number. Looking ends when the signal falls, as the file may be about the next recording after that.
  A plain number (`ExpID.txt` of the LabVIEW programs) is read as well.
- **`.lvd`**: big-endian doubles; samples per second, number of channels, start as the number YYYYMMDDhhmmss, input range in V; then the samples in
  V, channels side by side. **`.ach`**: the `auxrec.` lines as in a file of AuxRec from 2023; its `mfb.` and `VR_controller.` lines
  come from the VR controller (next section). `pyris.` lines are new: samples before the trigger, problems.
- **Two-photon**: the shutter also opens in Live, and then a recording without a stack ID is made. A time series in several files closes
  the shutter between them, so each has its auxiliary file (*A scan for each file*). Any other recording in several files
  keeps the shutter open, so it has one auxiliary file, under the number of its first file.
- Not run on a real board: `keller-lab-setups/rigs/rig4-2p-aux/TODO.md`.

### The systems of the auxiliary computer (gui/system.py)

Decided with Georg, 2026-12-30: one entry of the list for each system, with a viewer (what is needed while the animal waits) and settings, and nothing below them. The order is that of `MODULES` (`gui/page_list.py`).

- **Only the window of the auxiliary recorder** (`HERE == "aux"`) is built like this. Where the recorder is a page of an imaging program, its pages are the ones described elsewhere here.
- **Sensory stimuli** (`gui/vr/system.py`): `VRSystem` opens the windows of the two programs without showing them and puts their panels into its viewer and its sections (`Slot`). `_Engines` is the `VRPage` that opens and closes them; only
  screens with one window can be chosen.
- **Stimulation** (`gui/stim_system.py`): the viewer; its settings are the `StimPage`, whose buttons to add, use and arm are hidden (`chosen_elsewhere`). *Pulses on* uses and arms a module, *off* disarms it and leaves it out.
  A session begins with nothing armed, as before.
- **One train by hand** (`StimControl.by_hand`, `AuxStim`): `Module.one_train(settings)` is the same train without the pause before it, and once; a shock refuses. The board is loaded as for a test of a line, and times the train. When the start signal
  rises, the train is ended before the pulses of the recording are loaded. It is in no `_stim.csv`, only as a trace of the recorder.
- **Which devices a setup has** (`gui/setup_devices.py`, page *Devices*): stimulation in `stim.added` and `stim.devices` (channel with the copy, light, power by hand), which are in the user's profile; cameras in `behaviour`, saved for this computer.
- **Behaviour cameras** (`gui/behaviour/window.py`, `split`): the viewer has image, traces and what is tracked; the wiring of a camera is on the page *Devices*.
- **Data viewer** (`all_pages.DataViewer`): the viewer and the backup. There is no page *Recordings*; the list of the last recordings is on the page of the recorder.

### Training with licks (engine/licks/, gui/auxrec/training_page.py, drivers/valves/)

One general module in place of the many LabVIEW programs for licks, water and air puffs. [Training](training.md) says which settings stand for which program.

- **Rules** (`task.py`): samples go in, events come out. The only clock are the samples of the recorder, so the result does not depend on the size of the blocks, and a test plays an hour
  in a second. A signal has to stay in its voltages for 5 ms, so a level that is only passed on the way to a higher one starts no trial. What is there already at the start starts nothing.
  Two licks are at least 50 ms apart.
- **Way of an event** (`control.py`): reader thread of the recorder → rules → queue → valve thread, and → queue → file thread. The reader never waits for a valve or a disk, and an error in
  the rules or at the valves ends the training, not the recording. Lines that a disk does not take are kept and written later.
- **Delay**: a lick is seen at the end of its block (`analog_in.block_ms`, 50 ms), so water comes up to about 0.1 s after it. A lower value is possible.
- **Valves** (`valves.py`, `drivers/valves/ni.py`): the board times each opening, with a counter or with port0 and its sample clock, so a program that stands still leaves no valve open.
  If the program is ended by force, `last_resort.py` sets the lines low. *Stop*, an error, the end of listening and closing the program close all of them at once. An opening longer than
  `valves.*.longest_ms` is refused, not made shorter. By hand a valve is open for 30 s at most.
- **Lines** (`valves`) belong to the setup, the rules (`lick_training`) to the user. No line is preset in the program or in a setup, and nothing is opened before one is entered. A line belongs to
  one part of the program: one that the Stimulation page or another output has is refused. port0 has one clock for all its lines, so its openings come one after the other, and a
  stimulation that is armed on port0 of the same board excludes the training there.
- **Files**: `training_<date>_<time>.csv` for the whole training, `<recording>_training.csv` for the part in a recording, with times from its start trigger, and the rule in the `.ach` file
  (`pyris.training`). The first lines of the whole file have all settings.
- **Left out**: the tones and beeps of the LabVIEW programs, which their computers played, and the switch that counts rewards while the valve stays closed.
- **Not run on a board**: what to check is in `keller-lab-setups/rigs/rig4-2p-aux/TODO.md`.

### Pages by device (engine/streams.py, engine/auxrec/host.py, gui/base_window.py)

- **Which page is open** is asked per stream of data (`STREAMS`: imaging, ephys, auxrec, behaviour, vr). A stream is on this computer if the private settings name it
  for the setup (`rig.computers`), otherwise if the program for this side (`HERE`) is the one entered in `ephys:`, `auxrec:`, `behaviour:` or `vr:` of the setup.
  Simulated devices ignore the names.
- **A device that did not answer** (`not_found` of the engine) locks its page too, until it answers or the user opens the page without it. A failure
  after that locks nothing: a running recording keeps its page.
- **A recorder in the imaging program** has its own engine, settings file and threads; it takes the stack ID straight from the imaging engine.
  The page is built when it is first opened.

### The view VR controller of the page Sensory stimuli (engine/vr/host.py, gui/vr/page.py)

- **It holds the windows of the separate programs** (`VRWindow`, `VRControlWindow`, `UnitsWindow` of either), without their top bars. They are `guests` of the window
  around them: started, asked and closed with it. Their engines draw and give signals in processes of their own.
- **The list** has every setup with `engine: vr`; the controller is the one of this setup, or the one that a rig file names beside that screen.
- **Made at the first look, never during a recording:** making the four setups takes about 2 s in the thread that calls `engine.poll()`.
- **A device that does not answer does not lock it** (`Stream.missing_locks`): its devices are opened with the page, and the projector is chosen there.
- **Several setups in one window** (rig1-wf-1c-4x) have one page, which goes to the setup that is looked at (`VRPlace.share`), because the four displays are drawn once.

## Behaviour camera (engine/behaviour/, gui/behaviour/, drivers/behaviour_camera/)

Takes the place of eye_monitor (LabVIEW) and follows body parts live. The lab's constraints, 2026-12-24: images in their present
size; any body part; networks are trained on another computer and run on the processor; no trigger is connected to the camera. The tracker for a bright
pupil and the whisker pad (`pupil.py`), the driver for NI-IMAQdx and the way recordings are cut come from pull request 42. How to use it: `behaviour-camera.md`.

- **Three processes** (`engine.py`): the camera process saves each image, then puts it into shared memory (`frames.py`). The tracking process, at low
  priority, takes the newest one and leaves out what it has no time for (if not every image is saved: see there). The program has the window, the stack ID and the points. The camera process
  waits for neither of the others, only for the disk, and its queue holds 1 GB. If the program crashes, the camera process goes on until the signal falls and
  ends then (`Recorder.goes_on`). A recording by hand ends at once, because nobody could end it any more.
- **The recording goes first** (`room.py`): the camera process says how long images waited until they were saved. If they are late for half a second, window and
  tracking go one step down (smaller and rarer picture and one image at a time in the network, 5 images per second, pause), and up again after a quiet time.
- **Several images at the same time** (`tracking.py`): a method has two halves (`trackers.py`), `look()` for what does not depend on other images, in threads
  of their own, and `place()` for one image after the other. A network (`model.py`) works on as many images as it may use cores: the first half of them
  share threads that help, so that one image alone is found soon; the others get one thread each. The network alone with 14 cores: 280 to 290 images per second in
  place of 180 to 210 with helping threads for all (`cspnext_s`), and 70 to 75 in place of 51 to 55 (`resnet_50` in 8 bit). In the whole program on a PC in use, with 76
  images per second: 64 and 69 in place of 47 for `resnet_50`, but each point after 170 ms in place of 126 ms; no difference for `cspnext_s`, nor at 30 per second.
- **Which images belong to a recording**: those that arrived after the signal rose and before it fell. The writer waits until the signal was read
  after the image arrived. Start signal, names and stack ID as in the auxiliary recorder (`engine/auxrec/follower.py`). The Main computer divides
  a long recording: its signal drops before each new file. One by hand is divided here, at the first image after `file_minutes()`.
- **Networks** (`model.py`): one `.onnx` file, run by ONNX Runtime (MIT). It takes one grey image of any size and gives x, y and likelihood of
  each body part, so what DeepLabCut does before and after the network is inside the file, and pyRIS needs neither DeepLabCut nor PyTorch.
  `tools/deeplabcut/export_model.py` makes it and compares it with DeepLabCut (3, PyTorch, or 2, TensorFlow). Its weights are saved with 16 bits, which halves the
  file and moves the points by some thousandths of a pixel. Those that come with pyRIS are in `models/behaviour/`, with their names in `settings.NETWORKS`. DeepLabCut-live was not taken: AGPL, and it needs a numpy before 2.
- **A pupil** (`trackers.py`) is the point `pupil` and the values of its ellipse, with the same names from both methods, so that they can be exchanged. From a
  network it is the ellipse through its points on the edge: those chosen in the window, else those that the file names, else those with *pupil* in their name. A dark
  pupil is given to `pupil.py`, which looks for a bright one, as a turned image.
- **Labels without handwork** (`tools/deeplabcut/label_pupil.py`): the same trackers mark the pupil in images for the training, only where they are sure.
- **Clicked body parts** (`clicked.py`) need no network: the place that looks most like one of the clicked places (normalized correlation of 25 x 25 pixels of an
  image of about 350), near the last place, and in turns in the whole image. They are followed beside the chosen method; what its network knows, the network follows.
  The images lie in `data/behaviour_labels/<setup>_<ending>/`, in the form of DeepLabCut (`labels.py`), so the same clicks serve for a training.
- **A training on another computer** (`training.py`, `tools/deeplabcut/training_computer.py`): the two computers share only a folder, no connection and no
  account. Each file has one writer and is written as a whole. What touches the folder runs in a thread of its own, so a server that hangs holds up nothing. The new network
  is copied to this computer before it is used, so a recording never depends on the server.
- **The stimulation** (`stimulation.py`, driver kind `pulse_in`) comes as a copy of its lines at digital inputs, because this computer does not give it. The camera
  process reads the changes in a thread that nobody waits for: if it fails, the recording goes on and says so. The times are those of this computer, to about 2 ms, like those
  of the images. The strip in the plots is the one of the imaging pages (`gui/stim_trace.py`), and the file has the columns of their `_stim.csv`.
- **Small images** (`small.py`): the region, then the mean of binning x binning pixels. Points are given in pixels of the camera image.
- **Motion JPEG** (`video.py`): each image is compressed for itself, so there is no delay, any image can be read alone, and a file that
  was cut off can be read up to there. H.264 makes smaller files, but needs three to six times longer for an image, and loses the end of a file that was cut off.
  Lossless formats save only half. The `.csv` with the times is needed because the images follow the clock of the camera.
- **GenICam cameras** (`drivers/genicam.py`, used by `drivers/behaviour_camera/genicam.py`): through the maker's GenTL producer with Harvesters (Apache 2.0) and the package genicam (EMVA,
  free licence; installed, not copied), so one driver does for all makers and none of their own Python packages is needed. The packages hold all threads of Python while they wait, so the driver
  asks without waiting, every half millisecond. An image that arrived damaged is thrown away there, which shows as a gap in the numbers.
- **Time stamps of the camera** (`stamps.py`): mapped to the clock of the computer after each recording, by the images that came soonest in each second.
- **Uncompressed** (`eyefile.py`): the `.eye` format of eye_monitor, for programs that read only that. `video.py --to-eye` makes it of a video.
- **A changed setting** of the files counts from the next recording on. Of the tracking only on/off and rate can be changed during one: the likelihood decides
  which points make the pupil, so it has one value for a whole file.
- **In the data viewer** (`film.py`) are the points that the window showed: those below the setting *Likelihood* of that recording are left out. The marks are the same
  (`gui/behaviour/marks.py: Marks`). Any word can be in the names of its files, so a camera is known by its `.json`, `.avi` or `_points.csv`.
- **As a page** (`gui/behaviour/page.py`) of the auxiliary recorder or of an imaging program it is the window and the engine of the program of its own, with a `host`
  (`engine/ephys/host.py`) that gives the stack ID, and with simulated devices the start signal. With a real camera the start signal comes over its own wire here too,
  or from the trigger channel of the auxiliary recorder on this computer.
- **Several cameras on one computer** (`engine/behaviour/several.py`, `gui/behaviour/together.py`): each has an engine of its own with its own processes, so none can hold up another
  one. The engines know each other only for the word in the names of the files, the number of cores, and to make room together (`Room.look(around=...)`) when images of any of them wait.
  The page shows the window of each camera in a tab, and one with the images of all, drawn by the windows themselves at the rate that their recording leaves.
- **The start signal from the recorder** (`engine/auxrec/start_signal.py`, driver `trigger_in/recorder.py`): the read loop of the recorder writes the time of each edge and up to when all
  are known into a named piece of memory (no file, no lock, nobody waits). The time of a sample is that of the earliest block of the last 10 s, so a late block does not move an edge. The writer of
  the camera process holds each image until the signal is known at its time, at most one block (`analog_in.block_ms`), or 1 s if the recorder falls silent; that is not
  counted as waiting for the disk. A recorder that does not listen ends no recording. Simulated recorders tell nothing, so that they cannot start real recordings
- **True times of the images** (`exposures.py`, `engine/auxrec/edges.py`): the recorder writes the edges of its digital channels, in samples, into a named piece of memory for each. After a
  recording the program matches them to the images: counted from the first pulse after the start of the camera, with the numbers of the driver. An image can be late, never early, so the shortest way
  from the end of a pulse to the arrival is the same all the time; if it grows for good by one period, an image was lost unnoticed. The times are samples since the edge of the start signal on
  the same board, so no clock of a computer is in them. The simulated camera gives its pulses itself.
- **Values and video in parallel** (`save.images: all`, the default): the values of the images that were followed are beside the video, so that both can be compared before the video is left out.
- **Not every image is saved** (`save.images: some` or `none`): the values are the raw data then. The camera process puts every image into a line in shared memory
  (`frames.Line`: first in, first out), and the tracking takes them from there, the oldest first. The program says that an image is done when its values are in the file. Before the camera
  process puts the next one in, it looks at the oldest ones (`Recorder._settle`): one that is done goes; one that has waited for `WAIT_S`, or whose place is needed, is written into
  `_few.<ending>` itself. This one rule holds for whatever goes wrong with the tracking, the program or the file with the values, and it keeps times and images in their order. The
  tracking begins with none that has less than a quarter of the time left, or many images would be followed and saved as well. It does not give way to the disk
  (`room.VALUES_STEPS`), because the images would have to be written in place of the values. While nothing is followed, the camera process is told to save all images
  (`BehaviourEngine._save_what`). The name `_few` is there because calliopy's `find_saccades` takes any `.eye` file for a whole recording.
- **Brightness of the eye and movement of the face** (`face.py`) are what `find_saccades` takes from all images beside the pupil. They are measured in the second half of the work on an
  image, because the movement needs the image before, and give the same numbers.
- Not run with a real camera: `keller-lab-setups/rigs/behaviour-camera/TODO.md`.

## Quests (engine/quests/, gui/quests/, tools/quests/)

Labelling games, and the networks that learn from them. The lab's wishes, 2026-12-25: three games (spines, cells, body parts of the mouse), images of all setups in even
shares, the labels of each game in a folder of its own on the NAS, the answers used for a training at once, and **no effect at all on recordings and control signals**. How
to use it: `quests.md`.

- **While this computer records, nothing of it runs.** Whether it does is one question for all of pyRIS, `helpers.recording()`: here, or in another pyRIS on this computer.
  The process that makes questions is ended, not paused: a paused one keeps its memory and its open files, and what it had written is whole anyway. The threads rest, the game
  pauses, and the page is not even loaded, because loading it holds the window for 0.4 s (for the same reason the data viewer does not load its windows for cells and for 3D).
  Answers wait in memory until the recording is over.
- **The start** (`gui/quests/start.py`) has a button for each quest, and no image is looked up or made before one is chosen: a thread only reads which quests the lab has described itself. Another page of pyRIS leads back to it; the round and
  its image are kept.
- **On the page of a quest nothing stands twice** (a wish of the lab, 2026-12-26). What is needed for each answer is on the page, what one sets once is in *Options*, one click away.
- **Behind another page it rests, too** (`Desk.pause`): the process is ended, and the shared folder is not looked through any more. So nothing calculates beside a live view.
- **Record says it first** (`BaseWindow._recording_begins`), before the recording is prepared: the window wakes the thread that ends the process (`helpers.when_one_begins`).
  Another pyRIS on this computer sees it within a tenth of a second. A recording at several locations counts as one, also while the stage moves.
- **Measured, not only said:** `tools/quests/beside_recordings.py` records with simulated devices with and without somebody who plays, here or in a second pyRIS, and
  compares missing frames, frames that waited, and how late the control signals came. On 2026-12-25, on Linux with 4 cores: 104 recordings of 8 s, widefield,
  two-photon and fiber, 42,000 frames, none missing. The signals came 0.1 to 0.8 ms after their time (median), 99.9 % of them within 3 to 16 ms, with somebody who plays as without.
  The process was gone 0.01 to 0.02 s after Record in the same window, and at most 0.09 s after it if somebody played in another pyRIS. One two-photon recording beside a second
  pyRIS stood still for 0.24 s, long after the game had paused; 19 more did not show that again, and the cause is not known. On Windows with 16 cores, 36 more recordings: 13,000 frames, none missing,
  signals 0.3 to 0.7 ms late (median), 99.9 % within 1 to 10 ms, with somebody who plays as without, and the process gone after 0.13 s at most. Not measured yet with real devices.
- **Files, no server program** (`files.py`): one file for a question, one for the answers of each person to it. Each file has one writer and is written as a whole, so nobody has
  to lock anything, and the names alone say which setup, which recording and who. The programs that train read the same files, so only numpy is needed for them.
- **No answer is lost** if the shared folder is away: it is tried again, and what is left at the end of the program is written on this computer (`sources.KEPT`). The desk hands
  it in as soon as the page is open and the folder is back.
- **Whose turn it is** (`turns.py`): the setup with the fewest answered images, then its recording with the fewest. Not the oldest one first: then a setup that records much would
  fill the training.
- **A list that grows for years** (`sources.py`): of each setup the newest 200 recordings are used (`MOST`), every entry is read once, and the list is looked through once a minute at
  most, only while somebody plays and nothing is recorded.
- **One network for each game**, for all setups. The cameras see the mouse from different sides; a network that has learned all views also works for a camera that was moved.
- **The same proposals as elsewhere** (`making.py`): spines come from the code of the 3D view, cells from that of the data viewer (`celljob.plan_for`), body parts from the trackers of
  the behaviour camera. So what people correct is what they would get there. Without a network, spines are looked for by eye, and active cells are proposed.
- **Not every faint spot** (`making.CLEAREST`, `OTHERS`): of an image with cells, the 5 clearest are asked about, and 3 of the others by chance. With all of them, about two of three
  answers would be "no" (by eye, in images of the lab). The others are drawn with a dashed outline at the end: a click takes them. Nothing is learned from a mark that nobody was asked
  about. What only the search over time finds, and the network nowhere, gets no mark: by eye, none of 30 such places was a cell.
- **How clear a mark is:** how likely the network finds its pixels (the mean of the three images that it looks at), added up, of the area of a usual cell or its own, if that is larger.
  Compared on 19 public recordings with outlines of people (Neurofinder, mean over its five sets), where 65 % of all marks are cells: a cell is clearer than a mark that is none in
  81 of 100 pairs, and 73 % of what is asked is a cell. Before, marks came first that were found in the mean or by two searches: 64 of 100 pairs, and 64 %, no better than by chance. How
  bright a mark is beside what is around it says nothing (52 to 55 of 100). In ten recordings of the lab, judged by eye, 82 % of what is asked is a cell on rig2-2p (before 80 %) and
  50 % on rig4-2p (before 47 %), where most of the others are faint rings of which nobody can tell.
- **All three images of the cells in one** (`cells.picture`, "sum") stand in the middle: the one that the network of the data viewer sees too, no second function for the eye. What it does,
  and what it is worth for a network, stands with the search for cells. The line below the picture also offers the plain maximum projection (`gui/quests/board.py::Middle`), which is shown
  nowhere else. Before, it was the maximum projection alone, normalised locally with a sigma of 0.5 or 1.5 cells: a silent cell could not be seen in it. It is made of the whole field
  and kept in the question, because what is around the edge of a question is only known then. The pixels are not smoothed: the lab prefers it sharp. Training takes the three
  images as they are.
- **A spine from three sides** (`engine/twophoton/sideviews.py`): what is around an image, 8 µm to each side and 20 µm up and down, is kept in the question (`sides`: averaged, and
  deconvolved with the PSF that `psf_guess` finds in the whole field, 15 rounds), because the cuts have to follow the dendrite out of the image, and because the PSF and the background are
  only known from the whole field. That is about 0.3 MB for each question. The direction and the middle of the dendrite are looked for in the view from above, near the mark. Both cuts are maximum projections,
  never along x or y of the image: the one along follows the dendrite and is 6 µm wide, about 4 times a dendrite; the one across is 2 µm thick. All views have one scale; z is drawn at `render.Z_DRAWN`, as in the 3D window with *Control the z-spread*.
  The background of a depth is measured between its bright structures: a plain blur would also take away light of the dendrite itself. The views are cut in the thread that reads the
  questions ahead, and the networks do not see them.
- **The same in 3D** (`gui/quests/round.py`): the view of the 3D window, with the volume within 9 µm of the mark and 12 µm above and below, drawn in a thread of its own. It has the
  contrast strip of the page, so all pictures are read the same way. The four lines lie in the plane of the screen and not along x, y and z: along the line of sight one would cover the mark.
  Beside it stands the same place as solid shapes (`ModelView`, `engine/quests/model.py`): `dendrite.Finder` of the 3D window follows the dendrite of the mark and up to seven others from the
  brightest places around it, and what does not stand out from what lies beside it is dropped. That takes 0.3 to 1.2 s for each mark, in the thread, where a network for dendrites would have to
  run on the whole surroundings. The spines are the marks as they are now, also those that were put right. Turn, zoom and place of the two views are one (`round.together`).
- **In a VR headset** (`engine/quests/vr.py`, `gui/quests/vr.py`): the page and the connection of the hologram (`headset.py`), with marks in the stack (`headset.Marks`). What is done to a mark
  comes back at `/edits`, each with a number and in order: of wishes only the newest counts, but an answer must neither be lost nor done twice. The headset shows it at once, sends it again until it was
  taken (not during a recording), and shows the marks of the computer as soon as these contain it. Places are parts of the stack; `Piece` turns them into places of the image, and `Play` does
  the rest as if somebody had clicked there (`mark`, `move`, `click`, `finish`). So the trainings need to know nothing of it. A choice (`choice`, how the image is made) comes the same way, because it must be done once and in order as well, but belongs to no image. The headset looks for the brightest point within 0.3 µm of the tip, and
  2.5 µm in z, because a hand is not steadier than that and the depth is not known better.
  *Reconstruction* sends three channels: dendrites and spines (`vr.Rebuilt`, the balls of `model.Model` filled into the points of the same box by `solid.filled`, with a soft edge so that the headset draws them smooth), and the
  light, which is not drawn beside shapes (`headset.Channel.shape`) but is where the brightest point is looked for. When a mark is said to be none, moved or added, the shapes are made and sent again.
- **Longer dendrites** (`making._long_pieces`, `Question.way`): 1 to 3 images of 128 pixels high and wide, around at least 20 and up to 44 µm of a dendrite that `dendrite.Finder` follows between the marks of the
  network. Their numbers begin at `files.LONG`, and only the headset asks them. Marks beside another dendrite are not asked about, and what is more than `vr.AROUND_UM` away from the way is left out of the
  training, because it was not shown. For the training they are cut into images of the usual size (`tools/quests/train_spines.py`).
- **The shape of a spine** (`engine/quests/shapes.py`, `gui/quests/shapes.py`) is said together with the yes, in one step: Q, W, E and R lie side by side under one hand, with F (none) and D
  (cannot tell) below them. It stands in the answer beside the yes (`Answer.spine_shapes`), not as other answers than yes: the trainings, the second look and older answers stay as they are.
  The places in the list `SPINE_SHAPES` are what is saved: new ones only at its end. The sizes below the drawings are measured in open electron microscopy of the cortex
  ([script](https://github.com/KellerLabFMI/pyRIS/blob/38d9d144/tools/quests/cortex_spines.py), no longer part of pyRIS), because no table of sizes for each shape in the cortex was found that could be read. No published model was
  taken over: those for shapes in 3D (SpineTool, NeuronStudio) are made for confocal images of 0.1 µm or finer in z. The answers are to show whether the lab's own images tell the shapes apart.
  While one looks for what is missing, the drawings belong to the spine that was clicked last (`Play.name_shape`), and the choices of the views stay. The pictures of the depths are then cut out of
  what is around the image (`Sides.depths`), so that they can be deconvolved and without the background as well.
- **The picture of the keyboard** (`gui/quests/keyboard.py`) stands above the contrast, and names what each key does now. A click on a key does the same as the key, and the keys
  mean the same in all quests (Q yes, F no, D cannot tell). It and the sizes of the shapes are shown for 20 s to somebody new to a quest, counted while an image is seen; which
  quests a user knows is kept on this computer (`users.last`). The pictures keep room for it all the time, so nothing moves when it comes or goes.
- **Outlines are put right only by who wants to** ("Feeling adventurous?", `gui/quests/page.py::Tools`): yes, no and cannot tell stay the whole game for everybody else, because many
  simple answers are worth more than a few perfect ones. What a person has done to an outline is saved with it (`Answer.how`, `clicks`), and the question still has the one that was
  proposed. So a training can use either, and other ways to find an outline can be tried with the same clicks.
- **An outline after one click** (`outline.py`) is a closed line, not all pixels above a limit of brightness: a cell with a dark nucleus or a bright neighbour would come out with holes or
  with both. It is looked for along rays from the click, where three things change: what the network says about each pixel (kept in the question as `hints`, 3 bytes per pixel), the
  brightness, and how far it is from the usual size. On 19 public recordings with outlines of people (Neurofinder, 40 cells of each, mean over its five sets): overlap 0.68, or 0.63 with the
  images alone; a circle of the usual size 0.63; the pixels in a box above a limit, as in RoiQuest, 0.35 with the limit of the cell before and 0.52 with the best one for each cell. The
  cells there are 9 to 16 pixels wide. Not compared yet with outlines of people on the lab's own recordings, where they are 24 to 34 pixels wide.
- **An outline of a spine after one click** (`play.py::_bright`) spreads as well, but pixel by pixel and through the depths: a spine is 4 to 8 pixels wide, too few for rays (overlap 0.55 on the
  made-up spines below). It never goes to a pixel that is brighter than the one it comes from (2 % are allowed), so it stops in the dip before a dendrite, where all that is bright and connected runs on.
  150 made-up spines, 0.4 to 0.84 µm wide, 0 to 0.9 µm from a dendrite, blurred and noisy: overlap 0.64, before 0.49; closer than 0.35 µm to the dendrite 0.55, before 0.32. Not compared yet with
  outlines of people. Drawn and resized ones have the same line in each depth, because the focus is longer than a spine.
- **Confetti at the end of a round** (`gui/quests/confetti.py`), a wish of the lab, although its guidelines for GUIs have no animations (5.6). It tells nothing that the page does not
  say in words, lets the mouse through, and is over after 3.4 s. When something is recorded it is gone with the game. One picture of it takes 2 to 3 ms, with the page below it.
- **Brightness** (`look.py`): each picture has its own black and white, on a common scale with one strip for the contrast. What is asked about is drawn at a set brightness; a dendrite
  beside a dim spine is then not one white block. If it is itself the brightest, only its brightest pixel is white. Only what is drawn changes.
- **Trained with, or compared with, never both** (`networks.kept_apart`): one of five places in the brain (recordings, for the cameras) is chosen by the hash of its name. It is the same one in
  every training, so the comparison of the old and the new network is fair, also after ten trainings. A new network that is not better is thrown away, also one that is better by no more
  than chance gives (`networks.against`): its errors have to be fewer by the root of those of both. Of two networks that are equally good the new one then wins at most one time in six,
  instead of every second time. At least 30 have to be there to find, and it finds at least nine tenths of what the old one finds: in a try, a network that found 7 of 20 cells would have
  taken the place of one that found 17, because it was seldom wrong. The first training with a person's answers (84 images, 15 minutes on a GTX 1080) found 5 of 14 spines instead of 7.
  It was free to change whatever nobody had judged, so it could forget what it knew there. Since it has to see that as before (`train_spines.error`), the same answers give a
  network that finds 9 of 14, with 5 wrong marks instead of 4. That is not more than chance gives yet, so the one before stays.
- **A second look at the marks of spines** (`train_spines.look_again`) is learned in each training from the marks of the network itself, not from the ones that were asked about when an older
  network was in use: what people have said tells of each mark if it is a spine. Marks where nobody could tell are left out, and so is a second one on the same spine. *Quests* asks about
  all marks from 0.3 on without it. Otherwise nobody would ever be asked about what it turns down, and it could not learn that this was wrong.
- **The newest network, everywhere** (`newest.py`, `networks.fetch`): its `.json` comes last and makes it count. Each computer keeps a copy, renewed by a thread while nothing is recorded: a
  server that hangs holds up nothing. Deleting the `.json` takes a network back on all computers.
- **After how many images** (`networks.enough`): one number for all games and computers, in `settings.json` in the shared folder, 100 if there is none. So the pages on all setups say the
  same, whichever computer trains. It was 20 at first: with 84 images the network was still no better, and each training keeps a graphics card busy for a quarter of an hour.
- **The training** (`trainer.py`) runs each time in a process of its own, which is ended when its computer records. How far it is stands in `training.json`, which the page reads. DeepD3 is
  trained in PyTorch (`tools/deepd3/network.py`), because its TensorFlow version does not run with the other two in one environment. Doubtful places are left out, not learned as "none".
- Cells and body parts were trained with made-up answers only, body parts not on a graphics card yet.
- **Quests of a lab itself** (`own.py`, `own_making.py`, `choice.py`, `gui/quests/own_dialog.py`; a wish of the lab, 2026-12-28: labs define their own quests and train their own networks, from a template, and
  with their own code if they want to). The first part of the name of its folder says what it is like (`files.like`): `choice-`, `pose-` or `cells-`. So questions, answers, networks and trainings are kept
  and read like those of the other games, and whoever reads them needs no list. New is only the answer for a whole image. The description is a file of its own (`own/<game>/quest.yaml`),
  which the form writes, and people can write as well. One that cannot be used is shown with the reason, and does not hide the others.
- **Code of a lab** (`quest.py`) runs only in the two processes that are ended when something is recorded anyway: the one that makes questions, and the one that trains. Which functions it has
  is read from its text, without running it. Somebody has to allow it on each computer (`data/quest_code.json` keeps the SHA-256 of what was shown), and what runs are the bytes that were shown, not
  the file read once more: who can write into the shared folder could otherwise run code on every setup. It is not locked in: it has the rights of the user, and the question says so.
- **The first network for a choice is compared in turns** (`train_choice.py`): with 100 answered images only 20 would be kept apart, too few to say anything (`networks.FEWEST`). So
  each recording is kept apart once, in up to five trainings. As soon as there is a network, only recordings that it never saw can be used, as in the other games.

- **Training on another computer** (`parcel.py`; a wish of the lab, 2026-12-28): a zip with the answers goes there, one with the networks comes back. Inside, it is laid out as the shared folder,
  so the trainer reads it like any other. It leaves the lab: only fields in a list go into it, so that a new field does not leave by mistake. Names become numbers. Which recordings are kept apart was
  decided by a hash of their names; so the new name says how the old one was sorted and whether it is kept apart (`networks.number`), else a network would be tested with what it learned from.
  What comes back is not trusted: names of files are compared with those that we give, the weights (Python's pickle) may name nothing but tables of numbers, and each network is tried before it is used.
  Packing and opening is a process of its own, started and ended by the thread of the page *Training*, as a training is.
- **Label a folder** (`choice.label`; a wish of the lab, 2026-12-28): the same kind of process, with the newest network of a quest. The table is written beside its place and moved there when it is
  complete: half a table would look like a whole one. Only for *Choose an answer*; points and outlines have their own ways to be used.
- **Place a template** (`template.py`, `placing.py`, `tools/quests/train_place.py`; a wish of the lab, 2026-12-28, for ROIs on widefield images). Where it lies are five numbers, `[a.re, a.im, b.re, b.im, mirrored]`:
  a point z of the template, whose longer side goes from -1 to 1, is at a * z + b on the image. One answer is one placement, not hundreds of outlines, so people are quick and the network has little to
  learn: it finds 25 points of the template, and if they do not fit together, it is not sure and nothing is proposed. Measured on 62 widefield images of 13 mice, each
  mouse unknown to the network, against a grid of 8.4 mm that people had placed: with four points typically 0.36 mm off, with 25 points and pictures of where each one is 0.27 mm. Neither twice as many pixels, nor a place on
  the brain for each pixel, nor windows of made-up shapes was better. Two placements by people were 0.33 mm apart. Two of four such networks laid the grid back to front on one image, each time a network that had
  learned the same in another order did not. So a file has two networks that have to agree (at most 6 % of the longer side apart): then none of the grids that were proposed was more than 0.64 mm off, and 4 of 62 were
  *not sure*. (That was measured with one pair, whose second network had also learned from images with a painted EEG probe. The limit is older than this comparison, but the pair was chosen on these same images.) On a processor both together take 0.05 s with two threads.
  The network for the ready-made grid comes with pyRIS (`models/widefield/cortex_grid.onnx`, from recordings of the lab; a wish of the lab, 2026-12-29), so Auto ROIs works without a quest. The file has no images, no names and
  no dates of recordings. Its large layers are kept as whole numbers of 8 bit, the others as numbers of 16 bit: 26 MB in place of 91, and the grids move by 0.004 mm (at most 0.035). It has learned from all mice; the accuracy was measured with five others that each left out some of them. Its training began with the weights
  `resnet18.a1_in1k` of timm (Apache 2.0). The template is copied into the quest (`template.json`) and never replaced, as the answers would mean something else.
- **Where templates come from** (a wish of the lab, 2026-12-28: other labs make their own, without code). `recipe.py` describes one by numbers, in a `.yaml` of a few lines that people can read, change and
  pass on; the window is `gui/quests/template_maker.py`. A grid gets its form by taking ROIs out with the mouse, not by formulas for one brain, and `moved_to` keeps this form for another size of the ROIs.
  `svg.py` takes drawings from other programs: closed shapes only, nothing that is linked, no entities. What is drawn on a recording is in mm if the size of a pixel is known. The recording and the reference
  are never saved with a template, so that it can be public when they are not.
- **Auto ROIs of a widefield recording** (`auto_rois.py`, `gui/place_window.py`) use the same network in the data viewer, on the mean image of the first channel. What it finds is only a proposal, which *Use* makes ROIs of.
  *Areas:* `brainmap.named_areas` joins the outlines of the map with the names of the squares in `regions_grid.csv` by majority, on the computer of the lab. Areas without a square have no name and are left out, not
  guessed. `template.carried` keeps the place on the brain from one template to the next, by bregma if both have it.
  *Electrodes* (`electrodes.py`): the dark discs of the EEG probe are looked for when the window opens, and get the template made for them. The pattern is tried in 11 sizes and 14 directions on a darkness map of the
  image (at most 700 px), the best eight are laid on the middles of the discs. It counts from 90 % of the electrodes at a median distance of at most 0.06 mm: 25 recordings with a probe had at least 97 % at 0.028 mm, 64
  without at best 87 %, and 25 of 30 at 0.09 mm (the limits were chosen on these same recordings). Another template is placed from them only if there is neither a network nor an earlier recording:
  in 7 mice the middle of the probe lay 0.45 mm beside the sinus of the midline (at most 0.6), the network 0.1 mm (at most 0.43, pulled to the middle of the window; without a probe it is not). Left and right cannot be told: the pattern is symmetric.
  *The same animal again* (`placed_before.py`): `coregister.find` lays the earlier mean image on the new one, if there is no network or it is not sure: the network comes first, because it does not repeat an
  error that somebody made before. The vessels have to agree better than for two channels of one recording, because it may be another animal (`ALIKE`, `AHEAD`). A place that was only carried over is not kept as a new one, or errors would
  add up from day to day.
  The quests of the lab are looked for in a thread of their own: until the shared folder answers, the templates of pyRIS are there.
- **`roi_templates/`** has those that come with pyRIS. They were made from positions of the lab's calliope, without the names of the areas: outlines and names of the Allen atlas may not be in a GPL repository.
- **The real size** (`Template.mm`, `Quest.px_um`) only says how large a template is at first. It can always be changed by hand, as objectives and binning differ.
- **One image of each widefield recording** (`sources.Entries`): the list of recordings in the shared folder gets a small mean image beside each. Making it reads the recording, so it waits while something
  is recorded, sleeps after each frame, and gives up in the middle when a recording begins. One is enough: within a recording hardly anything changes, and many similar images would only seem to be many.
- **Quests from the private settings** (`own.bring`): copied once into the shared folder, which is where all computers read quests and where they are changed. A template is only taken from inside the private folder.
- **Vessels** (`look.vessels`; a wish of the lab: they are hazy in some channels and close up): the image without its slow background, each place compared with its surroundings, as in the registration
  (`register.prepare`). It is only drawn; the network and the answers have the image as it is.

## Fibre photometry with a point detector (engine/photometry/, gui/photometry/, drivers/modulation/)

Lights in turn through one fibre, one detector: the 405 and 561 nm lasers of rig1-wf-optostim. Fibre photometry with a camera (rig8-fiber) is another engine.

- **It is the auxiliary recorder plus lights.** `PhotometryEngine` extends `AuxRecEngine`, so buffer, start trigger, stack ID and files are the same code. New are
  `lights.py` (board and lasers), `pattern.py` (one round), `demultiplex.py` (one trace for each light) and the driver kind `modulation`.
- **Timing**: the board repeats one round from its own memory: each light on, then a dark gap. The defaults, 10 and 5 ms, are a start value: the
  lab's timing was not found.
- **Separating** goes by the recorded copies of the light signals, as in the lab until now (`Laser405`, `Laser561`), not by the pattern. So the boards
  of the outputs and the inputs need no common clock, and a recording of LabVIEW can be separated as well (`from_file`). The value of a pulse is the
  mean of the detector without the first `settle_ms` and the last sample, minus the mean of the dark gap before it. Samples with two lights on are not used.
- **Shutter**: a light that a shutter switches has `shutter_open_ms` and `shutter_close_ms`. They are left out at the start of its pulses and of every gap, and the
  shortest times allowed grow with them. A device that is switched by a shutter (`cobolt-561`) is refused without them.
- **Files**: `.lvd` and `.ach` as before, with `pyris.photometry.` lines (timing, lights, power); new is `<name>_photometry.csv`, one line for each pulse.
- **ΔF/F in the window**: the trace divided by the straight-line fit of the control light to it over the time shown, baseline 1. Only for looking, not saved.
  The data viewer (`trace.Lights`) does the same over the whole recording.
- **Lights** go on only by the button and stay on between recordings, so that the seconds before a trigger have light too. They go off with Lights off, Stop
  listening, any error of the board, closing, and if the copy of a light shows no pulse for 2 s. If switching off is not confirmed, it says so.
- **Power** of a laser with a `device` is set over its own port, refused above the lower limit of setup and device. Its emission is off while the lights are off.
- Not run on a real board: `keller-lab-setups/rigs/rig1-wf-optostim/photometry/TODO.md`.

## VR controller (engine/vrcontrol/, gui/vrcontrol/, drivers/ball/, drivers/analog_out/)

Port of VR_controller (LabVIEW, `VR_controller.vi`, ball version, revision 687), 2026-12-23. The version for the running wheel is not
ported; its sensor is (`drivers/ball/rotary_encoder.py`).

- **Signals** (`signals.py`), as in LabVIEW: each report of the sensor has signed counts, forward and rotation. A count above 1.4 times the one
  before and above 3 counts half. A signal is a position: it moves by counts / 256 x gain and wraps at ±10 V. Outputs: running, visual flow,
  rotation, and the number of the perturbation in volts. Number 1 holds visual flow and rotation, others only give their voltage.
- **Rotary encoder**: one count is 1 mV for 1 s, in reports of 4 ms, so everything behind the driver is the same for both sensors. Its values are not halved.
- **Encoder at a counter** (`drivers/ball/quadrature_encoder.py`): the board counts the edges of A and B, pyRIS reads the counter every 4 ms and
  reports the difference, so nothing is lost between two readings. A count is made one degree of NI's angle, because NI does not say what its "ticks" are
  with X2 and X4. Its values are not halved.
- **Calibration** (`calibration.py`): turns of the ball by hand x circumference / raw counts, because this needs no knowledge about the sensor's
  resolution, distance and angle. The outputs stay in volts as in LabVIEW; new is cm per volt in the `.ach` file (-256 x cm per count / gain). It is kept in
  the setup's folder with the sensor it was made with, and not used with another. A simulated ball has its own file. The speed in the window comes from
  the raw counts of the last half second.
- **Perturbations started by a signal** (`perturbation.started_by`, from VR_controller_PYS): timer, input or both. The input `outputs.start` is read in each round of the loop; a rising
  edge starts one, and the random interval begins anew after it. An edge that does nothing (gate closed, one runs) is a warning in the log. High from the beginning is no edge.
  `flow_left` is what number 1 leaves of visual flow and rotation (0 as before).
- **Gain of the visual flow** (`flow_gain`, `signals.FlowGain`, from randomGain): a factor for the visual flow alone, in shuffled decks at random intervals, held during a perturbation.
  `outputs.gain` gives the factor in volts (1 V without a change, 0 V without feedback).
- **Light in the playback**: a fourth row of the played data. Its channel is read only if `outputs.light_playback` is entered, because older recordings have none.
- **Perturbations**: the interval is drawn between mean - range and mean + range, from the end of one to the start of the next. If the gate
  is low when one is due, it is left out. They are timed by the computer, to some milliseconds; what counts is the recorded signal.
- **Playback**: perturbation, visual flow and running of an `.lvd` file from the sample before its shutter opens, clocked by the board and
  started by the trigger input. The running of the animal is given out meanwhile. Then feedback again. Stop, an error and closing set 0 V.
- **Settings in the `.ach` file** (`status.py`): the controller writes `vr_controller_file` every 10 s and after each change, the
  auxiliary recorder reads it when a recording starts and when it has ended. The later values have the names of LabVIEW, those that were
  different at the start are in `pyris.at_start.` lines. A file older than 30 s is not used, with a warning in the log. Simulated programs
  use a file of their own.
- **Starting** works through the checklist (`engine/startup.py`): the sensor is there, the board is there and its outputs are at 0 V.
- **Closing** works through the checklist (`engine/shutdown.py`): outputs, settings for the recorder, sensor, board. It says so if the outputs
  could not be set to 0 V.
- **One board, two programs**: each has its own tasks and closes only those. The device is never reset.
- **A process of its own** (`process.py`), at high priority on Windows: one thread there reads the sensor and sets the outputs, and shares
  Python with nothing that the window does. The window has a stand-in for the engine with the same commands and values. This holds for the program, for the page
  *VR controller* and for each of several setups on one computer (`rig1-wf-1c-4x vrcontrol`, `gui/vrcontrol/units_window.py`). Commands and changed settings go through a pipe, the
  values for the display come back 30 times a second. A process that has ended is told with an error on its page and is started again with
  Connect all; the others do not notice. If the program of the window is gone, each process sets its outputs to 0 V and ends.
  `settings.shared_by_units` refuses two setups with the same board, sensor or file.
- **Timer of Windows**: the process of the controller sets it to 1 ms (`_short_sleeps`). Without it NI-VISA wakes only every 10 ms. Measured with a G502 HERO at 1000 reports
  per second, Windows Server 2016, 5 s each, ball turning: 10 reports at a time every 10 ms without it, about 2 every 2 ms with it, longest 2.5 ms; no report was lost in either.
- **Delay**, from the moment a report of the sensor is due until the outputs are set. Measured on a cloud computer (Linux, simulated sensor at 1 kHz,
  window open, partly moved and used, 4 times 25 s each): later than 5 ms were 0.21 % of the reports with the engine in the program of the window and
  0.02 % in its own process; 99.9 % were faster than 4.2 to 9.5 ms before and 2.5 to 3.6 ms now. A bare loop has 2.5 ms on that computer. Single
  delays of up to 33 ms remain there (97 ms before). Not measured on Windows or with a real sensor.
- Not run with a real sensor or board: `keller-lab-setups/rigs/rig4-2p-aux/vrcontrol/TODO.md`.

## Ephys (engine/ephys/, gui/ephys/, drivers/patch/, drivers/electrodes/, drivers/lines/)

Issue #116. Shreyas, 2026-12-24: all of ephys in pyRIS, no Open Ephys beside it, with its detectors and spike sorting written anew; patch clamp with recording,
stimulation and the virtual reality in closed loop, on any NI board, whether or not an amplifier of Axon Instruments is there; planned for rig 4. The rest of this section are the
choices made for that.

- **Process:** reading, detecting and answering (`core.py`) are in a process of their own at high priority, so that the window cannot hold up the closed
  loop. The window gets the samples through shared memory and everything else as messages. If the process ends unexpectedly, that is told,
  with the warning that the command output may still have its last value, and Connect starts it again. If the program itself is gone,
  the process switches the outputs off and closes the files.
- **Two speeds** (`Core.step`, `Core.catch_up`; issue #191): read, detect, answer with every block; display, seal test, cutting and the disk for `REST_S` (5 ms)
  at once, because each of these takes nearly as long for 8 samples as for 150. While the closed loop is on, a block is a quarter of the acceptable delay
  (`closed_loop.latency_ms`), else `block_ms`. Before each command the rest is done first, so a command always finds everything at the same sample. A program
  that is late reads all that waits, up to 20 ms (`EphysBoard.due`), so it catches up and loses nothing.
- **What made it slow before:** 5 ms were read at once, so an event waited 2.5 ms on average. Smaller blocks alone did not help: the splitter copied all samples
  kept from before the start with every block, and SciPy's `sosfilt` takes 0.1 ms for a few samples. A short block is now filtered with one matrix, which the
  filter itself makes once for each block length (`detectors._Filter`, up to `SHORT` samples): the same values but for rounding, so the same events, and the
  detectors need half the time (phase of an oscillation 30 instead of 58 µs per block, spikes 20 instead of 32 µs). The process also has no garbage collection while it
  listens (`first_of_all`), a short time before a thread gives way (`SWITCH_S`), and on Windows the highest priority for the thread that reads.
- **Less live view** (`drawing.py`, `gui/live_view.py`): once per second the core tells within which time 99 of 100 answers would begin (`reached_ms`: age of the
  oldest sample of a block once it was looked at, plus the median start of the output). Two values in a row above the acceptable delay take the view down one
  step, never up again in that state, because a try would cost late answers. If the boards alone need longer, nothing is taken away, as it would not help.
  What is not drawn is not copied either: the window tells the program of the images how many the screen needs (`LiveView.limit_images`, `limit_live`), and the
  camera processes copy no more than that, with the progress bar only the last image. Measured in five rounds with 419 MB/s: 0.82 instead of 0.92 ms.
- **Detectors without a rule** (`Core._look_in_turn`) are fed after the answers, so many of them with each block that each has had all samples after `REST_S`. All of
  them with each block, eight tetrodes that are sorted beside a rule for something else, made half of the answers come after 0.9 instead of 0.4 ms: one tetrode
  needs 28 µs for 8 samples, but only 55 µs for 150. When a file ends, all of them look first, so that what they find is written into the file it belongs to.
- **Each *Listen* begins the detectors anew** (`Core._build(anew=True)`), because it counts the samples from 0 again. Kept from before, they found nothing for as long
  as the last listening had lasted. Only the units of the spikes stay (`sorter`).
- **Numbers of the units** (`ephys/units.py`): counted twice from the same spikes, in the main program for the table (`EphysEngine.numbers_of_units`) and by the thread that writes
  for `_units.csv`, so the process of the board has no more to do than before. They begin at `Sorter.since`, the sample from which on spikes get a unit, and again when units are
  learned. The sorter keeps the waveforms of its newest 2000 spikes; one is sent only when it is asked for (`look_at_spike`). The signal around it comes from the memory for the display.
- **Lowest acceptable delay 0.5 ms** (`LOWEST_MS`): its blocks are 0.125 ms long, and with them the process of the board, its simulation included, needs nearly
  a whole processor of the computer that was measured. To be looked at again with the measurement on a real board.
- **What is left of the delay,** measured with a board that costs nothing and 1 ms asked for: 0.27 ms in which a block fills up, 0.10 ms until the operating system
  lets the program go on, 0.05 ms for the detectors. Faster code can change only the last of them.
- **Boards that send in blocks** get the size when listening starts (`at_once`, `EphysBoard.sends`). Their `now()` is the clock of the computer, compared with the
  samples that came quickest within the last one to two seconds (`CountedBoard._compare`), so the wait for a block is in the delays that are told.
- **Outputs are ready beforehand:** counters are stopped and the waveform of the first rule for the command is prepared again as soon as nothing runs
  (`Core._prepare`), so an answer has only to start them. A waveform that is given again keeps its task (`NiPatch.prepare`): to make one anew takes time in
  which nothing is read or answered.
- **How the program waits for the samples** (issue #244): with blocks shorter than 1 ms the driver of an NI board looks for them again and again
  (`NiPatch._wait`, `WaitMode.YIELD`), as its other ways can take longer than such a block lasts. Longer blocks keep the usual way of the board, which needs less
  of the processor. A board may refuse the change while it samples; then nothing else changes. An XDAQ hands its samples over by itself. The simulated boards
  look at the clock for the last 0.7 ms on Windows (`drivers/simulated_clock.py`), where a sleep can last longer than a block.
- **The disk** has a thread and 1 GB of room. A write that fails is tried again every 0.5 s, from the first byte that is not in the file. If the room is
  used up, listening ends with a message; nothing is left out silently.
- **Raw data first** (issue #158): events, pulses and details are files of their own (`core._Lines`), and an error in a detector, the seal test or the sync
  pulse switches off that part only. Files that a dead process has left are completed (`oefile.repair`).
- **Commands** have a time until which the window waits. What starts something (`core.LATE`) is not done later, or ended again if it was on the way, so that
  no current and no recording begins that nobody expects. `_watch` says in the log where a call to a board stands still for 5 s.
- **One clock:** inputs and command run on the sample clock of the inputs. The start of a waveform is given by software, so the program knows it to
  some milliseconds only. Its true sample is found afterwards in the recorded command (`protocol.locate`) and written to `_patch_ephys.json`. That needs the
  command as an input channel: `_ao0_vs_aognd`, a channel inside the board, or a cable.
- **Pulses** come from counters, prepared beforehand. So each output belongs to one rule that is on.
- **What is recorded** (issue #250): `file_ending` is EEG, LFP or tetrode (`settings.RECORDED`), of a cell always patch. It decides the names of the files and which of the
  `save_folders` counts (`host.source_of`), nothing else; `host.called` has the word for it in the window. It can be changed while the board listens, but not in a recording. The process tells
  the ending of each file that it opens, so the name is right even if a trigger comes at that very moment. A tetrode is a detector for spikes with four channels.
- **Movable tetrodes** (issue #534; `drive.py`): the log belongs to the mouse, so it is in the mouse folder, one file for each day and setup. Entries are only ever added; one
  that was wrong is taken back by a later one, and the depth is always summed anew from all of them. So no computer overwrites what another one has entered, and a day that
  cannot be read is an error, not a wrong depth. Each entry has its way in µm, so the pitch of a screw is not applied to turns of before it. Files are written in threads. It is off unless
  `tetrode_drive.on` is set; the process that reads the board knows nothing of it.
- **Several boards** each have an engine and a process of their own. `EphysPage.places` has all that belong to the setup, also those on the other computer.
- **Cutting and stack IDs** are those of the auxiliary recorder (`splitter.py`, `follower.py`). Started here, the Record button takes the place of the trigger channel.
- **Main and listener** (`started_by`; issues #178 and #252; leader and follower in the code): in an ephys setup `trigger` or `here`; in an imaging
  program empty, or the name of the ephys setup, read only by
  `gui/ephys/starter.py`. A board in the imaging program is always `trigger`. If it is main, the engine of the imaging calls `before_start` when all checks are
  done and the stack ID is told, and `EphysEngine.start_first` begins the recording by software (`Core.record(early=True)`). Once the trigger rises,
  `Core._take_over` moves `rise` there, so stimulation, pulse lists and `.oebin` are as if it had begun with the trigger. If the trigger does not come within
  `FIRST_S` after the imaging has stopped, the recording ends and says so. `EphysEngine.record()` with `trigger` is a recording of this board alone: it ends one
  sample before a rising trigger. With the board on the other computer, `engine/ephys/waiting.py` reads the shared file every 0.1 s, and the
  imaging gets the number with `start_recording(stack=…)`.
- **Files of a long recording** (issue #222): `series.Series` takes the next stack ID early, tells it to the listeners, and only then `Core.divide` has the file
  change. With `started_by: here` the start trigger goes low for `LOW_S` (10 ms), as that of the imaging between two files; a recording of this board alone changes at
  one exact sample. The splitter keeps the samples of the gap, so nothing is missing whatever times before and after are set, and a part that `follows` keeps the
  runner of the stimulation, the protocol that waits and the counts of the rules. A protocol that is to start with the recording counts from the first file.
- **The images of a recording that starts here** (`images.Images`; issue #231): "pyRIS start trigger in" is watched in this case, too. The rise closest to the
  start of a file is that of its images, whichever came first; less than 0.1 s of it is a wire that hangs free. `.oebin` gets it as soon as it is known, its end
  when the file ends. The next file begins `after_s` after that rise, not after the own one: between two files the trigger here is low for `LOW_S`
  and longer, the imaging does this within its last image, so the files of the two would drift apart by about 15 ms each. Lists of pulses count from the own
  start (`trace.Source.from_start`), `_events.csv` from the first sample of the file.
- **Joined late** (`auxrec/follower.py`): how many rises there were is not known then. Between two rises the main program writes one number, long before the second one (if
  its file has `file_min`), so a number that is new just after a rise belongs to it.
- **Outputs:** 0 V before anything else when the board opens, at Stop and at the end. Holding values and the closed loop are
  never restored at the start of the program. Everything is checked against the limits before the board sees it, and refused, not cut off.
- **The command to a cell when something fails** (issue #237): it is at the holding value whenever nothing else is given. After an error of the board
  it goes there, not to 0 V (`PatchBoard.rest`), and `Engine._listen_again` opens the board again at once, then after 1, 5 and 20 s; seal test, protocol and closed loop
  stay off. A waveform that cannot be started leaves the holding value, not the place where the last one stood (`Core._play`). `Core._look_at_command` asks the board
  whether it still gives the waveform (`failed`): the memory of its output can run empty. Nothing of this ends a recording: a command that fails is
  told and noted in the details.
- **Drawing the signals** (`gui/downsample.py`, `theme.signal_pen`; issue #199): *Downsample to* gives the share of the samples, 1 % at first, but never fewer than
  one point for two pixels nor more than two for one; each point pair is the lowest and the highest value of its stretch. The lines are one pixel wide, because
  Qt has a quicker way for these: 40 traces take 20 ms for a picture instead of 400 ms, during which the window stood still.
- **Numbers in the file:** 32000 for the input range, so that the little more that a board measures still fits. A gain cannot be changed during a
  recording: a file has one `bit_volts` for each channel.
- **An amplifier that tells its settings** (`amplifier.py`, `drivers/amplifier/`): asked every 50 ms in a thread of the engine. What it tells takes the place of
  `per_volt`, `gain` and `input` of the two channels of the cell, and of `mode`, `pa_per_v` and `mv_per_v` of the command; the window cannot set them then. The outputs of
  a MultiClamp change places with the mode, so the core sorts the inputs by signal (`Core._scale`). A file has one `bit_volts`: during a
  recording the samples are multiplied and rounded instead, which only happens if a gain is changed, not with the mode alone. Samples that do not fit are
  cut off and reported as a problem of the recording.
- **MultiClamp 700B:** messages of Windows to and from MultiClamp Commander ("Telegraph Interface" in the maker's documents), read only. The other way, the maker's
  library AxMultiClampMsg.dll, could also set the amplifier; not used. The hidden window is a real one, because windows only for messages do not get
  what is sent to all, such as the message that the Commander was started again.
- **Detectors** (`detectors.py`) give the same events whatever the size of the blocks (tested). Filters look only at the past. *Phase*: the signal is
  multiplied by the middle frequency of the band and smoothed twice; the delay of the smoothing follows from the measured frequency and is taken
  out. Off by less than 8 degrees for 6.5 to 10 Hz in a band from 5 to 11 Hz (tested without noise). *Spikes*: noise from the median, on
  pieces of fixed length; dead time 1.5 ms, because the filter makes a small echo of a large spike until then. `begun` has the samples at which a spike
  crosses the threshold, for rules that do not ask for a unit.
- **Spike sorting** (`sorting.py`): principal components of the first 500 waveforms, a mixture of normal distributions whose number is chosen by the Bayesian
  information criterion, groups without a gap between them joined. Waveforms are moved by parts of a sample first; without that, one cell made
  several units. Learning runs beside the reading, in a thread. Tested with two made-up cells on two electrodes: more than 98 % right.
- **Around an event** (`around.py`): the sums are kept, not the stretches, in the thread of the engine that hears the process, at most 20 ms at once ten times a
  second; what does not fit waits. A stretch is added 0.1 s after its end, because spikes are told only when their waveform is complete. If the memory no
  longer has the signal of an event, the view says how many were left out.
- **Not known:** an empty sensitivity (`per_volt`, `pa_per_v`, `mv_per_v`) is refused with a real board. With the simulated one a usual value is taken.
- Not run with a real board: `keller-lab-setups/rigs/rig4-ephys/TODO.md`.

### Electrodes

Shreyas, 2026-12-24: the EEG recorded so far with Open Ephys and HACER-MAN has to stay the same as raw data; their old parts need not be built again.

- **One engine for both kinds.** `settings.kind(cfg)` says whether it is a cell (`patch`) or electrodes. Reading, detectors, closed loop, cutting and files
  are shared; what differs is the board, the left column and the views.
- **Same numbers as Open Ephys:** its program makes int16 from what the headstage sends, minus 32768 for electrodes and minus 35452 for the analog inputs,
  cut off at 32767. The driver gives those numbers directly, so nothing is computed twice.
- **Driver of the Open Ephys board** (`drivers/electrodes/openephys.py`, `drivers/oni.py`, `drivers/rhd2000.py`): from the plugin "OE FPGA Acquisition
  Board" 0.2.7, through the maker's `liboni`. Checked by running the plugin's own C++ and this driver against one imitated board: identical
  samples in seven cases; the registers differ only where no recording is affected (light on the board, lines out, inputs that are not used).
- **Driver of the XDAQ** (`drivers/electrodes/xdaq.py`): through the maker's package `pyxdaq` 0.8 (MIT). Tried with the real package against an imitated device.
- **Drivers for Neuropixels** (issue #486; `drivers/neuropixels.py` with what they share, `drivers/neuropix.py` for imec's library, `drivers/electrodes/neuropixels_pxi.py`,
  `_onebox.py`, `_xdaq.py`): the order of the steps and the maps of the electrodes follow the plugin of Open Ephys. imec's library is not in the repository, it is loaded from
  where Open Ephys has put it; the XDAQ goes through `pylibxdaq` (MIT), which `pyxdaq` brings. One probe is one board, because every headstage has its own
  clock; samples are numbered by the time that comes with each. Tried only against imitated libraries. No setup uses them, so nothing of them is loaded.
- **Driver for SpikeGadgets** (issue #535; `drivers/electrodes/spikegadgets.py`): reads the Main Control Unit over Ethernet, as Trodes does, whose published source (GPL-3.0 or later)
  describes the protocol. Not through Trodes and its network interface, because that would put a second program between the board and the file, with a delay for the closed loop and
  possible losses that pyRIS cannot see. One UDP packet is one sample, so 30,000 of them come per second; they are taken in the thread that reads the board, out of 64 MB that the
  system keeps for it. The port is opened only at the network card that leads to the unit. Windows allows that although Trodes has the port at all cards, and tells neither, so
  pyRIS first asks Windows which program has the port (`drivers/udp_ports.py`), only while it connects. Tried only against an imitation: 1024 electrodes at 30 kHz for 20 s over the network interface of one Linux computer, none lost, with a fifth of one core.
  How long the head of a packet is depends on the headstage; the driver looks at some packets before it listens and refuses what does not fit. A damaged packet counts as lost and
  does not end the recording.
- **The rest of the SpikeGadgets hardware** (issue #574; the bytes in `drivers/spikegadgets.py`, the USB socket as a driver of its own, `spikegadgets_usb.py`, which only
  replaces the connection). Inputs 9 to 32 are channels of their own, because the column of digital lines in the file has 16 bits. Neuropixels probes are read as Trodes has set
  them: pyRIS sends them nothing, so it cannot set them wrongly. Pixie384 and Kodama have the chip of a probe 1.0 without a shank: their inputs are the channels of the chip, in the same order, and the
  number that Trodes uses goes into the description of the raw data. Impedances have no phase, because it is not known where the sine begins. Current: one pattern of the unit for each
  site, a train that ends by itself; the unit marks the samples in which current flows, which the same check follows as with the XDAQ. The unit does not confirm commands, so the
  pattern and the step are sent twice; at first all its memories are cleared, because a pattern that Trodes has left there would start together with ours; the stimulator is
  switched off when the unit is opened, at Stop and at the end. `spikegadgets.stimulate` is false until somebody has looked at the current. Tried only against an imitation.
- **Intan, Blackrock, ONIX** (issue #634; `drivers/electrodes/intan_rhx.py`, `blackrock.py`, `onix.py`). Intan goes through RHX and its TCP sockets, because that is the interface that the
  maker offers; the samples come in blocks of 128, which RHX numbers. Blackrock goes through `pycbsdk` (CereLink), which talks to the instrument without Central; its samples have a time
  and no number, so `CountedBoard.numbers` counts from time to time, as for ONIX. The digital port sends only changes: they are laid over the samples by their time, and the newest
  samples wait until the events that belong to them have come. ONIX uses liboni, as the acquisition board of Open Ephys does, with the driver for the PCI Express card. The voltage at its port
  is the one thing here that can destroy something: it needs the name of the headstage in the settings, stays between 3.3 and 10.8 V (what the search of the maker's software can come
  to), and goes to 0 whenever opening fails and at the end. Two headstages would be two clocks, so there is one. Taking its
  160,000 frames per second (electrodes, digital and all analog inputs) needs about 0.3 of one core, measured with an imitated library. All three were tried only against imitations.
- **EEG of people** (issue #664; `drivers/scalp.py`, `drivers/electrodes/brain_flow.py`, `lsl.py`, `brainvision_rda.py`; for users: `docs/human-eeg.md`). An amplifier for people gives volts and
  not the steps of a converter that are the same for all, so its samples stay 32-bit floating point numbers on the whole way, and `sample_format` in the `.oebin` says so (`oefile.format_of`; without it
  they are int16). `settings.of_person` decides by the inputs, `EEG1` and `AUX1`. BrainFlow, because one interface has the open amplifiers and many others; the Lab Streaming Layer, because
  the makers' programs speak it and stimulus programs send markers through it; Recorder directly, because its blocks are numbered and its markers have a sample. A gap is filled by the
  number of the packet, which goes from 0 to 255 for most; where the time says that more than one round is missing, the rounds are added. `EphysBoard.markers` gives events in words with
  their sample, counted from the start of listening. The files of BrainVision are written beside the `.dat` at the end (`brainvision.py`), not instead of it: they are text, and both descriptions fit the same samples.
- **Stimuli for a person** (issue #664; `engine/person/`, `drivers/person_screen/`, `drivers/person_sound/`; for users: `docs/human-eeg.md`). A part of the electrodes' program and not the virtual
  reality of the mice: that one follows a ball and has no trials. `plan.py` makes the whole order with all times from one number (seed) before the first trial, so what is shown never waits for anything, and
  the files have it. A process of its own shows it (`show.py`); it ends by itself if pyRIS has crashed. The picture is one shader in Python (`field.py`), translated for the screen and for the browser of the headset;
  `plan.look` works out the same with numpy, for the picture in the window and to test the shader against. Sizes are angles, azimuth and elevation from the eye, not flat: at 25° a check drawn flat would be 20 % too large.
  The headset draws by its own clock and tells when; the offset of the clocks is that of the quickest answer of the last ones. No sound is given without a calibration, and none above the limit: refused, not made quieter.
  The settings cannot be changed while stimuli run, because the files have one set for each recording.
- **Virtual reality for a person** (issue #664; `engine/person/world.py`, `walk.py`, `way.py`). The worlds are those of the mice: one shader (`engine/vr/scene.py`), with two more displays, `shape` 2 (flat screen, the ray of each pixel goes from
  the eye at the viewing distance through its place on the screen) and 3 (an eye of a headset, by the tangents of its field of view). `walk.Walk` draws everything by lot before the start: when a mismatch comes and which, gains, order, dots.
  `walk.Loop` makes each picture from that plan and from where the person is. In the headset the same class runs in JavaScript (`headset.html`), because a way over the network with each picture would let the world lag behind
  the head; `tests/test_person_world.py` feeds both with the same steps and compares every number. A change in one needs the same in the other. The headset sends the way of the person, a row per picture, and repeats what was
  not confirmed. Its times are put into the time of the recording at the end, by the events that both files have (`way.give_time`). In straight tunnels the gain is only for the way along them: a head that moves aside
  sees what a head sees. A run in the 2D tunnel begins in the direction in which the person looks, other than for a mouse, which cannot turn round on the ball.
- **EEG or a cell leads a setup without imaging** (`shared.led_by_a_board`): the recorder and the camera beside it read the stack ID in the shared folder of this setup, as they do from an imaging. With simulated devices
  they follow it through `ephys/host.Led` in place of the wire.
- **Lost samples** (`drivers/counted.py`): the boards number their samples. Missing ones are filled with the last value and counted; a gap of more
  than 10 s ends listening with a message.
- **Reference** only in the window and for the detectors, never in the file: a mean that was taken off cannot be put back.
- **Sync pulse** (`sync.py`): high and low for a random time between 0.5 and 1 s, as measured in a recording made with HACER-MAN. It comes from the program,
  so its lengths go in steps of 5 ms. That does not matter, because both recorders see the same line.
- **View** (`view.py`, issue #233): `Samples.picture` gives the columns that are chosen, less the reference, filtered (Butterworth, second order, looks only at the
  past) and reduced to the largest and smallest value of each stretch. It keeps the last picture and computes only what is new: 40 signals at 30 kHz over 5 s
  take 0.3 ms ten times a second, with a filter 1.1 ms. `Held` is a copy of the memory for the pause (57 s, 36 ms once), so the live signal
  can go on. All of this is in the process of the window; the one that reads the board knows nothing of it.
- **Impedances:** listening stops, because the headstage needs other filters for them (XDAQ) or the board other lists of commands (Open Ephys board). There
  `openephys.impedances` does what the plugin does: the chip makes a sine that goes through one of three small capacitors to one electrode, and the size and
  phase of what is measured there give the impedance. At the end a short run with the usual list tells the chips to switch the current off. The formula
  (`rhd2000.impedance`) is the plugin's, with its corrections found by trying; compiled and run beside this one, it gave the same for 28 made-up electrodes.
- **Shunts** (`rhd2000.shunts`, issue #311) need no measurement of their own, because the chips read all electrodes while one gets the current. The share of its
  voltage that is also at another electrode is Z / (R + Z), with Z the impedance of that other one and R the way between the two. So more than half means that
  the way between them has less impedance than the electrode itself. Neighbours in the tissue share a third at most, wires beside each other about a quarter.
  Two more things look like a shunt: the voltage that drops at the ground electrode is common to all electrodes in the tissue, which matters for an EEG with its
  few kΩ, and with a reference of its own it is seen at inputs without an electrode instead. So all is compared with the voltage of the tissue, which is taken
  from the electrodes that differ most from the one with the current. Tried on 16,000 computed networks (4 to 32 electrodes for LFP or EEG, 100 to 3000 Hz, with
  open inputs, wires, tissue and poor grounds): of the shunts with less than 30 % of the electrodes' impedance 99.8 % were found. 0.5 % of the networks had a pair
  that is not connected, all of them an EEG whose ground is worse than its electrodes.
- **No electrode:** an impedance above that of 30 pF (5.3 MΩ at 1000 Hz, `device.is_open`) is told as "as high as with nothing connected". Then only wires are left at
  the input, beside the chip's own 12 pF, which are 13 MΩ at 1 kHz (data sheet of the RHD2000).
- Not run with real boards: `keller-lab-setups/rigs/rig2-wf-1c/eeg/TODO.md`, `keller-lab-setups/rigs/xdaq-lfp/TODO.md`.

### Stimulation through electrodes

Shreyas, 2026-12-24: DBS or transcranial, uni- or bipolar, while the remaining electrodes record; each electrode or pair with its own frequency, bursts (within,
between, pulses), train on and off, number of trains, start.

- **Program** (`engine/ephys/electrical.py`): a site becomes whole samples: runs of up to 256 pulses with a fixed period, which the stimulator in the FPGA
  plays by itself, but cannot count. Where possible each run is started by the program and ends by itself: a train of up to 256 equal pulses, and each burst if at least
  0.1 s are left after it (`Program.bursts`; issue #803: a computer that stood still gave a burst too many). Its start is then as exact as that of a train, not to the sample.
  Otherwise (longer trains, quicker bursts) one run follows the other without a gap while the trigger is on, and the program has to take it off during the last run, for which
  at least 0.1 s are kept; what does not leave it is refused. If the computer stands still for longer just then, a run too many is given; the runner notices it and ends all current.
- **Registers** (`drivers/stim_sequencer.py`) are written in samples. The helper of pyxdaq is not used: it cuts times off to whole samples, limits
  currents without a word, and sets the currents of the other electrodes to 0. The file has also an imitation of the stimulator, compared in the tests
  with a transcription of Intan's published logic, sample by sample.
- **Currents** are written into the headstage while nothing is received, and read back. A difference is an error.
- **Runner** (`electrical.Runner`, in the process of `core.py`): gets for each sample whether the current was on, as the stimulator reports it, compares that with
  the plan, and switches the triggers. Anything else than planned: all triggers off, sequencers reset, nothing armed, the recording goes on.
- **A single run starts at the edge** of its trigger (`ON_EDGE`), so no second run follows if the program is late or hangs. A train of several runs needs
  the trigger as long as it lasts.
- **After a pause of the computer** the runs that were missed are not given in a hurry: no pause is shorter than planned by more than 5 ms (`PAUSE_S`, `_Way.behind`).
- **At events** (issue #209; `start: event` of a site): the site is an output of the rules by its name, "DBS 1-7" (`electrical.at_events`). `Core.fire` gives the sample
  of the event to `Runner.answer`; the times of the site count from there, and the delay of the rule is added. After its last train the site waits for the next
  event, once the trigger was off for 1 ms (`LOW_S`). Its last run ends as soon as its pulses and the time for the charge have passed; one that starts with
  the recording has the longest run that is possible, which leaves the program more time. A rule never starts current outside a recording (`started_only`).
  When the rules change or are switched off, trains that still wait for their time are withdrawn (`Runner.forget`).
- **The end:** triggers off and sequencers reset while the headstage still gets the commands of the stimulator, then sampling stops. In the other
  order the headstage could keep its last state.
- **Triggers left on:** the maker's package clears the stimulator when it opens a device, but not its eight manual triggers. After a program that was killed
  they would start a current with the next start. So they are switched off when the device is opened, before each start and at each end.
- **The program dies:** `core.py` ends by itself when the window's process is gone, and with it the current. If `core.py` dies while something is
  armed, the engine opens the board again, which loads its FPGA anew.
- **That the FPGA of KonteX does what Intan's does** is not known, only that the registers are the same. To check: `keller-lab-setups/rigs/xdaq-lfp/TODO.md`.

### In line with the images

Shreyas, 2026-12-24: the stimulation in line with the ephys traces; EEG, patch clamp and injected current over the imaging trace, and the other way round;
icon buttons for each.

- **All pulses in one list** (`core.Given`): protocols and rules are planned when they start and listed as they pass (`_plan`, `_begin_pulses`), cut where they
  are ended (`_cut_pulses`); those through electrodes come from the stimulator. The window gets them when they begin, `_estim.csv` when they have ended.
  Protocols and rules are known to some milliseconds on a real board; the recorded command and light tell their true sample.
- **Start trigger in the raw data:** `.oebin` has `start_trigger` (`high_at_sample`, `low_at_sample`), which readers of the format ignore. So the raw data folder
  alone is enough to line up a recording.
- **Clocks** (`trace.Source.line_up`): the images last frames / rate by the clock of the imaging board, the trigger is high as long by the ephys clock. If both
  agree to 0.03 s + 0.03 %, the ratio is taken for the difference of the clocks. "pyRIS start trigger out" rises with the first exposure of a file and
  goes low at its end, or 10 ms earlier if another file follows, so the end is right to about 10 ms.
- **Reading** (`trace.Reader`): lowest and highest value of each 256 samples of all channels, once, in a thread; short stretches from the file itself. 480 MB took 0.3 s
  from memory, so the drive sets the pace. It waits while a recording runs.
- **Drawing** (`gui/overlay.py`): a second `ViewBox` behind the plot, with the axis at the right. As soon as one plot needs that axis, all plots of the column
  keep the room free, so that they stay in line.
- **Not live:** the two programs run on two computers and exchange only the stack ID and the start trigger.

### The page Stimulation of the ephys program

- `engine/ephys/stim.py` offers only what this program gives itself (`EphysStim`): Patch clamp with a cell; DBS and Transcranial with a headstage that can give current. The lines of ECT, TMS and so on belong to
  other programs, and showing them here would only say so.
- **Patch clamp is not armed.** Its protocol starts by itself or with the next recording, as before. A module that is not used cannot be started.
- Its settings stay in `protocol`, not in `stim`: they existed before the page, and closed loop, files and profiles read them there.
- The view (`gui/ephys/protocol_view.py`) draws the corners of each sweep, computed by `protocol.outline` with the same checks as at the start.

### Micromanipulator

Shreyas, 2026-12-24: for DBS and patch clamp, controlled like the stage of the two-photon microscopes, in a panel of its own on the page Stimulation. The model is
the one of the lab's protocol (Jordan 2021): Luigs & Neumann Mini 25, SM-5.

- **Two senders:** the hand control has its own way into the control box, and every message of the serial line has a checksum. So the two cannot garble each
  other. They can still move it at the same time: a movement that pyRIS did not order during a
  way ends the way and leaves it to the hand control. Whether the hand control works while the PC is connected is not known (to-do lists), so the
  connection is given back with *Leave to the hand*.
- **Small steps** (`engine/manipulator.py`): the box has no command that ends by itself when the PC falls silent. A way is therefore ordered in steps of
  at most 0.1 s (at least 1 µm), the next one after the last one has arrived. Every order names a place, never a distance, so repeating a message moves
  nothing twice. Where it starts comes from the same reading as all that is checked, so that a wrong one cannot make a way longer.
- **Late is not done** (issue #241): `_ask` gives up after 5 s, and an order that has not begun by then is refused by the thread. Stop empties the queue. Both would otherwise
  move the tip when nobody expects it any more. Only *Leave to the hand* is done however late.
- **The window never waits:** the panel gives its orders in a thread of its own, one after the other; `halt()` does not wait at all. At the end of the program all is halted first,
  then the outputs go off, then it is asked whether the tip stands still.
- **After any error** the port is opened again when control is taken the next time: the port of a serial adapter that was pulled out does not come back with the cable.
- **Nothing is set in the box.** It keeps its settings for good, and the hand control uses them too. The speed is made by the time between the
  steps; the box's slow speed is the most that can be reached.
- **A new zero** that somebody gives a counter would shift all depths. The box has two counters for each axis; when their difference changes, or both jump to 0, the
  surface is forgotten.
- **Driver** (`drivers/manipulator/sm5.py`): from the maker's description of the interface V1.8. The messages are compared in a test with those that
  LandNSM5 (Michael Graupner) and holypipette (Romain Brette) send to real boxes. An answer does not say to which message it belongs, except that to the beginning of a
  connection: after silence everything begins with this one, so that a late answer is not taken for the next one.
- **SM-10** (`drivers/manipulator/sm10.py`): the same form and numbers of messages without a connection, compared in holypipette, LN-Remote and Lnscope-GUI. An answer names
  its message, not its axis. After silence a question that is asked nowhere else marks the place from which answers count again; only Stop is sent before that, and then once more.
- **Sensapex uMp** (`drivers/manipulator/ump.py`, issue #604): the maker's library libum, called with ctypes from their package `sensapex`. The Python part of that package is not
  used: it repeats and corrects moves by itself, up to five times, and frees a stuck axis with a relative step, which moves twice if it arrives twice.
  - The device says whether it still moves (`moves`), how far its axes go (`travel`), how near it comes (`arrived_um`), and keeps to the speed of the way (`keeps_speed`). One that
    stands still beside its place gets the same order again after 0.3 s, five times in all.
  - Pieces of 0.25 s, not 0.1 s: ACQ4 has found that shorter movements miss their place by much. Never below 1 µm/s: sensapex-py says that this crashes it.
  - The library gives 0 for the position of an axis that it does not know. A step from there would drive the tip through its whole travel. So each position is read twice,
    fresh and from the library's memory, where such an axis is left out.
  - Numbers from 20 on are refused: these are Sensapex's stages and pressure controls.
  - Tried with the maker's library 1.504.7 on Linux against an imitated uMp-4 in the network: ways, stop, lost confirmations, silence.
- **Scientifica** (`drivers/manipulator/scientifica.py`; the card itself, also of the stages: `drivers/motion_card.py`): commands as in ACQ4 and Micro-Manager.
  - The way along a tilted pipette is made of the motors X and Z, because no public program orders the card's own approach mode from a PC, and ACQ4 found that setting its angle
    switches it. The axes that pyRIS shows are independent of each other: `approach` = Z / sin(angle), `x` = X - cos(angle) * `approach`. An order that is sent again keeps to the line
    of the first one, also when only one of the two motors has arrived.
  - Speeds are never set: versions 2 and 3 of the card read the same number differently.
  - The card says what it runs (`type`): the stage driver refuses a manipulator, this one a stage.
- Not run with a real box, a real uMp or a real PatchStar.

## Virtual reality (engine/vr/, gui/vr/, drivers/vr_screen/, vr_position/, vr_marker/)

In place of the Panda3D programs of the lab (revision 627), 2026-12-24: tunnel, gratings all around, round patches; 2026-12-25: 2D tunnel, LFM tunnel, patches on the walls and
sparse noise.

- **One shader** (`scene.py`): for each pixel the place on the ring, the direction seen by the animal, and the grey value there. The old
  programs drew 12 views of 256 x 256 pixels, put them on a 3D model of the ring and looked at that with a 13th camera.
- **The shader is written in Python** and translated once, when the picture begins, into GLSL, the language that graphics cards take (`glsl.py`, which says
  what the file can contain). For the pixels no Python runs: the card gets the same program as from a shader written in GLSL. The translation is pyRIS's own, without
  a package: py2glsl needs Python 3.13 and Pillow and takes no values of its own (uniforms), pyglsl has no `and`, `or` and `a if b else c`, metashade
  writes for Vulkan and has no 2 x 2 matrices for GLSL (looked at 2026-12-25).
- **Mapping as before**, so that stimuli look the same. There is no model of the mirror in the old programs either: the ring has 12 tiles of
  30°, each a flat view of 30° x 70°, bottom at the inner edge. Inner and outer radius are 0.245 and 0.98 of half the picture's height.
  The edges of the tiles show as slight waves in horizontal lines. `tests/data/vr_present_programs.npz` has pictures of the old programs, and
  a test compares the shader with them.
- **Different on purpose**: the tunnel has no end, where the old one had a grey opening behind the animal that came back every 320 units.
  A slow change of the voltage adds up, where the old program dropped changes below 0.05 V per picture. Stripes finer than a pixel fade to their
  mean. Not taken over because no settings use them: standing gratings mixed in at random, and grey mixed with standing gratings between two.
- **2D tunnel** (`tunnels.Tunnel2D`, in place of `automated_tunnel_2d.py`) and **LFM tunnel** (`tunnels.LFMTunnel`, in place of `lfmVR.py`), only for the
  ring. The pictures on their walls are those of the old programs (`patterns.npz`: dots, stripes, the dashes on the target, 90 pieces of random blocks),
  and a test compares both with pictures of the old programs (`tests/data/vr_present_tunnels.npz`).
  Different on purpose in the 2D tunnel: each run begins at the start of the tunnel as before, but in the middle between the walls, where the old program put the
  mouse at one of them; it keeps its heading, as before. The old settings asked for a
  perturbation in 80 % of the runs, but the program drew again with each picture until it came, so it came in all; `probability` is now per run and 1.
  The program does not end itself after an hour (`AUTO_DISABLE`, which was off).
  Different in the LFM tunnel: a movement below 0.5 V adds up and is not held back until it is 0.5 V, which made steps of 0.2 units; a patch does not
  vanish while the mouse still sees it, also when it lasted long. The old program called the walls of the voltages 2 and 3 right and those of 4 and 5 left on the
  command line, but drew them the other way round; here they are called as they are drawn.
- **Length of the 2D tunnel** (`tunnels.Training`): the rule of `RewardController.vi` (aux-code, revision 687), which wrote the length into the `.vrd` file from which
  the old program took it. After every 4 rewards, also those given by hand: factor = wanted interval (26 s) / mean of the last 4 intervals, not below 1 and not above 1.5;
  the length times that, to a whole number and up to the next multiple of 4, 100 at most. So the tunnel never becomes shorter by itself. It counts from the next run on and
  stays from recording to recording and after Stop; for another mouse the length is entered. Different: the old program counted the rewards from the opening of the
  shutter, this one from Show, since it does not know the shutter. Which way the old one made whole numbers is not certain from the block diagram; here to the nearest.
- **`.vrd` file** (`runs.py`): the virtual reality writes what it shows with the time into `stimulus_file`, by the process of the window, never by the one that draws. The auxiliary
  recorder on the same computer (`vr_stimulus_file`) takes from it what falls into a recording and writes `S1-T<stack ID>.vrd` beside the `.lvd` file when that is
  closed. Sections and names are the old ones: `Current_Length`, `Initial_Length`, `Target_IRI`, `n_Rewards`, `Curr_IRI`, `read(n)`, `traversal_time_in_s(n)`; callioPY's `parse_vrd`
  reads it. A section begins with the recording and with each new length. A run stands in the section of the length that it had; `read(n)` has the date too.
- **Outputs of the 2D tunnel**, as in the old program: x, y, heading and perturbation are analog, 0 to 5 V, each on a line of its own; the reward is a digital line.
- **Patches on the walls** (`wall_patches`, in place of `movpatch_VR.py`): walls 3.5 from the animal, places and voltages as there: 1 V both walls, 2 and 3 V above and below on the
  right, 4 and 5 V on the left. The old program showed its ring smaller by 23/25 than all others (its camera was farther away); here it is the ring of the setup.
- **Sparse noise** (`noise.py`, in place of `noise_VR.py`): the same rule for the places, the same marker (for one picture 2 V + colour of the first dot + half the colour of
  the second), and the same `.vrd` file with the places of all dots of the whole presentation, a line for each picture. The first line belongs to the first marker.
  `tests/data/vr_present_patches.npz` has pictures of both old programs.
- **Reward and ready** are digital outputs of the marker board, the reward for one picture. Both, and all analog outputs, go off with Stop, an error and the end.
- **Units**: as in the old programs. Tunnel 12 wide, 12 high, eye at 4. Gratings on a cylinder of radius 20 over 270°, open behind the
  animal. The old speed in radians per second is now a frequency (14 rad/s are 2.23 Hz). In `patches` the radius is the old `diskScale`.
- **Own process for drawing** (`display.py`): wait until `margin_ms` before the projector takes the next picture, read the position, draw,
  show, set the marker outputs. It returns from showing only when the picture was taken, so none wait in a queue. At the start 40 pictures
  are timed; if they do not come at the projector's rate, the projector is not used and the program says why.
- **Late pictures** are counted, shown in the footer and told in the log.
- **Replica** (`replica.py`): a process of its own with low priority draws what the animal sees (`view: 1` of the shader, the inverse of the mapping) and the
  small copy of the projector's picture. The process that draws for the animal only writes the numbers of the shader into shared memory with each
  picture, without a lock; it never reads a picture back. The replica starts at the first look and rests while no page shows it.
- **Turned and flipped** (`screen.rotate_deg`, `screen.mirrored`): the shader turns the place of each pixel, about the middle of the ring or of each flat
  display. The page changes the screen of the computer only while nothing is shown, and refuses the one on which its own window is.
- **Calibration image** (scene 10, `VREngine.calibrate`, 2026-12-28): the directions as lines and words, from one picture of all directions (`calibration.npz`, made by
  `tools/calibration_image.py`), so it goes through the same mapping as the stimuli and shows what is wrong with it. The edges of the ring are drawn by the shader. It is
  no stimulus of the settings (`CALIBRATION` is not in `STIMULI`): the chosen one stays, and nothing can begin with it.
- **Markers**: voltage of the condition while it is shown, 0 V otherwise. Set by software just after the first picture was taken.
- **Closing** ends the process, which sets the marker outputs to 0 V; it says so if that failed.
- Not run with a real projector or board: `keller-lab-setups/rigs/rig4-2p-aux/vr/TODO.md`. Not there yet: patches that the VR controller asks for (`lfmSensoryMap.py`).
- **Two flat displays in a V** (`screen.shape: flat`, `drivers/vr_screen/displays.py`, setup `rig1-wf-1c-4x vr`): the shader takes the place of each pixel in
  cm and from it the direction from the eye; everything after that is the same as for the ring. One picture over both displays, so that they change
  together. The place of the displays is measured and entered (`screen.flat`); without it only the grey is shown. Simulated displays have a place of their own.
- **Drawn on the glass**: `stripes` and `screen_gratings`, for flat displays only, take the place of the two stimuli of the lab's program for
  rig1-wf-1c-4x (VR_HAS, revision 608). That code has no licence, so nothing of it was copied: its pictures were measured (4 stripes over a display, 0.754 cm
  outwards for one volt; gratings 3.73 Hz, 0° is down, 90° left) and `tests/test_vr_flat.py` compares the shader with these numbers. Only the places that a
  stimulus needs have to be entered (`measures_for`).
- **Defaults of rig1-wf-1c-4x as in the present program** (decided 2026-12-24): changes below the noise are dropped (`position.keep_small_changes: false`),
  and gratings are the same in all four. For that the window gives every process the same seed and start time; the sequence then depends on the clock only,
  so that none has to wait for another one, and one that is started later joins. The settings are mirrored between the pages. While some still show
  the settings from before a change, Show is refused. `own_gratings` switches all of this off.
- **Several on one computer**: `gui/vr/units_window.py`. Two with the same screen, input or marker output are refused. A board gives its inputs to one task
  only, so one process of its own reads the inputs of all (`engine/vr/inputs.py`) about every ms and passes the newest voltage on through shared memory. A
  value older than 0.3 s is an error, never shown as rest. The process is started again if it ends.
