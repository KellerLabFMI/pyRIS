# Stimulation

One page for everything that acts directly on the brain: light, current, magnetic pulses. You put your experiment together from **modules**, and use one or several at once. What the mouse sees, hears and feels is on the page [Sensory stimuli](sensory-stimuli.md).

![The Stimulation page](screenshots/stim.png)

> **Not tried on hardware yet.** Before an animal is connected, look at the triggers with an oscilloscope.

| Section | |
|---|---|
| [Give pulses](#give-pulses) | the steps for every module |
| [Modules](#modules) | what there is |
| [Which computer has the line?](#which-computer-has-the-line) | Main or Aux computer |
| [Trains and bursts](#trains-and-bursts) | what the settings mean |
| [Opto trials by chance](#opto-trials-by-chance) | laser and control light in random order |
| [Photoconversion](#photoconversion) | CaMPARI2 |
| [Your own module](#your-own-module) | any pulse shape on any line |
| [How exact is the timing?](#how-exact-is-the-timing) | steps and delays |
| [What is saved](#what-is-saved) | |

## Give pulses

1. ***Add module*,** if yours is not in the list.
2. **Enter its line** in the panel *Lines*, then *Apply*. Without a line you can look at the module, but not arm it.
3. **Set its times.** They count from the start of the recording. The plot shows the pulses of all used modules together. Instead, a module can wait for [a trigger](triggers.md), such as the start of running.
4. Press ***Arm***. On an Aux computer, *Listen* has to be on.
5. **Start the recording** on the Main.

**To stop:** on an Aux computer, *Stop stimulation* sets all lines low, and the recording goes on. On the Main the pulses are part of the recording, so *Stop* ends both.

- **The name of a module is lit while your experiment uses it.** Pressing it only shows it. *Leave out* takes it out for a while, *Use* takes it in again. The cross takes it off the page; its settings stay.
- **A change disarms.** A new setting or line, *Disarm*, or a restart. TMS, DBS, transcranial, tTIS and opto otherwise stay armed for the next recordings.
- **ECT and tDCS are armed for one recording.** ECT gives one shock. Its duration has no preset: enter it.
- **Used but not armed?** The Main refuses to record. An Aux computer cannot refuse, so it reports an error.
- **Long recordings** in several files: the pulses go through.

## Modules

![The list of Add module](screenshots/stim_add_module.png)

| Module | What pyRIS gives | Offered |
|---|---|---|
| **Opto** | pulses for the laser, or [trials by chance](#opto-trials-by-chance). On the Main also targets, power and a sequence: [widefield](widefield.md#opto-stimulation), [two-photon](two-photon-stimulation.md), [fibers](fiber.md#protocols) | with an opto laser |
| **[Photoconversion](#photoconversion)** | violet light at fixed times, or when the mouse runs or sees something | on setups that name it in `stim_lines` |
| **ECT** | one trigger for the shock generator, and a relay that disconnects the EEG from 200 ms before to 200 ms after | everywhere |
| **TMS** | one trigger for each pulse, in bursts and trains | everywhere |
| **DBS**, **Transcranial** | the same, or [current through electrodes](electrodes.md#stimulation-through-electrodes) | everywhere; the current with an XDAQ |
| **[tTIS](ttis-tdcs.md)**, **[tDCS](ttis-tdcs.md)** | sines or a steady voltage for a current stimulator | everywhere, on an Aux computer |
| **[Patch clamp](patch-clamp.md#protocols)** | current or voltage through the pipette, in sweeps. It is not armed: *Run protocol* starts it, at once or with the next recording | with an amplifier |
| **[Your own](#your-own-module)** | square pulses on a digital line, or waves in volts | where the line can be driven |

**ECT, TMS, DBS and transcranial are triggers.** Current, strength and shape are set at the stimulator. Only with an XDAQ is pyRIS itself the stimulator for DBS and transcranial.

## Which computer has the line?

Each module has its line on the board of one computer, and only pyRIS there controls it. The other computers say where that is. *The lines are on* lists all [computers of the setup](several-computers.md). Set it on all of them, then enter the line there.

| Line on | Good for | Example |
|---|---|---|
| **Main** | pulses at a known place in a frame, such as opto between two frames | `port0/line8` |
| **Aux computer** | everything else. The start signal of the recording starts the pulses, which then run on the clock of that board | `Dev1/port0/line8`, or `Dev1/ao3` for a pulse of 5 V |

On the Main, ECT, TMS, DBS and transcranial are possible only on widefield setups whose cameras the board triggers. On two-photon setups, and with a camera that runs at its own rate, use the Aux computer. For opto choose the computer in *Settings, The opto stimulation line is on*.

## Trains and bursts

```
     train on                    train off
|<------------------->|<---------------------->|
  ||||   ||||   ||||                              ||||   ||||   ||||
  burst  |<---->|
         1 / inter burst frequency
```

| Setting | Meaning |
|---|---|
| First pulse after | from the start of the recording |
| Pulse width | how long the line is high |
| Pulses per burst, intra burst frequency | the pulses in one burst; 1 gives single pulses |
| Inter burst frequency | bursts (or single pulses) per second in a train |
| Train on, train off, number of trains | how long a train lasts, the pause after it, and how many there are |

Settings that do not fit each other are refused, not changed. An example is a burst that is longer than the time to the next one.

## Opto trials by chance

On an Aux computer, choose *Trials by chance* at *Light*. Trials come at random intervals, some with the laser, the others with a control light.

![Opto trials by chance](screenshots/stim_opto_trials.png)

- **Drawn before the recording.** The plot shows all trials, and the board plays them by its own clock.
- **Laser or control light:** *Laser in* 50 % of 100 trials is exactly 50. Only the order is by chance. Without a line for the control light, the other trials have no light at all.
- **Durations, pulse rates, powers:** lists with commas. Each value comes equally often. A rate of 0 is steady light.
- **Power** needs an analog output that sets the power of the laser. *Volts for 100 %* is in its manual. On a digital line every trial has the power that is set at the laser.
- **The same trials again?** The number they were drawn with is in the `.ach` file (`drawn_with`). Enter it at *Order*.

<details>
<summary>Together with mismatches of the virtual reality</summary>

Enter the line that goes to the VR controller, and there the input (`outputs.start`): see [Perturbations](vr-controller.md#perturbations). The four shares say how often each kind comes: light alone, light with a mismatch, light before a mismatch, mismatch alone. How long a mismatch lasts is set in the VR controller, so make the interval between trials longer than that.

`_estim.csv` has every pulse of `trigger` (laser), `control` and `mismatch`. A mismatch that the VR controller really gave is there as module `vr`, if the recorder has the perturbation signal.

Not possible: trains with a random number of pulses. A masking light can be [a module of your own](#your-own-module) on the page *Sensory stimuli*.

</details>

## Photoconversion

Violet light turns CaMPARI2 from green to red in neurons that are active at that moment. This module gives the light at the moments that you choose. The presets are those of [O'Toole, Oyibo and Keller 2023](https://doi.org/10.1016/j.neuron.2023.08.015): 1 s of light, at most 50 times.

![Photoconversion on the Stimulation page](screenshots/stim_photoconversion.png)

| Light | Given when | Condition (preset) |
|---|---|---|
| At fixed times | after the first delay, then at equal intervals | none |
| Running onset | the speed rises by 1.4 cm/s within 500 ms | below 1 cm/s from 1500 to 500 ms before |
| Visual onset | the signal of the visual stimulus begins | mouse slower than 0.5 cm/s |
| Mismatch | the visual flow halts | mouse faster than 2 cm/s |

It can also wait for [any other trigger](triggers.md).

- **Number of stimuli** counts for one recording. With events it is the most that are given.
- **Time between stimuli** is the shortest time from one to the next with events. An event within it gets no light.
- **Running signal:** centimetres for one volt. At 0 it is taken from the VR controller on this computer, if its [ball is calibrated](vr-controller.md#calibrate-the-ball). Without either, light at events is refused.
- **Mirrors:** with a line for X and Y the light goes to two places in turn, 60 times per second. Between the stimuli the laser is off and the mirrors are at 0 V.
- **Power** is set at the laser. pyRIS does not know it.

<details>
<summary>How late the light comes</summary>

The auxiliary recorder looks for the events every 5 ms, so the light comes up to about 10 ms after the event. This is not measured on a board yet. `event_s` in `_estim.csv` is the time of the event; `on_s` is the time at which the board was told to play. For the exact time record the laser trigger on an input.

No light is given once the start signal is low. A stimulus that is on then ends about 1 s later at the latest. Which inputs show the events is set in `events` of the setup.

</details>

## Your own module

*Add module*, *Make my own…* It belongs to the page on which you make it: *Stimulation*, or *Sensory stimuli* for what the mouse sees or hears.

![The function generator](screenshots/stim_generator.png)

1. Enter a name, choose *Digital (TTL)* or *Analog (volts)*, enter the line, and press *Apply*.
2. For an analog output also enter the lowest and highest voltage that the device on it may get. Anything beyond is refused, not cut off.
3. Program the pulses as steps, one after the other. The plot beside the table shows the first burst of the chosen step, the one below shows everything over time.
4. Use and arm it like the other modules.

| Setting of a step | Meaning |
|---|---|
| Shape of a pulse | square, biphasic, sine, sine on one side of 0 V, triangle, ramp up, ramp down. A digital line gives only square pulses |
| Height | volts at the peak. Negative volts turn the shape over |
| Pause before | from the end of the step before; for the first step from the start of the recording |
| the others | as in [Trains and bursts](#trains-and-bursts) |

*Example:* a ramp of 500 ms, a pause of 1 s, then 20 sine waves at 10 Hz are two steps. For waves without a gap, make the pulse as long as the time from one to the next: 100 ms at 10 Hz.

| Computer | Digital | Analog |
|---|---|---|
| Aux computer | port0 of the board with the start trigger | its analog outputs, for example `Dev2/ao1`, -10 to 10 V at most |
| Main, widefield with cameras triggered by the board | a free line of port0 | no: the analog outputs belong to the galvos |
| Main, two-photon or a camera at its own rate | no | no |

The line is at 0 V before, between and after the pulses. *Delete module…* removes it for good.

## How exact is the timing?

The bar *Timing* at the bottom of the page tells it for the module that is shown. Two numbers matter: the **step** on which each pulse begins and ends, and the **delay** before the first pulse.

| Line on | Step | Delay after the start trigger |
|---|---|---|
| Aux computer | 10 µs; 0.1 ms for a board that cannot | less than one step: the trigger starts the board itself |
| Main, widefield and fiber photometry | 10 µs | none: the pulses are played with the triggers of the cameras |
| Main, two-photon (opto) | 42 µs at 12 kHz, one line of the scanner | none |
| Patch clamp | 10 µs, or one sample of the inputs (50 µs at 20 kHz) | about 0.4 ms |
| Current through electrodes (XDAQ) | 33.3 µs at 30 kHz | about 0.4 ms |
| after [a trigger](triggers.md) in the traces | as above | up to about 10 ms |

These are the values by design; those of the ephys modules were measured with simulated boards.

![What steps of 10 µs need](screenshots/stim_timing.png)

*Requirements and limits…* lists what a step needs. pyRIS asks the connected board, and marks each point as met, not met, or to be checked by you.

<details>
<summary>What is refused, long patterns, how to see the steps in a recording</summary>

- **What the board cannot do is refused when you arm,** with the reason. For steps of 10 µs on digital lines it needs a clock for them, as NI X Series boards (63xx) have. M Series boards (62xx) have none; their analog outputs can be used instead.
- **What only makes the delay longer is never refused:** a board at a USB cable, a busy computer or a slow detector. The list says it.
- **Pulse width:** a width that is not a whole number of steps is refused, and the two nearest are named. The times between pulses may be anything: each pulse begins on the nearest step.
- **Current through electrodes in steps of 10 µs:** not with the headstage. Use a stimulator of its own and give its trigger from the Aux computer.
- **Long patterns:** up to 4 h. The board has the next 20 s in its memory, and pyRIS adds to it while it plays. If the computer ever stops for longer, the board stops between two pulses, all lines go low, and an error says so. Nothing is played twice or moved.
- **To see such steps in the recording** the auxiliary recorder needs as many samples per second, 100,000 for 10 µs. The tip *What to know at the limit* works out what that means for your board. The pulses do not need it.

</details>

## What is saved

`<recording>_estim.csv` lists every pulse, beside the recording of the computer that gave it: module, line, begin and end, shape and volts (`ttl` for a trigger). On the Main there is also the frame of each channel. What waited for a trigger has its time (`event_s`). A sound has its frequency as the shape. The auxiliary recorder also writes the settings into its `.ach` file.

> These are the times that the board was told to play. **To know what reached the animal, record the trigger** on an input of the auxiliary recorder.

**On screen,** pulses stand below the traces of the images, in the colour of their light: on the Imaging page during a recording for what this computer gives, and in the Data viewer for everything that was given. The lightning button shows or hides them. The Data viewer also shows the [mean response around each stimulus](data-viewer.md#mean-response-around-a-stimulus).

## Adding a module

For programmers. A module is a class in `src/pyris/engine/stim/modules.py` with its name, its lines and its settings, and an entry in `settings.py` beside it. The page, arming, triggers and files come with it.

- With `sensory = True` it is on the page *Sensory stimuli*.
- A setup shows it from the start if it is in `stim.added` of its `rig.yaml`; otherwise it is in the list of *Add module*.
- A stimulator that needs more than a trigger gets a view of its own, which is given to `StimPage` (`views`). A device that belongs to certain modules, such as a micromanipulator, gets a panel beside them (`panels`).
