# Channels and test outputs

The page **Channels** lists every line of a program: what it is for, and at which board it is connected. Here you name lines, add your own, and try each output by hand before the first experiment.

| Section | |
|---|---|
| [Inputs and Outputs](#inputs-and-outputs) | the two tabs |
| [Change a line](#change-a-line) | names, lines, boards, outputs of your own |
| [Test outputs](#test-outputs) | switch an output by hand |
| [Function generator](#function-generator) | a wave instead of on and off |
| [Outputs that can do damage](#outputs-that-can-do-damage) | two questions, and tighter limits |

> Not tried with real boards yet. Look at frequency and pulse length of each kind of output with a scope first.

## Inputs and Outputs

| Tab | What is in it |
|---|---|
| ***Inputs*** | the channels of the [auxiliary recorder](auxiliary-recorder.md#choose-the-channels), if it runs in this window. *Other inputs* are read by the devices and not recorded, such as the exposure output of a camera |
| ***Outputs*** | all lines that the boards give, with *Test outputs* beside them |

![The tab Inputs of an auxiliary recorder](screenshots/auxrec_channels.png)

- *Device* in a row is the board: its name in NI MAX and its model. A setup can have several.
- *Device* and *Module* above a table show only the lines of one board or one part of the setup, such as *Shutters*.
- An auxiliary recorder on another computer has its inputs on its own page *Channels*.

## Change a line

1. Rest the mouse on a cell and click the pencil. You can change name, line, board and description.
2. Press *Apply*.

| Changed | Counts |
|---|---|
| name, description | at once, also in *Test outputs* |
| lines for stimulation and valves | at once |
| line or board of a device | after a restart. If all its lines are on one board, another board counts for all of them |

A line that another output has is refused.

***Add output*** makes a line of your own, for whatever you connect, or gives a line to an output that has none yet. It stays low except when you try it in *Test outputs*. On the board of the stimulation it is also a module of the page [Stimulation](stimulation.md), where it gets its pulses. *Remove* asks once. What a device needs, such as the line of an LED, goes only with the device ([*Change setup*](new-setup.md)).

> **All of this is in your profile,** for this setup only. If somebody changes a cable, each profile with a line of its own has to be changed too. The start window shows where a profile differs from the setup.

## Test outputs

Switches light sources, shutters and trigger lines by hand, to check the wiring.

- **Everything goes off** with *All off*, when you leave the tab or the page, and before *Live* or a recording.
- **To see an output at an input of the recorder,** [detach](window.md#arrange-the-window) the panel. It stays on as long as you can see that window.
- The start trigger starts a recording in every program that listens, as a real one does.

## Function generator

Choose a wave instead of *Steady*, enter its numbers, and press *Start*. Several outputs can run at once, each with its own wave. A changed number applies at once, and all waves then begin again together.

| Output | Waves | Highest frequency | Shortest time high or low |
|---|---|---|---|
| Lights, camera triggers, markers | square, pulses | 1000 Hz | 0.1 ms |
| Opto laser | square, pulses | 1000 Hz; 5 Hz if a shutter switches it | its shortest pulse, or the time of the shutter |
| Shutters | square, pulses | 5 Hz | its opening time, at least 20 ms |
| pyRIS start trigger out | square, pulses | 1 Hz | 50 ms |
| Galvos | sine, triangle | 100 Hz | |
| Galvos | square, ramp up, ramp down | 20 Hz | |

- What is beyond these limits is refused. A galvo also stays within its voltage limit, and a square wave or ramp within its *Largest step*.
- Boards without a clock for their digital lines (USB-6001, USB-6009) give up to 5 Hz, timed by the computer.
- [Ephys](ephys.md#check-the-wires): a pulse output gives a train of 1 minute, up to 1000 Hz, timed by the board. The sync pulse goes up to 5 Hz and the start trigger up to 1 Hz, both timed by the computer.

## Outputs that can do damage

The outputs of a two-photon microscope, the lines for stimulation, the valves, and the outputs that you have added can damage a device or give a stimulus that nobody expects.

**Two questions come first:** a warning, which recommends to disconnect the line from everything, and *Are you sure you want to continue?* Enter and Escape mean no. You are asked again after you have left the page.

- One of them at a time, for 1 minute at most.
- Not while the recorder listens (press *Stop listening*), and not while a stimulation is armed.
- **Two-photon:** the shutter opens only while the shutter of the laser is closed or its power is 0 %, because the beam stands still. Nothing else can be tried while a PMT is on. The mirrors of a MEMS scan head are not in the panel: a wave that is not made for them breaks them.

| Output | Limits |
|---|---|
| Laser shutter | 5 Hz, its opening time |
| Galvos | their voltage limit, 100 Hz; square and ramps 20 Hz |
| Piezo | its voltage limits, sine or triangle, 5 Hz |
| Monitor lines, TTL of the opto laser, own outputs at the scanner board | 5 Hz, 50 ms |
| Stimulation, digital | 1000 Hz, 0.1 ms |
| Stimulation with a current or a mirror, own analog outputs | 0.1 V |
| Sound | one tone of 2 s, 0.1 V |
| Valves | 5 Hz, never longer than *longest* on the page [Training](training.md) |
