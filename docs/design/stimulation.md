# Stimulation and triggers

Design, and the reasons for it: opto pulses, galvo calibration, modules, triggers, behaviour events. Part of the [specification](../specification.md).

**On this page:** [Opto stimulation](#opto-stimulation) · [Galvo calibration](#galvo-calibration) · [The Stimulation page and its modules](#the-stimulation-page-and-its-modules) · [Triggers and behaviour events](#triggers-and-behaviour-events)

## Opto stimulation

*Code:* `engine/opto.py`

- Targets: point, circle or rectangle in sensor pixels of the calibration camera. Circles and rectangles are filled with points (spiral or serpentine grid, set spacing).
- Events: start time, targets, pulse width, frequency, number of pulses, power, repeats and interval, dwell per point. A generator makes one event per target per block, in order or shuffled (seeded).
- With several points in one pulse the galvos hop from point to point; the laser is blanked for the galvo settle time (300 µs) at each hop.
- Largest step (`galvo.max_step_v`, `engine/galvo_steps.py`): see [Safety](safety.md#safety).
- Checks before the start: targets exist, galvo volts within limits, power ≤ `laser.max_power_mw`, pulses fit the train, events do not overlap and end inside the recording, a calibration exists. Different powers per event need analog power control (`laser.power_control: analog`); over USB one power is set per recording.
- `laser.input` names the input of the laser at which the TTL line is plugged in. The drivers of `drivers/serial_laser.py` set the laser to it, read it back, and look for light while the line is low. With an analog power the laser itself is set to the highest power allowed.
- Option `blank_laser_during_led`: laser pulses only while no LED is on.
- The pulses are part of the board stream, so every pulse is at a known tick and frame (`_stim.csv`).

## Galvo calibration

*Code:* `engine/calibration.py`

A fluorescent slide in the imaging plane. Frame 0 with the laser closed is the background; then one frame per grid point (default 7 x 7, ±2 V), the laser open from the trigger until the last row has finished, the galvos moving after that. Each camera finds the spot (box blur, peak, centroid, SNR). Fit volts → sensor pixels and back (2nd order polynomial by default, takes up scan lens distortion; affine with fewer than 8 points), plus an affine map camera B → camera A from the same spots. Saved to `config/galvo_calibration.yaml` and copied with every recording that stimulates. Simulated test: 25 points, 0.04 px rms error.

## The Stimulation page and its modules

*Code:* `engine/stim/`, `gui/stim_page.py`

- One page for all stimulation. A module (`modules.py`) knows its lines, its settings and the pulses they give, as (on, off) in samples after the start trigger. `Timing` (`pattern.py`) makes pulses, bursts and trains, and refuses what does not fit.
- `engine.stim` (`control.py`) knows what is chosen, where the lines are (`stim_lines.<module>.from`: imaging or aux; opto: `hardware.opto_from`) and what is armed. Only modules whose line is on this computer are controlled here. Lines are kept for the next start; what is armed is not.
- `StimPage.make()` makes the contents of the page when it is opened for the first time, or when one of its parts was left in a window of its own. Made with the window, it made a setup with four windows open a third slower. New parts are announced to the Detacher (`parts_made`).
- The page shows the modules of `stim.added`: those of the setup (`rig.yaml`), then what the user adds or takes off (kept in the profile). `keys()` is everything that this setup can have and is the list of *Add module*. What is used is always shown. Views are made when a module is looked at for the first time.
- **Its view Air puff** is `EventsView(engine, only="puff")` (`gui/auxrec/events_view.py`), a second view of the behaviour event `puff` that the page *Training* has too. There is one event with one line, so it cannot be given twice; each view follows what is changed in the other, and arming it here adds it to the list there.
- Looking and using are apart: the button with the name (`StimPage.buttons`) only shows a module, the one beside it (`use_btns`) uses it or leaves it out.
- A line without a value is a placeholder: the module cannot be armed and nothing is driven. The same line twice, or one of a camera, LED, laser or shutter, is refused.
- **Widefield** (`ImagingStim`): the pulses are bits of the digital waveform that carries the triggers of the cameras, so they are locked to the frames. A recording is refused if a chosen module is not armed or would not end within the recording. Refused with a camera at its own rate (issue 52).
- **Two-photon** (`NoBoardStim`): only opto, by its own plan ([Opto stimulation](#opto-stimulation)). The other modules have to be on the auxiliary computer.
- The samples are made in pieces of 1 s (`PulseOut.samples`, `volts`), at 10 µs an hour of them would be gigabytes. The board has 20 s in advance, before the start trigger as well, and does not play its buffer twice (no regeneration). A piece ends where all lines are low (`PulseOut.whole`): a board that runs dry holds its last sample, so it stops between two pulses. The thread that supplies it then sets the lines low and `problem()` becomes an error; the recording goes on.
- The tip about recording at such steps (`engine/sampling.py`, `gui/limit_tip.py`) is worked out from the board's own limits (`AnalogIn.limits`), the number of channels and the rate.
- ECT is armed for one recording, has no preset for the duration of the shock, and gives one pulse. Its relay disconnects the EEG 200 ms before and after.
- Opto on the auxiliary computer (`opto.py`): trains, or trials by chance. The trials are drawn before the recording (`Opto.plan`), so they are ordinary pulses for the board. How many trials have the laser, and how often each kind and value comes, is exact; only the order and the intervals are by chance. So whether the settings can be played does not depend on the draw. `Module.draws`: the auxiliary recorder adds `drawn_with` to the settings, another number after each recording, and it is written into the `.ach` file. Lines: laser (`trigger`), `control`, and `mismatch`, 100 ms to `outputs.start` of the VR controller. Power needs an analog output; a digital one is refused, never rounded.
- Photoconversion (`photoconversion.py`) is offered only on setups that name it in `stim_lines` (`Module.everywhere`). At fixed times it is played like the others. At events it has the fields of its own (`own_start`), and otherwise works like every module that waits for a trigger ([Triggers and behaviour events](#triggers-and-behaviour-events)). `events.py` finds the events: speed is the way in 100 ms; presets from O'Toole, Oyibo and Keller 2023. Unknown inputs (`events`) or an unknown calibration (`cm_per_v`) are refused.
- Currents (`current.py`: tTIS, tDCS): one block of current is one pulse whose shape is a text (`Block`: sine or steady, length, ramps), so that a block of an hour is computed a piece at a time and the files say what it was. What is connected to the lines (`Module.device`: mA for 1 V, highest current) is kept in `stim_lines`, with the setup and not with the experiment or the user, and is a part of `settings(key)`. `Module.refused` holds back the arming while something is not entered or too much; the plot shows the module nevertheless. tDCS is armed for one recording.
- `auxrec/last_resort.py`: an NI output keeps its last level when its program ends. A process of its own, started when lines are armed, waits for the end of its input and then sets them low, for all modules of the NI board. On a normal close the program does it itself and says so to that process.
- Sound (`sound.py`, `auxrec/sound_out.py`, `drivers/sound_out/`): a second device of the auxiliary recorder with its own clock (200 kHz) and start trigger; `Module.board` says which device plays a module. Its times are in samples of `pulse_out`, so all modules have the same time axis. The samples are computed while it plays, 0.5 s at a time into a buffer of 4 s that is never played twice; if it runs empty, the board stops and that is an error.
- Perturbations of the VR controller are read from the recorder's input `events.mismatch.channel` and written to `_estim.csv` as module `vr`. Nothing here controls them.
- An error, stop or close ends the pulses and sets the lines low.
- Own modules (`own.py`, `gui/stim_generator.py`): name, output and limits in `stim_modules`, the steps in `stim.<key>.steps`. A step is a `Timing` with a shape and volts. Volts beyond the limits, a wave of too few samples and squares that touch each other are refused. The key of a deleted module stays in the settings as `null`, so that it is not used again: files name it. Not on the scanner's board, not with a camera at its own rate, and no analog output on the widefield board.
- `_estim.csv`: the pulses that began in this file, cut off where the board was stopped, with shape and volts.
- In line with the traces (`rows.py`, `gui/stim_trace.py`): `rows_of_run` of the running recording, `rows_of_files` of a saved one. A `StimStrip` follows the x axis of the plot above it, in s from the start of the recording, and draws only what is seen. The live widefield trace takes its times from the frame numbers, not from when an image was displayed. One `StimSwitch` per window, kept in `display.stim_trace`. The data viewer has a second strip with `EventSwitch` (`display.event_trace`) for digital inputs, events and spikes.

### Two pages, one `engine.stim`

`Module.sensory` says whether a module is on *Sensory stimuli* (sound, and own modules with `sensory: true` in `stim_modules`, set by the page on which they are made) or on *Stimulation*. `StimPage(sensory=True)` lists only those, and always the ones of pyRIS; both draw the pulses of everything that is used. Messages name the page (`Module.page`).

### The page Sensory stimuli

(`gui/sensory_page.py`) is called `VR` in the code and the settings, as before it had the sound. Its views are `VRPlace` and that `StimPage`; the first belongs to the module `vr` of a setup, the second to `stim`, the third to `training` (`engine/machines.py`). Where the recorder is a page of the imaging program, the sound and the air puff are those of the recorder's engine.

### Auxiliary computer

(`auxrec/stim.py`, `drivers/pulse_out/`)

The pulses of all armed modules are loaded into the board, which waits for the edge at `pulse_out.start_in` and plays them on its own clock. The program only watches the start trigger to know what was given: it loads the board again once the signal has been low for more than 1 s, so the next file of the same recording (10 ms low) does not start the pulses anew. Lines are port0 (digital) or ao (0 or 5 V) of the board with the start trigger. At most 4 h.

### Steps

(`precision.py`, `gui/stim_timing.py`)

`precision(key)` of every `StimControl` says the step, the delay after the start trigger and after an event, and the requirements (`Need`: met, not met, not known). On the auxiliary computer `set_step` chooses 10 µs (preset) or 0.1 ms for all modules of the board (`pulse_out.sample_rate_hz`), and `PulseOut.limits()` is what the connected board says it can do; what is not met refuses to be armed. Digital lines need a board with a clock and a start trigger for them (NI X Series).

## Triggers and behaviour events

*Code:* `engine/triggers/`, `engine/events/`, `gui/triggers/`

For users: [Triggers](../triggers.md).

- **Where:** only the program with the auxiliary recorder finds triggers (`StimControl.finds_triggers`). In an imaging program a trigger is refused with these words, not ignored. A board that plays the triggers of the cameras could not start a pulse in between either.
- **A trigger** (`settings.py`) is a dict: what starts it, a trace with a level, after_s, gap_s, most, or the text of a script. `stim.triggers.<module>` and `behaviour_events.set.<event>.trigger` have the same one, the panel `TriggerFields` the same fields.
- **Small blocks:** while something waits for a trigger (or another computer takes the traces) the inputs are read every `analog_in.trigger_block_ms` (5 ms). They are put together to the usual blocks for the file and the display, so the files are the same.
- **The board** has the pulses of each waiting module loaded under its name (`on_call`), and plays them on its own clock once it is told. One part of a board (port0, or its analog outputs) has one clock: modules that wait for triggers take turns on it, and one that starts with the recording cannot share it (`_clash`, refused when arming).
- **CED 1401** (`drivers/analog_in/ced.py`): ADCMEM round a ring in the memory of the 1401, asked for its place with text commands. Inputs only: timed pulses (DIGTIM) differ between the models and were not checked, so it is not in `OTHERS`.
- **Not run on a board.** What to check: `keller-lab-setups/rigs/rig4-2p-aux/TODO.md`.

### Way of a trigger

Reader thread → `Watch.feed(block)` → finder (`finders.py`) → `AuxStim._give` → `fire(name)` of the board, all in the reader thread, without a disk or a lock that a disk holds. A finder keeps its state from block to block, so the result does not depend on their size. The state before a recording counts: what is high already gives nothing.

### Scripts

(`script.py`) run in a process of their own, spawned when the module is armed. The reader lays each block into a queue and never waits. Samples that a slow script has not fetched come in one piece, so none is missed; no answer for 5 s ends the script, disarms the module and is an error. `look_at` checks names and brackets without running it; `tried` runs it on the last seconds, in a process as well. The script is written beside each recording that it was used in.

### Everything else that is recorded

(`live.py`, `sources.py`)

Each window offers its engine to the `Hub` of the program. For each kind of engine a `Source` says which signals there are, and takes what is new from what the engine keeps for its display. This happens in a thread of its own, every 5 ms, and only while somebody asks (`want`): a trigger that is armed, a window, another computer. No engine waits for it, and none of it comes from a file. A `Series` keeps the values with the time at which they came, and how old they were. `Beside` lays them over the next block of the recorder in their order, so none is missed; the last one stays. So finders and scripts have one kind of block, and the clock of the recorder counts. nan until there is a value; nothing begins with nan. ROIs and fibers are computed in the process that reads the device. They come from there through a small queue of their own (`quick.py`), only while they are wanted, because the window asks its processes only 30 times a second. A full queue leaves values out; it never waits.

### Data of other computers

(`link.py`)

A TCP connection. A program gives (`traces.give`, off by default), the one with the auxiliary recorder takes (`traces.from`, several names). Up to three programs of a computer give, each at its own port; of two givers in one program only the first has the live values. Values are sent only while the other side wants them for itself, so two programs that give to each other do not keep each other awake, and a program does not take its own. Messages are JSON and raw float32, nothing is unpickled, and the giver only answers pings: nothing can be changed through it. The reader lays blocks into a queue; who is more than 2 s behind is let go. Both sides count from the start trigger, which each sees at its own input. The delay that is shown is the age of the sample at the other computer, plus half of the way there and back, measured every second; a live value brings its age in the same way.

### Behaviour events

(`engine/events/control.py`)

Lines of `valves` (air puff, water) and of `own_events`, opened by a `Valves` driver of their own for a time that the board counts. A line that the training, a module or another output has is refused. The reader puts an event into a queue; a thread of its own opens the valve. The file is written with those of the recording, by the thread that ends them.

### From outside of pyRIS

(`outside.py`, `engine/auxrec/outside.py`; issue #605)

Another program (`drivers/exchange/`, [Bonsai](../bonsai.md)) and a board with a clock of its own (`drivers/behaviour_board/`, [Harp Behavior board](../harp.md)). Only setups with `hardware.exchange` or `hardware.behaviour_board` have them or show their settings; both are `none` by default. What comes is a `Series` of the `Hub` (`Inlet`), so it can only start what the user has armed; an event is a pulse of 5 for 20 ms, because a trigger looks for a level. nan as long as there is no connection. The reader of the board only notes how many samples there are and lays messages into a queue. A thread of `Outside` sends, and `SideFile` (`auxrec/sidefile.py`) writes the rows in a thread per file, under a temporary name like the `.lvd`; a full queue or a disk that fails costs rows, which is told as a problem of the recording. The stack ID follows the start as a message of its own, because the start must not wait for it. OSC (`osc.py`) is written from its specification. pyRIS is the server, so that the computers that may connect are chosen here. The exchange is not simulated together with the devices: a workflow can be tried without hardware.

### Harp

(`drivers/harp_behavior.py`; settings, limits and what fits together: `engine/licks/harpboard.py`)

One connection for valves and inputs. An output only opens as a pulse of the board, after the board has said back the length and that the pulse is on. That holds for lights and tones (PWM) too. A servo motor is the exception: the board cannot time its way back, so a timer of the driver sends it, and Stop at once. Camera triggers begin and end with the recording, in the thread of the driver: the reader of the recorder only sets a flag. What the board does by itself (camera triggers, motors, copies) is switched off at the connection and at the end. Nothing here is used for imaging: its clock is the board of the setup.

### Microcontrollers

(`firmware/pyris_io`, `drivers/microcontroller.py`; settings: `engine/licks/mcu.py`; issue #613)

One firmware for all chips, `core.cpp`, with one small `hal_*.cpp` for each family. It speaks the Harp protocol, so the messages, their check sums and the time in each of them come from harp-serial. Firmata was left out because its pulses are timed by the computer. A pulse is ended by a timer of the chip, and once more by the loop 20 ms later; the board holds the longest opening of each line, confirms each length, sets everything low without a word from pyRIS, and has a watchdog. `PYRIS_INTERFACE` in `core.h` and `INTERFACE` in the driver change together. The tests compile `core.cpp` for the computer and run the driver against it.

### LabJack, Measurement Computing, Bpod

(`drivers/labjack.py`, `drivers/mcc.py`, `drivers/valves/bpod.py`)

Lines have the name of the maker in place of an NI device, `OTHERS` in `engine/licks/valves.py`. Only outputs that the board times are taken. Not as a clock for imaging: a LabJack refills its output from the computer too slowly, and a USB-1808X has four digital lines.
