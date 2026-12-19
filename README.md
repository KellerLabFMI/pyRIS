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

The window follows the lab's Scope Control design: page tabs in the header with the run state and
elapsed time, settings panels on the left, Record / Live / Stop above the pages, and a status footer
(frames, rate, write queue, dropped frames, free disk). Two themes, Carbon and Graphite, are in
`src/wfacq/gui/theme.py`; pick one in the header (remembered in `config/session.yaml`, default in
`display.theme`). The design uses the Source Sans 3 and JetBrains Mono fonts; where they are not
installed the program falls back to Segoe UI and Consolas.

![Cameras, Carbon](docs/screenshots/cameras.png)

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
| Opto targets (point, circle, rectangle) drawn on the live image | "Opto stimulation" tab |
| Stimulation sequence planned before the start: times, targets, pulses, power, repeats; sequence generator (sequential or random blocks) | "Opto stimulation" tab |
| Digital output high while a recording acquires, low once it is complete (or stopped) | `board.acquisition_active_line` |
| Galvo calibration with a fluorescent slide: galvo volts ↔ camera pixels, plus camera-to-camera registration | "Galvo calibration" tab |
| Click on the image to aim the galvos; test pulse on a target | both tabs |
| Channels: separate cameras (one channel each), a single channel, or one camera with LEDs multiplexed frame by frame (one .wid per channel, with a warning about the shared emission filter) | "Channels" in "Imaging timing" |
| Optics: filters and dichroics of each microscope (bands, edges, blocking, or measured CSV), light paths per LED and camera, fluorophore / opsin spectra (built-in approximations or imported CSV, for example from FPbase) and an assessment of excitation, collection, crosstalk, excitation and laser bleed-through, and opsin activation | "Optics" tab, `config/optics.yaml` |
| Light-path diagram of the microscope (beams in the colour they carry, transmission curve on each element) and a spectrum explorer to overlay any dye, LED, filter, camera path or the laser, linear or log | "Optics" tab, "Light path" and "Spectrum explorer" |
| The light path follows the hardware live: LEDs on or pulsed, laser armed or firing, shutters open or closed (optional automatic or manual shutters on board lines), cameras live or recording | "Light path", `shutters:` in `config/widefield.yaml` |
| Carbon and Graphite themes (lab Scope Control design), switchable while running; grey or magma image colour map | window header, toolbar |

## Imaging modes

Times are per camera; the frame rate is the rate of each channel.

- **Simultaneous**: both cameras exposed together, both LEDs on together. Fastest.
- **Sequential**: cameras alternate, each LED on from its camera's start until just before the other
  camera starts. Most light, but on a rolling-shutter sensor the rows read out last also see the
  other LED (the program shows the fraction).
- **Minimal crosstalk**: cameras alternate, each LED lights only while *all* rows of its camera are
  exposing, and a guard time (default 1 ms) lets one LED switch off and the next stabilise before the
  other camera starts. No row of either camera sees the wrong LED. Cycle = 2 x (exposure + guard):
  9 ms + 1 ms gives 50 Hz per channel.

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
