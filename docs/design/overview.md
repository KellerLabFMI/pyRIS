# How the program is built

Design, and the reasons for it: processes, setups and devices, what is measured. Part of the [specification](../specification.md).

**On this page:** [Hardware](#hardware) · [Architecture](#architecture) · [Setups, devices and drivers](#setups-devices-and-drivers) · [What is in the pyRIS folder](#what-is-in-the-pyris-folder) · [Speed](#speed) · [Test coverage](#test-coverage)

## Hardware

| Device | Role | Control |
|---|---|---|
| 2 x pco.edge 4.2 CL | one camera per emission channel (ch525, ch610) | `pco` Python package, fifo recorder, trigger mode "external exposure start & software trigger" |
| 2 x LED | excitation, one per camera | TTL from the board, high = on, up to 1 kHz |
| Opto laser (OBIS or other) | stimulation | TTL from the board; power over USB (OBIS) or analog output |
| Thorlabs galvo scan head | aims the laser | 2 analog outputs of the board |
| NI X-series board | master clock | `nidaqmx`; AO task + DO task (port0) on the AO sample clock |

## Architecture

```
GUI process (PySide6, pyqtgraph)          engine/ has no Qt; usable from scripts
  └─ Engine: planning, laser over USB, job control, result files
       ├─ camera process 0: read thread → queue (≤4 GB) → write thread → .wid ; newest frame → shared memory
       ├─ camera process 1: same
       ├─ board process: streams the Generator to the board in chunks (no regeneration)
       └─ compression processes (optional, low priority): follow the growing .wid → .h5
```

- Raw data first: cameras and file writing are in their own high-priority processes; the display only reads the newest frame from shared memory and may skip frames. A busy GUI cannot cost frames.
- The pco driver FIFO (2000 frames, `sensor.fifo_frames`) and the write queue (4 GB per camera) absorb short disk stalls. Each of them is at most 15 % of the memory that is free when it is made, because pco's library takes all memory for its images at once (2000 full frames are 17 GB). The pco image counter in each frame's time stamp is checked for gaps; the result is in the `.wii` and `_acq.json`, and shown after the recording. `_frames.csv` is written only if frames were lost (`engine/lostframes.py`), also for a camera that runs at its own rate: the auxiliary recorder has its exposure output.
- The save folder gets only `.wid` + `.wii` or `.bin` + `.ini`, and what is chosen in Settings, *Storage*: `_acq.json` with all details (`storage.save_details`, off by default) and the `.h5` copy. **Wherever this document says that something is in `_acq.json`, it is only saved if that is on.** Without it the program still shows mouse (two-photon, from `_rois.json`), frame counts and blank frames; session details, devices, changes during a recording, the frames of each depth and the full result of the frame check are then kept nowhere.
- Everything else about a recording (`_frames.csv`, `_stim.csv`, `_opto.yaml`, calibration, `_rois.json` with its images, snapshots) is in `records_folder`, in subfolders of 1000 stack IDs (`engine/files.py`), so it is found from the name of a movie, also if the movie was moved.
- `_framelog.csv` (`storage.frame_details`, off by default, on in `newrig.empty`; `engine/framelog.py`): a row for each saved frame. Writer threads only append a note to a list; a thread of its own makes the rows and writes them every 0.5 s. Two-photon: the acquisition process sends number, end and lost scans of its frames in batches, and the engine joins them with the time-stamped answers of the devices (`Link.readings`, `twophoton/framedetails.py`). Widefield: in the camera process (`recorder.FrameDetails`). Fiber recordings have the times of every image in `_aux.h5`. `framelog.add_table` puts it into an open NWB file as `TimeIntervals`.
- While a recording runs, Python's search for unused objects is off in the camera processes, and online compression leaves the disk alone for 10 s whenever more than 4 frames wait.
- After Stop or at the end, a camera that still writes waiting frames says so four times a second. The engine gives up a camera only after 15 s without a word, and closing the program waits for the files.
- Only what a setup needs is loaded: the drivers of its devices, the opto and calibration pages with `hardware.opto`, the compression with online compression, the FPbase search when it is opened (`tests/test_recording_first.py`).
- Every device has a simulated version with the same interface.

## Setups, devices and drivers

*Code:* `rigs.py`, `drivers/`

- Merged in this order, later wins: `DEFAULTS` → `rigs/<setup>/rig.yaml` → the lab's private settings, one file per computer with sections for its parts (`read_private`; see [Private settings](../lab-config.md)) → `settings.yaml` and `session.yaml` (or the profile) → the settings of the device in use from `devices/`. Exception: `laser.max_power_mw` is the lower one.
- **The setups of the Keller lab** are in `keller-lab-setups/`, divided like the folder `pyris` of a lab-config. Their place for the program stays `rigs/<setup>/`: `config.shipped` gives the file that is read, `config.rig_files` lists both folders. A file in `rigs/` wins, and everything that is saved goes to `rigs/<setup>/`.
- **Enforced settings** (`enforced.py`, section `enforce` of the lab-config, [for users](../enforced-settings.md)):
  - Entered last, in `config.apply_lab`, and listed in `cfg["_enforced"]` and `cfg["_lab_formats"]`. By these lists `labformats.fixed` locks inputs, and profiles leave them out.
  - `enforced.allow` refuses every change in `save_overrides`, and before that wherever a change counts at once. A device file still says what its device is.
  - Limits (`AT_MOST`, `AT_LEAST`, `RANGES`) are not locked: the stricter of two counts (`within`). A new limit is entered there.
  - What windows change by themselves is in `enforced.CHOSEN` and cannot be enforced. A new section of that kind is added there.
- **Setups as a zip for another laboratory** (`engine/setupzip.py`, `gui/share_dialog.py`, [for users](../sharing-setups.md)):
  - Two lists, `SHARED` and `STAYS`, name every section of the settings. `tests/test_setupzip.py` fails until a new section is in one of them.
  - Within a shared section, ports, serial numbers, folders and measured values are taken out by name, and every text by what an address looks like. The same is done again with a file that comes in.
  - It becomes a setup made in the start window that nobody has confirmed, so with simulated devices.
- **Signed lab-config** (optional, [for users](../signed-lab-config.md)):
  - `lab_signing.py`: Ed25519, lists of admins that sign each other. `lab_admin.py`: what an admin does.
  - `lab_trust.py`: the list that only an administrator of the computer can change. If it exists, signatures are checked.
  - `lab_shared.py` takes over only what is signed and not older. `config.private_folder()` is then the last signed version, told to all processes by an environment variable.
  - The administrator's file also fixes the folder of lab-config (`config.FIXED`). Then `shared.json` and `LAB_CONFIG`, which every user can change, do not count, and a settings file outside `rigs/` opens only with simulated devices.
  - The version in use is checked again before a setup opens (`lab_shared.look_again`).
  - A missing or wrong signature never keeps a setup from recording: the administrator's file holds a whole signed version.
- `drivers.connect` opens a device where it lives (camera and board in their processes, the laser in the engine) and reports which one it is; the engine then applies the same settings, so both sides plan with the same numbers.
- `Driver.check_identity` compares the device's own name with `match` before anything is set on it.
- `auto` never ends in a simulated device. A laser that is missing is a `MissingLaser`, which refuses everything.
- The NI board is taken under another name than `board.device` only when its model is defined (`match`) and it is the only one of that model: the outputs of another board may belong to another program.
- An LED with `driver` in the rig file has a current source that is set over USB (`engine/led.py`, `drivers/led/dc22.py`). After the board has opened (its lines are low): output off, TTL mode, `current_percent` of the lower one of the LED's own limit and the limit set in the source, output on, everything read back. Not the DC22's MOD mode: there the voltage sets the current (2 A/V), so the board's 5 V would give the full limit.
- Before each live view and recording the source is read again. Another mode is put right; a current changed with the knob stays, with a warning. If it does not answer, that start is refused once; then it counts as set by hand. While something runs it is never asked. Its state is saved as `led_sources` in `_acq.json`. When the program closes, its output goes off.
- COM ports are not probed. Only a port whose USB description names the laser is opened.
- `hardware.usual_camera` (with `camera: auto`): tried first; its sensor is used for planning until a camera has answered, and for the simulated one. Every camera file sets the same keys (tested), or they go back to the defaults, so nothing of the last camera is left.
- The NI board is refused at the start if it cannot play digital lines from a hardware clock (`do_max_rate`).
- Two cameras of different models are reported as an error: the timing is computed for one sensor.
- `rig.engine` chooses engine and window (`ENGINES` in `rigs.py`), so another kind of setup does not touch this engine.
- Settings that a device brings along are not stored in profiles and do not make a profile "changed".
- **Untested devices** (`Device.words`, `drivers.untested`): without `tried: true` in its file a real device is called "untested" where it is chosen or listed. If a setup uses one, the startup checklist gets a line for it and the log a warning. The line stops nothing. Simulated devices are never in it.
- **Thorlabs cameras** (`drivers/camera/thorlabs.py`): own calls of the maker's library, because those of pylablib need numba. The same checks (`drivers/checked_camera.py`).
- **Basler and FLIR for imaging** (`drivers/camera/genicam.py`, on `drivers/genicam.py`, which the behaviour cameras use too): FLIR puts its 12 bits at the upper end of 16. They are moved down, and every image is checked for bits below them, so that nothing is lost and no calculation in the camera goes unseen.
- **`sensor.bits`**: how many bits of a pixel the camera uses, 16 for most. `pixel_bits(cfg)` takes the chosen modes into account. `Bits_per_pixel` is in the `.wii` only if there are fewer than 16.
- **Shutters** (`sensor.shutter`): `rolling`, `global`, `reset` (`engine/timing.py`). `Schedule.first_ticks` and `last_ticks` are the times from the first to the last row at the start and at the end of the exposure. The check of the light goes through every start and, with a global reset, every length of a row.
- **pco.edge 5.5 with Camera Link**: `raw_columns` refuses a region that would come compressed, and the driver looks for the table (`get_active_lookup_table`) after arming and after the start of the recording, because pco's driver may choose it only then.
- **Time per row of a pco camera**: the one that the camera says is taken only within 5 % of the one in its file. It is made for light sheets, and could be that of another speed.
- Camera, light sources and laser can be changed in Settings (from `drivers.choices` and `devices("led")`, never a list of its own). An LED is replaced at its place in `leds` and keeps its line, so that the length of the list never changes. What belonged to one camera or laser only (serial number, cooling, trigger delay, name, wavelength, port) is cleared with it.
- A setup made in the window for setups (`rig.made_in_pyris`) does not start its hardware when a device of the user's settings lacks an entry (`newrig.refusal`), and never falls back to simulated ones. One that is not the checked device is named in the log.
- **What a device needs** (`drivers/needs.py`): other devices, settings and rates that a chosen device needs and the setup does not have, told in a window at the choice, below the device and on the last page. See [What a device needs from the others](../developing.md#what-a-device-needs-from-the-others).
- **Only hardware of this lab** (`drivers/lab_devices.py`): what the page Devices offers at first, from the lab-config. A filter only; nothing about a lab is in pyRIS. See [Show only the hardware of your lab](../lab-config.md#show-only-the-hardware-of-your-lab).
- **Recommended computer** (`engine/computer.py`): cores, memory and disk for the chosen devices, shown on the page Devices of the window for a new setup beside what this computer has, and written into `TODO.md`. It never refuses anything. Rules and sources: [Which computer](../new-setup.md#which-computer).

### First use of an untested device

(`engine/firstuse.py`, `drivers/checks.yaml`, `gui/firstuse_window.py`)

`drivers.connect()` gives a stage, manipulator, laser or power control without `tried: true` a `first_use` limit before it is opened. The base classes ask it at each order and refuse, never clip, what is above `most` of the checks that have not worked yet. The answers count for one state of the driver: its code, its wiring and its scales. The window sends nothing to a device but Stop. See [Untested devices](../devices.md#untested-devices).

### Stages on a COM port

(`drivers/serial_stage.py`)

Motor numbers, travel and counts per µm have to be entered, else the port is not opened. If a move is refused or an answer is missing, all axes are stopped. None is ever sent home from here. `ZERO_BY_HAND`: can somebody give the controller a new zero at its panel? Then the zero has to lie away from the travel, as with the MCM5000 (`zero_too_near`). It is false only where the maker's manual rules it out (MPC-200, MCM3000, KDC101, Zaber).

### Hamamatsu and Andor cameras

(`drivers/pylablib_camera.py`)

Each value is read back after it was set. A region, exposure or frame rate that the camera cannot do is refused instead of taking the nearest one, and so is a camera that reads more slowly than the settings say, because then the light of one channel would fall into the images of the other. The counter starts at 1 in each recording; with Hamamatsu it has the gaps that the stamp of the camera shows. Andor's driver does not say which images are gone when its memory is full: the recording ends with an error then.

### Modes of a camera

(`sensor.modes` in its file, `sensor.chosen` in the settings)

Each mode is a set of sensor settings that takes the place of the usual ones (`config.sensor(cfg)`); planning, drivers, windows and files all read them there. A choice can also be a number with its limits (gain). The driver sets the mode, reads it back, and refuses to start if the camera did not take it. `OF_ONE_CAMERA` in `drivers/__init__.py` goes back to the defaults when another camera is applied.

### Details and limits

(`drivers/details.py`, `gui/device_details.py`)

Of every device, in the window for a new setup on hover, below the choice and in a window of their own. They come from its file in `devices/`, the `note` of its driver and, for NI boards, `drivers/ni_models.py`. Nothing is refused because of them. How they are written: [Details and limits of a device](../developing.md#details-and-limits-of-a-device).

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

pco.edge 4.2 CLHS (fibre optic): as the Camera Link version, with 9.68 µs per row, region steps 16 x 1, no symmetry needed, 274 instead of 272 MHz. The driver takes the pixel rate of the camera nearest to the one in `devices/`, within 2 %.

Prime 95B: rules from FiberQuest's tests: port 0, speed 1, gain 1 is the only 16 bit mode; speed 0 has 12 bit with three gains (chosen as a mode, never tried; other models: the fastest entry of PyVCAM's table with these bits and this gain, the slowest one with `speed: slow`, and a run is prepared at the start to ask for the time per row: a Kinetix has two readouts with 16 bit, one of them 16 times slower); clearing "Never"; ask the camera nothing but frames while it runs (its readout time, asked then, ends the run); all filters in the camera off, or no start.

### Several setups on one computer

*Code:* `gui/units_window.py`

- `rigs/<setup>/<unit>/rig.yaml` is merged over `rigs/<setup>/rig.yaml`. Everything that a setup keeps (settings, session, profiles, optics) is in the unit's folder.
- One `Engine` and one `MainWindow` per unit, all in one program: with one unit that fails, the others run on. The engine knows nothing of units, except `other_needs`: the space that running recordings of the others will still take.
- Stack IDs come from the same folder as those of all other setups ([Stack IDs](files.md#stack-ids)).
- Record in the overview checks every ticked unit first (devices, timing, space on shared drives together) and starts all or none. The runs are started one after the other; the boards have no common clock.
- Copy settings: `MainWindow.acquire_settings` / `use_acquire_settings`. To all ticked units or none: refused if one is recording or has another sensor, camera or LEDs. One step can be undone.
- Moving regions (`MainWindow.begin_region_move`, `end_region_move`, `timing.move_roi`): meanwhile the region is the whole sensor and Live runs with the same light per row at the rate that is then possible. The box keeps its size and goes to the nearest place that the camera accepts. Recording, another page, another copy or closing ends it with the boxes where they are.
- The last line of a tile is the footer of the unit in short: progress bar, frames written, dropped, queue.
- Contrast (limits, gamma, auto) is handed over between the overview and the page of a unit when the tab changes.
- Optics and Settings are built when they are opened for the first time (`Later` in `gui/later.py`, the same in a window with one setup): every unit has them, and most are never looked at. `window.optics` and `window.settings` build them too, so code that runs while the window opens asks `optics_place.made` first. New pages that show nothing by themselves should be added in the same way.
- With hardware, the program does not start if two units have the same camera serial number (or none) or the same board.

### Several kinds of recording in one setup

*Code:* `gui/mixed_window.py`, `engine/lightpath.py`

- A further kind is a part of the setup: `rigs/<setup>/<engine>/rig.yaml`, not merged with that of the setup. The part says itself how it goes with it, so the rig file of the setup needs no change: `rig: {page: imaging|aux}`, a page of its window (`streams.named`), or `rig: {beside: shared|separate}`, a window beside it (`Rig.beside`, `Rig.programs`). `newrig.placing` decides which.
- What is beside has the stack ID folder, mouse folder and save folder of the setup (`config.read_rig`). On separate paths it writes its stack ID for listeners into a file of its own, `<name>-<part>.json`, so that nobody reads the number of the other recording.
- Shared path: each engine asks `other_light()` before anything shines, scans or detects (`_require_light`), and refuses with the reason. The other one answers with `light_in_use`. A light or PMT that was just switched on counts for `lightpath.ANSWER_S`, until its device has told. What is not said, or misspelt, is shared. Such a part cannot be opened alone, because then nothing would keep the other one dark.
- With hardware, the program does not start if two of them have the same line, port or camera (`catalogue.clashes`).
- Boards for cells and electrodes without imaging: the first one of the setup has `started_by: here`, the others `trigger` (`newrig.tell_boards_apart`, which also gives each its own `file_ending`). They read its stack ID in the file `current_stack_id_file` that they share. Simulated ones have no wire: `EphysEngine(main=...)` gives them level and stack ID of the first one. *Record* on the Overview presses only that of the Main.
- Which imaging a page follows: `ephys/host.Host` holds the engines of all of them (`among`) and the one it follows now. Each imaging calls `Host.begins` through `before_start`, before its start trigger rises, so the page never guesses from what is running. With `either` a page that is busy stays with its imaging. The choice is `follows: {<setup of the page>: either | <name>}` in the settings of the setup. `engine.told` says whether the newest stack ID was written: if not, the page gets none, rather than that of a recording it has not seen.
- A second one of a kind is the folder `<kind>-2` (to 9), `config.kind_of`; its name is `rig: {called: ...}` (`rigs.program_words`). `rigs.beside_problems` refuses the hardware of two that choose from the same cameras without serial numbers.

## What is in the pyRIS folder

*Code:* `engine/cleanup.py`, `gui/clean_up.py`

- `look` counts the files of each kind (`KINDS`); a folder with no line of its own is counted under *Recordings and other files*. It takes seconds, so it runs in a thread.
- `delete` takes only what has the name of a log file of pyRIS, or of a folder made by `helpers.scratch`, and only of a process that has ended. So a new kind of data is safe without a line in this file. Every folder for temporary files has to be made with `helpers.scratch`, whose name holds the number of the process.
- Links are neither followed nor counted. Both stop at the next file when a recording begins, here, in another pyRIS or after a crash of its program (`alone.running`).
- Nothing is deleted without a press of the button. `tell` looks once, a minute after the start, and says so above `MUCH_GB`.

## Speed

*Code:* `tools/performance.py`

- Compares two versions on one computer, in turns, with simulated devices: the start of the program (logo, choice of user, window), opening the windows, live images, Find reference, writing files, data viewer, and memory. Times of different computers cannot be compared, only the versions that were measured in one run.
- A time is the shortest of three rounds. Much slower means by over a quarter and by over 0.15 s, 1 ms or 25 MB; it is measured six more times before it is reported.
- `--since` measures a fixed older version too (`SINCE`), so that small losses which add up over many merges are seen.
- GitHub runs it in the merge queue, with `--since`. If something is much slower than `master` the merge waits for a person (CLAUDE.md). A loss against the fixed version is only reported.
- After the merge, `.github/workflows/speed-note.yml` writes the table as a comment on the pull request and adds it to the branch `speed-history` (`tools/speed_note.py`): all values in `history.csv`, and in its `README.md` the change of each merge against the fixed version.

## Test coverage

*Code:* `.github/workflows/coverage.yml`

- Once a night, if `master` has changed, GitHub runs all tests on Windows and Linux with coverage.py and joins both: a line counts as covered if a test ran it on one of the two. It is a workflow of its own, so that the merge queue does not get slower. No merge depends on the result.
- The branch `coverage` has the result (`tools/coverage_note.py`): the percentage per folder and the files with most lines left in its `README.md`, every night in `history.csv`. The page of the run has a report with every line (`coverage-lines`).
- Lines in processes that pyRIS starts count too. A process that is killed writes nothing, so the true value is a little higher.
- Linux draws the virtual reality without a graphics card (extra `vr-screen`). `engine/vr/scene.py` is left out: it runs only on the card, never in Python.
- Low values are expected for `drivers/`: the tests have only simulated devices. A covered line was run, which does not mean that its result was checked.
- By hand: `uv run --group coverage --extra digitizer-ni-flexrio --extra behaviour-camera coverage run tools/part_of_tests.py 1/1`, then `coverage combine` and `coverage report`.
