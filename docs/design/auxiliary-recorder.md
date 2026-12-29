# Auxiliary recorder and training

Design, and the reasons for it: reading inputs, training with licks, pages by device. Part of the [specification](../specification.md).

**On this page:** [Way of the data](#way-of-the-data) · [Highest rate](#highest-rate) · [Channels](#channels) · [Names](#names) · [.lvd](#lvd) · [Training with licks](#training-with-licks) · [Pages by device](#pages-by-device) · [The view VR controller of the page Sensory stimuli](#the-view-vr-controller-of-the-page-sensory-stimuli)

*Code:* `engine/auxrec/`, `gui/auxrec/`, `drivers/analog_in/`

Port of AuxRec (LabVIEW, `recorder2.vi`, revision 687). Georg's constraints, 2026-12-23: a running buffer so that 1 s before the shutter signal is recorded; 1 s after it, both adjustable; no knowledge of what gives the signal; it can be a listener, with the stack ID from a file of the main program; files as before (`.lvd`). Song detection, playback, error handling and automatic restart of AuxRec are left out on purpose.

- **Trigger channel**: the window calls it "pyRIS start trigger in". Its name in the `.ach` file stays (`shutter`): the analysis programs of the lab look for the channel by that name.
- **Cutting** (`splitter.py`) counts samples only, no clock of the computer. First sample: `rise - pre`, last one: `fall + post - 1`. If the signal rises again within `post`, both recordings get all their samples and overlap.
- **Two-photon**: the shutter also opens in Live, and then a recording without a stack ID is made. A time series in several files closes the shutter between them, so each has its auxiliary file ([A scan for each file](two-photon.md#a-scan-for-each-file)). Any other recording in several files keeps the shutter open, so it has one auxiliary file, under the number of its first file.
- Not run on a real board: `keller-lab-setups/rigs/rig4-2p-aux/TODO.md`.

## Way of the data

The board samples on its own clock into the memory of its driver (`buffer_s`, 60 s) → reader thread → queue (30 s) → writer thread, which cuts and writes: all this in a process of its own (`core.py`, `tests/test_recorder_alone.py`). The program with the window gets the samples through shared memory (`board.py`, up to 30 s) for the stimulation, the training and the live traces, about 0.1 ms after they were read, and its finisher thread names and describes the file. Unread samples are never overwritten: the driver reports an error, listening ends, and what was read before is saved. The display has its own copy, above 2 kHz only the lowest and the highest value of each millisecond (`SHOWN_HZ`): at 100 kHz and 7 channels drawing all samples took half a second at a time and 450 MB.

**If the program with the window ends without a word**, a recording goes on in `core.py` until the start signal has ended, with its next files and their stack IDs (`Follower.resume`), and is completed there; the `.ach` file says so. Stimulation and training end, their lines are set low. If the program only stands still for longer than the shared memory lasts, the recording goes on, stimulation and training end, and listening begins anew after it. If the process ends, it is started again and what it had written is kept. A LabJack or a board of Measurement Computing that has the valves as well can be opened by one program only: there `core.run` is a thread of the window's program (`board.apart`), as in tests with `PROCESS = False`.

## Highest rate

(`engine/sampling.py`)

`limits` of the driver after `open()`, on an NI board `ai_max_single_chan_rate`, `ai_max_multi_chan_rate` (shared by all channels) and `ai_simultaneous_sampling_supported`. `fastest(n)` is shown on the Channels page, for the table as it is, and in the settings. `use_channels` and Apply refuse what is above it; at the start of listening the driver decides, so that a wrong number of a board never keeps a setup from recording.

## Channels

`show` and `save` of each channel (Shreyas, 2026-12-24). In the window, ticking Save also ticks Show (Shreyas, 2026-12-27). All are sampled; the writer picks the columns to save, as they were when the recording began, and the `.ach` file numbers only those. The trigger channel is always saved. `use_channels` changes them without a restart: listening stops and starts again, and if the board refuses, the old channels are used again. Names come from `keller-lab-setups/devices/signal-*.yaml`; others are kept in `own_signals`. Playback in the VR controller needs its channels in the file.

## Names

(`follower.py`)

Written as `aux_<date>_<time>.lvd` and renamed at the end; never over an existing file. The n-th rise of a recording gets its n-th number. A rise less than 1 s after the last fall belongs to the same recording (widefield makes a gap of 10 ms). The file of the main program still names the last recording if it could not be written, so a recording that was seen before, also when listening started, gives no number. Looking ends when the signal falls, as the file may be about the next recording after that. A plain number (`ExpID.txt` of the LabVIEW programs) is read as well.

## `.lvd`

Big-endian doubles; samples per second, number of channels, start as the number YYYYMMDDhhmmss, input range in V; then the samples in V, channels side by side. **`.ach`**: the `auxrec.` lines as in a file of AuxRec from 2023; its `mfb.` and `VR_controller.` lines come from the VR controller (next section). `pyris.` lines are new: samples before the trigger, problems.

## Training with licks

*Code:* `engine/licks/`, `gui/auxrec/training_page.py`, `drivers/valves/`

One general module in place of the many LabVIEW programs for licks, water and air puffs. [Training](../training.md) says which settings stand for which program.

- **Way of an event** (`control.py`): reader thread of the recorder → rules → queue → valve thread, and → queue → file thread. The reader never waits for a valve or a disk, and an error in the rules or at the valves ends the training, not the recording. Lines that a disk does not take are kept and written later.
- **Delay**: a lick is seen at the end of its block (`analog_in.block_ms`, 50 ms), so water comes up to about 0.1 s after it. A lower value is possible.
- **Files**: `training_<date>_<time>.csv` for the whole training, `<recording>_training.csv` for the part in a recording, with times from its start trigger, and the rule in the `.ach` file (`pyris.training`). The first lines of the whole file have all settings.
- **Left out**: the tones and beeps of the LabVIEW programs, which their computers played, and the switch that counts rewards while the valve stays closed.
- **Not run on a board**: what to check is in `keller-lab-setups/rigs/rig4-2p-aux/TODO.md`.

### Rules

(`task.py`)

Samples go in, events come out. The only clock are the samples of the recorder, so the result does not depend on the size of the blocks, and a test plays an hour in a second. A signal has to stay in its voltages for 5 ms, so a level that is only passed on the way to a higher one starts no trial. What is there already at the start starts nothing. Two licks are at least 50 ms apart.

### Valves

(`valves.py`, `drivers/valves/ni.py`)

The board times each opening, with a counter or with port0 and its sample clock, so a program that stands still leaves no valve open. If the program is ended by force, `last_resort.py` sets the lines low. *Stop*, an error, the end of listening and closing the program close all of them at once. An opening longer than `valves.*.longest_ms` is refused, not made shorter. By hand a valve is open for 30 s at most.

### Lines

(`valves`) belong to the setup, the rules (`lick_training`) to the user. No line is preset in the program or in a setup, and nothing is opened before one is entered. A line belongs to one part of the program: one that the Stimulation page or another output has is refused. port0 has one clock for all its lines, so its openings come one after the other, and a stimulation that is armed on port0 of the same board excludes the training there.

## Pages by device

*Code:* `engine/streams.py`, `engine/auxrec/host.py`, `gui/base_window.py`

- **Which page is open** is asked per stream of data (`STREAMS`: imaging, ephys, auxrec, behaviour, vr). A stream is on this computer if the private settings name it for the setup (`rig.computers`), otherwise if the program for this side (`HERE`) is the one entered in `ephys:`, `auxrec:`, `behaviour:` or `vr:` of the setup. Simulated devices ignore the names.
- **A device that did not answer** (`not_found` of the engine) locks its page too, until it answers or the user opens the page without it. A failure after that locks nothing: a running recording keeps its page.
- **A recorder in the imaging program** has its own engine, settings file and threads; it takes the stack ID straight from the imaging engine. The page is built when it is first opened.

## The view VR controller of the page Sensory stimuli

*Code:* `engine/vr/host.py`, `gui/vr/page.py`

- **It holds the windows of the separate programs** (`VRWindow`, `VRControlWindow`, `UnitsWindow` of either), without their top bars. They are `guests` of the window around them: started, asked and closed with it. Their engines draw and give signals in processes of their own.
- **The list** has every setup with `engine: vr`; the controller is the one of this setup, or the one that a rig file names beside that screen.
- **Made at the first look, never during a recording:** making the four setups takes about 2 s in the thread that calls `engine.poll()`.
- **A device that does not answer does not lock it** (`Stream.missing_locks`): its devices are opened with the page, and the projector is chosen there.
- **Several setups in one window** (rig1-wf-1c-4x) have one page, which goes to the setup that is looked at (`VRPlace.share`), because the four displays are drawn once.
