# Two-photon: scan and recording

Design, and the reasons for it: processes, mirrors, digitizers, layers, stimulation, files, safety. Part of the [specification](../specification.md).

**On this page:** [Processes](#processes) · [The recording comes first](#the-recording-comes-first) · [Clock](#clock) · [MEMS mirror](#mems-mirror) · [Two galvos](#two-galvos) · [Lasers for three photons](#lasers-for-three-photons) · [AlazarTech digitizer](#alazartech-digitizer) · [Averaging of lines and frames](#averaging-of-lines-and-frames) · [The resonant scanner stays on](#the-resonant-scanner-stays-on) · [Start of a scan](#start-of-a-scan) · [Full field only](#full-field-only) · [Flyback](#flyback) · [Proportions of the image](#proportions-of-the-image) · [Channels that are recorded](#channels-that-are-recorded) · [Flip of the view](#flip-of-the-view) · [Piezo](#piezo) · [FPGA card](#fpga-card) · [Phase offset](#phase-offset) · [What is recorded](#what-is-recorded) · [Opto stimulation](#opto-stimulation) · [Monitor flicker](#monitor-flicker) · [Second line](#second-line) · [A scan head for the opto laser](#a-scan-head-for-the-opto-laser) · [The imaging laser switched with the mirrors](#the-imaging-laser-switched-with-the-mirrors) · [Holographic stimulation](#holographic-stimulation) · [Optics](#optics) · [Names of the PMTs](#names-of-the-pmts) · [Files](#files) · [Safety](#safety) · [To check on the rig](#to-check-on-the-rig)

*Code:* `engine/twophoton/`, `gui/twophoton/`

## Processes

The scanner and the digitizer are in a process of their own (`worker.py`): digitizer, queue, writer thread, file. The display gets copies. Slow devices (PMTs, imaging laser, laser power, stage, opto laser) have a thread each (`link.py`).

## The recording comes first

The loop of that process only reads a frame, puts it into the queue of the writer and hands a reference to the display thread; it waits for neither. When more than 0.5 s of frames (and more than 6) wait to be read or written, live images and traces pause until this has been over for 0.5 s, and go on at half the rate (`Display.offer`). If it happens again within 10 s, the pause is twice as long, up to 5 s. So a disk that takes 0.1 to 0.2 s for a write now and then does not stop them; until 28 December 2026 more than 6 frames stopped them for 5 s. The log file notes each pause and the most frames that waited (`TIME`), and the traces have a gap where values are missing. The data viewer waits too. Python's search for unused memory is off while a recording runs. Up to 4 GB may wait for the disk. After Stop, and when the program is closed, all frames that wait are written first. 750 x 400 pixels, 2 channels at 60 Hz are 72 MB/s. Time per frame on 1 core of a server, of 16.7 ms: conversion of the FPGA data 0.8 ms, writing 0.3 ms, reference sum 0.4 ms. Tested in the simulation in real time for 40 s with 40 ROIs, overlay, changing pages with the data viewer, and all cores busy: no frame lost, at most 2 waited, and every 7th frame compared bit by bit with what the digitizer had given. A slow disk and Stop with frames waiting: `tests/test_twophoton_faults.py`. Not tested: the FPGA card, whose buffer holds `digitizer.buffer_s` (2 s; rig4: 13.5 s). The card writes into that buffer by DMA (`FIFO 5772` of the bitfile, target to host), and a loop does nothing but read it frame by frame and pass the frame on, as in the LabVIEW program. While a scan runs nothing slow may be done in that loop: an image test that turned the PMTs on between two reads ended with a full buffer (rig4, 2026-12-23). The reason is not proven: the PMTs answered within 10 ms in the next run. The NI board is now asked for problems 10 times a second, not for every frame.

## Clock

The resonant scanner gives the line, the FPGA counts lines and gives one pulse per line, and this clocks the y galvo and the piezo. Lines are recorded in both directions: lines/s = 2 x resonance. 750 x 400 pixels are 60 Hz at 12 kHz (both setups; 15 Hz for each of 4 piezo layers) and 40 Hz at 8 kHz. `scan.resonance_hz` is the only value to change for the other scanner.

## MEMS mirror

(`scan.mirrors: mems`; `mems.py`, `lens.py`, `drivers/scanner/ni_mems.py`; for new setups only, never run on hardware)

Also lines in both directions, so files, display and ROIs are the same.

- *Clock.* The board plays the sine of the fast axis and samples the PMTs from one clock; there is no line pulse. Half a period is a whole number of samples, so the real frequency is the next one that the clock can do, and it must lie in `mems.min_hz` to `max_hz`.
- *Pixels.* Samples are sorted into pixels of equal width by the cosine of the mirror (`mems.edges`) and averaged. `mems.fill` is the used share of a line.
- *No jumps.* A thread writes the samples `mems.ahead_s` ahead, so that start and stop are ramps and the lens can move during a scan. It has no part in the timing.
- *Lens.* `lens.curve` turns µm into volts. It is the axis z_fine, and `acquisition.plane_um` apart are the planes. Nobody has to take control of it (`Stage.can_be_lens`): no control box moves it, and it has no zero that could change.
- *Lens that the board does not play* (`lens.played: false`, `drivers/stage/varioptic_lens.py`, UCLA 2P Miniscope): only the axis z_fine, one plane. The same adapter switches the amplifier of the mirror (`mems.enabled_by_lens`). Two places of the array that the devices share keep the beam from standing still: `mirror_zero` (scanner at 0 V, no scan) must be there before the amplifier goes on or off, and without `mirror_on` no scan starts and a running one ends, shutter first.
- *Silicon detectors* (`drivers/detector/hamamatsu_c11204.py`): the gain in % is a voltage between `detectors.*.lowest_v` and `highest_v` at 25 °C. It is sent for the present temperature with every reading of the state, because the supply corrects only a voltage that it stores.
- *Rate of the inputs.* The outputs have a quarter of it (`mems.PER_OUTPUT`) and can do 3.33 MS/s. So 12.5 MS/s is the most, also with an NI PXIe-6386.
- *Distortion* (`distortion.py`, `gridslide.py`, `gui/twophoton/distortion_page.py`). `find_crossings` looks for the grid at any turn, `fit` gives µm as a polynomial of the place in the image; between two focuses the coefficients are interpolated. Only copies for the screen are corrected (`Correction.image`), in the GUI process. `engine.regions` are on the image that is shown; `regions_now` gives the pixels of the raw image, so traces never use corrected images. Kept in `distortion.yaml` beside the rig file, with the settings of the mirror for which it holds; `Distortion.block` goes into the `.ini`.

## Two galvos

(`scan.mirrors: galvo_galvo`; no setup of the lab has them, `scan.mirror_types` refuses them on rig2-2p and rig4-2p)

`ScanPlan` stays one of lines in both directions, so files, display, ROIs and data viewer are the same. Never run on hardware.

- *Clock.* The board is the clock: one sample of the outputs per pixel (`scan.pixel_waveforms`, `ni_galvos`), and a whole number of samples of the inputs per pixel (`ni_analog`), both divided from the same clock of the board. The outputs wait for the start trigger of the inputs. A rate that the board can only come near to is refused, because the image would drift.
- *Waveforms.* x is even while pixels are recorded and turns with an even acceleration in `scan.turn_us`; it goes beyond the field by a quarter of the turn, in pixels. y moves to the next line during the turn. The number of lines played is always even, so that the loop has no jump.
- *Lag.* `scan.mirror_lag_us` takes the place of `digitizer.start_delay`, and `samples_per_pixel` and `sample_rate_mhz` follow from the time for a pixel (`acquisition.pixel_us`, or `scan.pixel_us` until one is chosen; the engine sends them with each scan to the acquisition process) (`scan.set_timing`). Phase offset, turn-round light of the opto laser and calibration of its scan head then work as with a resonant mirror.
- *Shutter.* It opens once the board has given samples (`Scanner.moving`), during the first frame. The frames that began before are left out like those of `dark_ms`, and the opto pulses are moved by as many lines.
- *Opto pulses* have one sample per pixel on the clock of the outputs (`PixelPulseOutput`), without counters.
- *Numbers in the file* are the mean of the samples of a pixel in steps of the board (16 bit), with the sign of `digitizer.polarity`.
- *Recorded turns* (`scan.turn_recorded_percent`, 80 at most). `edge_px` of the plan is the part of a turn on each side that is recorded. The outer pixels then lie on the parabola of the turn (`pixel_at`): the samples are put where the mirror was, each pixel is the mean of its own. The mirror and `pixel_at` use the same curve, so no image is straightened afterwards.

## Lasers for three photons

For users: [Three-photon imaging](../three-photon.md). For new setups, never run on hardware.

- *The laser as clock* (`digitizer.clock: laser`, `ni_laser_clock.py`). The first counter makes one tick after each pulse (`clock_delay_us`, retriggerable, steps of 10 ns). It is the sample clock of the outputs, one sample for each pulse, and of the inputs (`ni_analog`) or the trigger of the card (`alazar_pulses`). It is started last (`Scanner.go`), so its first tick finds everything armed, and sample n belongs to place n of the mirrors. The second counter counts the pulses: 0.2 s before the scan (1 % off: refused), then every 5 ms in a thread. After 30 ms without a pulse it calls `lost`, which closes the shutter at once.
- *AlazarTech* (`alazar_pulses.py`). A record for each tick. A pulse is the mean of the samples with the light minus the mean of those before it, and full scale if one of them is at the end of the range. A record that does not fit between two pulses is refused. `samples.py` makes images of the numbers, for the NI inputs as well.
- *Energy of a pulse* (`devices.pulse_nj`, `check_pulse`). mW / MHz, divided by the share of the time with light while the power was measured (`lit_share`: a modulator that is dark in the turns makes the mean smaller than what a pixel gets). The limits `power.max_pulse_nj` and `max_focus_nj` hold wherever `max_power_mw` does (`check_light`), and for stimulation with the imaging beam. Without a measured power there is no light. With the laser as clock, `max_pulse_nj` has to be entered.
- *At the focus*: times exp(-depth / `imaging_laser.attenuation_um`), with the surface as somebody set it (`engine.set_surface`; not saved). Unknown surface: depth 0. If the stage goes up and the limit is passed by a tenth, the scan stops.

**Two stage controllers** (`drivers/two_stages.py`, `stage.z_device`). `TwoStages` is one `Stage` made of two: fine z goes to the second. Stop goes to both, z first. If one of them moves without an order, both are stopped. Each part keeps its own checks for *Take control*, and of the limits for the first use the stricter one holds for both.

## AlazarTech digitizer

(`drivers/digitizer/alazar.py`; for new setups, never run on hardware)

The card has no program of its own, so the line clock comes from the scanner's board: `ticks` of `ni_resonant.py`, two per pulse of the resonant scanner, 0.495 of its measured period apart, because the counter has to be ready again before the next pulse. It starts after the card is armed, so record 0 and the first sample of the galvo belong together. One record holds both lines of a period; the pixels are cut out in `_pixels`, half a (measured) period apart. Refused: another `line_clock_in` than that counter, an odd number of lines, and a record that leaves less than `alazar.rearm_samples` until the next trigger. If the card cannot be stopped, its buffers stay in memory, because it may still write into them. `flicker.calculated` adds `alazar.delay_us`.

## Averaging of lines and frames

(`scan.averages`, `worker.Averager`)

`ScanPlan.line_average` scans are one line of the image, `frame_average` frames of a layer one frame. Files, display, traces, opto log and all numbers of frames count what is saved; `swept_lines`, `scan_rate_hz` and `look_rate_hz` what the scanner makes. The digitizer reads frames of `swept_lines` lines, so the program of the FPGA card stays the same; y galvo and piezo get one value for each swept line. The loop adds in whole numbers (int32) and rounds once. If the digitizer lost some scans, their frame is the mean of the others and the program says how many such frames there are; a frame of which nothing came is a lost one. Find reference and the size of a pixel use frames before they are averaged; the PSF page and the calibration of the opto scan head average nothing. `averaging.lines` and `averaging.frames` switch it off for a setup, whatever `acquisition` says; then plan, waveforms and `.ini` are the same as without this function. Never run on hardware.

## The resonant scanner stays on

The first scan turns it on; it goes off when the program closes, not between scans. So the animal does not hear when a scan starts, and the scanner is warm. Its exact frequency depends on the temperature and changes for minutes after it was turned on. *Resonant scanner* in Settings, Scanner, below its amplitude, turns it on before the first scan, and off (not while images are taken or the monitor flickers), and says for how long it has been on.

## Start of a scan

The first frame has come 1.94 s after the start of the FPGA card (rig4, 2026-12-23, two bitfiles), and until then the y galvo most likely gets no line pulse. The beam must not stand on one line of the sample, so the shutter opens when the first frame has come. 
- **A recording** saves every frame from the first one on, so its first image belongs to the first movement of the y galvo in the auxiliary file, which is where the analysis takes the images to begin. The two or three frames that began before the shutter was open are therefore dark. They are not shown, and `recording.dark_at_start` in `_acq.json` has their number.
- **A live view** leaves out the frames of the first `digitizer.dark_ms` (rig4: 100 ms, in whole rounds of layers), and moves the opto pulses by as many lines.

(Iris opens the shutter 1.5 s after the start, before the first line.) How to shorten the 1.9 s is open: a smaller `startup_delay`, or a card that runs on between scans.

## A scan for each file

(`scanner.restart_for_each_file`, on for rig2-2p and rig4-2p; `worker.Run`)

The shutter line is the start signal of the auxiliary recorder, so it cannot fall between two files while images are taken. A time series in several files therefore stops after each file: shutter closed, galvo parked, card stopped, the resonant scanner stays on. Then the scan starts as at the beginning, which takes about 2 s with the FPGA card.

- The galvo rests for at least `Run.REST_S` (1.2 s): the auxiliary file begins 1 s before the shutter opens, and a movement of the galvo in that second would be taken for the first images.
- Once the shutter is closed, the file with the running stack ID names the next file as a recording of its own.
- If the next stack ID is not known when a file ends, the scan goes on in the same file; one that comes later is not used. A start that fails is tried once more.
- **Without a pause stay** z series, recordings with opto pulses of this computer or with lifetimes (their times count from the start of the scan), and those that another program divides into files.

Never run on hardware.

## Full field only

With `scan.regions: false` (rig2-2p and rig4-2p) `make_plan` gives the full field whatever `acquisition.roi` says, so an old region in a user profile has no effect, and the Imaging page has no Region panel. Everything below about regions holds for `scan.regions: true`. ROIs drawn for the traces, and older recordings of a region in the data viewer, do not depend on it.

## Flyback

In the first `scan.flyback_lines` lines of every frame the y galvo returns. The `.bin` has them, as in the present program; display, data viewer, ROI files and reference images do not (`ScanPlan.shown`, `BinMovie.skip`). Files without `pyris.flyback_lines` are shown whole. The galvo follows its voltage late (rig4: 4 lines), so the voltage of every line is given `scanner.galvo_delay_lines` earlier; otherwise the first lines after the flyback still show the way back.

The user can show them above the image (`ImagePanel.offer_flyback`, off at every start, on Imaging and Data viewer): only the frame that is drawn and the field of the view change (`ScanPanel.place`, `PlaybackPage._place`). Places keep their coordinates, contrast and thumbnail follow the image without these lines (`show_frame(skip=...)`). Sizes that are named (`750 x 400 px`) are those of the raw frames, never those of the image shown.

## Proportions of the image

The scanned field (750 x 400 pixels) is taken as a square. The lines of the flyback are not shown, so the full image (750 x 386) is lower than wide by their share: 3.5 % for 14 of 400 lines. This holds in live view, data viewer, thumbnails and the overlay of the reference; a smaller region keeps the same proportions (`ScanPlan.aspect`, `ImagePanel.set_aspect`). It is only how it looks: files, snapshots and ROI coordinates stay in pixels. A circle is drawn round on the screen, so in pixels it is wider than high (`Region.aspect`).

## Channels that are recorded

The ticks above the images set `TwoPhotonEngine.saved_channels`. `start_recording` copies it into the job, so all files of a recording have the same channels; the digitizer always reads all, and `Writer` writes those of `part["channels"]`. A channel without the tick is shown with words above its image (`ImagePanel.set_mark`), side by side with the others also if *Overlay* is on, without the last frame, its histogram and the traces once no new ones come (`_clear_unsaved`), and has no `.bin`, no `.ini` and no reference image; `_acq.json` names it in `channels_not_recorded`. *Find reference* then compares only the channels that the reference has. No channel ticked: a recording without images. The scan runs all the same, since the shutter line of the FPGA is the start trigger.

## Flip of the view

`display.flip_x` and `flip_y` (Settings, Image view) mirror how the images of all PMTs are shown, for a microscope whose image comes out mirrored. Both PMTs flip together, as they come from the same scan. It is done in the view alone (`ImagePanel.set_flip` turns the axes of the view round), so ROIs, imaging region, opto targets and clicks keep their pixels of the scan, and a go-to or the laser goes to the same place as before. Thumbnail and data viewer are flipped with it, and so are the map of the saved locations and the arrows for x, y and rotation: "right" is to the right on the screen. The curves and sections of the PSF page keep the axes of the scan. Nothing that is saved is flipped: `.bin`, ROI and reference files, snapshots. The words "View flipped" stand above each image, and the `.ini` notes it (`pyris.view_only_flip_x`, `pyris.view_only_flip_y`).

## Piezo

1 to 4 layers (n). `acquisition.piezo_movement: steady` (default, decided 2026-12-26: less vibration and distortion, and the tilt is smaller than that of the cortical surface): it moves from the offset at a speed of amplitude per round, and goes back in the last `piezo.retrace_lines` lines of the last layer, as Iris does on rig4 (`AO_LineFrame.vi`). It gets to offset + amplitude x (1 - retrace_lines / lines of the round), which has to be inside `piezo.limit_v`. `steps`: it stands still at each layer and moves there in the first `retrace_lines` lines of each frame. Both have layer k (from 0) at offset + amplitude x (k + 0.5) / n, for the steady movement in the middle of the frame, so they can be compared at the same depths. With one layer it is off and stands at the offset; it also goes back there after a stop. `piezo.um_per_v`, measured, gives the distance of the layers in µm and, with `piezo.more_volts`, counts against the travel of fine z. `piezo.um_per_v_estimate` is only shown in the Piezo panel, as an estimate; the files then say "not measured". The movement is saved (`pyris.piezo_movement` in the `.ini`, `_acq.json`). That the piezo follows its voltage a little late is not corrected.

## FPGA card

The values that belong to a bitfile are in `devices/ni5772-*.yaml` with its signature; another bitfile is refused. They were read from the source of Iris (r289, June 2020; for rig4 the files of its PC). On the card of rig4, dark frames came at 60.12 per second (2026-12-23, 60 expected); no image was taken yet. The numbers of the FIFO are divided by `digitizer.data_scaling` (1000, as in Iris) and rounded to 16 bit; larger ones become 32767. In those dark frames most numbers were 2000 to 30000 before the division, so without it even noise is cut off. The program counts in cycles of the 200 MHz data clock of the 5772, each with 4 values of the 800 MS/s; these cycles are the "samples" of `start_delay`, `samples_per_pixel` and the phase offset. 4 of them are a pixel, so 750 pixels take 15.0 µs. That fits the start delay of 2512 (12.6 µs): the image is then in the middle of the 41.7 µs of a line. Both channels are always sent, one 32 bit number each, in turn. `tests/test_twophoton_fpga.py` compares the driver with the real bitfiles if `PYRIS_BITFILES` names their folder (they are not in this repository).

## Phase offset

Samples added to `digitizer.start_delay`. One sample more moves the lines of one direction to the left and those of the other to the right, so the two are 2 / `samples_per_pixel` pixels further apart. *Measure phase* compares every second line with the mean of its neighbours (`scan.line_shift`) and refuses if they are not alike. Before that the lines are smoothed over 5 pixels and their mean over 51 is taken away: with brightness that changes slowly along the lines, and is not quite the same in both directions, the shift came out wrong by some tenths of a pixel. It can change in live view, not during a recording. The `.ini` has the sum in `CRS.startdelay` and the offset in `pyris.line_offset`.

`twophoton/lines.py` uses the same comparison twice more, for the screen only:

- **In live view** `PhaseWatch` adds up 15 images every 10 s and compares their lines in a thread of its own. The window says so after two measurements above 0.5 pixels that agree, and never while something is recorded.
- **In the Data viewer** the `Player` measures one shift per recording in the thread that also calculates the medians (20 moments of 30 images; the first and the second half must agree within 0.4 pixels, otherwise nothing is moved), gives way to a recording, and moves each direction by half of it in the thread that reads the images. A file is left alone if its lines were averaged or if its frames have an odd number of lines, because the directions then change places in every frame.

## What is recorded

(`acquisition.py`)

A list of segments, each a number of rounds at one depth (a round: one frame of each piezo layer). A thread moves the stage and sets power and gain; then the acquisition process saves the wanted number of frames, counted by frame number, after `zseries.settle_frames` frames. Nothing is timed by a sleep. Compensation: power exponential between start and stop, gain linear. Power and gain that would leave their limits are refused before the start.

## Opto stimulation

(`opto.py`, `gui/twophoton/opto_page.py`)

The table and the plan files are those of the widefield setups ([Opto stimulation](stimulation.md#opto-stimulation)): start time, pulse width, frequency, number of pulses, power, repeats. Time series only; during a z series the stage moves. Every time is a line number of the scanner, counted from the first line of the recording (42 µs at 12 kHz).

- The gate is one digital line of the scanner's board, clocked by the same line pulses as the galvo (`ni_resonant.PulseOutput`). A long recording does not fit into the buffer of the board; a thread fills it 8 s ahead. If it fails, the line goes low and the recording ends.
- *Light only while the scanner turns round* (on by default, as in the lab's papers, for example [eLife 85111](https://doi.org/10.7554/eLife.85111)): in each line the light is on from the last pixel to the first one of the next line, less `scanner.turn_margin_us` on both sides. At 12 kHz the image takes 15.0 of 41.7 µs, so 24.7 µs or 59 % remain, and the mean power during a pulse is 59 % of the set one. The window is computed from `digitizer.start_delay`, `samples_per_pixel` and `sample_rate_mhz`; it has not been measured. Two counters place it, because it lasts beyond the next line pulse.
- One power per recording, set over USB before the start; more than `laser.max_power_mw` is refused. Emission goes on before the start, with the gate low, and off when the run has ended.
- The image is the max projection of the last 3 s (or the mean, or the live frame) of both channels on top of each other: their pseudocolours add up, and each has its own contrast (`ImagePanel.lay_over`). One channel alone can be chosen.
- *Test event* plays one event 1 s after the start of a live view. Nothing is saved.
- Files: `_stim.csv` (each pulse: times from the first line of that file, frame and line from 0, as they are in the `.bin`), `_opto.yaml` (the plan), and `opto` in `_acq.json`. A recording of several files has a `_stim.csv` for each.
- The plan is not kept for the next start, nor in a profile.

## Monitor flicker

(`flicker.py`, `ni_resonant.MonitorOutput`, `gui/twophoton/flicker_panel.py`)

The successor of the plugin `MonitorFlickerer` of Iris (r289). The light of the monitor in front of the animal reaches the PMTs, so the monitor is dark while pixels are recorded and lit while the resonant scanner turns round.

- One period of the resonant scanner has two lines. After its pulse the monitor is lit, dark, lit, dark for the four times in `flicker.timing_us` (whole µs), then lit until the next pulse. Times that do not end 2 µs before it are refused, because the counter would miss the pulse.
- How it is played: a counter, started anew by every pulse on `flicker.clock_in`, gives one tick per µs; a digital output takes the next sample of the pattern at each tick, from the memory of the board. Before the first start the pulses are counted for 0.2 s and refused when they are not one per period.
- What is known of Iris: the names of its controls, its help text and its settings files; the block diagram was not read. That high is lit, and the order of the times, follow from these: 0, 9, 18, 23, 20 µs of rig 2 (the first one, a shift, was always 0 and is left out) put both dark times on the pixels that `digitizer.start_delay` gives (12.6 to 27.6 µs, and 41.7 µs later).
- *Calculate* takes the times from the start delay, with `flicker.margin_us` on both sides, and takes for granted that the pulse of the period comes together with the one of its first line. Used as long as none were entered. New times are kept with the setup (`settings.yaml`).
- It is off at every start and is switched on by hand. It goes on between the scans, so that the animal sees no change of brightness when one starts; therefore it turns the resonant scanner on. The monitor is lit when the program closes. If it fails during a recording, the recording goes on, with a message.
- *Dark* keeps the monitor dark all the time. Mode and times are in `at_start.monitor_flicker` of `_acq.json`, later changes in `changes`.
- Not together with opto pulses of pyRIS: an X series board has one timing engine for digital outputs, and `PulseOutput` uses it.

## Second line

(`flicker.second_line`)

As `monitor.flickerer.DO2` of Iris: it flickers with the monitor and goes on when the monitor is *Dark*, so that a gate behind it keeps the light of the opto laser out of the pixels when the auxiliary computer gives the pulses (`opto_from: aux`). The gate works only while *Flicker* or *Dark* is on: with the monitor lit all the time the line is high. *Dark* then needs the resonant scanner as well.

## A scan head for the opto laser

(`hardware.opto_scan_head`, none now)

Without it the laser lights the whole field and an event with targets is refused. With it the page has the targets of the widefield setups, on the two-photon image or made from the ROIs, in pixels of the full field, and sequences of them. Expansion and checks are `engine/opto.expand`, with lines as ticks. This works in the simulation. On a real one two analog outputs (`drivers/ni_aim.py`) follow `Pulses.galvo_t`, `galvo_v` on the line clock. They are on a second board (`galvo.device`), because all analog outputs of a board share one clock; with galvos for imaging the clock is that of the pixels (`scanner.pixel_clock_out`). A third output sets a Pockels cell or AOM (`laser.power_control: analog`, driver `modulated`), so each event has its own power (`Pulses.mw`). `laser.gate` says what makes the pulses: the TTL line, with the modulator at its level at most 1 ms before, or the modulator alone, in whole lines, and then without light only in the turn-round. A thread fills the buffer 4 s ahead; if it falls behind or no clock comes for 0.3 s, the outputs are written directly: no light, parked. No hardware has been tried.

## The imaging laser switched with the mirrors

(`power.timed`, `beam.py`; no hardware tried)

Two galvos: the modulator is one more channel of the analog output task of the scanner, one sample per pixel (`beam.Waves`). Resonant: one sample per line on a second board, clocked by the line pulse at `power.clock_in` (`drivers/ni_light.py`, `beam.lit`). `ni_light.Fed` gives the samples `power.ahead_s` (time series: `ahead_recording_s`) before they are played, takes power and second power from the shared world, and says as `power_at` from which sample on a new power holds. If it falls behind, all outputs go dark.

- *Two lasers in turn* (`second_laser`, `acquisition.lasers`): `ScanPlan.lasers` is 2, and `layers` counts each depth twice; `depths` is the number of piezo layers.
- *Imaging beam as stimulation laser* (`laser.beam: imaging`, driver `imaging_beam`): `Pulses.visit` has the times in pixels: leave, light, back. The scan position goes on counting, and the beam comes back to where the scan is. `on` and `off` are the lines that the light touches. `_stim.csv` has `dark_from_s` and `dark_to_s` besides.
- *Gates of PMTs* (`gate.py`): lines in the digital output task of the opto line, closed `gate_before_us` before each pulse until `gate_after_us` after it.

## Holographic stimulation

(`hardware.slm`, `slm.py`, `drivers/slm/`; no hardware tried)

`Pulses.patterns` has one `Pattern` for each different group of targets, `which` says the pattern of each pulse. The phase comes from the weighted Gerchberg-Saxton method on 40,000 of the pixels, in smaller and smaller steps (whole ones do not converge for two or three spots of different strength); the places are µm that follow from the wavelength, `slm.focal_mm` and `pitch_um`. The power of the laser is chosen so that the strongest target gets what was entered.

- *Changes*: the SLM has no part in the timing. The scan process (`Keeper`) says in the shared world as `slm_wanted` which pattern is next, 10 ms after the last light of the one before. A thread of the main process (`Shower`) writes it and says so in `slm_shown` after `slm.settle_ms`. When the board gets the samples of a pulse (`slm.ahead_s` before they are played), the Keeper lets it through only if its own pattern is in `slm_shown`; what was decided once holds for the whole pulse. So a slow or lost SLM, or a program that hangs, gives dark pulses, never light at wrong places.
- *Dark time*: at least `ahead_s` + 0.21 s + `write_ms` + `settle_ms` between two different patterns, else the plan is refused.
- *An SLM as a screen* (`monitor.py`): a process of its own draws with GLFW and OpenGL over its screen, reads the framebuffer back and compares every pixel. The packages are those of the VR.
- *Calibration*: as below, with µm of the hologram in place of volts, in `slm.calibration_file`; each mark is a pattern of its own.

Its calibration (`head.py`, *Calibrate...* on the page) gives volts for pixels of the full two-photon field. The method of 7 does not work here: a PMT has no image of where the opto beam is, it sees its light at every pixel. So the opto laser writes marks:

1. A thin fluorescent slide is in focus. In one live run the opto laser bleaches `galvo.grid` x `galvo.grid` spots, one after the other (`mark_ms`, `mark_power_mw`), and before and after each the mean of `mark_average` frames is taken. All of it is on the line clock.
2. The spot is the centroid of what became darker between the two means. Spots that the edge of the image cuts, or that are lost in the noise, are left out. At least 6 are needed.
3. Volts are fitted to places (`engine/calibration.py`). The error is that of each spot when the others predict it. More than `tolerance_um`: refused, the earlier calibration stays.
4. Five more spots at other places are aimed at with the new calibration. How far off they are is what the page shows.

*Check aim* bleaches a spot at the centre of every target (without targets at five places) and shows how far each is off, as crosses on the image. The file `galvo.calibration_file` lies beside the rig file (`..._simulated` for the simulation) and says which scan settings it was made with; after a change of these, targets are refused until the next calibration. In the simulation the spots are 0.1 µm off with 5 x 5 spots and 30 frames. On a microscope it has not been tried. It holds for one depth, one wavelength and one objective. For a two-photon laser on a scan head the same spots work; beams of different wavelengths need not have the same focus in z, which this does not measure.

## Optics

(`optics.py`, `gui/twophoton/optics_page.py`, `lightpath.py`)

Spectra, filters, FPbase and `optics.yaml` are those of 6b. The light path is its own: the laser passes the primary dichroic, which reflects the emission (`main_use: transmit` for the other way round); then the infrared blocker, the splitter and one emission filter per PMT (`camera_paths`, numbered like the PMTs). Excitation is read from the two-photon spectrum at the wavelength of the laser, or at `imaging_nm` to plan with; this never sets the laser. Crosstalk assumes equal brightness and expression. Built in are only two-photon peaks that were found published (EGFP, tdTomato, mCherry: [Drobizhev 2011](https://doi.org/10.1038/nmeth.1596); YFP: [Ricard 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC6119111); red calcium indicators, about 1040 nm: [Dana 2016](https://elifesciences.org/articles/12727); GCaMP6: the 940 nm it is imaged at) with a rough width; others say that there is no spectrum until one comes from FPbase or a CSV with a column `2p`. With `imaging_laser.photons: 3` the page takes the column `3p`, else it says at which wavelengths papers have used the dye (`_THREEPHOTON` in `engine/optics.py`): a guessed width would be wrong there. More than OD 8 is not promised for filters in a row. The filters of the example set-up are not those of the microscopes.

## Names of the PMTs

`detectors[k].name` and in brackets `channels[k].suffix`, which ends the file names: letters, digits and `-`, and every PMT its own (`settings.check_channels`), or two files would have the same name.

## Files

(`binfile.py`)

`.bin`: two int16 (lines, pixels), then the frames as int16, little endian, line by line; one file per channel, piezo layers in turn. `.ini`: the keys of the present program, plus `pyris.*`, then the settings of the scan as a block `pyris.scan.*` (`binfile.scan_block`). It has no `[section]` line, because `readini.m` stops at a line without `=`; what was there before is unchanged. A z series has `FPGA.framesperzstep` and `FPGA.framesperlayer`: calliope needs both (`docs/files.md`). A lost frame is written as a blank one, noted at once in a temporary file in `lost_frames_folder`, and listed in `_frames.csv` when the file is complete; then the temporary file is deleted, also if there was none. If the acquisition process ends unexpectedly, the engine makes `_frames.csv` from it. After a recording with lost frames a window warns of it, without holding up the next one. `_acq.json` has all settings, which frames were recorded at which depth, and every change of power or gain. `_rois.json` has the position of the stage and its saved locations (its `rois` are empty since the drawn ones are only for the screen; those in older files are passed over); `_ref_*.png` are the mean of the file (z series: of its middle depth), 16 bit, negative values 0.

## Safety

On stop, error and close: shutter closed first; the beam moves on until the blade is closed (`scanner.shutter_open_ms`), then the y galvo is parked; the resonant scanner goes off only on close. A step that fails does not keep the others from being done (`devices.do_all`). On close also: laser shutter closed, power 0, PMTs off with gain 0, opto laser off, stage stopped. PMTs stay off at the start.

What can fail, and what then happens (`tests/test_twophoton_faults.py`):

| Fault | What happens |
|---|---|
| No image for `scanner.no_frames_s` (3 s), for example because the resonance or its trigger stopped | the scan ends, shutter closed, files valid |
| The galvo task or the pulses of the opto laser stop on the board | the same |
| The buffer of the FPGA card is full | the same: later pixels would be at wrong places |
| Lost frames | written as blank ones, and left out of the reference image of their layer |
| The acquisition process dies | laser shutter closed, scanner parked by the program; `_acq.json` is written from what is in the files |
| The program dies | a recording goes on to its planned end ([Safety](safety.md#safety)), a live view or a z series ends within 1 s with the shutter closed. Then PMTs, power, imaging laser and opto laser are switched off by `engine/guard.py` |
| The live images fail | the recording goes on without them |
| A device does not answer for 2 s | it counts as not connected; *Connect all* on the Devices page opens it again |
| The opto laser does not answer at the start | no recording, no stack ID is used up |
| The disk hangs at the end of the program | light, power and PMTs are switched off first; after 30 s without a sign the process is ended |

The highest power in mW holds for the present wavelength, for the one the laser is tuning to, and for the measured ones between them. A recording does not start while a go-to is still under way, and a z series is over only when the stage is back.

## To check on the rig

`keller-lab-setups/rigs/rig2-2p/TODO.md`, `keller-lab-setups/rigs/rig4-2p/TODO.md`.
