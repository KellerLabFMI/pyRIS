# Stimulation

All stimulation that acts directly on the brain is on one page, **Stimulation**. What the mouse sees, hears and feels is on the page above it, [**Sensory stimuli**](#the-page-sensory-stimuli). Both are made of modules. Use one, or several together, for your experiment.
Like every page it can be [detached](window.md) into a window of its own.

Each setup begins with the modules that belong to it. On the imaging computer *Add module* opens the list of all others, and *Make my own…* is for [a new one](#your-own-module). The cross beside a module takes it off the page; its
settings and lines stay. On the auxiliary computer you tick them on the page *Devices*.

## On the auxiliary computer

![Stimulation: the viewer](screenshots/stim_viewer.png)

*Viewer* has what you need during an experiment:

- **The list** shows the devices of the setup, each with its settings in short.
- **Pulses on / Pulses off** switches the chosen device. On: each recording gets its pulses. During a recording the same button stops the pulses of all devices at once; the recording goes on.
- **Leave them off** is there after a new start if the pulses were on in the last session: pulses are never switched on by themselves, and until you decide, each recording says that they are missing.
- **Give one train** gives one train now, for example to look at the light. It is in no recording: if one begins meanwhile, the train ends. ECT, and a train that is longer than 60 s, are not given by hand.
- **Given** counts the trains since pyRIS was started.
- At the right: one train as it is given, and the copy of the pulses with the running of the mouse.

*Settings* is the page with the pulses, the lines and the triggers of each device, as described below.

**Devices of this setup:** on the page *Devices*, *Stimulation*. A tick puts a device on the page; with none, the page is not in the list at the left. For each you can enter the line, the recorder channel with the copy of its
pulses, the wavelength of the laser or LED, and the power that you set by hand. The choice is kept in your profile.

## The page

![The Stimulation page](screenshots/stim.png)

| Module | What pyRIS gives | Offered |
|---|---|---|
| Opto | pulses for the laser, or [trials by chance](#opto-trials-by-chance) with a control light and mismatches; on Main also targets, power and a sequence | on setups with an opto laser (`hardware.opto`), also rig8-fiber |
| [Photoconversion](#photoconversion) | violet light at fixed times, or at running onset, visual onset or mismatch; two mirrors, if the setup has them | on setups that name it in `stim_lines`: rig4, rig2-wf-1c, rig1-wf-optostim |
| ECT | one trigger for the shock generator, and a relay that disconnects the EEG from 200 ms before to 200 ms after | everywhere |
| TMS | one trigger per pulse, in bursts and trains | everywhere |
| DBS | the same; or [current through electrodes](ephys.md#stimulation-through-electrodes) | everywhere; the current in the ephys program with an XDAQ |
| Transcranial | as DBS | as DBS |
| [tTIS](#ttis-and-tdcs) | temporal interference: two sines of slightly different frequency for two current stimulators | everywhere, on the Aux computer |
| [tDCS](#ttis-and-tdcs) | a steady voltage with ramps for a current stimulator | everywhere, on the Aux computer |
| [Sound](#sound), on the page *Sensory stimuli* | tones or white noise from a sound card | everywhere, on the Aux computer with the card |
| Patch clamp | current or voltage through the pipette, in sweeps | in the [ephys program](ephys.md#patch-clamp), which has the amplifier |
| [Your own](#your-own-module) | what you program: square pulses on a digital line, or waves in volts on an analog output | where the line can be driven, see there |

ECT, TMS, DBS and transcranial are triggers. Current, strength and shape are set at the stimulator. Only the ephys program with an XDAQ is itself the
stimulator for DBS and transcranial: there the page sets the current of each electrode.

> **Not tried on hardware yet.** The lines and what has to be checked are in the `TODO.md` of each setup. Before an animal is connected, look at the
> triggers with an oscilloscope.

## Where the line is

**Main** is the computer that images, an **Aux computer** one that waits for its start signal and has the auxiliary recorder. *The lines are on* lists all computers of the setup, with the names that
you gave them. A setup with one computer has both boards on Main.

Each module has its line on the board of one computer, and only pyRIS on that computer controls it. On the other computers the page says where it is
controlled, and shows no controls.

- **ECT, TMS, DBS, transcranial:** choose the computer and enter the line in the panel *Lines*, then *Apply*. Do it on all computers of the setup. The line
  belongs to one board, so it has to be entered again after a change of the computer.
- **Opto:** the computer is chosen in Settings, *The opto stimulation line is on*. pyRIS on Main then leaves the laser alone, and
  hides its other opto controls.
- **Line not set:** a placeholder. The module can be looked at but not armed, and no output is touched.

| Where | Good for | Lines |
|---|---|---|
| Main | pulses at a known place in a frame, such as opto between two frames | a free line of port0, for example `port0/line8` |
| Aux computer | everything else. The start trigger of the recording starts the pulses, which then run on the clock of that board | on the board with the start trigger: `Dev1/port0/line8`, or `Dev1/ao3` for a pulse of 5 V |

On Main ECT, TMS, DBS and transcranial pulses are possible only on widefield setups whose cameras the board triggers. On the
two-photon setups, and with a camera that runs at its own rate, use the Aux computer. tTIS and tDCS need analog outputs, so they are always there.

## Giving pulses

1. *Add module*, if it is not in the list. Its name is lit while the experiment uses it. *Leave out* takes it out for a while, *Use* takes it in again.
   To look at a module, press its name: that never switches it on, off or disarms it. The plot marks its pulses *not used*.
2. Set its times. They count from the start of the recording. The plot shows the pulses of all used modules together.
   On the Aux computer it can also wait for [a trigger](triggers.md): any recorded trace, running onset, visual onset, mismatch, or a script of your own. Then the times count from the trigger.
3. Press *Arm*. On the Aux computer *Listen* has to be on, and the start trigger low.
4. Start the recording on Main.

- **Armed until you change something:** a new setting or line, *Disarm*, or a restart disarms the module. TMS, DBS, transcranial, tTIS and opto stay armed
  for the next recordings.
- **ECT is armed for one recording,** and so is tDCS. ECT gives one shock. Its duration has no preset: enter it.
- **Used but not armed:** Main refuses to record. The Aux computer cannot refuse, so it reports an error.
- **Recording in several files:** the pulses go through. A new file does not start them again.
- **To stop:** on the Aux computer *Stop stimulation* sets all lines low, and the recording goes on. On Main the pulses are
  part of the recording, so *Stop recording* ends both.

Patch clamp is not armed either: *Run protocol* starts it, at once or with the next recording. Beside it is the panel of the
[micromanipulator](ephys.md#micromanipulator).

Opto on Main is not armed. It follows its own plan: see [Widefield](widefield.md#opto-stimulation),
[Two-photon](two-photon.md#opto-stimulation) and, with protocols for single fibers, [Fiber photometry](fiber.md#protocols).

## Steps and delays

The bar *Timing* at the bottom of the page says how exactly the module that is shown is timed. Two numbers are kept apart: the **step**, on which each pulse begins and
ends, and the **delay** before the first pulse.

| Line on | Step | Delay after the start trigger |
|---|---|---|
| Aux computer | 10 µs; 0.1 ms can be chosen for a board that cannot | less than one step: the trigger starts the board itself |
| Main, widefield and fiber photometry | 10 µs, one sample of its board | none: the pulses are played with the triggers of the cameras |
| Main, two-photon (opto) | 42 µs at 12 kHz, one line of the scanner | none: counted in lines of the scanner |
| [Ephys](ephys.md), patch clamp | 10 µs, or one sample of the inputs (50 µs at 20 kHz) | about 0.4 ms: the program sees the trigger and starts the command |
| Ephys, DBS and transcranial through electrodes (XDAQ) | 33.3 µs at 30 kHz, one sample of the headstage; shorter is not possible | about 0.4 ms, in the same way |

In the ephys program an event can start the pulses, too: patch clamp, light and [current through electrodes](ephys.md#current-at-events), about 0.5 ms after it.

These are the values by design; the delays of the ephys program were measured with simulated boards. Nothing has been measured on a real board. For the ephys modules the bar shows the delays
of your own computer, as they are measured with each start and each answer of the closed loop.

- **Requirements:** *Requirements and limits…* lists what the step needs. pyRIS asks the connected board and marks each point as met, not met, or to be checked by you.
  The list also opens before a shorter step is used.
- **Current through electrodes in steps of 10 µs:** not with the headstage. Use a stimulator of its own and give its trigger from the Aux computer.
- **What only makes the delay longer is never refused:** a board at a USB cable, a busy computer or a slow detector. The list says it.
- **What the board cannot do is refused when you arm,** with the reason. For steps of 10 µs on digital lines it needs a clock for them, as NI X Series boards (63xx) have.
  M Series boards (62xx) have none; their analog outputs can be used in place of it.
- **Pulse width:** a width that is not a whole number of steps is refused, and the two nearest are named. The times between pulses may be anything: each pulse
  begins on the nearest step.
- **Long patterns:** up to 4 h. The board has the next 20 s in its memory, and pyRIS adds to it while it plays. If the computer ever stops for longer, the board stops between two pulses, all lines
  go low, and an error says so. Nothing is played twice or moved.
- **After [a trigger](triggers.md#how-late)** in the traces: up to about 10 ms, whatever the step, because the program finds it in the inputs.
- **To see such steps in the recording** the auxiliary recorder needs as many samples per second, 100,000 for 10 µs. The tip *What to know at the limit* works out for your board and
  channels what that means: the fastest possible rate, the time between two inputs, crosstalk, and the size of the file. The same tip is in Settings, *Board*, for rates above 10,000 Hz. The pulses do not
  need it.

![What steps of 10 µs need](screenshots/stim_timing.png)

## Opto trials by chance

On the Aux computer. Choose *Trials by chance* at *Light*: trials then come at random intervals, some with the laser, the others with a control light.

![Opto trials by chance](screenshots/stim_opto_trials.png)

- **Drawn before the recording:** the plot shows all trials, and the board plays them by its own clock. Nothing is decided while they run.
- **Laser or control light:** *Laser in* 50 % of 100 trials is exactly 50. Only the order is by chance. Without a line for the control light the other trials have no light at all.
- **Durations, pulse rates, powers:** lists with commas. Each value comes equally often, in random order. A rate of 0 is steady light.
- **Power:** needs an analog output that sets the power of the laser, for example `Dev1/ao3`. *Volts for 100 %* is what the laser takes at its full power: see its manual. On a digital line
  every trial has the power that is set at the laser.
- **Mismatches:** enter the line that goes to the VR controller, and there the input (`outputs.start`), see [Mismatches started by a signal](auxiliary-and-vr.md#mismatches-started-by-a-signal). The four
  shares say how often each kind comes: light alone, light with a mismatch, light before a mismatch, mismatch alone. How long a mismatch lasts is set in the VR controller, so make the
  interval between trials longer than that.
- **Another order for each recording:** with *Order* at *New each time*. The number it was drawn with is in the `.ach` file (`drawn_with`); enter it at *Order* to get the same trials again.
- **What was given:** `_estim.csv` has every pulse of `trigger` (laser), `control` and `mismatch`. A power below 100 % is seen in the volts. A mismatch that the VR controller really gave is
  there as module `vr`, if the recorder has the perturbation signal.

Not there: trains with a random number of pulses. A masking light can be [a module of your own](#your-own-module) on the page *Sensory stimuli*, and that page has [air puffs](#air-puff) too.

## Photoconversion

Violet light turns CaMPARI2 from green to red in neurons that are active at that moment. This module gives the light at the moments you choose. It replaces the
LabVIEW programs for photoconversion. The presets are those of
[O'Toole, Oyibo and Keller 2023](https://doi.org/10.1016/j.neuron.2023.08.015) (read in the preprint): 1 s of light, at most 50 times.

![Photoconversion on the Stimulation page](screenshots/stim_photoconversion.png)

| Light | Given when | Condition (preset) |
|---|---|---|
| At fixed times | after the first delay, then at equal intervals | none |
| Running onset | the speed rises by 1.4 cm/s within 500 ms | below 1 cm/s from 1500 to 500 ms before |
| Visual onset | the signal of the visual stimulus begins | mouse slower than 0.5 cm/s |
| Mismatch | the visual flow halts | mouse faster than 2 cm/s |

- **Number of stimuli** counts for one recording. With events it is the most that are given.
- **Time between stimuli** is the shortest time from one to the next with events. An event within it gets no light.
- **Running signal:** centimetres for one volt. At 0 it is taken from the VR controller on this computer, if its [ball is calibrated](auxiliary-and-vr.md), for the gain it has when you
  arm. Without a calibration, light at events is refused until you enter the number.
- **Mirrors:** with a line for X and Y the light goes to two places in turn, 60 times per second. Enter the volts of both places. Between the stimuli the
  laser is off and the mirrors are at 0 V.
- **Other triggers:** the light can also wait for any trace or for a script of your own, see [Triggers](triggers.md).
- **Delay:** the auxiliary recorder looks for the events every 5 ms, so the light comes up to about 10 ms after the event. This is not
  measured on a board yet. `event_s` in `_estim.csv` is the time of the event; `on_s` is the time at which the board was told to play, not measured. For the exact time record
  the laser trigger on an input.
- **After the recording:** no light once the start trigger is low. A stimulus that is on then ends about 1 s later at the latest.

The power is set at the laser, and pyRIS does not know it. Which inputs show the events is set in `events` of the setup. An [air puff](#air-puff) can come at fixed
times; another signal is [your own module](#your-own-module).

## The page Sensory stimuli

What the mouse sees, hears and feels, directly above *Stimulation*. On the auxiliary computer it has [a viewer and settings](auxiliary-and-vr.md#the-page-sensory-stimuli-on-the-auxiliary-computer), with sound and air puff in the settings. On the imaging computer it has three views:

- **VR controller:** the virtual reality and the ball, see [The view VR controller](auxiliary-and-vr.md#the-view-vr-controller).
- **Sound and own modules:** [Sound](#sound), and [modules of your own](#your-own-module) that you make here, for example a masking light.
- **Air puff:** [an air puff](#air-puff) that a trigger gives.

The second view works like the page *Stimulation*: the same list, arming, triggers, steps and files. Modules of both pages can be used in one experiment, such as sound with opto, and each page
draws the pulses of all that are used. Sound is always in its list; it does nothing unless it is used and armed.

A view whose devices are on another computer is locked, and the mouse shows on it where they are. The page itself is locked only if all are. Water, and air puffs
for licks, are on the page [Training](training.md).

## Sound

Tones or white noise from a sound card of its own, through an amplifier to a speaker (in the lab an NI PCI-6738, TDT SA1 and MF1). The card is on the
Aux computer; choose it in *Settings, Stimulation*, with the input that gets the start trigger.

![Sound on the page Sensory stimuli](screenshots/stim_sound.png)

The same page with bursts and trains:

![Sound in bursts and trains](screenshots/stim_sound_trains.png)

- **Frequencies and volts:** a list of tones, and for each the volts that give the wanted level at the ear. They come from a calibration with a microphone. There is no
  preset. More than `sound_out.highest_v` is refused.
- **Level:** what was measured with these volts. pyRIS writes it down, but does not know whether it is right.
- **Timing:** *At equal intervals* gives the list, one sound after the other, as often as *Repetitions* says. *Bursts and trains* has the settings of
  [Trains and bursts](#trains-and-bursts), with a sound in place of each pulse. All sounds of a train are the same; the next train has the next sound of the list, and
  after the last one the list begins again.
- **Shuffle:** 0 keeps the order of the list. Another number gives a new order each time the list is through, and the same number gives the same orders again.
- **On the recorder:** split the sound output with a T junction to an input of the auxiliary recorder. At 1000 samples per second that input cannot show the tone, and
  4, 8, 16 and 32 kHz can look like a flat line, because each sample falls on the same point of the wave. To see when a sound was on, record at another rate, for
  example 1100 Hz; to see the wave itself, at more than twice the highest tone. Frequency, volts and planned times are in `_estim.csv` in any case.
- **Together** with other modules: yes, the start trigger starts both boards.

Sound that follows the running of the mouse is not part of this.

## Air puff

An air puff that comes when its trigger comes, for example at fixed times, or when the mouse begins to run. It is on the page *Sensory stimuli*, view *Air puff* (on the auxiliary computer: *Settings*, *Air puff*), on the computer with the
auxiliary recorder.

1. Enter the line of the valve and how long it is open.
2. Choose what starts it in *Given when*: see [Triggers](triggers.md).
3. *Give once* tries it. *Arm* gives it in the next recordings, until you press *Disarm*.

It is the same air puff as in *Training*, [Behaviour events](triggers.md#behaviour-events): what you set or arm on one page is so on the other, and one that is armed is in the list there. It is written
into the same file. Air puffs for licks have their own rules in [Training with licks](training.md); while the air puff is armed, that training cannot use its line.

## tTIS and tDCS

Both send a current through the skull. pyRIS gives the volts on analog outputs of an NI board, and a current stimulator for each pair of electrodes turns them into mA.
The XDAQ is not used for them.

![Temporal interference on the Stimulation page](screenshots/stim_ttis.png)

**tTIS** (transcranial temporal interference stimulation) uses two currents of a few kHz, which neurons do not follow. Where both fields meet, their sum grows and shrinks with
the difference of the two frequencies. The preset times and frequencies are those of
[Grossman et al. 2017](https://doi.org/10.1016/j.cell.2017.05.024) for mouse hippocampus: 2 kHz and 2.01 kHz, ramps of 0.5 s, 10 s on and 10 s off. They used 0.125 mA for each pair.
**tDCS** (transcranial direct current stimulation) uses one steady current. Its ramps of 10 s are those of
[Jackson et al. 2017](https://doi.org/10.1016/j.bbi.2017.04.008).

![Direct current on the Stimulation page](screenshots/stim_tdcs.png)

First, in the panel *Lines*, then *Apply*:

1. Enter the analog output, for tTIS one for each pair. Both are on the board with the start trigger, so they share its clock.
2. Enter the current for 1 V. It is in the manual of the stimulator and depends on the range that is set at it.
3. Enter the highest current that is allowed for this animal and these electrodes.

None of these has a preset, and neither has the current. As long as one is missing, the module cannot be armed and no output is touched. More than the highest current, or more
than 10 V at the board, is refused, not cut off.

| Setting | Meaning |
|---|---|
| Current | the full current; for tTIS from 0 to the peak of the sine |
| Frequency, difference (tTIS) | pair 1 gets the frequency, pair 2 the frequency and the difference. With a difference of 0 there is no beat, as a control |
| Full current for | without the ramps, which are added before and after |
| Pause, number of blocks (tTIS) | the pause is from the end of one block to the beginning of the next |
| Electrode on the head (tDCS) | anode or cathode, if it is connected to the + output of the stimulator |
| Area of this electrode (tDCS) | not needed; with it the page shows the current density |

- **Armed for one recording:** tDCS, so that it does not come again with the next one. tTIS stays armed.
- **Without a ramp:** *Stop stimulation*, *Stop listening* and the end of the recording set the outputs to 0 V at once. Let the recording last longer than the current.
- **If pyRIS is ended by force or crashes,** a small process of its own sets the outputs to 0 V. It cannot help if the computer itself stops: the outputs can then keep their last
  voltage. Somebody has to be beside the animal and able to switch the stimulator off.
- **Steps:** a sine needs 20 steps for each period: up to 5 kHz with steps of 10 µs, and only 500 Hz with 0.1 ms.
- **VR controller:** it uses the clock of the analog outputs of its board, and only one program can. Take another board for tTIS and tDCS.
- **In the plots** a block of tTIS is drawn as the outline of its sines. The files say frequency, length and ramps, for example `sine 2010 Hz 11 s with ramps of 0.5 s`.

> **How much current is safe is not known to pyRIS.** In anesthetized rats, 60 minutes of anodal current damaged the cortex from 0.5 mA through an electrode of 25 mm² on the skull
> (20 A/m²), and in one rat already at 0.25 mA through 10.6 mm² (Jackson et al. 2017). The current density below the electrode did not predict the damage well, and other electrodes, durations and mice are
> another matter. This is not a safe limit; your animal licence decides.

These modules have run with simulated boards only.

## Trains and bursts

| Setting | Meaning |
|---|---|
| First pulse after | from the start of the recording |
| Pulse width | how long the line is high |
| Pulses per burst, intra burst frequency | the pulses in one burst; 1 gives single pulses |
| Inter burst frequency | bursts (or single pulses) per second in a train |
| Train on, train off, number of trains | how long a train lasts, the pause after it, and how many there are |

Settings that do not fit each other are refused, not changed. An example is a burst that is longer than the time to the next one. So is a pulse width between two
[steps](#steps-and-delays) of the board.

## Your own module

*Add module*, *Make my own…* makes one, with a function generator. It belongs to the page on which you make it: *Stimulation*, or *Sensory stimuli* for what the mouse sees or hears.

![The function generator](screenshots/stim_generator.png)

1. In *Module and output* enter a name, choose *Digital (TTL)* or *Analog (volts)*, enter the line, and press *Apply*.
2. For an analog output also enter the lowest and highest voltage that the device on it may get. Anything beyond is refused, not cut off.
3. Program the pulses as steps, one after the other. The fields below the table set the chosen step. The plot beside it shows the first burst of
   that step, the one below shows everything over time.
4. Use and arm it like the other modules.

| Setting of a step | Meaning |
|---|---|
| Shape of a pulse | square, biphasic, sine, sine on one side of 0 V, triangle, ramp up, ramp down. A digital line gives only square pulses |
| Height | volts at the peak. Negative volts turn the shape over |
| Pause before | from the end of the step before; for the first step from the start of the recording |
| the others | as in [Trains and bursts](#trains-and-bursts) |

An example: a ramp of 500 ms, a pause of 1 s, then 20 sine waves at 10 Hz are two steps. For waves without a gap make the pulse as long as the time
from one to the next: 100 ms at 10 Hz.

| Computer | Digital | Analog |
|---|---|---|
| Aux computer | port0 of the board with the start trigger | its analog outputs, for example `Dev2/ao1`, -10 to 10 V at most |
| Main, widefield with cameras triggered by the board | a free line of port0 | no: the analog outputs belong to the galvos |
| Main, two-photon or a camera at its own rate | no | no |

The line is at 0 V before, between and after the pulses. A module belongs to the computer on which it was made. Its steps are kept with the settings, or with your
user profile. *Delete module…* removes it for good.

## Beside the traces

The stimulation is shown in line with the traces of the images, below them, with the same time axis:

- **Imaging:** during a recording, for everything that this computer gives. What the Aux computer gives is not known here.
- **Data viewer:** what was given, from `_stim.csv` and `_estim.csv` of the recording. Also what the [ephys program](ephys.md#in-line-with-the-images) gave, if its folder
  is entered.
- **Ephys window:** the pulses of the last seconds, below the signals.

The perturbations of the VR controller are there too, in the data viewer, as the auxiliary recorder saw them (`events.mismatch` of its setup). They are
controlled in the VR controller, on the page *Sensory stimuli*.

The button with the lightning shows or hides it. Without stimulation there is nothing below the traces.

Light is drawn in the colour of its wavelength: photoconversion violet, opto in that of the laser on the *Optics* page, your own module if its name says it, such as *LED 595*.

## Mean response around each trigger

In the *Data viewer*, the button right of the lightning and the wave (a line with a response after it) shows the mean response beside the traces: one plot for the ROIs of each
channel, and one for the signals of the other devices that are chosen (EEG, LFP, patch clamp, fibers, auxiliary recorder and so on). It is there if the recording
has stimulation, digital inputs or events.

| Field | What it sets |
|---|---|
| Around | which stimulation, digital input or event is the trigger |
| Baseline | from when to when before each trigger. It is shaded in the plots |
| Shown | how much before and after the trigger is drawn |
| Min. interval | a pulse is a trigger only if so much time has passed since the end of the one before it, 2 s at first. TMS that is on for 2 s and off for 8 s counts once for each train, from its first pulse on. With a shorter interval than between two pulses each pulse counts |

- **Each trigger is compared with its own baseline.** ROIs, fibers and the lights of the photometry become ΔF/F = (F − F0) / F0, where F0 is the mean in the baseline: here the
  baseline is 0, while it is 1 in the traces beside them. From potentials, currents and all other signals the mean in the baseline is subtracted.
- **The line is the mean over all triggers, the band its standard error.** The line above the plots says how many triggers are in it, how many were left out because the
  recording does not have all of the time around them, and if pulses of the train before are still in the baseline.
- **Every frame and every sample around the triggers is used,** whatever *Downsample to* says. A signal that is drawn filtered has a filtered response.
- The frame in which the trigger comes is at 0 s. The frames of the baseline were taken before it.
- Only for the view: nothing is saved, and nothing is read while something is recorded.

## What is saved

The pulses that were given are in `<recording>_estim.csv`, beside the recording of the computer that gave them: module, line, begin and end, shape and volts (`ttl` for a trigger). On
Main the frame of each channel is there too. What waited for a trigger has the time of its trigger (`event_s`). A sound has its frequency as the shape. The auxiliary recorder also writes the settings into its `.ach` file. These are the
times the board was told to play. To know what reached the animal, record the trigger on an input of the auxiliary recorder.

## Adding a module

A module is a class in `src/pyris/engine/stim/modules.py` with its name, its lines and its settings, and an entry in `settings.py` beside it. With `sensory = True` it is on the page *Sensory stimuli*. The
page, arming, triggers and files come with it. A setup shows it from the start if it is in `stim.added` of its `rig.yaml`; otherwise it is in the list of *Add module*. A stimulator that needs more than a trigger gets a view of its own, which is given to `StimPage` (`views`). A device that belongs to certain modules, such as
a micromanipulator, gets a panel beside them (`panels`).
