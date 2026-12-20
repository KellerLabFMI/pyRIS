# Widefield acquisition

Acquisition software for the dual-camera high speed widefield microscope:

- two pco.edge 4.2 cameras (Camera Link), each with its own excitation LED
- two TTL-controlled LEDs (up to 1 kHz)
- an opto laser (Coherent OBIS, or any laser with a TTL input) aimed by a Thorlabs galvo scan head
- one NI board as the master clock for every camera trigger, LED, laser pulse and galvo sample

It runs fully simulated on any Windows PC, so everything can be tried away from the rig.

## Start

```
uv sync                    # development PC (simulated hardware)
uv sync --extra hardware   # rig PC: adds the pco package
uv run wfacq               # the program
uv run pytest              # tests
```

Python packages come from PyPI through uv (no conda). On the rig you also need the pco.sdk with
the Silicon Software (Basler) ME4 Camera Link runtime, and the NI-DAQmx driver.
Then set `hardware:` in [config/widefield.yaml](config/widefield.yaml) to `pco`, `ni` and `obis`,
and check the line names and COM port there.

## Look

The window follows the lab's Scope Control design. The header has the page tabs (Acquire, Opto
stimulation, Calibration, Optics, Session, Devices, Settings), the run state and the elapsed time;
the footer has frames, rate, write queue, dropped frames and free disk.

- **Acquire**: settings panels on the left (Imaging timing, Channels, Recording region, Recording);
  Record, Live, Stop and Snapshot; a checkbox per channel to show or hide it (display only); the
  images; and a strip with the mean intensity of each channel over the last minute (display only,
  from the preview frames). Snapshot saves the frames on screen as 16-bit PNG in
  `<save folder>/snapshots`.
- **Session**: mouse ID (required, checked), experimenter (remembered list), project, experiment,
  awake or anesthetized, notes. Saved with every recording under `session` in its `_acq.json` (the
  `.wid` / `.wii` files are unchanged), and remembered in `config/session.yaml`. Recording without a
  saved session asks first. The table lists today's recordings in the save folder with their status.
- **Devices**: a card per camera, the board, galvos, laser, LEDs and shutters with address and
  status; Rescan and Connect all; the log with INFO, WARN and ERROR.
- **Settings**: a side list (General, Cameras, LEDs, Laser, Galvo, Board, Shutters, Storage,
  Display) with Restore defaults, Cancel and Apply. Applied sections are kept in
  `config/settings.yaml`, which is read over `widefield.yaml` at start (so the comments in
  `widefield.yaml` stay). Storage and Display apply at once; device settings after a restart.
- Stop during a recording asks "Stop recording?" first (Keep recording, or Stop).

Two themes, Graphite (default, colours as in the Scope Control screenshots) and Carbon, are in
`src/wfacq/gui/theme.py`; pick one in Settings → Display. The design uses the Source Sans 3 and
JetBrains Mono fonts; where they are not installed the program falls back to Segoe UI and Consolas.

![Acquire, Graphite](docs/screenshots/acquire_rec.png)
![Session](docs/screenshots/session.png)
![Devices](docs/screenshots/devices.png)
![Settings](docs/screenshots/settings.png)

## What it does

