# VR controller

Reads how the mouse runs on the ball, and gives running, visual flow and perturbations as voltages. The [virtual reality](virtual-reality.md) moves with them, and the [auxiliary recorder](auxiliary-recorder.md) records them.

![VR controller](screenshots/vrcontrol.png)

> Not run with a real board or sensor yet. Try it: `uv run pyris --rig "rig4-2p-aux vrcontrol" --simulate`

It is the view *VR controller* of the page [Sensory stimuli](sensory-stimuli.md), or a window of its own. Do not run both at the same time.

## Use it

- ***Feedback*:** what the animal runs moves the virtual reality.
- ***Arm playback*:** the trigger of the next recording starts the visual flow of an earlier recording, whatever the mouse does. Feedback follows.
- **Nothing is saved here.** Its settings go into the `.ach` file of each recording.

## The sensor

*Settings, General*. Either an optical USB mouse that looks at the ball, or a rotary encoder at the axis of ball or wheel.

### Rotary encoder

For the usual encoders with the signals A and B, for example Kübler 05.2400, Omron or Yumo E6B2-CWZ3E. Some give the speed as a voltage; others go to a counter:

> **Power it with 5 V, never with 24 V.** Many put out the voltage that they are powered with, and more than 5 V destroys the inputs of the board.

- **Board:** one with counters for encoders, such as the NI X series. A USB-6001 or USB-6008 cannot do it.
- ***Settings, Sensor*:** counter, inputs of A and B, which edges are counted (X1, X2, X4 or two pulses), direction, and a filter against noise.
- With X4, an encoder of 1024 pulses gives 4096 counts for one turn.

## Calibrate the ball

Without this, speeds are only known in counts of the sensor. With it you see cm/s, and each recording says how many cm of running one volt is.

1. Take the animal off. Measure the diameter of the ball and put a mark on it.
2. Stop the feedback, press **Calibrate the ball**, and enter the diameter and the number of turns, for example 5.
3. Press **Start**, turn the ball forward by hand, slowly and evenly, exactly this number of turns, and press **Turned**.
4. Do this three times. Repeat it if the measurements are more than 3 % apart.
5. If rotation matters, choose *Rotation* and turn the ball about its vertical axis in the same way.
6. Press **Use this calibration**.

**Do it again** after a change of the ball, the sensor or its place. pyRIS cannot see that. The calibration belongs to the setup, not to a user.

<details>
<summary>Running speed in your analysis</summary>

`VR_controller.pyris_running_cm_per_V` in the `.ach` file is for the gain of that recording. The running signal is a position that wraps at ±10 V:

```matlab
step  = diff(running);                    % volts
step  = step - 20*round(step/20);         % it wraps
speed = step * cm_per_V * sample_rate;    % cm/s, forward is positive
```

The same goes for `pyris_rotation_deg_per_V`. Both are empty without a calibration. The voltages themselves do not change by a calibration, so older analysis sees no difference. Sudden values of the mouse count half, as in LabVIEW, so the signal can show a little less than the ball moved at the very start of a run.

</details>

<details>
<summary>When a measurement is refused</summary>

If the ball was turned in the wrong direction, or so fast that the sensor's report overflowed: a report of the mouse holds no more than 127 counts. The window also shows up to which speed the sensor is right at least.

</details>

## Perturbations

*Started by* in the panel *Perturbations* says what starts a mismatch: the random timer, a signal at an input, or both.

- **Flow left in number 1:** 0 stops the visual flow for the time of the mismatch; 0.5 halves it. Negative numbers are possible, but the recorder marks only mismatches above 0 V.
- **By a signal** (`outputs.start`): its rising edge starts a mismatch. It has to be high for 50 ms or longer, because the program looks at it every few milliseconds. The delay is as long. A signal during a mismatch, or while the gate is closed, is ignored, and the window says so.
- **With opto:** the module *Opto* can give this signal, with or without light: see [Opto trials by chance](stimulation.md#opto-trials-by-chance).

## Changing gain

*Gain of the visual flow* multiplies the speed with a factor that changes at random intervals during feedback. Each factor comes once, in random order, before the first comes again. It never changes during a mismatch. The recorded running signal stays right.

> **Record this output** (`outputs.gain`: 1 V for a factor of 1). Otherwise the factor is only known from the ratio of visual flow and running.

A playback can also give the light of the recording again (`outputs.light_playback`), as the voltage that was recorded.

## Several setups on one computer

Several mice, each with a ball and a virtual reality of its own, in one window: `uv run pyris --rig "rig1-wf-1c-4x vrcontrol" --simulate`

- **All setups** shows the state and the signals of each. *Feedback*, *Arm playback* and *Stop* work for the ticked ones.
- **Each has its own page** with its own settings, profile and calibration.
- **They are independent.** If one stops or crashes, the others go on; *Connect all* on its *Devices* page starts it again. A setup that shares a board, a sensor or a file with another one is refused at the start.
