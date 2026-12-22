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
uv run python -m wfacq.main   # the program (or: uv run wfacq)
uv run pytest              # tests
```

Python packages come from PyPI through uv (no conda). On the rig you also need the pco.sdk with
the Silicon Software (Basler) ME4 Camera Link runtime, and the NI-DAQmx driver.
Then set `hardware:` in [config/widefield.yaml](config/widefield.yaml) to `pco`, `ni` and `obis`,
and check the line names and COM port there.

## Look

The window follows the Keller lab GUI guidelines v1.0.0 (KellerLabFMI/lab-standards); the look comes
only from the `labstyle/` folder, an unchanged copy from that repo. From top to bottom:

- **Top bar**: what the program is doing, in words: "Idle", "Live, not saving", "Recording" with the
  file name and a counter of saved frames that goes up, then "Saved" or "Saved with N frames lost".
- **Problem strip**: every error and every data problem (lost frames, a refused start, a device
  error) appears here in red and stays until you press Acknowledge. Red is used for nothing else.
- **Main buttons**: Record (the only highlighted button), Live, Stop, Snapshot.
- **Pages**, chosen with the icons on the left (rest the mouse on one for its name; the button above them
  or Ctrl+B shows the names): Acquire, Playback, Opto stimulation, Calibration, Optics, Session, Devices,
  Settings.
- **Footer**: frames, rate, write queue, dropped frames and free disk.

- **Acquire**: settings panels on the left (Imaging timing, Channels, Recording region, Recording), all in
  view on a 1080p screen; a text that ends in "…" is shown in full when the mouse rests on it;
  Record, Live, Stop and Snapshot; a checkbox per channel to show or hide it (display only); the
  images; and a strip with the mean intensity of each channel over the last minute (display only,
  from the preview frames). Snapshot saves the frames on screen as 16-bit PNG in
  `<save folder>/snapshots`.
- **Session**: mouse ID (required, checked), experimenter (remembered list), project, experiment,
  awake or anesthetized, notes. Saved with every recording under `session` in its `_acq.json` (the
  `.wid` / `.wii` files are unchanged), and remembered in `config/session.yaml`. Recording without a
  saved session asks first. The table lists today's recordings in the save folder with their status.
- **Devices**: a card per camera, the board, galvos, laser, LEDs and shutters with address and
  status; Rescan and Connect all; the log with INFO, WARN and ERROR. **Test outputs** switches every light
  source, shutter and trigger line by hand to check the wiring, and moves galvo X and galvo Y on a sine
  (amplitude and frequency beside them). All of them go off when you leave the page or start
  Live or a recording.
- **Rigs without opto stimulation or with one camera**: Settings, General ("Opto stimulation is on this rig") and
  Settings, Cameras ("Camera 1 is on this rig"), then restart. The pages and choices that need them disappear.
- **Settings**: a side list (General, Cameras, LEDs, Laser, Galvo, Board, Shutters, Storage,
  Display) with Restore defaults, Cancel and Apply. Applied sections are kept in
  `config/settings.yaml`, which is read over `widefield.yaml` at start (so the comments in
  `widefield.yaml` stay). Storage and Display apply at once; device settings after a restart.
- **Profiles**: at every start the program asks which user profile to open. A profile holds all settings
  (imaging, channels, folders, colours, devices, optics, experimenter), as one file in `config/profiles/`.
  The profile button in the top bar updates it, saves the present settings under a new name, or changes to
  another profile (the devices are then opened again). Closing asks when settings were changed. Mouse ID,
  notes and the stimulation plan are never part of a profile. `uv run wfacq --profile NAME` skips the question.
- **Long recordings** are split into files of 5 min (Settings, Storage), each with its own stack ID, without a gap
  between them. If a finished file has an error or more than 1 % lost frames, the recording ends. Finished files can
  be played while the next ones are recorded; playback pauses whenever the recording needs the time.
- **Disk speed**: this PC's drive D: writes 1.0 GB/s for as long as you like (measured with 20 GB files). Two full-frame
  cameras at 100 Hz make 1.67 GB/s; the rest waits in memory and is written after the end ("Writing to disk"). Fine for
  short recordings, but memory fills up in long ones, so Acquire warns. The 1200 x 1108 region at 100 Hz
  (530 MB/s) and both alternating modes are well below the limit. Settings, Storage, "Speed of one drive".
- **Contrast**: drag the two edges on the histogram for black and white, and the handle on the curve between them for the
  gamma (up brightens dark parts, double click for a straight curve). Display only.
- **dF/F images**: Playback, Images, "dF/F" shows every pixel divided by its median over the recording (baseline 1).
- Settings, Display: show playback when a recording has ended (off by default).
- Stop during a recording asks "Stop recording?" first (Keep recording, or Stop).

There is one look, the lab style (dark grey, sky-blue accent, Source Sans 3 and JetBrains Mono, which
come with `labstyle/`). To change it, change it in the lab-standards repo and copy the folder again;
never edit `labstyle/` here. Images are shown in the colour of their channel (ch525 green, ch610 red), chosen with the colour button beside the histogram.

![Acquire while recording](docs/screenshots/acquire_rec.png)
![Playback with regions and traces](docs/screenshots/playback.png)
![Playback as dF/F images](docs/screenshots/playback_dff.png)
![A problem stays until acknowledged](docs/screenshots/problem.png)
![Session](docs/screenshots/session.png)
![Devices](docs/screenshots/devices.png)
![Settings](docs/screenshots/settings_1_cameras.png)

More pictures are in `docs/screenshots`. All of them are made by `uv run python tools/screenshots.py`, with simulated devices.

## What it does

| Feature | Where |
|---|---|
| Exposure, frame rate, binning 1x1 / 2x2 / 4x4 | left panel, "Imaging timing" |
| Enforce exposure or frame rate; the other one is set to its computed maximum | "Enforce" |
| Simultaneous, minimal-crosstalk and sequential modes, with a to-scale timing diagram | "Mode" |
| Recording ROI drawn on the live image, snapped to what the camera accepts | "Recording region" |
| Live view with the real timing (board-triggered, LEDs alternating) | Live |
| Images keep updating while recording, or not | Acquire, Recording, "Live view" |
| Play a finished recording, plot the mean of drawn ROIs (rectangle, circle, polygon) | Playback (also opens older .wid files with Open file) |
| Recording to the lab `.wid` / `.wii` format, no frame drops, checked by the camera frame counter | Record |
| Online compression in the background (never slows acquisition), or afterwards | "Recording" |
| Opto targets (point, circle, rectangle) drawn on the camera image on the Opto page: live frame, or a max / mean projection of the last seconds (Hold keeps it while placing) | "Opto stimulation" page |
| Stimulation sequence planned before the start: times, targets, pulses, power, repeats; sequence generator (sequential or random blocks) | "Opto stimulation" tab |
| Digital output high while a recording acquires, low once it is complete (or stopped) | `board.acquisition_active_line` |
| Recording trigger for an auxiliary program: high during a recording, with a 10 ms drop before each new file | `board.recording_trigger_line` (port0/line6) |
| Every output switched by hand to test wiring and light sources | Devices page, "Test outputs" |
| Galvo calibration with a fluorescent slide: galvo volts ↔ camera pixels, plus camera-to-camera registration | "Calibration" page |
| Click on the image to aim the galvos; test pulse on a target | both tabs |
| Channels: separate cameras (one channel each), a single channel, or one camera with LEDs multiplexed frame by frame (one .wid per channel, with a warning about the shared emission filter) | "Channels" in "Imaging timing" |
| Optics: filters and dichroics of each microscope (bands, edges, blocking, or measured CSV), light paths per LED and camera, fluorophore / opsin spectra (built-in approximations or imported CSV, for example from FPbase) and an assessment of excitation, collection, crosstalk, excitation and laser bleed-through, and opsin activation | "Optics" tab, `config/optics.yaml` |
| Light-path diagram of the microscope, drawn upright, with draggable elements saved per microscope (beams in the colour they carry, transmission curve on each element) and a spectrum explorer to overlay any dye, LED, filter, camera path or the laser, linear or log | "Optics" tab, "Light path" and "Spectrum explorer" |
| The light path follows the hardware live: LEDs on or pulsed, laser armed or firing, shutters open or closed (optional automatic or manual shutters on board lines), cameras live or recording | "Light path", `shutters:` in `config/widefield.yaml` |
| Lab GUI style (`labstyle/`), state in words in the top bar, problem strip | whole window |
| Pseudocolour for each channel (default ch525 green, ch610 red), the same in live, recording, playback and opto; the recording ROI fills the view, with one grey full-frame thumbnail for all channels at the bottom right | colour button above each image |
| Session details saved with every recording; today's recordings | Session page |
| Every frame matched to the trigger that started it, from the cameras' exposure outputs counted by the board: an ignored trigger or a lost frame gets a marked blank frame, so frames keep their time and multiplexed channels never swap | `board.camera_exposure_in` |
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
