# VR controller and virtual reality

Design, and the reasons for it: the ball, visual flow, drawing for dome and displays. Part of the [specification](../specification.md).

## VR controller

*Code:* `engine/vrcontrol/`, `gui/vrcontrol/`, `drivers/ball/`, `drivers/analog_out/`

Port of VR_controller (LabVIEW, `VR_controller.vi`, ball version, revision 687), 2026-12-23. The version for the running wheel is not ported; its sensor is (`drivers/ball/rotary_encoder.py`).

- **Rotary encoder**: one count is 1 mV for 1 s, in reports of 4 ms, so everything behind the driver is the same for both sensors. Its values are not halved.
- **Encoder at a counter** (`drivers/ball/quadrature_encoder.py`): the board counts the edges of A and B, pyRIS reads the counter every 4 ms and reports the difference, so nothing is lost between two readings. A count is made one degree of NI's angle, because NI does not say what its "ticks" are with X2 and X4. Its values are not halved.
- **Gain of the visual flow** (`flow_gain`, `signals.FlowGain`, from randomGain): a factor for the visual flow alone, in shuffled decks at random intervals, held during a perturbation. `outputs.gain` gives the factor in volts (1 V without a change, 0 V without feedback).
- **Light in the playback**: a fourth row of the played data. Its channel is read only if `outputs.light_playback` is entered, because older recordings have none.
- **Perturbations**: the interval is drawn between mean - range and mean + range, from the end of one to the start of the next. If the gate is low when one is due, it is left out. They are timed by the computer, to some milliseconds; what counts is the recorded signal.
- **Playback**: perturbation, visual flow and running of an `.lvd` file from the sample before its shutter opens, clocked by the board and started by the trigger input. The running of the animal is given out meanwhile. Then feedback again. Stop, an error and closing set 0 V.
- **Starting** works through the checklist (`engine/startup.py`): the sensor is there, the board is there and its outputs are at 0 V.
- **Closing** works through the checklist (`engine/shutdown.py`): outputs, settings for the recorder, sensor, board. It says so if the outputs could not be set to 0 V.
- **One board, two programs**: each has its own tasks and closes only those. The device is never reset.
- Not run with a real sensor or board: `keller-lab-setups/rigs/rig4-2p-aux/vrcontrol/TODO.md`.

### Signals

(`signals.py`)

As in LabVIEW: each report of the sensor has signed counts, forward and rotation. A count above 1.4 times the one before and above 3 counts half. A signal is a position: it moves by counts / 256 x gain and wraps at ±10 V. Outputs: running, visual flow, rotation, and the number of the perturbation in volts. Number 1 holds visual flow and rotation, others only give their voltage.

### Calibration

(`calibration.py`)

Turns of the ball by hand x circumference / raw counts, because this needs no knowledge about the sensor's resolution, distance and angle. The outputs stay in volts as in LabVIEW; new is cm per volt in the `.ach` file (-256 x cm per count / gain). It is kept in the setup's folder with the sensor it was made with, and not used with another. A simulated ball has its own file. The speed in the window comes from the raw counts of the last half second.

### Perturbations started by a signal

(`perturbation.started_by`, from VR_controller_PYS)

Timer, input or both. The input `outputs.start` is read in each round of the loop; a rising edge starts one, and the random interval begins anew after it. An edge that does nothing (gate closed, one runs) is a warning in the log. High from the beginning is no edge. `flow_left` is what number 1 leaves of visual flow and rotation (0 as before).

### Settings in the `.ach` file

(`status.py`)

The controller writes `vr_controller_file` every second and after each change, the auxiliary recorder reads it when a recording starts and when it has ended. The later values have the names of LabVIEW, those that were different at the start are in `pyris.at_start.` lines. A file older than 5 s is not used, with a warning in the log. Simulated programs use a file of their own.

### A process of its own

(`process.py`)

At high priority on Windows: one thread there reads the sensor and sets the outputs, and shares Python with nothing that the window does. The window has a stand-in for the engine with the same commands and values. This holds for the program, for the page *VR controller* and for each of several setups on one computer (`rig1-wf-1c-4x vrcontrol`, `gui/vrcontrol/units_window.py`). Commands and changed settings go through a pipe, the values for the display come back 30 times a second. A process that has ended is told with an error on its page and is started again with Connect all; the others do not notice. If the program of the window is gone, each process sets its outputs to 0 V and ends. `settings.shared_by_units` refuses two setups with the same board, sensor or file.

### Delay

, from the moment a report of the sensor is due until the outputs are set. Measured on a cloud computer (Linux, simulated sensor at 1 kHz, window open, partly moved and used, 4 times 25 s each): later than 5 ms were 0.21 % of the reports with the engine in the program of the window and 0.02 % in its own process; 99.9 % were faster than 4.2 to 9.5 ms before and 2.5 to 3.6 ms now. A bare loop has 2.5 ms on that computer. Single delays of up to 33 ms remain there (97 ms before). These delays were not measured on Windows or with a real sensor.

