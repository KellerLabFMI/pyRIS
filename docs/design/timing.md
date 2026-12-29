# Timing

Design, and the reasons for it: the board as the only clock, frames, LEDs, cameras without a trigger input. Part of the [specification](../specification.md).

**On this page:** [Timing](#timing) · [Channels](#channels) · [Rigs without opto stimulation or a second camera](#rigs-without-opto-stimulation-or-a-second-camera) · [Cooling of the cameras](#cooling-of-the-cameras)

## Timing

*Code:* `engine/timing.py`

All times are ticks of the board sample clock (default 100 kHz, 10 µs). One cycle = one frame per camera.

Rolling shutter: `readout = ceil(rows/2) x line_time` (the edge 4.2 reads both sensor halves in parallel, outer rows first (manual 6.1); for a ROI that is not centred the larger half counts; line time 9.76 µs in fast scan, read from the camera at start). The exposure starts on the camera's line clock, up to one line time after the trigger. All rows expose together only in `[readout + one line, exposure]` after the trigger. A camera accepts the next trigger after `max(exposure, readout) + overhead`, or after `exposure + readout + overhead` if it cannot expose while it reads out (`sensor.readout_overlap: false`, Prime 95B); in the table below read max(exp, readout) that way.

| Mode | Camera B trigger | LED of each camera | Shortest cycle |
|---|---|---|---|
| simultaneous | with camera A | continuous, or only in the all-rows window | max(exp, readout) + overhead |
| minimal crosstalk | half a cycle after A | on for exactly exp, in the all-rows window; camera exposure = exp + readout + one line | 2 x (exp + readout + one line + guard) |
| sequential | when camera A's last row has finished, plus the guard | guard before its camera starts, until that camera's last row has finished; then the next LED at once; camera exposure = exp | 2 x (guard + exp + readout + one line) |

Sequential: one LED takes over from the other at the same clock tick, so the sample is never dark during a run. No row of any camera exposes from that tick until the guard is over. The guard counts as at least `led_limits.settle_us`. The first LED switches on one guard before the first trigger (the preroll is made long enough), and no LED comes on again after the last frame. Same rate and same light per row as minimal crosstalk, but the sample is lit for guard + exp + readout per frame instead of exp. `Illumination` in the .wii is `full`. With `blank_laser_during_led` a stimulation plan is refused, because no laser pulse would come out.

No LED artifacts in the image, in any alternating mode. Minimal crosstalk ("global" in the .wii): the whole LED pulse, both edges included, lies inside every row's exposure, so all rows integrate the identical pulse (a flash, as the pco manual recommends for rolling shutter). Sequential ("full"): rows start one after the other while the LED is on, so the LED is switched on one guard before the first row starts and off after the last row ends; no row contains an LED edge (`timing.led_edges_inside_rows`, checked for every schedule). This relies on the LED output being steady while on; minimal crosstalk does not.

Acquisition-active output (`board.acquisition_active_line`, default port0/line5): high from the first camera trigger until the last frame of the last camera has been read out, then low. It is low during Live (unless `acquisition_active_in_live`), calibration, after Stop and after any error.

pyRIS start trigger out (`board.recording_trigger_line`, default port0/line6), for an auxiliary program that records along (the start signal on the line shared with the auxiliary computer; no other program may drive that line): up at the first camera trigger of a recording, down when its last frame has been read out. In a recording of several files it goes down `recording_trigger_gap_ms` (10 ms) before the first trigger of the next file and up again at that trigger, so there is one rising edge per file. Frames continue through the gap: the last 10 ms of a file fall in it. It is part of the board's sample-exact waveform, never up in Live, and down after Stop and after any error. After Stop there is one file less than planned, so the auxiliary program should end on the falling edge, not on a count. `_acq.json` keeps the line and the gap.

`exp` (the exposure setting, `acquisition.exposure_ms`) is the LED light every row integrates per frame. In minimal crosstalk the LED is on for exactly `exp`, so the sample is lit for 9 ms and every row integrates those 9 ms; the camera's own exposure time is derived (`exp + readout + one line`) so that a window with all rows exposing exists for any ROI. In sequential mode the camera exposure is `exp` and the LED stays on for guard + `exp` + readout. (Minimal crosstalk had a second setting that worked like sequential; it was removed on 2026-12-22. `acquisition.illumination` in older settings is ignored.) The .wii `ExpTime` and `Exposure_ms` are `exp`; `Camera_exposure_ms` is the camera setting. In minimal-crosstalk and sequential mode no row of a camera is exposing while the other LED is on, and every row gets the same light. Every schedule is checked row by row against the LED windows before it is played (`timing.row_light`), and refused if any row would differ (also tested in `tests/test_timing.py` with the trigger jitter). Further limits: LED pulse rate ≤ `led_limits.max_rate_hz` (1 kHz), LED on and off times ≥ 100 µs.

Enforce: with "exposure" the frame rate is set to the highest that fits; with "frame rate" the exposure is set to the longest that fits. The cycle is a whole number of ticks, so the frame rate shown is the exact rate played.

ROI: drawn in sensor pixels, then grown to the pco steps (x step 4, y step 2, times binning) and kept symmetric about the sensor middle (dual readout on Camera Link). Binning does not shorten the readout.

### Cameras without a trigger input

*Code:* `board.frames_started_by: camera`

Everywhere except on rig1-wf-2c the cameras have no trigger cable and run at their own rate (told on 24 December 2026). Two clocks that are not the same cannot be kept together by a plan, so here the camera starts each frame and the board follows it. It is the exception to "the board is the only clock": the light within a frame is still timed by the board, in hardware.

- Each rising edge of the camera's exposure output (`board.camera_exposure_in`, a PFI input) starts a counter that gives as many ticks as the LED pattern of one frame has samples. They clock the digital lines; between two bursts the lines hold their state. No software is between an exposure and its light. Burst k has the pattern of the k-th frame (`waveforms.ExposureClocked`), so LEDs that take turns do so from exposure to exposure. A pattern ends at least 0.1 ms and 1 % of the period before the next exposure is due.
- The board gets ready first, then the camera starts (`Engine._start_run`): exposure 0 meets the pattern of channel 0.
- A second counter notes the time of every exposure on the board's 100 kHz clock. `exposure_log.ExposureFollower` says from it which LED each exposure of the camera had. An exposure that the board did not see is dark: its frame is left out and a blank one stands in its place. After it the LEDs are one frame late, and the log says so: the channels do not swap. The same for frames lost on the way (the image counter of the camera, which starts at 1) and for a pulse before the camera runs.
- The last column of the frames csv (written if frames were lost), `exposure_tick`, is the start of the exposure on the board's clock. The frame rate in the .wii is the one that the camera says it has; the planned, the told and the measured period are in `_acq.json` (`board.camera_period_s`).
- The run ends with an error if the camera is faster than the patterns, if patterns and exposures do not agree in number, or if frames come but no exposure signal does (then no LED was on).
- pco: auto sequence; the delay is set until the camera's own frame period is the planned one. Prime 95B: it cannot wait between frames, so its exposure fills the rest of the period, which does not change the light.
- One LED that stays on (simultaneous, continuous) also works without the exposure output. The time of a frame on the board's clock is then not known, and the drop of the start trigger between two files is only as exact as the two clocks agree. The start trigger rises before the first frame, because the board starts before the camera.
- Boards without a clock for their digital lines (USB-6001, USB-6009; `Board.clocked` is false, asked from the board when it opens) can do only that: one LED that stays on, and the start signal. The computer sets these lines (`Board._play_by_software`), so this is not "the board is the only clock" either, and no frame depends on it: the LED is on before the camera starts and stays on until it has all its frames. The start signal may move by some milliseconds; no drop of it is left out or shorter than planned. Only the lines that are entered become outputs. An LED that is switched with the frames is refused there, never set by software: a late change would put the light of the wrong LED into a frame.
- **The board of an Aux computer switches the LEDs** (`board.leds_by: listener`, only with frames started by the camera), if the board of the Main has no clock. No wire and no message between the computers decides about a light: the exposure output of the camera goes to the Aux computer's board, and its counters do the rest.
  - Settings of the Aux computer: `led_switch` (recorder and VR controller), device `hardware.led_switch`. A process of its own (`ledswitch.switch_worker`) holds the board, so neither the window nor the recorder can delay it.
  - Two LEDs take all four counters of an X Series board (`drivers/led_switch/ni.py`), because its only clock for digital outputs belongs to the stimulation. Counter 0 makes two short pulses for each exposure, counter 1 counts them and turns its output over once per exposure, counter 2 lights the first LED when that rises and counter 3 the second when it falls. One LED that stays on is a static line.
  - The two computers talk through small files in the shared folder of the Main, beside the running stack ID (folder `..._leds`): what the Main asks for, and what the Aux computer answers. The Main asks before each run and starts the camera only after "armed". Without an answer imaging is refused with the reason, and nothing is written. During a recording nothing is sent that a light waits for: a slow or lost network changes nothing.
  - Frames go to their channels by the camera's own image counter (`FrameAssigner.by_count`): image k belongs to channel k % 2. The Aux computer samples the exposure output and copies of both LED signals at 20 kHz (`ledswitch.Watch`) and compares the light of every exposure with that rule. An exposure without its light is told once during the recording, and stands in the result and in `_acq.json` (`board.leds_seen_by_listener`). It changes no frame and ends no recording.
  - The Aux computer switches the LEDs off when the Main says so. An LED that stays on also goes off if no exposure came for 5 s (60 s before the first one). Its window asks before it closes while the LEDs are in use, and a restarted Aux computer never lights an LED for an old request.
  - With simulated devices the simulated board of the Main stands for both computers.
- Refused, with the reason: sequential (its LED must be on before the exposure starts), two cameras, a switched LED without the exposure output, opto stimulation and galvo calibration (timed by the board's triggers).

## Channels

*Code:* `engine/timing.py`, `engine/engine.py`

A channel is one camera plus one LED and is saved as one `.wid`/`.wii` pair. `acquisition.channel_mode`:

- `separate`: one channel per camera (the original dual-camera set-up), file suffix from the camera.
- `single`: one camera and one LED.
- `multiplexed`: one camera, two LEDs alternating frame by frame. The board triggers the camera once per channel per cycle (`cycle / n` apart) and the LEDs follow the chosen mode (minimal crosstalk; simultaneous is refused). The camera process sends frame `i` to channel `i % n`, each into its own file named by the LED's `suffix`. This relies on the camera being armed before the first trigger, so the engine waits for "armed" in live view too. A dropped frame shows as a gap in the camera counter (`_frames.csv`) and would shift the assignment, so check the counters after a multiplexed recording. The rate limit adds `n x (max(exposure, readout) + overhead)` for the one camera. Both channels go through the same emission filter: it must pass both emissions, and each channel also collects what its LED excites in the other fluorophore; the Optics tab quantifies this.

## Rigs without opto stimulation or a second camera

- `hardware.opto: false`: no laser is opened (`NoLaser`), the stimulation plan is ignored, the module Opto of the Stimulation page and the page Calibration are hidden, and the board uses no analog output: the digital outputs run on their own sample clock (`do/SampleClock`), which the exposure counters then use too. A board without analog outputs is enough.
- `hardware.opto_from`: where the stimulation line of the laser is. `imaging` (preset): on the board that runs the imaging, played by pyRIS. `aux`: on the board of the auxiliary computer. pyRIS then does the same as with `opto: false`, also in the two-photon engine: it opens neither laser nor galvos, drives no line of theirs, and plays no pulses. The controls of the laser are hidden and only the Stimulation page says where to control it; the Optics page still counts the laser. `opto_from` is in `_acq.json`; the times of the pulses are only in the file of the auxiliary recorder. The other modules have the same choice in `stim_lines` (6d).
- **More than two cameras** (`newrig.set_cameras`): `cameras`, `board.camera_trigger_lines` and `board.camera_exposure_in` get as many entries, `exposure_counters` up to four. Nothing in the engine or the timing counts to two; more wired exposure outputs than counters are refused at the start. The state of LEDs beyond the second one is behind the places of the cameras in `engine.static_state` (`config.light_places`). In the optics a camera path has its first splitter as before and those behind it in `more`; `optics.splitters` gives all, `splitter_order` the order for the drawing. From four images on they are in two rows.
- `cameras[i].installed: false`: no process is started for that camera and no channel offers it. Camera numbers stay as they are. One camera can still record two LEDs multiplexed; there is one display per LED at least.
- An installed device that does not open is not fatal: it is reported, the rest is usable, Connect all on the Devices page tries again, and a run that needs it is refused with its name.

## Cooling of the cameras

*Code:* `engine/camera.py`, `gui/cooling_panel.py`

`Camera.cooling()` says what the camera has and can (`fans`, `range_c` or `setpoints_c`); what it does not answer is left out and not shown. `cool()` applies `fan_speed` and `temperature_c` of `cameras` when the camera is opened; a refusal is told and never stops a recording. The camera is only asked between runs: with PVCAM a question during an acquisition can end it. The temperature at the start of a fiber recording is in its `_config.h5`.
