# Ephys

Design, and the reasons for it: patch clamp, electrodes, closed loop, micromanipulators. Part of the [specification](../specification.md).

**On this page:** [Process](#process) · [Two speeds](#two-speeds) · [What made it slow before](#what-made-it-slow-before) · [Less live view](#less-live-view) · [Detectors without a rule](#detectors-without-a-rule) · [Numbers of the units](#numbers-of-the-units) · [How the program waits for the samples](#how-the-program-waits-for-the-samples) · [One clock](#one-clock) · [What is recorded](#what-is-recorded) · [Movable tetrodes](#movable-tetrodes) · [Main and listener](#main-and-listener) · [Files of a long recording](#files-of-a-long-recording) · [The images of a recording that starts here](#the-images-of-a-recording-that-starts-here) · [The command to a cell when something fails](#the-command-to-a-cell-when-something-fails) · [Drawing the signals](#drawing-the-signals) · [An amplifier that tells its settings](#an-amplifier-that-tells-its-settings) · [MultiClamp 700B](#multiclamp-700b) · [Detectors](#detectors) · [Spike sorting](#spike-sorting) · [Around an event](#around-an-event) · [Electrodes](#electrodes) · [Stimulation through electrodes](#stimulation-through-electrodes) · [In line with the images](#in-line-with-the-images) · [The page Stimulation of the ephys program](#the-page-stimulation-of-the-ephys-program) · [Micromanipulator](#micromanipulator)

*Code:* `engine/ephys/`, `gui/ephys/`, `drivers/patch/`, `drivers/electrodes/`, `drivers/lines/`

Issue #116. Shreyas, 2026-12-24: all of ephys in pyRIS, no Open Ephys beside it, with its detectors and spike sorting written anew; patch clamp with recording, stimulation and the virtual reality in closed loop, on any NI board, whether or not an amplifier of Axon Instruments is there; planned for rig 4. The rest of this section are the choices made for that.

- **Each *Listen* begins the detectors anew** (`Core._build(anew=True)`), because it counts the samples from 0 again. Kept from before, they found nothing for as long as the last listening had lasted. Only the units of the spikes stay (`sorter`).
- **Lowest acceptable delay 0.5 ms** (`LOWEST_MS`): its blocks are 0.125 ms long, and with them the process of the board, its simulation included, needs nearly a whole processor of the computer that was measured. To be looked at again with the measurement on a real board.
- **What is left of the delay,** measured with a board that costs nothing and 1 ms asked for: 0.27 ms in which a block fills up, 0.10 ms until the operating system lets the program go on, 0.05 ms for the detectors. Faster code can change only the last of them.
- **Boards that send in blocks** get the size when listening starts (`at_once`, `EphysBoard.sends`). Their `now()` is the clock of the computer, compared with the samples that came quickest within the last one to two seconds (`CountedBoard._compare`), so the wait for a block is in the delays that are told.
- **Outputs are ready beforehand:** counters are stopped and the waveform of the first rule for the command is prepared again as soon as nothing runs (`Core._prepare`), so an answer has only to start them. A waveform that is given again keeps its task (`NiPatch.prepare`): to make one anew takes time in which nothing is read or answered.
- **The disk** has a thread and 1 GB of room. A write that fails is tried again every 0.5 s, from the first byte that is not in the file. If the room is used up, listening ends with a message; nothing is left out silently.
- **Raw data first** (issue #158): events, pulses and details are files of their own (`core._Lines`), and an error in a detector, the seal test or the sync pulse switches off that part only. Files that a dead process has left are completed (`oefile.repair`).
- **Commands** have a time until which the window waits. What starts something (`core.LATE`) is not done later, or ended again if it was on the way, so that no current and no recording begins that nobody expects. `_watch` says in the log where a call to a board stands still for 5 s.
- **Pulses** come from counters, prepared beforehand. So each output belongs to one rule that is on.
- **Several boards** each have an engine and a process of their own. `EphysPage.places` has all that belong to the setup, also those on the other computer.
- **Cutting and stack IDs** are those of the auxiliary recorder (`splitter.py`, `follower.py`). Started here, the Record button takes the place of the trigger channel.
- **Joined late** (`auxrec/follower.py`): how many rises there were is not known then. Between two rises the main program writes one number, long before the second one (if its file has `file_min`), so a number that is new just after a rise belongs to it.
- **Outputs:** 0 V before anything else when the board opens, at Stop and at the end. Holding values and the closed loop are never restored at the start of the program. Everything is checked against the limits before the board sees it, and refused, not cut off.
- **Numbers in the file:** 32000 for the input range, so that the little more that a board measures still fits. A gain cannot be changed during a recording: a file has one `bit_volts` for each channel.
- **Not known:** an empty sensitivity (`per_volt`, `pa_per_v`, `mv_per_v`) is refused with a real board. With the simulated one a usual value is taken.
- Not run with a real board: `keller-lab-setups/rigs/rig4-ephys/TODO.md`.

## Process

Reading, detecting and answering (`core.py`) are in a process of their own at high priority, so that the window cannot hold up the closed loop. The window gets the samples through shared memory and everything else as messages. If the process ends unexpectedly, that is told, with the warning that the command output may still have its last value, and Connect starts it again. If the program itself is gone, the process switches the outputs off and closes the files.

## Two speeds

(`Core.step`, `Core.catch_up`; issue #191)

Read, detect, answer with every block; display, seal test, cutting and the disk for `REST_S` (5 ms) at once, because each of these takes nearly as long for 8 samples as for 150. While the closed loop is on, a block is a quarter of the acceptable delay (`closed_loop.latency_ms`), else `block_ms`. Before each command the rest is done first, so a command always finds everything at the same sample. A program that is late reads all that waits, up to 20 ms (`EphysBoard.due`), so it catches up and loses nothing.

## What made it slow before

5 ms were read at once, so an event waited 2.5 ms on average. Smaller blocks alone did not help: the splitter copied all samples kept from before the start with every block, and SciPy's `sosfilt` takes 0.1 ms for a few samples. A short block is now filtered with one matrix, which the filter itself makes once for each block length (`detectors._Filter`, up to `SHORT` samples): the same values but for rounding, so the same events, and the detectors need half the time (phase of an oscillation 30 instead of 58 µs per block, spikes 20 instead of 32 µs). The process also has no garbage collection while it listens (`first_of_all`), a short time before a thread gives way (`SWITCH_S`), and on Windows the highest priority for the thread that reads.

## Less live view

(`drawing.py`, `gui/live_view.py`)

Once per second the core tells within which time 99 of 100 answers would begin (`reached_ms`: age of the oldest sample of a block once it was looked at, plus the median start of the output). Two values in a row above the acceptable delay take the view down one step, never up again in that state, because a try would cost late answers. If the boards alone need longer, nothing is taken away, as it would not help. What is not drawn is not copied either: the window tells the program of the images how many the screen needs (`LiveView.limit_images`, `limit_live`), and the camera processes copy no more than that, with the progress bar only the last image. Measured in five rounds with 419 MB/s: 0.82 instead of 0.92 ms.

## Detectors without a rule

(`Core._look_in_turn`) are fed after the answers, so many of them with each block that each has had all samples after `REST_S`. All of them with each block, eight tetrodes that are sorted beside a rule for something else, made half of the answers come after 0.9 instead of 0.4 ms: one tetrode needs 28 µs for 8 samples, but only 55 µs for 150. When a file ends, all of them look first, so that what they find is written into the file it belongs to.

## Numbers of the units

(`ephys/units.py`)

Counted twice from the same spikes, in the main program for the table (`EphysEngine.numbers_of_units`) and by the thread that writes for `_units.csv`, so the process of the board has no more to do than before. They begin at `Sorter.since`, the sample from which on spikes get a unit, and again when units are learned. The sorter keeps the waveforms of its newest 2000 spikes; one is sent only when it is asked for (`look_at_spike`). The signal around it comes from the memory for the display.

## How the program waits for the samples

*issue #244*

With blocks shorter than 1 ms the driver of an NI board looks for them again and again (`NiPatch._wait`, `WaitMode.YIELD`), as its other ways can take longer than such a block lasts. Longer blocks keep the usual way of the board, which needs less of the processor. A board may refuse the change while it samples; then nothing else changes. An XDAQ hands its samples over by itself. The simulated boards look at the clock for the last 0.7 ms on Windows (`drivers/simulated_clock.py`), where a sleep can last longer than a block.

## One clock

Inputs and command run on the sample clock of the inputs. The start of a waveform is given by software, so the program knows it to some milliseconds only. Its true sample is found afterwards in the recorded command (`protocol.locate`) and written to `_patch_ephys.json`. That needs the command as an input channel: `_ao0_vs_aognd`, a channel inside the board, or a cable.

## What is recorded

*issue #250*

`file_ending` is EEG, LFP or tetrode (`settings.RECORDED`), of a cell always patch. It decides the names of the files and which of the `save_folders` counts (`host.source_of`), nothing else; `host.called` has the word for it in the window. It can be changed while the board listens, but not in a recording. The process tells the ending of each file that it opens, so the name is right even if a trigger comes at that very moment. A tetrode is a detector for spikes with four channels.

## Movable tetrodes

(issue #534; `drive.py`)

The log belongs to the mouse, so it is in the mouse folder, one file for each day and setup. Entries are only ever added; one that was wrong is taken back by a later one, and the depth is always summed anew from all of them. So no computer overwrites what another one has entered, and a day that cannot be read is an error, not a wrong depth. Each entry has its way in µm, so the pitch of a screw is not applied to turns of before it. Files are written in threads. It is off unless `tetrode_drive.on` is set; the process that reads the board knows nothing of it.

## Main and listener

(`started_by`; issues #178 and #252; leader and follower in the code)

In an ephys setup `trigger` or `here`; in an imaging program empty, or the name of the ephys setup, read only by `gui/ephys/starter.py`. A board in the imaging program is always `trigger`. If it is main, the engine of the imaging calls `before_start` when all checks are done and the stack ID is told, and `EphysEngine.start_first` begins the recording by software (`Core.record(early=True)`). Once the trigger rises, `Core._take_over` moves `rise` there, so stimulation, pulse lists and `.oebin` are as if it had begun with the trigger. If the trigger does not come within `FIRST_S` after the imaging has stopped, the recording ends and says so. `EphysEngine.record()` with `trigger` is a recording of this board alone: it ends one sample before a rising trigger. With the board on the other computer, `engine/ephys/waiting.py` reads the shared file every 0.1 s, and the imaging gets the number with `start_recording(stack=…)`.

## Files of a long recording

*issue #222*

`series.Series` takes the next stack ID early, tells it to the listeners, and only then `Core.divide` has the file change. With `started_by: here` the start trigger goes low for `LOW_S` (10 ms), as that of the imaging between two files; a recording of this board alone changes at one exact sample. The splitter keeps the samples of the gap, so nothing is missing whatever times before and after are set, and a part that `follows` keeps the runner of the stimulation, the protocol that waits and the counts of the rules. A protocol that is to start with the recording counts from the first file.

## The images of a recording that starts here

(`images.Images`; issue #231)

"pyRIS start trigger in" is watched in this case, too. The rise closest to the start of a file is that of its images, whichever came first; less than 0.1 s of it is a wire that hangs free. `.oebin` gets it as soon as it is known, its end when the file ends. The next file begins `after_s` after that rise, not after the own one: between two files the trigger here is low for `LOW_S` and longer, the imaging does this within its last image, so the files of the two would drift apart by about 15 ms each. Lists of pulses count from the own start (`trace.Source.from_start`), `_events.csv` from the first sample of the file.

## The command to a cell when something fails

*issue #237*

It is at the holding value whenever nothing else is given. After an error of the board it goes there, not to 0 V (`PatchBoard.rest`), and `Engine._listen_again` opens the board again at once, then after 1, 5 and 20 s; seal test, protocol and closed loop stay off. A waveform that cannot be started leaves the holding value, not the place where the last one stood (`Core._play`). `Core._look_at_command` asks the board whether it still gives the waveform (`failed`): the memory of its output can run empty. Nothing of this ends a recording: a command that fails is told and noted in the details.

## Drawing the signals

(`gui/downsample.py`, `theme.signal_pen`; issue #199)

*Downsample to* gives the share of the samples, 1 % at first, but never fewer than one point for two pixels nor more than two for one; each point pair is the lowest and the highest value of its stretch. The lines are one pixel wide, because Qt has a quicker way for these: 40 traces take 20 ms for a picture instead of 400 ms, during which the window stood still.

## An amplifier that tells its settings

(`amplifier.py`, `drivers/amplifier/`)

Asked every 50 ms in a thread of the engine. What it tells takes the place of `per_volt`, `gain` and `input` of the two channels of the cell, and of `mode`, `pa_per_v` and `mv_per_v` of the command; the window cannot set them then. The outputs of a MultiClamp change places with the mode, so the core sorts the inputs by signal (`Core._scale`). A file has one `bit_volts`: during a recording the samples are multiplied and rounded instead, which only happens if a gain is changed, not with the mode alone. Samples that do not fit are cut off and reported as a problem of the recording.

## MultiClamp 700B

Messages of Windows to and from MultiClamp Commander ("Telegraph Interface" in the maker's documents), read only. The other way, the maker's library AxMultiClampMsg.dll, could also set the amplifier; not used. The hidden window is a real one, because windows only for messages do not get what is sent to all, such as the message that the Commander was started again.

## Detectors

(`detectors.py`) give the same events whatever the size of the blocks (tested). Filters look only at the past. *Phase*: the signal is multiplied by the middle frequency of the band and smoothed twice; the delay of the smoothing follows from the measured frequency and is taken out. Off by less than 8 degrees for 6.5 to 10 Hz in a band from 5 to 11 Hz (tested without noise). *Spikes*: noise from the median, on pieces of fixed length; dead time 1.5 ms, because the filter makes a small echo of a large spike until then. `begun` has the samples at which a spike crosses the threshold, for rules that do not ask for a unit.

## Spike sorting

(`sorting.py`)

Principal components of the first 500 waveforms, a mixture of normal distributions whose number is chosen by the Bayesian information criterion, groups without a gap between them joined. Waveforms are moved by parts of a sample first; without that, one cell made several units. Learning runs beside the reading, in a thread. Tested with two made-up cells on two electrodes: more than 98 % right.

## Around an event

(`around.py`)

The sums are kept, not the stretches, in the thread of the engine that hears the process, at most 20 ms at once ten times a second; what does not fit waits. A stretch is added 0.1 s after its end, because spikes are told only when their waveform is complete. If the memory no longer has the signal of an event, the view says how many were left out.

## Electrodes

Shreyas, 2026-12-24: the EEG recorded so far with Open Ephys and HACER-MAN has to stay the same as raw data; their old parts need not be built again.

- **One engine for both kinds.** `settings.kind(cfg)` says whether it is a cell (`patch`) or electrodes. Reading, detectors, closed loop, cutting and files are shared; what differs is the board, the left column and the views.
- **Same numbers as Open Ephys:** its program makes int16 from what the headstage sends, minus 32768 for electrodes and minus 35452 for the analog inputs, cut off at 32767. The driver gives those numbers directly, so nothing is computed twice.
- **Driver of the XDAQ** (`drivers/electrodes/xdaq.py`): through the maker's package `pyxdaq` 0.8 (MIT). Tried with the real package against an imitated device.
- **EEG or a cell leads a setup without imaging** (`shared.led_by_a_board`): the recorder and the camera beside it read the stack ID in the shared folder of this setup, as they do from an imaging. With simulated devices they follow it through `ephys/host.Led` in place of the wire.
- **Lost samples** (`drivers/counted.py`): the boards number their samples. Missing ones are filled with the last value and counted; a gap of more than 10 s ends listening with a message.
- **Reference** only in the window and for the detectors, never in the file: a mean that was taken off cannot be put back.
- **Sync pulse** (`sync.py`): high and low for a random time between 0.5 and 1 s, as measured in a recording made with HACER-MAN. It comes from the program, so its lengths go in steps of 5 ms. That does not matter, because both recorders see the same line.
- **No electrode:** an impedance above that of 30 pF (5.3 MΩ at 1000 Hz, `device.is_open`) is told as "as high as with nothing connected". Then only wires are left at the input, beside the chip's own 12 pF, which are 13 MΩ at 1 kHz (data sheet of the RHD2000).
- Not run with real boards: `keller-lab-setups/rigs/rig2-wf-1c/eeg/TODO.md`, `keller-lab-setups/rigs/xdaq-lfp/TODO.md`.

### Driver of the Open Ephys board

(`drivers/electrodes/openephys.py`, `drivers/oni.py`, `drivers/rhd2000.py`)

From the plugin "OE FPGA Acquisition Board" 0.2.7, through the maker's `liboni`. Checked by running the plugin's own C++ and this driver against one imitated board: identical samples in seven cases; the registers differ only where no recording is affected (light on the board, lines out, inputs that are not used).

### Drivers for Neuropixels

(issue #486; `drivers/neuropixels.py` with what they share, `drivers/neuropix.py` for imec's library, `drivers/electrodes/neuropixels_pxi.py`, `_onebox.py`, `_xdaq.py`)

The order of the steps and the maps of the electrodes follow the plugin of Open Ephys. imec's library is not in the repository, it is loaded from where Open Ephys has put it; the XDAQ goes through `pylibxdaq` (MIT), which `pyxdaq` brings. One probe is one board, because every headstage has its own clock; samples are numbered by the time that comes with each. Tried only against imitated libraries. No setup uses them, so nothing of them is loaded.

### Driver for SpikeGadgets

(issue #535; `drivers/electrodes/spikegadgets.py`)

Reads the Main Control Unit over Ethernet, as Trodes does, whose published source (GPL-3.0 or later) describes the protocol. Not through Trodes and its network interface, because that would put a second program between the board and the file, with a delay for the closed loop and possible losses that pyRIS cannot see. One UDP packet is one sample, so 30,000 of them come per second; they are taken in the thread that reads the board, out of 64 MB that the system keeps for it. The port is opened only at the network card that leads to the unit. Windows allows that although Trodes has the port at all cards, and tells neither, so pyRIS first asks Windows which program has the port (`drivers/udp_ports.py`), only while it connects. Tried only against an imitation: 1024 electrodes at 30 kHz for 20 s over the network interface of one Linux computer, none lost, with a fifth of one core. How long the head of a packet is depends on the headstage; the driver looks at some packets before it listens and refuses what does not fit. A damaged packet counts as lost and does not end the recording.

### The rest of the SpikeGadgets hardware

(issue #574; the bytes in `drivers/spikegadgets.py`, the USB socket as a driver of its own, `spikegadgets_usb.py`, which only replaces the connection)

Inputs 9 to 32 are channels of their own, because the column of digital lines in the file has 16 bits. Neuropixels probes are read as Trodes has set them: pyRIS sends them nothing, so it cannot set them wrongly. Pixie384 and Kodama have the chip of a probe 1.0 without a shank: their inputs are the channels of the chip, in the same order, and the number that Trodes uses goes into the description of the raw data. Impedances have no phase, because it is not known where the sine begins. Current: one pattern of the unit for each site, a train that ends by itself; the unit marks the samples in which current flows, which the same check follows as with the XDAQ. The unit does not confirm commands, so the pattern and the step are sent twice; at first all its memories are cleared, because a pattern that Trodes has left there would start together with ours; the stimulator is switched off when the unit is opened, at Stop and at the end. `spikegadgets.stimulate` is false until somebody has looked at the current. Tried only against an imitation.

### Intan, Blackrock, ONIX

(issue #634; `drivers/electrodes/intan_rhx.py`, `blackrock.py`, `onix.py`)

Intan goes through RHX and its TCP sockets, because that is the interface that the maker offers; the samples come in blocks of 128, which RHX numbers. Blackrock goes through `pycbsdk` (CereLink), which talks to the instrument without Central; its samples have a time and no number, so `CountedBoard.numbers` counts from time to time, as for ONIX. The digital port sends only changes: they are laid over the samples by their time, and the newest samples wait until the events that belong to them have come. ONIX uses liboni, as the acquisition board of Open Ephys does, with the driver for the PCI Express card. The voltage at its port is the one thing here that can destroy something: it needs the name of the headstage in the settings, stays between 3.3 and 10.8 V (what the search of the maker's software can come to), and goes to 0 whenever opening fails and at the end. Two headstages would be two clocks, so there is one. Taking its 160,000 frames per second (electrodes, digital and all analog inputs) needs about 0.3 of one core, measured with an imitated library. All three were tried only against imitations.

### Human EEG

(issue #664; `drivers/scalp.py`, `drivers/electrodes/brain_flow.py`, `lsl.py`, `brainvision_rda.py`; for users: `docs/human-eeg.md`)

An amplifier for human EEG gives volts and not the steps of a converter that are the same for all, so its samples stay 32-bit floating point numbers on the whole way, and `sample_format` in the `.oebin` says so (`oefile.format_of`; without it they are int16). `settings.of_person` decides by the inputs, `EEG1` and `AUX1`. BrainFlow, because one interface has the open amplifiers and many others; the Lab Streaming Layer, because the makers' programs speak it and stimulus programs send markers through it; Recorder directly, because its blocks are numbered and its markers have a sample. A gap is filled by the number of the packet, which goes from 0 to 255 for most; where the time says that more than one round is missing, the rounds are added. `EphysBoard.markers` gives events in words with their sample, counted from the start of listening. The files of BrainVision are written beside the `.dat` at the end (`brainvision.py`), not instead of it: they are text, and both descriptions fit the same samples.

### Stimuli for a participant

(issue #664; `engine/person/`, `drivers/person_screen/`, `drivers/person_sound/`; for users: `docs/human-eeg.md`)

A part of the electrodes' program and not the virtual reality of the mice: that one follows a ball and has no trials. `plan.py` makes the whole order with all times from one number (seed) before the first trial, so what is shown never waits for anything, and the files have it. A process of its own shows it (`show.py`); it ends by itself if pyRIS has crashed. The picture is one shader in Python (`field.py`), translated for the screen and for the browser of the headset; `plan.look` works out the same with numpy, for the picture in the window and to test the shader against. Sizes are angles, azimuth and elevation from the eye, not flat: at 25° a check drawn flat would be 20 % too large. The headset draws by its own clock and tells when; the offset of the clocks is that of the quickest answer of the last ones. No sound is given without a calibration, and none above the limit: refused, not made quieter. The settings cannot be changed while stimuli run, because the files have one set for each recording.

### Virtual reality for a participant

(issue #664; `engine/person/world.py`, `walk.py`, `way.py`)

The worlds are those of the mice: one shader (`engine/vr/scene.py`), with two more displays, `shape` 2 (flat screen, the ray of each pixel goes from the eye at the viewing distance through its place on the screen) and 3 (an eye of a headset, by the tangents of its field of view). `walk.Walk` draws everything by lot before the start: when a mismatch comes and which, gains, order, dots. `walk.Loop` makes each picture from that plan and from where the participant is. In the headset the same class runs in JavaScript (`headset.html`), because a way over the network with each picture would let the world lag behind the head; `tests/test_person_world.py` feeds both with the same steps and compares every number. A change in one needs the same in the other. The headset sends the way of the participant, a row per picture, and repeats what was not confirmed. Its times are put into the time of the recording at the end, by the events that both files have (`way.give_time`). In straight tunnels the gain is only for the way along them: a head that moves aside sees what a head sees. A run in the 2D tunnel begins in the direction in which the participant looks, other than for a mouse, which cannot turn round on the ball.

### View

(`view.py`, issue #233)

`Samples.picture` gives the columns that are chosen, less the reference, filtered (Butterworth, second order, looks only at the past) and reduced to the largest and smallest value of each stretch. It keeps the last picture and computes only what is new: 40 signals at 30 kHz over 5 s take 0.3 ms ten times a second, with a filter 1.1 ms. `Held` is a copy of the memory for the pause (57 s, 36 ms once), so the live signal can go on. All of this is in the process of the window; the one that reads the board knows nothing of it.

### Impedances

Listening stops, because the headstage needs other filters for them (XDAQ) or the board other lists of commands (Open Ephys board). There `openephys.impedances` does what the plugin does: the chip makes a sine that goes through one of three small capacitors to one electrode, and the size and phase of what is measured there give the impedance. At the end a short run with the usual list tells the chips to switch the current off. The formula (`rhd2000.impedance`) is the plugin's, with its corrections found by trying; compiled and run beside this one, it gave the same for 28 made-up electrodes.

### Shunts

(`rhd2000.shunts`, issue #311) need no measurement of their own, because the chips read all electrodes while one gets the current. The share of its voltage that is also at another electrode is Z / (R + Z), with Z the impedance of that other one and R the way between the two. So more than half means that the way between them has less impedance than the electrode itself. Neighbours in the tissue share a third at most, wires beside each other about a quarter. Two more things look like a shunt: the voltage that drops at the ground electrode is common to all electrodes in the tissue, which matters for an EEG with its few kΩ, and with a reference of its own it is seen at inputs without an electrode instead. So all is compared with the voltage of the tissue, which is taken from the electrodes that differ most from the one with the current. Tried on 16,000 computed networks (4 to 32 electrodes for LFP or EEG, 100 to 3000 Hz, with open inputs, wires, tissue and poor grounds): of the shunts with less than 30 % of the electrodes' impedance 99.8 % were found. 0.5 % of the networks had a pair that is not connected, all of them an EEG whose ground is worse than its electrodes.

## Stimulation through electrodes

Shreyas, 2026-12-24: DBS or transcranial, uni- or bipolar, while the remaining electrodes record; each electrode or pair with its own frequency, bursts (within, between, pulses), train on and off, number of trains, start.

- **Currents** are written into the headstage while nothing is received, and read back. A difference is an error.
- **Runner** (`electrical.Runner`, in the process of `core.py`): gets for each sample whether the current was on, as the stimulator reports it, compares that with the plan, and switches the triggers. Anything else than planned: all triggers off, sequencers reset, nothing armed, the recording goes on.
- **A single run starts at the edge** of its trigger (`ON_EDGE`), so no second run follows if the program is late or hangs. A train of several runs needs the trigger as long as it lasts.
- **After a pause of the computer** the runs that were missed are not given in a hurry: no pause is shorter than planned by more than 5 ms (`PAUSE_S`, `_Way.behind`).
- **The end:** triggers off and sequencers reset while the headstage still gets the commands of the stimulator, then sampling stops. In the other order the headstage could keep its last state.
- **Triggers left on:** the maker's package clears the stimulator when it opens a device, but not its eight manual triggers. After a program that was killed they would start a current with the next start. So they are switched off when the device is opened, before each start and at each end.
- **The program dies:** `core.py` ends by itself when the window's process is gone, and with it the current. If `core.py` dies while something is armed, the engine opens the board again, which loads its FPGA anew.
- **That the FPGA of KonteX does what Intan's does** is not known, only that the registers are the same. To check: `keller-lab-setups/rigs/xdaq-lfp/TODO.md`.

### Program

(`engine/ephys/electrical.py`)

A site becomes whole samples: runs of up to 256 pulses with a fixed period, which the stimulator in the FPGA plays by itself, but cannot count.

- **Where possible each run is started by the program and ends by itself:** a train of up to 256 equal pulses, and each burst if at least 0.1 s are left after it (`Program.bursts`; issue #803: a computer that stood still gave a burst too many). Its start is then as exact as that of a train, not to the sample.
- **Otherwise** (longer trains, quicker bursts) one run follows the other without a gap while the trigger is on, and the program has to take it off during the last run. At least 0.1 s are kept for that; what does not leave it is refused. If the computer stands still for longer just then, a run too many is given; the runner notices it and ends all current.

### Registers

(`drivers/stim_sequencer.py`) are written in samples. The helper of pyxdaq is not used: it cuts times off to whole samples, limits currents without a word, and sets the currents of the other electrodes to 0. The file has also an imitation of the stimulator, compared in the tests with a transcription of Intan's published logic, sample by sample.

### At events

(issue #209; `start: event` of a site)

The site is an output of the rules by its name, "DBS 1-7" (`electrical.at_events`). `Core.fire` gives the sample of the event to `Runner.answer`; the times of the site count from there, and the delay of the rule is added. After its last train the site waits for the next event, once the trigger was off for 1 ms (`LOW_S`). Its last run ends as soon as its pulses and the time for the charge have passed; one that starts with the recording has the longest run that is possible, which leaves the program more time. A rule never starts current outside a recording (`started_only`). When the rules change or are switched off, trains that still wait for their time are withdrawn (`Runner.forget`).

## In line with the images

Shreyas, 2026-12-24: the stimulation in line with the ephys traces; EEG, patch clamp and injected current over the imaging trace, and the other way round; icon buttons for each.

- **All pulses in one list** (`core.Given`): protocols and rules are planned when they start and listed as they pass (`_plan`, `_begin_pulses`), cut where they are ended (`_cut_pulses`); those through electrodes come from the stimulator. The window gets them when they begin, `_estim.csv` when they have ended. Protocols and rules are known to some milliseconds on a real board; the recorded command and light tell their true sample.
- **Start trigger in the raw data:** `.oebin` has `start_trigger` (`high_at_sample`, `low_at_sample`), which readers of the format ignore. So the raw data folder alone is enough to line up a recording.
- **Clocks** (`trace.Source.line_up`): the images last frames / rate by the clock of the imaging board, the trigger is high as long by the ephys clock. If both agree to 0.03 s + 0.03 %, the ratio is taken for the difference of the clocks. "pyRIS start trigger out" rises with the first exposure of a file and goes low at its end, or 10 ms earlier if another file follows, so the end is right to about 10 ms.
- **Reading** (`trace.Reader`): lowest and highest value of each 256 samples of all channels, once, in a thread; short stretches from the file itself. 480 MB took 0.3 s from memory, so the drive sets the pace. It waits while a recording runs.
- **Drawing** (`gui/overlay.py`): a second `ViewBox` behind the plot, with the axis at the right. As soon as one plot needs that axis, all plots of the column keep the room free, so that they stay in line.
- **Not live:** the two programs run on two computers and exchange only the stack ID and the start trigger.

## The page Stimulation of the ephys program

- `engine/ephys/stim.py` offers only what this program gives itself (`EphysStim`): Patch clamp with a cell; DBS and Transcranial with a headstage that can give current. The lines of ECT, TMS and so on belong to other programs, and showing them here would only say so.
- **Patch clamp is not armed.** Its protocol starts by itself or with the next recording, as before. A module that is not used cannot be started.
- Its settings stay in `protocol`, not in `stim`: they existed before the page, and closed loop, files and profiles read them there.
- The view (`gui/ephys/protocol_view.py`) draws the corners of each sweep, computed by `protocol.outline` with the same checks as at the start.

## Micromanipulator

Shreyas, 2026-12-24: for DBS and patch clamp, controlled like the stage of the two-photon microscopes, in a panel of its own on the page Stimulation. The model is the one of the lab's protocol (Jordan 2021): Luigs & Neumann Mini 25, SM-5.

- **Late is not done** (issue #241): `_ask` gives up after 5 s, and an order that has not begun by then is refused by the thread. Stop empties the queue. Both would otherwise move the tip when nobody expects it any more. Only *Leave to the hand* is done however late.
- **The window never waits:** the panel gives its orders in a thread of its own, one after the other; `halt()` does not wait at all. At the end of the program all is halted first, then the outputs go off, then it is asked whether the tip stands still.
- **After any error** the port is opened again when control is taken the next time: the port of a serial adapter that was pulled out does not come back with the cable.
- **Nothing is set in the box.** It keeps its settings for good, and the hand control uses them too. The speed is made by the time between the steps; the box's slow speed is the most that can be reached.
- **A new zero** that somebody gives a counter would shift all depths. The box has two counters for each axis; when their difference changes, or both jump to 0, the surface is forgotten.
- **SM-10** (`drivers/manipulator/sm10.py`): the same form and numbers of messages without a connection, compared in holypipette, LN-Remote and Lnscope-GUI. An answer names its message, not its axis. After silence a question that is asked nowhere else marks the place from which answers count again; only Stop is sent before that, and then once more.
- Not run with a real box, a real uMp or a real PatchStar.

### Two senders

The hand control has its own way into the control box, and every message of the serial line has a checksum. So the two cannot garble each other, as they can on the shared line of the MCM5000. They can still move it at the same time: a movement that pyRIS did not order during a way ends the way and leaves it to the hand control. Whether the hand control works while the PC is connected is not known (to-do lists), so the connection is given back with *Leave to the hand*.

### Small steps

(`engine/manipulator.py`)

The box has no command that ends by itself when the PC falls silent. A way is therefore ordered in steps of at most 0.1 s (at least 1 µm), the next one after the last one has arrived. Every order names a place, never a distance, so repeating a message moves nothing twice. Where it starts comes from the same reading as all that is checked, so that a wrong one cannot make a way longer.

### Driver

(`drivers/manipulator/sm5.py`)

From the maker's description of the interface V1.8. The messages are compared in a test with those that LandNSM5 (Michael Graupner) and holypipette (Romain Brette) send to real boxes. An answer does not say to which message it belongs, except that to the beginning of a connection: after silence everything begins with this one, so that a late answer is not taken for the next one.

### Sensapex uMp

(`drivers/manipulator/ump.py`, issue #604)

The maker's library libum, called with ctypes from their package `sensapex`. The Python part of that package is not used: it repeats and corrects moves by itself, up to five times, and frees a stuck axis with a relative step, which moves twice if it arrives twice.

- The device says whether it still moves (`moves`), how far its axes go (`travel`), how near it comes (`arrived_um`), and keeps to the speed of the way (`keeps_speed`). One that stands still beside its place gets the same order again after 0.3 s, five times in all.
- Pieces of 0.25 s, not 0.1 s: ACQ4 has found that shorter movements miss their place by much. Never below 1 µm/s: sensapex-py says that this crashes it.
- The library gives 0 for the position of an axis that it does not know. A step from there would drive the tip through its whole travel. So each position is read twice, fresh and from the library's memory, where such an axis is left out.
- Numbers from 20 on are refused: these are Sensapex's stages and pressure controls.
- Tried with the maker's library 1.504.7 on Linux against an imitated uMp-4 in the network: ways, stop, lost confirmations, silence.

### Scientifica

(`drivers/manipulator/scientifica.py`; the card itself, also of the stages: `drivers/motion_card.py`)

Commands as in ACQ4 and Micro-Manager.

- The way along a tilted pipette is made of the motors X and Z, because no public program orders the card's own approach mode from a PC, and ACQ4 found that setting its angle switches it. The axes that pyRIS shows are independent of each other: `approach` = Z / sin(angle), `x` = X - cos(angle) * `approach`. An order that is sent again keeps to the line of the first one, also when only one of the two motors has arrived.
- Speeds are never set: versions 2 and 3 of the card read the same number differently.
- The card says what it runs (`type`): the stage driver refuses a manipulator, this one a stage.
