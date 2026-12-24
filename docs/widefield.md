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
  then the space left on the drive of the save folder, and below it the MB/s that all programs together write there. Cameras with
  folders on other drives add a column for each drive, up to four. A value turns red at 90 % of the whole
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

![Acquire while recording](screenshots/acquire_rec.png)
![Playback with regions and traces](screenshots/playback.png)
![Playback as ΔF/F images](screenshots/playback_dff.png)
![A problem stays until acknowledged](screenshots/problem.png)
![Recordings](screenshots/recordings.png)
![Devices](screenshots/devices.png)
![Settings](screenshots/settings_1_cameras.png)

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

![Four setups](screenshots/four_setups.png)
![Moving the regions](screenshots/four_setups_move.png)
![One of them](screenshots/four_setups_one.png)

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