**Timer of Windows:** the process of the controller sets it to 1 ms (`_short_sleeps`). Without it NI-VISA wakes only every 10 ms. Measured with a G502 HERO at 1000 reports per second, Windows Server 2016, 5 s each, ball turning: 10 reports at a time every 10 ms without it, about 2 every 2 ms with it, longest 2.5 ms. No report was lost in either.

## Virtual reality

*Code:* `engine/vr/`, `gui/vr/`, `drivers/vr_screen/`, `vr_position/`, `vr_marker/`

In place of the Panda3D programs of the lab (revision 627), 2026-12-24: tunnel, gratings all around, round patches; 2026-12-25: 2D tunnel, LFM tunnel, patches on the walls and sparse noise.

- **One shader** (`scene.py`): for each pixel the place on the ring, the direction seen by the animal, and the grey value there. The old programs drew 12 views of 256 x 256 pixels, put them on a 3D model of the ring and looked at that with a 13th camera.
- **Outputs of the 2D tunnel**, as in the old program: x, y, heading and perturbation are analog, 0 to 5 V, each on a line of its own; the reward is a digital line.
- **Patches on the walls** (`wall_patches`, in place of `movpatch_VR.py`): walls 3.5 from the animal, places and voltages as there: 1 V both walls, 2 and 3 V above and below on the right, 4 and 5 V on the left. The old program showed its ring smaller by 23/25 than all others (its camera was farther away); here it is the ring of the setup.
- **Reward and ready** are digital outputs of the marker board, the reward for one picture. Both, and all analog outputs, go off with Stop, an error and the end.
- **Units**: as in the old programs. Tunnel 12 wide, 12 high, eye at 4. Gratings on a cylinder of radius 20 over 270°, open behind the animal. The old speed in radians per second is now a frequency (14 rad/s are 2.23 Hz). In `patches` the radius is the old `diskScale`.
- **Late pictures** are counted, shown in the footer and told in the log.
- **Turned and flipped** (`screen.rotate_deg`, `screen.mirrored`): the shader turns the place of each pixel, about the middle of the ring or of each flat display. The page changes the screen of the computer only while nothing is shown, and refuses the one on which its own window is.
- **Markers**: voltage of the condition while it is shown, 0 V otherwise. Set by software just after the first picture was taken.
- **Closing** ends the process, which sets the marker outputs to 0 V; it says so if that failed.
- Not run with a real projector or board: `keller-lab-setups/rigs/rig4-2p-aux/vr/TODO.md`. Not there yet: patches that the VR controller asks for (`lfmSensoryMap.py`).

### The shader is written in Python

And translated once, when the picture begins, into GLSL, the language that graphics cards take (`glsl.py`, which says what the file can contain). For the pixels no Python runs: the card gets the same program as from a shader written in GLSL. The translation is pyRIS's own, without a package: py2glsl needs Python 3.13 and Pillow and takes no values of its own (uniforms), pyglsl has no `and`, `or` and `a if b else c`, metashade writes for Vulkan and has no 2 x 2 matrices for GLSL (looked at 2026-12-25).

### Mapping as before

, so that stimuli look the same. There is no model of the mirror in the old programs either: the ring has 12 tiles of 30°, each a flat view of 30° x 70°, bottom at the inner edge. Inner and outer radius are 0.245 and 0.98 of half the picture's height. The edges of the tiles show as slight waves in horizontal lines. `tests/data/vr_present_programs.npz` has pictures of the old programs, and a test compares the shader with them.

### Calibration image

(scene 10, `VREngine.calibrate`, 2026-12-28)

The directions as lines and words, from one picture of all directions (`calibration.npz`, made by `tools/calibration_image.py`). It goes through the same mapping as the stimuli, so it shows what is wrong with it. The shader draws the edges of the ring. It is no stimulus of the settings (`CALIBRATION` is not in `STIMULI`): the chosen one stays, and nothing can begin with it.

### Different on purpose

The tunnel has no end, where the old one had a grey opening behind the animal that came back every 320 units. A slow change of the voltage adds up, where the old program dropped changes below 0.05 V per picture. Stripes finer than a pixel fade to their mean. Not taken over because no settings use them: standing gratings mixed in at random, and grey mixed with standing gratings between two.

### 2D tunnel

