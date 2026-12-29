# Events, spikes and closed loop

What can be done with [ephys](ephys.md) signals: find events while they happen, answer them with light or current, sort spikes, and look at everything beside the images.

| Section | |
|---|---|
| [Find events](#find-events) | thresholds, ripples, phases |
| [Around an event](#around-an-event) | the mean answer, live |
| [Spike sorting](#spike-sorting) | units, and how good they are |
| [Closed loop](#closed-loop) | answer an event within about 1 ms |
| [In line with the images](#in-line-with-the-images) | in the Data viewer |

## Find events

On the tab *Events*, add a detector for a channel. It looks at the samples while they come in. There can be any number of them.

| Looks for | Finds |
|---|---|
| **Threshold** | a crossing upwards, downwards or both, of a fixed value or of a multiple of the noise: action potentials, the start of a perturbation |
| **Strength of a frequency band** | a band that is stronger than its mean by some standard deviations, for some time: ripples |
| **Phase of an oscillation** | any phase, for example the trough of theta, only while the oscillation is strong enough |
| **Spikes** | of extracellular electrodes, [sorted into units](#spike-sorting) |

Detectors learn what is usual during the first seconds of listening, anew with each *Listen*. Everything that they find is saved in `_events.csv`.

## Around an event

The view *Around an event*, below the signals, shows **while you record** whether something answers: the mean of one signal around the event, with its standard error as a band, and how often a detector finds something, such as spikes of each unit.

- **The event** is what any detector finds, or the pulses of a stimulation. Of a train only the first pulse counts.
- **You can choose afterwards:** it begins with what is in the memory, up to the last minute. The arrow begins anew.
- Nothing of this view is saved. Events and raw data are, so you can make any mean later.

## Spike sorting

pyRIS finds the units from the first 500 spikes (*Learns from*). You only say how many there may be at most. Each later spike gets the unit that it fits, or none. The raw data are always saved whole, so any other sorting is possible later.

**Tetrodes:** *Add one for each tetrode* makes a detector for electrodes 1 to 4, one for 5 to 8, and so on. If yours are wired in another order, choose *Others…* under *Electrodes* and type them: `CH1, CH3, CH5, CH7`. To see spikes in the live view, set *Drawn from* to 300 Hz and *to* to 6000 Hz.

***Learn units again*** starts anew, for example after an electrode was moved.

### Look at a single spike

*Spikes* has a dot for each one, and spikes that look alike lie together. Click a dot to see

- its waveform over the mean of its unit,
- the signal half a second before and after it, with all spikes of the unit in its colour,
- the intervals between the spikes of the unit.

A click on a line of the table does the same for the newest spike of that unit. The signal is kept for about a minute, the waveforms of the last 2000 spikes. For an older spike you see the signal around the newest one of its unit, and the plot says so.

### Numbers of each unit

In the table and, for each recording, in `_units.csv`:

| Number | What it is |
|---|---|
| Spikes, Rate | since the units are known, or since the last *Listen*. In the file: of the recording, from the moment at which the units were known or learned again |
| Last 10 s | the rate of the last 10 s, only in the window |
| Peak | how low the unit goes on the electrode where it is largest, of the filtered signal. In the window that of the mean waveform, in the file the mean of all its spikes |
| Width | from the lowest value of the mean waveform to the highest one after it. Empty if that comes later than the waveform ends (1 ms, *after_ms*) |
| < 2 ms | how many of the intervals are shorter than 2 ms. Many mean that the unit has the spikes of several cells |

> **A low "< 2 ms" does not prove a good unit.** The detector finds no second spike within 1.5 ms (*timeout_ms*). Look at the shortest intervals of the plot, too.

## Closed loop

A rule says: *when this detector finds something, give these pulses*, on an output for light, as a command to a cell, or as current through an electrode. It is off whenever the program starts.

![The closed loop gives light at each perturbation](screenshots/ephys_loop.png)

1. Add a detector.
2. In *Closed loop*, add a rule: the detector, what to give, and the delay from the event.
3. Switch it on.

- **Only while:** a rule can wait for another channel to be above a value, and for a recording.
- **Control trials:** with a probability below 1, some events are left out by chance and written down as `sham`.
- **Virtual reality:** with the signals of the [VR controller](vr-controller.md) on inputs of the board, a perturbation can start the light or a current.
- **The detector sees the stimulation, too.** Use an electrode away from it, or make *At least between two* long enough that the pulses do not start the next ones.

### Current at events

An event can start [stimulation through electrodes](electrodes.md#stimulation-through-electrodes), for example DBS at a phase of theta.

1. On the page *Stimulation*, set *Starts* of the electrode to *At events*, and its current and times. Press *Arm*.
2. In *Closed loop*, add a rule and choose the electrode under *Give pulses at*.

- It gives current only in a recording, from its start trigger to its end, and only while it is armed.
- Make *At least between two* longer than the pulses last. An event that comes before they have ended is not answered, and the file says so.
- With the closed loop off nothing more begins, also no pulses that wait for their delay. A train that runs goes on to its end; *Stop stimulation* ends it at once.
- The limits of the electrode hold. The rule has *At most in a recording*.

### How quickly it answers

The pulses run on the clock of the board, but their start waits for the program, which has to read the samples first. Enter in *Acceptable delay* the longest delay that your experiment accepts: 1 ms at first, **0.5 ms at the shortest.**

- **The live view gives way.** If the computer does not reach the delay, pyRIS draws less: twice per second, then only a progress bar. If that is not enough either, it says what is reached. All raw data are saved in any case.
- **Below the field** you see *Delay* and *Longest delay* of the answers, *Too late*, *Reached* (measured all the time), and the part that the output board needs.
- **To know the true delay,** connect the output to an input of the same board and look at the recorded pulses. The time that samples need to come from the board is not in the values above.

**What a short delay needs.** *Requirements…* shows this list for your setup:

| | |
|---|---|
| NI board of the output | in a slot of the computer, not at a USB cable |
| Board of the electrodes | at the computer itself, not at a hub. The Open Ephys board needs 10 to 20 ms from an input back to an output, [as measured with its own program](https://open-ephys.github.io/acq-board-docs/Tutorials/Measuring-latency.html): 1 ms is hardly possible with it |
| Rule | in the list *before* you press *Listen*. Boards then send fewer samples at once |
| Detector | one that does not wait itself. *Has to stay so for* comes before the delay, and the unit of a spike is known only 1.5 ms after it. A rule for unit 0, every spike, answers as soon as a spike begins |
| Computer | at least 4 processors, Windows power plan *High performance*, nothing else that keeps it busy |

<details>
<summary>Measured delays (simulated boards only)</summary>

On a cloud computer with 4 processors, two cameras (170 MB/s) and 40 channels of EEG at 30 kHz, all recorded:

- Half of the answers came within 0.4 ms, all of them within 0.7 ms. *Reached* was 0.85 ms. Asked for 0.5 ms, that computer reaches 0.6 ms and says so.
- With two cameras at their full size (419 MB/s), *Reached* is 1.45 ms with the full live view, 1.1 ms with two images per second, 0.8 ms with the progress bar, and 0.7 ms without cameras. The live view goes down to the progress bar by itself.
- Current through an electrode, 76 events: half of the first pulses within 0.47 ms of the event, the slowest 1.07 ms. With a delay of 3 ms at the rule they came within 0.2 ms of their time, because the program is then ready before.
- No image and no sample was lost in any of these cases. **No real board has been measured.**

Detectors without a rule get the samples after the answers, within 5 ms. So you can sort the spikes of eight tetrodes beside a quick answer to something else. From 1 ms on a recording has the full live view, below it is drawn twice per second. Switch the closed loop off and on to begin with the full view again.

</details>

## In line with the images

After a recording, the [Data viewer](data-viewer.md) shows all signals below the traces of the images, on one time axis. During a recording images and ephys cannot be drawn over each other, because they come from two processes, often on two computers.

| Signals | From |
|---|---|
| EEG, LFP, patch clamp | the ephys program, or Open Ephys. The injected current is the channel `Im` |
| Fibers | the traces that were saved with a fiber recording |
| Auxiliary recorder | the `.lvd` file, with the names in the `.ach` file. Also of the LabVIEW program AuxRec |
| Fibre photometry with a detector | `_photometry.csv`: the ΔF/F of each light, corrected with the control light, and each light in volts |
| Behaviour camera | `_points.csv`: the pupil, x and y of each body part, and its likelihood. Its [images](behaviour-camera.md) are beside those of the microscope |

What was recorded on this computer and on the [linked ones](data-viewer.md#recordings-on-other-computers) is found by itself. For any other folder enter *Folders with ephys and auxiliary recordings* in *Settings, General*, with `;` between them.

| Button | Shows |
|---|---|
| Lightning | all pulses below the image traces, whichever program gave them |
| Wave | digital inputs, events and spikes below the image traces |
| Spike | the chosen signals below the image traces |
| Two circles, beside *Traces* | the first chosen signal over the image traces |
| Two circles, beside *Over it* | the image traces, or another signal, over the chosen one, if that is one alone |

*Signals* opens the list of all of them. Drag and turn the wheel to zoom, from the whole recording down to single samples.

### Reference and filter

*Reference and filter* changes the view, never a file.

- **Reference:** as recorded, less the mean of all electrodes of the board, or less the mean of those that you enter, for example `CH3, CH4`. Leave out electrodes with a bad contact: what they pick up would be in all others.
- **Filter:** low-pass, high-pass or band-pass, or ready-made for *LFP* (1 to 300 Hz) and *Spikes* (300 to 6000 Hz). *50 Hz notch* takes out the hum of the mains, 49 to 51 Hz.

> **Measure delays without a filter.** Nothing is shifted in time, but for that the filter also looks at later samples, so a sharp event can begin to show a little before it happened.

<details>
<summary>Details of the filter</summary>

- It is `filtfilt(butter(2, ...))` of MATLAB. Half of the amplitude is left at the limits.
- The overtones of the mains (100, 150 Hz and so on) stay.
- All electrodes of a board together, the potential of a cell, and its current each have their own choice, kept for the next recordings. Other inputs, fibers, photometry, the auxiliary recorder and the behaviour camera are drawn as recorded.
- The part that is on the screen is computed first. 32 signals of five minutes need some seconds, one alone less than one.

</details>

### How the times are lined up

**0 s is the start trigger of the images,** which the ephys board records. The clocks of two boards differ a little, by about 0.1 s after an hour, so the end of the trigger is used too: signals are stretched until both ends fit. The line beside the signals says how it was done, and a red note says when something is missing.

<details>
<summary>Special cases</summary>

- Without images the first board is the clock for the others.
- Photometry has the clock of the `.lvd` file with the same name, from which it was made. The behaviour camera has that of its computer.
- If the trigger was high for another time than the images last, only its start is used.
- If the ephys has started a recording and the trigger of the images did not come to its board, the images began some tenths of a second after 0 s.
- Files that Open Ephys wrote do not say when the start trigger came: they are shown from their first sample on. In a file of AuxRec the trigger is the channel `shutter`.
- **Two-photon:** the shutter line is the start signal. It goes high up to 0.1 s before the first image that is saved. This is not corrected yet.
- While anything is recorded on this computer or on a linked one, the Data viewer reads no signals: the raw data need the disk.

</details>

**In the ephys window** itself, the lightning button draws the pulses that this program gives below the signals, and the two circles (patch clamp) draw another signal, for example the injected current, over the potential of the cell.
