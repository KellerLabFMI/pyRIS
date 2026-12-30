# Human EEG

Record a human EEG, with pictures, sounds or a virtual reality that pyRIS shows. It works on the [ephys](ephys.md) page, together with auxiliary recorder, behaviour cameras and stimulation. To *look at* EEG and fMRI recordings, see [Human recordings](human-recordings.md).

> **pyRIS is for research. It is no medical device.**
>
> - The amplifier has to be one that its maker made for use on humans, on its battery or isolated from the mains. Nothing else at the mains may touch the participant.
> - pyRIS only listens to the amplifier: it sends no current and measures no impedances. Use the maker's program for these before you begin.
> - **Ask about epilepsy before anybody looks.** Pictures that flicker between 3 and 60 Hz can start a seizure in anybody with photosensitive epilepsy. pyRIS says so when a protocol does that; it does not know the participant.
>
> All of it has only run with imitations of the amplifiers, not with a real one or a participant. Go through the checks for the first use, which begin with these points.

## Set it up

1. **Install:** `uv sync --extra human-eeg --extra person-stimuli`, with the other extras of the setup. The first is for BrainFlow and the Lab Streaming Layer, the second for the stimuli that pyRIS shows itself.
2. ***New setup*:** choose the amplifier under *Electrodes*, and beside it the screen or headset and the sound card.
3. Enter in *Settings* what the table says, and reference and ground in *Settings, Participant*.
4. On the page *Channels*, ***Usual channels*** takes over what the connected amplifier tells. `EEG1`, `EEG2` ... are its electrodes, `AUX1`, `AUX2` ... all else that it sends (trigger, light sensor, acceleration).