(`tunnels.Tunnel2D`, in place of `automated_tunnel_2d.py`) and **LFM tunnel** (`tunnels.LFMTunnel`, in place of `lfmVR.py`), only for the ring. The pictures on their walls are those of the old programs (`patterns.npz`: dots, stripes, the dashes on the target, 90 pieces of random blocks), and a test compares both with pictures of the old programs (`tests/data/vr_present_tunnels.npz`). Different on purpose in the 2D tunnel: each run begins at the start of the tunnel as before, but in the middle between the walls, where the old program put the mouse at one of them; it keeps its heading, as before. The old settings asked for a perturbation in 80 % of the runs, but the program drew again with each picture until it came, so it came in all; `probability` is now per run and 1. The program does not end itself after an hour (`AUTO_DISABLE`, which was off). Different in the LFM tunnel: a movement below 0.5 V adds up and is not held back until it is 0.5 V, which made steps of 0.2 units; a patch does not vanish while the mouse still sees it, also when it lasted long. The old program called the walls of the voltages 2 and 3 right and those of 4 and 5 left on the command line, but drew them the other way round; here they are called as they are drawn.

### Length of the 2D tunnel

(`tunnels.Training`)

The rule of `RewardController.vi` (aux-code, revision 687), which wrote the length into the `.vrd` file from which the old program took it. After every 4 rewards, also those given by hand: factor = wanted interval (26 s) / mean of the last 4 intervals, not below 1 and not above 1.5; the length times that, to a whole number and up to the next multiple of 4, 100 at most. So the tunnel never becomes shorter by itself. It counts from the next run on and stays from recording to recording and after Stop; for another mouse the length is entered. Different: the old program counted the rewards from the opening of the shutter, this one from Show, since it does not know the shutter. Which way the old one made whole numbers is not certain from the block diagram; here to the nearest.

### `.vrd` file

(`runs.py`)

The virtual reality writes what it shows with the time into `stimulus_file`, by the process of the window, never by the one that draws. The auxiliary recorder on the same computer (`vr_stimulus_file`) takes from it what falls into a recording and writes `S1-T<stack ID>.vrd` beside the `.lvd` file when that is closed. Sections and names are the old ones: `Current_Length`, `Initial_Length`, `Target_IRI`, `n_Rewards`, `Curr_IRI`, `read(n)`, `traversal_time_in_s(n)`; callioPY's `parse_vrd` reads it. A section begins with the recording and with each new length. A run stands in the section of the length that it had; `read(n)` has the date too.

### Sparse noise

(`noise.py`, in place of `noise_VR.py`)

The same rule for the places, the same marker (for one picture 2 V + colour of the first dot + half the colour of the second), and the same `.vrd` file with the places of all dots of the whole presentation, a line for each picture. The first line belongs to the first marker. `tests/data/vr_present_patches.npz` has pictures of both old programs.

### Own process for drawing

(`display.py`)

Wait until `margin_ms` before the projector takes the next picture, read the position, draw, show, set the marker outputs. It returns from showing only when the picture was taken, so none wait in a queue. At the start 40 pictures are timed; if they do not come at the projector's rate, the projector is not used and the program says why.

### Replica

(`replica.py`)

A process of its own with low priority draws what the animal sees (`view: 1` of the shader, the inverse of the mapping) and the small copy of the projector's picture. The process that draws for the animal only writes the numbers of the shader into shared memory with each picture, without a lock; it never reads a picture back. The replica starts at the first look and rests while no page shows it.

### Two flat displays in a V

(`screen.shape: flat`, `drivers/vr_screen/displays.py`, setup `rig1-wf-1c-4x vr`)

The shader takes the place of each pixel in cm and from it the direction from the eye; everything after that is the same as for the ring. One picture over both displays, so that they change together. The place of the displays is measured and entered (`screen.flat`); without it only the grey is shown. Simulated displays have a place of their own.

### Drawn on the glass

`stripes` and `screen_gratings`, for flat displays only, take the place of the two stimuli of the lab's program for rig1-wf-1c-4x (VR_HAS, revision 608). That code has no licence, so nothing of it was copied: its pictures were measured (4 stripes over a display, 0.754 cm outwards for one volt; gratings 3.73 Hz, 0° is down, 90° left) and `tests/test_vr_flat.py` compares the shader with these numbers. Only the places that a stimulus needs have to be entered (`measures_for`).

### Defaults of rig1-wf-1c-4x as in the present program

*decided 2026-12-24*

Changes below the noise are dropped (`position.keep_small_changes: false`), and gratings are the same in all four. For that the window gives every process the same seed and start time; the sequence then depends on the clock only, so that none has to wait for another one, and one that is started later joins. The settings are mirrored between the pages. While some still show the settings from before a change, Show is refused. `own_gratings` switches all of this off.

### Several on one computer

`gui/vr/units_window.py`. Two with the same screen, input or marker output are refused. A board gives its inputs to one task only, so one process of its own reads the inputs of all (`engine/vr/inputs.py`) about every ms and passes the newest voltage on through shared memory. A value older than 0.3 s is an error, never shown as rest. The process is started again if it ends.
