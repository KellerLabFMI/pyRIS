# Auxiliary recorder and VR controller

Two programs that run beside the imaging, usually on the same auxiliary computer. Neither has run with a real board or sensor yet.

## Auxiliary recorder

It records the signals that belong to a recording but are not images: running, visual flow, perturbations and so on. It takes the place of
the LabVIEW program AuxRec.

    uv run pyris --rig rig4-aux --simulate

It is a page beside *Imaging* and *Electrophysiology*, and can be opened only on the computer that has its board: see
[Pages and computers](setups-and-devices.md#pages-and-computers).

![Auxiliary recorder](screenshots/auxrec_record.png)

It follows a **leader**, the program that starts the recordings: two-photon or widefield imaging, an EEG or an ephys recorder. The leader can
run on the same computer or on another one.

- **When it records:** it listens to all channels all the time. When "pyRIS start trigger in" rises, it records, from 1 s before that moment
  until 1 s after the signal has fallen. Both times are set in the window.
- **One file per rise:** each file of a long widefield recording gets its own auxiliary file. The seconds before and after overlap; nothing
  is missing between them. The leader's limit for the length of a file (Settings, Storage there) therefore holds for these files too.
- **Files:** `S1-T<stack ID>.lvd` and `.ach`, as AuxRec wrote them.
- **Stack ID:** the one of the leader, read from its file (`current_stack_id_file`, see
  [Files](files.md#for-an-auxiliary-program)). If there is no new number, the recording is kept as `aux_<date>_<time>`, with a message that
  stays until it is acknowledged.
- **Channels** are in the table of the Channels page. They count as soon as you press Apply, without a restart; listening is interrupted for
  a moment. During a recording only *Show* can be changed.
  - The pencil beside input, values, key and description opens a field to type in. An input that the connected board does not have, with the
    wiring that is set, is refused.
  - *Show*: the channel is drawn on the Record page. *Save*: it is in the `.lvd` and `.ach` files. A channel that is shown but not saved
    says so above its trace, and the `.ach` file names the channels that were left out (`pyris.channels_not_saved`).
  - *Name*: choose one of the lab's known signals (`devices/signal-*.yaml`), which also fills in values, key and description, or type a
    new name. A new name stays in your list.
  - The trigger channel is always saved and keeps its name in the file (`shutter`), because the analysis programs look for it.
  - The table, the trigger and your own names are in the user profile that is open, or in `settings.yaml` of the setup if there is none.
- **Sampling rate:** in Settings, *Board*. The highest rate that the connected board can give is above this field, and below the table of the Channels page, where it follows the
  table while you add and remove channels. Most boards read their inputs one after the other, so it is shared by all channels in the table, also by those that are neither shown nor saved. A
  rate or a channel that is too much for the board is refused, and everything stays as it was.
  - Above 10,000 Hz per channel a tip works out what that means for your board and channels: the time between two inputs, crosstalk, and the size of the file.
  - Above 2,000 Hz the Record page draws the lowest and the highest value of each millisecond. The file has every sample.

- **Stimulation:** the page *Stimulation* gives the pulses for ECT, TMS, opto and so on, started by the start trigger: see [Stimulation](stimulation.md).

## VR controller

It reads the sensor at the ball and gives running, visual flow and perturbations as voltages to the computer of the virtual reality and to
the auxiliary recorder. It takes the place of the LabVIEW program VR_controller, and runs on the computer of the auxiliary recorder.

    uv run pyris --rig rig4-vrcontrol --simulate

![VR controller](screenshots/vrcontrol.png)

- **Feedback:** what the animal runs moves the virtual reality, with perturbations if they are switched on.
- **Arm playback:** the trigger of the next recording starts the visual flow of an earlier recording. Feedback follows.
- **Nothing is saved here.** Its settings go into the `.ach` file of each recording, through a small file that both programs name
  (`vr_controller_file`).
- **Sensor:** an optical USB mouse that looks at the ball, or a rotary encoder at its axis that gives the speed as a voltage (Settings, General).

### Several controllers on one computer

rig1-wf-1c-4x has four setups, each with a mouse, a ball and a virtual reality of its own. Their controllers open in one window:

    uv run pyris --rig rig1-wf-1c-4x-vrcontrol --simulate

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
