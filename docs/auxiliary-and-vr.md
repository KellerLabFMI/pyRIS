# Auxiliary recorder, VR controller and virtual reality

Three programs that run beside the imaging, on the auxiliary computer or, for the virtual reality, on one of its own. None has run with a real
board, sensor or projector yet.

## Auxiliary recorder

It records the signals that belong to a recording but are not images: running, visual flow, perturbations and so on. It takes the place of
the LabVIEW program AuxRec.

    uv run pyris --rig rig4-2p-aux --simulate

It is a page beside *Imaging* and *Electrophysiology*, and can be opened only on the computer that has its board: see
[Pages and computers](setups-and-devices.md#pages-and-computers).

![Auxiliary recorder](screenshots/auxrec_record.png)

### The pages of the auxiliary computer

Each entry of the list at the left is one system. *Viewer*, at the top right, has what you need while an animal is in the setup, and *Settings* what you choose before.
A system that the setup does not have is not in the list.

| Page | Viewer | Settings |
|---|---|---|
| **Auxiliary recorder** | the signals, the start trigger, the last recordings | save folder, times before and after, what is drawn and with which limits |
| **Sensory stimuli** | [what the mouse sees and what comes from the ball](#the-page-sensory-stimuli-on-the-auxiliary-computer), perturbations, air puff and reward by hand | stimulus, screen, ball, air puff, reward, sound |
| **Stimulation** | [pulses on and off, one train by hand](stimulation.md#on-the-auxiliary-computer) | the pulses, lines and triggers of each device |
| **Behaviour** | [the image of each camera and what is tracked](behaviour-camera.md#beside-other-recordings) | recording and tracking |
| **Data viewer** | [any finished recording](window.md#data-viewer-for-any-folder) | instead of settings: the [backup](files.md#backup) of all computers of the setup |

- **What a setup has** is ticked on the page *Devices*: the stimulation devices and the behaviour cameras, with what is known about each. The stimulation devices are kept in your profile, the cameras for this computer.
- **Live traces** can be switched off on the page of the recorder, if the computer is slow. What is recorded stays the same.
- *Training*, *Quests* and *Optics* are switched on or off for each machine in *Settings, Pages*.

![Stimulation devices of the setup on the page Devices](screenshots/aux_devices.png)

### How it records

It is always a **listener**: it waits for the **main** program, the one that starts the recordings, and records along. That can be two-photon or widefield
imaging, an EEG or an ephys recorder, on the same computer or on another one.

- **When it records:** it listens to all channels all the time. When "pyRIS start trigger in" rises, it records, from 1 s before that moment
  until 1 s after the signal has fallen. Both times are set in the window.
- **One file per rise:** each file of a long widefield recording gets its own auxiliary file. The seconds before and after overlap; nothing
  is missing between them, even if both times are 0. The main program's limit for the length of a file (Settings, Storage there) therefore holds for these files too.
- **Files:** `S1-T<stack ID>.lvd` and `.ach`, as AuxRec wrote them.
- **Stack ID:** the one of the main program, read from the
  [shared folder of the Main](setups-and-devices.md#main-and-aux-on-several-computers) (its form: [Files](files.md#for-an-auxiliary-program)). If there is no new number, the recording is kept as `aux_<date>_<time>`, with a message that
  stays until it is acknowledged.
- **Channels** are in the table of the Channels page, tab *Inputs*. They count as soon as you press Apply, without a restart; listening is interrupted for
  a moment. During a recording only *Show* can be changed.
  - The pencil at the right end of input, values, key and description, seen while the mouse is on that cell, opens a field to type in. An input that the connected board does not have, with the
    wiring that is set, is refused.
  - *Device* is the board of the inputs, set in Settings, *Board*. The recorder reads the inputs of one board.
  - *Values* are the limits and steps of the signal, for example `[0 5]` or `[-10:0.1:10]`.
  - Ticking *Save* also ticks *Show*; you can take *Show* off again.
  - *Show*: the channel is drawn on the page *Auxiliary recorder*. *Save*: it is in the `.lvd` and `.ach` files. A channel that is shown but not saved
    says so above its trace, and the `.ach` file names the channels that were left out (`pyris.channels_not_saved`).
  - *Name*: choose one of the lab's known signals (`keller-lab-setups/devices/signal-*.yaml`), which also fills in values, key and description, or type a
    new name. A new name stays in your list.
  - The trigger channel is always saved and keeps its name in the file (`shutter`), because the analysis programs look for it.
  - *Test inputs*, beside the table, shows what each input reads now, its lowest and highest value in the last 2 s, and the signal of the one you choose, to check
    the wires. It needs the program to listen, and shows a new channel once it is applied. The tab *Outputs* lists the lines for stimulation and valves, and *Test outputs* beside
    them switches each by hand, after [two warnings](window.md#outputs-that-can-do-damage). Press *Stop listening* first.
  - *Device* and *Module* above the table show only the inputs of one board or one part of the setup.
  - The table, the trigger and your own names are in the user profile that is open, or in `settings.yaml` of the setup if there is none.
- **Sampling rate:** in Settings, *Board*. The highest rate that the connected board can give is above this field, and below the table of the Channels page, where it follows the
  table while you add and remove channels. Most boards read their inputs one after the other, so it is shared by all channels in the table, also by those that are neither shown nor saved. A
  rate or a channel that is too much for the board is refused, and everything stays as it was.
  - Above 10,000 Hz per channel a tip works out what that means for your board and channels: the time between two inputs, crosstalk, and the size of the file.
  - Above 2,000 Hz the Record page draws the lowest and the highest value of each millisecond. The file has every sample.

- **Stimulation:** the page *Stimulation* gives the pulses for ECT, TMS, opto and so on, started by the start trigger, and the page *Sensory stimuli* sound and air puffs: see [Stimulation](stimulation.md).
- **Training:** the page *Training* gives the mouse water or an air puff for its licks: see [Training](training.md).
- **Triggers:** every trace, and what the other programs record (ROIs, electrophysiology, behaviour camera and so on), can start a stimulation, an air puff, water or an event of your own, also from another
  computer: see [Triggers](triggers.md).

## The page Sensory stimuli on the auxiliary computer

Everything that the mouse sees, hears and feels. The virtual reality and the VR controller are opened together when you open the page for the first time.

![Sensory stimuli](screenshots/aux_vr.png)

- **Feedback** shows the chosen stimulus, and what the mouse runs moves it. *Playback* shows the visual flow of an earlier recording again, from the trigger of the next recording on. *Stop, grey screen* ends both.
- **Perturbations** are switched on and off with one button. Below it you see how many were given.
- **Air puff** and **Reward** are given once by hand here. When they come by themselves is chosen in *Settings*. A reward is shown once its valve has a line.
- **What the mouse sees**, and below it running, visual flow, rotation and perturbations of the last 10 s.
- **Recordings come first:** nothing is opened while something is recorded; it follows when the recording has ended.

## The view VR controller

The virtual reality and the VR controller, which are described below, are also in the imaging programs, for setups that have them on that computer: on the page *Sensory stimuli*, directly above
*Stimulation*, as the view *VR controller*. The other views have [sound and the air puff](stimulation.md#the-page-sensory-stimuli). It can be opened on the computer that has the projector or displays, or the board of the controller.

- **Screen of the mouse** is the list at the top: *Dome: projector and mirror* (rig4-2p-aux) or *Two flat displays in a V*, setups A to D (rig1-wf-1c-4x). A change
  asks first if a stimulus is on the screen.
- **Display for the mouse** has the stimuli, what the mouse sees, the choice of the projector, and the buttons to rotate and flip.
- **Ball and signals** is the VR controller that goes with this screen.
- **Which setups belong to a setup** is in its `rig.yaml`, or chosen in *Settings, Computers*: `vr: {rig4-2p-aux: aux}`, which stands for the VR controller and the screen of that computer. With real devices only these
  open, and only when they are checked (`ready: true`). With simulated devices every screen can be tried.
- **Recordings come first:** each picture is drawn in a process of its own. Nothing is opened or changed in this view while something is recorded; it follows when
  the recording has ended. A stimulus can be started and stopped at any time.
- On rig1-wf-1c-4x the four setups have this view together. It opens with the tab of the setup from which it was opened.

Do not start the same virtual reality as a program of its own at the same time.

## VR controller

It reads the sensor at the ball and gives running, visual flow and perturbations as voltages to the computer of the virtual reality and to
the auxiliary recorder. It takes the place of the LabVIEW program VR_controller, and runs on the computer of the auxiliary recorder.
The signals are made in a process of their own, so that they go on evenly whatever the window does.

    uv run pyris --rig "rig4-2p-aux vrcontrol" --simulate

![VR controller](screenshots/vrcontrol.png)

- **Feedback:** what the animal runs moves the virtual reality, with perturbations if they are switched on.
- **Arm playback:** the trigger of the next recording starts the visual flow of an earlier recording. Feedback follows.
- **Nothing is saved here.** Its settings go into the `.ach` file of each recording, through a small file that both programs name
  (`vr_controller_file`).
- **Sensor** (Settings, General): an optical USB mouse that looks at the ball, or a rotary encoder at the axis of the ball or wheel. The encoder either
  gives the speed as a voltage, or its signals A and B go to a counter of an NI board.

### Rotary encoder at a counter

For the usual incremental encoders with the signals A and B, for example Kübler 05.2400, Omron or Yumo E6B2-CWZ3E.

- **Power it with 5 V, never with 24 V.** Many of them put out the voltage they are powered with, and more than 5 V destroys the inputs of the board.
- **Board:** one with counters for encoders, for example of the X series. A USB-6001 or USB-6008 cannot do it, and pyRIS says so.
- **Settings, Sensor:** counter, inputs of A and B, which edges are counted (X1, X2, X4 or two pulses), direction, and a filter against noise.
- **Calibration:** turn the wheel a few times ([Calibrating the ball](#calibrating-the-ball)). With X4, an encoder of 1024 pulses should give 4096 counts for one turn.

### Mismatches started by a signal

*Started by* in the panel *Perturbations* says what starts a mismatch: the random timer, a signal at an input (`outputs.start`), or both.

- **The signal:** its rising edge starts a mismatch. It has to be high for 50 ms or longer, because the program looks at it every few milliseconds. The delay is as long.
- **Ignored:** a signal while a mismatch runs, or while the gate is closed. The window says so.
- **With opto:** the Opto module of the auxiliary recorder can give this signal, with or without light: [Opto trials by chance](stimulation.md#opto-trials-by-chance).
- **Flow left in number 1:** 0 stops the visual flow, as always; 0.5 halves it for the time of the mismatch.
- **Negative numbers** are possible, but the recorder marks only mismatches above 0 V.

### Changing gain

*Gain of the visual flow* multiplies the speed gain with a factor that changes at random intervals during feedback.

- Each factor comes once, in random order, before the first comes again. It never changes during a mismatch.
- Running and rotation keep their gain, so the recorded running signal stays right.
- The present factor is in the footer and, with a line for it (`outputs.gain`), a voltage: 1 V for a factor of 1. **Record this output,** otherwise the factor is only known from the ratio
  of visual flow and running.

A playback can also give the light of the recording again (`outputs.light_playback`), as the voltage that was recorded.

### Several controllers on one computer

rig1-wf-1c-4x has four setups, each with a mouse, a ball and a virtual reality of its own. Their controllers open in one window:

    uv run pyris --rig "rig1-wf-1c-4x vrcontrol" --simulate

- **All setups** shows the state and the signals of each. *Feedback*, *Arm playback* and *Stop* work for the ticked ones.
- **Each setup has its own page,** the usual window with its own settings, profile and calibration of the ball.
- **They are independent.** Each runs in a process of its own, with its own boards. If one stops or crashes, the others go on; *Connect all* on its
  Devices page starts it again. A setup that shares a board, a sensor or a file with another one is refused at the start.

### Calibrating the ball

Without a calibration, speeds are only known in counts of the sensor. With it the window shows cm/s, and each recording says how many cm of running one volt is.

1. Take the animal off. Measure the diameter of the ball and put a mark on it.
2. Press **Calibrate the ball** on the Control page (feedback has to be stopped), and enter the diameter and the number of turns, for example 5.
3. Press **Start**, turn the ball forward by hand, slowly and evenly, exactly this number of turns, and press **Turned**.
4. Do this three times. The window shows how far the measurements are apart; repeat them if it is more than 3 %.
5. If rotation matters, choose *Rotation* and turn the ball about its vertical axis in the same way.
6. Press **Use this calibration**.

It refuses a measurement in which the ball was turned so fast that the sensor's report overflowed, or in the wrong direction. It also shows up to which
speed the sensor is right at least: a report of the mouse holds no more than 127 counts.

- **It belongs to the setup, not to a user,** and is kept in `ball_calibration.yaml` in the folder of the setup. With another sensor, or another byte of
  its report, it is not used. **Repeat it** after a change of the ball, the sensor or its place: pyRIS cannot see that.
- **The voltages stay as they were,** so the virtual reality and older analysis see no difference.
- **In the `.ach` file:** `VR_controller.pyris_running_cm_per_V`, for the gain of that recording. The running signal is a position that wraps at ±10 V, so
  in an analysis:

      step  = diff(running);                    % volts
      step  = step - 20*round(step/20);         % it wraps
      speed = step * cm_per_V * sample_rate;    % cm/s, forward is positive

  The same goes for `pyris_rotation_deg_per_V`. Both are empty without a calibration. The recorded signal counts sudden values of the mouse half, as in
  LabVIEW, so it can show a little less than the ball moved at the very start of a run.

## Virtual reality

It draws the picture for the projector, which a spherical mirror throws onto the toroidal screen. It takes the place of the Panda3D programs
`infinite_tunnel.py`, `automated_tunnel_2d.py`, `lfmVR.py`, `movgrating_VR.py`, `localGratings_VR.py`, `movpatch_VR.py` and `noise_VR.py`.

    uv run pyris --rig "rig4-2p-aux vr" --simulate

![Virtual reality](screenshots/vr.png)

- **Tunnel:** has no end. It moves with the visual flow signal of the VR controller.
- **2D tunnel:** the mouse also turns, and runs to a blue target. There it gets a reward, the screen is grey for a pause, and the next run begins. See below.
- **LFM tunnel** (local feedback mismatch): a patch of a wall stands still for the mouse while everything else moves with its running. See below.
- **Gratings all around** and **grating patches:** one of the conditions in the table is shown at a time, with grey or the next grating
  standing still in between. Each condition has a voltage on the marker outputs, so that the recording says what was shown.
- **Grating patches on the walls** and **sparse noise:** see below.
- **Own settings:** save them as a profile. That replaces the sections with initials in the settings files of the present programs.
- **Ring on the projector:** place and size of the ring, changed on the projector at once.
- **Late pictures** are counted in the footer. More than a few: see `margin_ms` on the Settings page.
- **What the mouse sees:** a replica of the picture from the place of the mouse, straightened, and beside it a small copy of what goes to the projector.
  Both also run while the picture is in full screen on the projector. They show what pyRIS computes, not what a camera would see: if the mirror or the
  projector stands wrong, the replica does not show it.
- **Projector:** choose the screen of the computer that the picture fills. *Rotate left*, *Rotate right*, *Flip horizontal* and *Flip vertical* change the
  picture on the projector as it is at that moment, also while a stimulus is shown. What the mouse should see stays the same, so the replica of it
  does not turn. With flat displays each display is turned by itself: left stays left.
- **Calibration image**, a button below these: lines for the directions, every 30° around and every 15° up and down. It can be shown while no stimulus is. Look at the screen from the
  place of the mouse. The words can be read and are not mirrored, *AHEAD* is ahead of the mouse, the thick horizontal line is at the height of its eyes, and the two white edges of the
  ring are at the edges of the toroidal screen. If not, flip and rotate the picture and change *Ring on the projector*: the image follows at once. Save the
  settings afterwards. Press the button again for the grey screen. No marker is given, and the ball does not move the image.

### 2D tunnel

![2D tunnel](screenshots/vr-tunnel-2d.png)

It needs two inputs from the VR controller on one board: running and turning. Enter the input of the turning, the digital output for the reward and, if the
recorder should have them, the outputs for the place and the heading on the page Settings, Board.

Each run begins at the start of the tunnel.

- **Length:** from the start to the target. The tunnel becomes longer as the mouse gets better: after every 4 rewards the mean time between them is compared with the
  wanted one (26 s). If the mouse is faster, the tunnel becomes longer by the same factor, by half at most. It never becomes shorter by itself. The page shows the length
  of the next run and the mean time between the rewards. **Enter the length for each mouse:** the last one stays there. It counts from the next run on.
- **`.vrd` file:** each recording of the auxiliary recorder on the same computer gets one, with the length, the time of each run and the mean time between the rewards, as before.
  The same file has to be entered in both programs: *File with what is shown* here, *File with what the virtual reality shows* there.
- **Outputs for the recorder:** x, y, heading and perturbation, each on an analog output of its own. The reward is a digital output, which the recorder can have
  on one of its inputs.
- **Turn the view once in a run:** a perturbation. The view jumps to the left or right between two places in the tunnel, in as many of the runs as entered.
- **Give a reward** and **Back to the start** work while the tunnel is shown.
- The log says when the mouse has reached the target and how long it took.

The reward output is on for one picture, 1/60 s with a projector at 60 Hz. How much the mouse gets depends on what the output switches.

### LFM tunnel

![LFM tunnel](screenshots/vr-lfm.png)

The VR controller asks for a patch with the voltage of a second input, for as long as the voltage stays. The page shows which voltage stands for which patch. When it
ends, the patch moves on with the wall, and the next one can come when the mouse has passed it. A digital output says when that is. With 1 V nothing is
changed here: then the VR controller itself stops the visual flow. Other patches and sizes are entered under `lfm`, `conditions` in the settings of the setup.

### Patches on the walls and sparse noise

![Patches on the walls](screenshots/vr-wall-patches.png)

**Patches on the walls:** gratings on one of four places of the walls (left or right, above or below the eye) or on both walls, one at a time in random order, with grey in
between. The marker output says which. Other places are entered under `wall_patches`, `conditions` in the settings of the setup.

![Sparse noise](screenshots/vr-sparse-noise.png)

**Sparse noise:** a few black and white dots on grey, others every 0.25 s, for 590 s; then the screen is grey. The places of all dots go into the `.vrd` file of the recording, a line for
each picture, and the marker output has a short pulse when the dots change. Begin the recording before *Show*, so that the first line belongs to the first pulse.

Both tunnels, the patches on the walls and the sparse noise are only for the toroidal screen.

### Two flat displays instead of the toroidal screen

rig1-wf-1c-4x has two flat displays in front of each mouse, which meet in a V. The four virtual realities open in one window, each drawn in a process of
its own:

    uv run pyris --rig "rig1-wf-1c-4x vr" --simulate

The displays are like two windows to the tunnel or the gratings: each pixel shows what the mouse would see in its direction. For that pyRIS has to know where
the displays are, so measure at each setup, and enter on the page Stimulus:

- width and height of the visible part of one display,
- the angle between the two,
- the distance from the eye straight ahead to the edge where they meet,
- the height of the eye above the lower edge of the visible part,
- the gap: what is not visible where they meet, both frames together.

Nothing is shown on real displays before what the chosen stimulus needs is entered. The tunnel, the gratings all around and the patches are the same as on the
toroidal screen, in the same units, and need all of it.

Two more stimuli are there for flat displays. They take the place of `infinite_tunnels_main.py` and `movgratings_main.py` (VR_HAS), and are drawn evenly on
the glass, not for the eye, so they do not need the angle, the distance and the height of the eye:

- **Stripes on the displays:** upright, over the whole height. They move outwards when the mouse runs forward.
- **Gratings on the displays:** one grating over both, in eight directions, with the voltages of the present program on the marker output.

**The same in all four.** Gratings and patches have the same settings on all pages, and all setups show the same one at the same time, also one that is
started later. Tick *Own gratings for each setup* on the overview to give each its own settings and order.

**Slow running.** On rig1-wf-1c-4x small changes of the visual flow are dropped as noise, as in the present program. Tick *Slow running moves the picture
too* on the page Stimulus to keep them until they have added up.

**One board for the inputs of all four.** A board gives its inputs to one program only, so one process reads them and passes them on. If the board is
unplugged, the stimuli that move stop with a message; pyRIS opens it again by itself, and *Show* goes on.