| Way | Amplifiers | What you enter in Settings |
|---|---|---|
| **BrainFlow** | OpenBCI Cyton, Cyton with Daisy, Ganglion, Galea; g.tec Unicorn; Muse 2 and S; Neurosity Crown; BrainBit; Mentalab Explore; FreeEEG32; any other one in [its list](https://brainflow.readthedocs.io/en/stable/SupportedBoards.html), by its name there | the COM port of its dongle or cable, if it has one |
| **Lab Streaming Layer** | every amplifier with a program that gives such a stream ([list](https://labstreaminglayer.readthedocs.io/info/supported_devices.html)): Brain Products, BioSemi, ANT Neuro, EGI, TMSi, Neuroelectrics and more | the name of the stream; nothing if there is only one of type EEG |
| **BrainVision Recorder** | those that Recorder of Brain Products records: actiCHamp, BrainAmp, LiveAmp and others | the computer on which Recorder runs. In Recorder, *Remote Data Access* has to be on and the monitor has to run |

**Start and end:** such an amplifier has no input for the start signal, so its recordings are started in pyRIS ([Main](words.md)). If one of its channels gets the start signal, choose that channel on the page *Channels*; the recordings then begin and end with it.

## Show pictures, give sounds

On **a flat screen or projector**, or in **a VR headset** (Meta Quest 3). Each trial is written into the EEG recording. Open the page **Sensory stimuli**:

1. Enter [viewing distance and size](#viewing-distance-and-size) of the screen, and calibrate the [sound](#sound-level).
2. Choose a protocol. It fills in the conditions, their order and their times. All of it can be changed, and is saved with every recording.
3. Record.

| Protocol | What | For |
|---|---|---|
| Checkerboard | black and white change places every 2 to 4 s | the response to a change that cannot be expected |
| Checkerboard, twice a second | 15°, checks of 1°, 2 reversals per second | the usual pattern reversal |
| Left and right half | a checkerboard 7° beside the dot | where in the visual cortex |
| Gratings, contrast | 5 to 80 % | the dependence on contrast |
| Movement with halts | a grating that moves for 10 to 15 s and stands still for 0.5 s | halts of visual flow |
| Sound oddball | 1000 Hz, and 1200 Hz in 10 % of the trials, after at least 5 standards | mismatch negativity |
| Visual oddball | two directions, 20 % rare | P300 |

The stimuli run in a process of their own, so neither the window nor the recording can delay them, and the recording goes on if they fail.

### Viewing distance and size

All sizes and places are in degrees of the visual field, from the place straight ahead of the eyes, where the fixation dot is.

- **Screen:** enter the viewing distance from the eyes to the picture, and its width and height, **measured on the screen,** not taken from the data sheet. pyRIS shows nothing before. Use a chin rest, or measure the distance again for each participant. If the eyes are not in front of the middle, enter that too.
- **Headset:** the sizes follow from its lenses. *Distance of the picture* is how far away it seems. *To the head* keeps it at the same place of the visual field, *In the room* lets the participant look around.

### Luminance

The contrast is that of Michelson, around the grey between the trials. **For a true contrast the gamma of the screen has to be right:** measure black, grey and white with a luminance meter, and change the gamma until the grey is halfway. Switch off what the screen or projector does to improve pictures.

### Sound level

**Calibrate it first; before that pyRIS plays nothing.** Play a quiet tone, measure it at the headphones in dB SPL, and enter in *Level at full scale* what it would be at the largest value. Leave the volume of the computer as it is afterwards.

Nothing above *Not louder than* is played, 85 dB at first and never more than 100 dB.

### When a picture is really there

The markers have the time at which the computer gave the picture to the screen, or at which the headset says that it shows it. **The screen itself is later, by some 10 to 50 ms,** which no program can know. For exact times:

- **Light sensor:** *Field for a light sensor* is a corner that is white during each trial. Put a photodiode on it, and its signal to an auxiliary input of the amplifier.
- **Pulse in the sound:** the right channel of the sound card can give a pulse with each event, for an input of the amplifier. The participant then hears the left channel only.

Pictures that came late are counted, shown on the page and written into the log.

### The headset

1. The page shows an address and a code. Open the address in the browser of the headset and enter the code. No app is needed. Both have to be in the same network, or be connected by a USB cable.
2. Put it on the participant and let them press *Begin*.
3. **Look at the EEG before you begin:** the strap presses on electrodes at the back of the head.

The headset gets the whole plan before the first trial and shows it by its own clock, which is compared with that of the computer again and again; the page says how well it is known.

## Virtual reality

*Virtual reality, as for the mice* has the stimuli of the [virtual reality of the mice](virtual-reality.md), drawn for human eyes: tunnel, 2D tunnel with a target, tunnel with patches that stand still (LFM), gratings on the walls, on the screen and in patches, sparse noise and stripes.

> **Before the participant stands up:** a world that stops or does not fit the own movement can make somebody dizzy or fall. Somebody has to stand beside them, or let them sit. Enter the *Free space around the start*; farther out the world is replaced by grey. pyRIS only counts from where the participant was at the start, and does not know the walls and the furniture. Draw the boundary of the headset too.

| What moves the world | Headset | Flat screen |
|---|---|---|
| **The participant walks:** 1 m in the room is 1 m in the tunnel, times the *gain* | yes | no |
| **The participant leans:** the farther, the faster they go | yes | no |
| **The participant moves the thumbstick** of a controller, in the direction in which they look | yes | no |
| **By itself, steadily** | yes | yes |
| **As recorded before:** a recorded way once more, without the control of the participant (open loop) | yes | yes |

**To compare closed and open loop,** record while the participant walks, and then choose the `_walk.csv` of that recording for *As recorded before*.

**Mismatches** stop the visual flow, or leave a part of it, for one of several durations. The **gain** can change between several values. Both come at random intervals.

<details>
<summary>Projection and size of the world</summary>

On a flat screen each pixel shows what lies behind it, seen from the viewing distance, so the screen is a window into the tunnel. In the headset each eye gets its own picture from its own place. All angles are true in both.

The world is made so large that its floor is where the feet are, from *Height of the eyes*; *A unit is* makes it smaller or larger. Patches and gratings keep their angles, whatever the size of the participant. The number of metres that a tunnel needs is told before the start if the free space is too small for it.

In the headset, mismatches and gain are worked out in the headset itself, so that the picture follows the head with the next frame, whatever the network does. The same number gives the same order as for the mice.

</details>

## Together with other parts

In *New setup*, choose electrodes as what the setup mainly records, and add the [auxiliary recorder](auxiliary-recorder.md) and the [behaviour camera](behaviour-camera.md). The EEG then starts the recordings of all of them, and all get the same stack ID.

- **Start signal:** such a setup needs an NI board. Wire *pyRIS start trigger out* (*Digital lines*) to the Shutter channel of the recorder and the start input of the camera.
- **Line up both files:** connect *Sync pulse* of the same board to an auxiliary input of the amplifier and to the recorder.
- **Keypad, pedal, treadmill:** record them at the inputs of the auxiliary recorder.

### Stimuli from another program

Use both ways when milliseconds matter.

- **A line into the amplifier:** the sound itself, a light sensor at the screen, or the marker output of the stimulus computer. It is in the same samples as the EEG, so nothing in between can shift it. For an OpenBCI Cyton enter `/2` in *Commands before the start*: its analog inputs then come instead of the acceleration.
- **Markers in words** through the Lab Streaming Layer, from PsychoPy, Psychtoolbox, Unity, Presentation and others: enter in *Settings, Participant, Marker stream* the name of the stream, or `*` for all.

<details>
<summary>How exact the markers are</summary>

They are put at the sample that was taken at that time. With an amplifier that has its own time stamps in the Lab Streaming Layer this is exact to about a millisecond. With BrainFlow the samples have the time at which the computer got them, some 10 ms late and not evenly. BrainVision Recorder sends its own markers with the sample at which the trigger came.

When a program says that it shows a picture, the screen does not show it yet. Measure that delay once with a light sensor, for each screen and headset, and again after each change of the computer.

</details>

## Files

For the stack ID 350012, beside the other parts of the recording:

| File | What |
|---|---|
| `S1-T350012_EEG.dat` | the samples as the amplifier gives them, unfiltered: 32-bit floating point numbers, all channels of one sample after each other |
| `S1-T350012_EEG.vhdr`, `.vmrk` | the same recording in the format of BrainVision, on the same `.dat`. MNE, EEGLAB, FieldTrip and BrainVision Analyzer open the `.vhdr` |
| `S1-T350012_EEG.npy`, `.oebin` | number of each sample, and the description, as for [other electrodes](ephys.md#files), with `sample_format: float32`, reference and ground |
| `S1-T350012_EEG_events.csv` | in the folder for the details of recordings: all events with sample and time. A marker has its text in *name* and its kind in *unit* |
| `S1-T350012_EEG_walk.csv` | after a virtual reality, a line for each picture, see below |

In MNE: `mne.io.read_raw_brainvision("S1-T350012_EEG.vhdr")`. The three files of BrainVision name each other, so rename them only together. The Data viewer, the combined file and [NWB](nwb.md#photons-fibre-photometry-and-human-eeg) take these recordings too. In NWB they keep the labels of the electrodes, the reference and the ground.

<details>
<summary>What is in _walk.csv; lost samples</summary>

- **`_walk.csv`:** time in the recording; place of the head in m from the start (right, ahead), height of the eyes, turned to the left in degrees; place and direction in the world; way of the visual flow in m; number of the mismatch (0: none); gain. The mismatches are markers in the EEG too.
- **Lost samples:** where the amplifier numbers its samples (most in BrainFlow, blocks of Recorder) or gives their times (Lab Streaming Layer), missing ones are filled with the last value, so that all later ones keep their time, and counted. A rate that is wrong in the settings ends listening after 20 s with the measured one.

</details>

## Please cite

If your amplifier came through the **Lab Streaming Layer**: [Kothe et al. 2025](https://doi.org/10.1162/IMAG.a.136). More: [Built on](built-on.md).