| Feature | Where |
|---|---|
| Exposure, frame rate, binning 1x1 / 2x2 / 4x4 | left panel, "Imaging timing" |
| Enforce exposure or frame rate; the other one is set to its computed maximum | "Enforce" |
| Simultaneous, sequential and minimal-crosstalk modes, with a to-scale timing diagram | "Mode" |
| Recording ROI drawn on the live image, snapped to what the camera accepts | "Recording region" |
| Live view with the real timing (board-triggered, LEDs alternating) | Live |
| Recording to the lab `.wid` / `.wii` format, no frame drops, checked by the camera frame counter | Record |
| Online compression in the background (never slows acquisition), or afterwards | "Recording" |
| Opto targets (point, circle, rectangle) drawn on the camera image on the Opto page: live frame, or a max / mean projection of the last seconds (Hold keeps it while placing) | "Opto stimulation" page |
| Stimulation sequence planned before the start: times, targets, pulses, power, repeats; sequence generator (sequential or random blocks) | "Opto stimulation" tab |
| Digital output high while a recording acquires, low once it is complete (or stopped) | `board.acquisition_active_line` |
| Galvo calibration with a fluorescent slide: galvo volts ↔ camera pixels, plus camera-to-camera registration | "Calibration" page |
| Click on the image to aim the galvos; test pulse on a target | both tabs |
| Channels: separate cameras (one channel each), a single channel, or one camera with LEDs multiplexed frame by frame (one .wid per channel, with a warning about the shared emission filter) | "Channels" in "Imaging timing" |
| Optics: filters and dichroics of each microscope (bands, edges, blocking, or measured CSV), light paths per LED and camera, fluorophore / opsin spectra (built-in approximations or imported CSV, for example from FPbase) and an assessment of excitation, collection, crosstalk, excitation and laser bleed-through, and opsin activation | "Optics" tab, `config/optics.yaml` |
| Light-path diagram of the microscope, drawn upright, with draggable elements saved per microscope (beams in the colour they carry, transmission curve on each element) and a spectrum explorer to overlay any dye, LED, filter, camera path or the laser, linear or log | "Optics" tab, "Light path" and "Spectrum explorer" |
| The light path follows the hardware live: LEDs on or pulsed, laser armed or firing, shutters open or closed (optional automatic or manual shutters on board lines), cameras live or recording | "Light path", `shutters:` in `config/widefield.yaml` |
| Graphite and Carbon themes (lab Scope Control design), switchable while running; grey or magma image colour map | Settings → Display |
| Session details saved with every recording; today's recordings | Session page |
| Every frame matched to the trigger that started it, from the cameras' exposure outputs counted by the board: an ignored trigger or a lost frame gets a marked blank frame, so frames keep their time and multiplexed channels never swap | `board.camera_exposure_in` |
| Device status and the log | Devices page |

## Imaging modes

Times are per camera; the frame rate is the rate of each channel.

- **Simultaneous**: both cameras exposed together, both LEDs on together. Fastest.
- **Sequential**: cameras alternate. Each LED is on from just before its camera's first row starts
  until its last row has finished; the LED is then switched and only then the next camera starts.
  Every row is lit for its whole exposure and no row sees the other LED. The same as minimal crosstalk
  with first-to-last illumination, without the guard time.
- **Minimal crosstalk**: cameras alternate, each LED lights only while *all* rows of its camera are
  exposing, and a guard time (default 1 ms) lets one LED switch off and the next stabilise before the
  other camera starts. No row of either camera sees the wrong LED. Cycle = 2 x (exposure + guard):
  9 ms + 1 ms gives 50 Hz per channel. This needs an exposure longer than the readout. When it is not
  (full frame: readout 10 ms), "LED illumination" switches to lighting from the first row starting to
  the last row finishing: every row is lit for its whole exposure, still with no light from the other
  LED. Cycle = 2 x (exposure + readout + guard). Auto picks between the two; either can be forced.

The pco.edge 4.2 is a rolling-shutter camera: its rows start one after the other, over the readout time
(about 5.4 ms for 1108 rows, 10 ms for the full chip). All rows expose together only for
exposure − readout, so in minimal-crosstalk mode the LED is lit for that long. A shorter ROI height
reads out faster and gives more light. Full frame needs an exposure longer than 10 ms in this mode.

## Output files

All files of one recording share the name `S1-T<stackID>`:

| File | Content |
|---|---|
| `_ch525.wid`, `_ch610.wid` | movies, byte-for-byte the existing lab format (`load_wid_data` reads them); pco BCD time stamp in the first 14 pixels |
| `_ch525.wii`, `_ch610.wii` | settings, existing keys first, then mode, binning, LED, readout, trigger offset, frames saved |
| `_chXXX_frames.csv` | per frame: camera counter (gaps = lost frames) and arrival time |
| `_acq.json` | everything: schedule, ROI, board clock, devices, result of the frame checks |
| `_stim.csv` | every laser pulse: time, target, galvo volts, power, and the frame of each camera |
| `_opto.yaml`, `_galvo_calibration.yaml` | the stimulation plan and calibration used |
| `.h5` | lossless compressed copy (if chosen), verified against the `.wid` |

Compress afterwards, or restore a `.wid`:

```
uv run wfacq-compress D:\RawData\mirashre\SM_260818_001 --codec zstd
uv run wfacq-compress --to-wid file.h5
uv run wfacq-compress --plugin-path     # folder for MATLAB's HDF5_PLUGIN_PATH (zstd codec)
```

Design notes and the rationale for each choice: [docs/specification.md](docs/specification.md).
