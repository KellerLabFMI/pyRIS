# EEG of people

pyRIS records the EEG of a person with amplifiers that are sold or built for people, on the page Electrophysiology, together with the other parts of a setup:
auxiliary recorder, behaviour cameras, stimulation. All of it has only run with imitations of the amplifiers, not with a real one.

**pyRIS is for research. It is no medical device.** It only listens to the amplifier: it sends no current and measures no impedances; for these use the maker's
program before you begin. The amplifier has to be one that its maker made for people, on its battery or isolated from the mains. Nothing else at the mains
may touch the person. The checks for the first use of a device begin with these points.

    uv sync --extra human-eeg --extra person-stimuli

The first part is for BrainFlow and the Lab Streaming Layer, the second for the stimuli that pyRIS shows itself.

## Amplifiers

| Way | Amplifiers | What you enter in Settings |
|---|---|---|
| **BrainFlow** | OpenBCI Cyton, Cyton with Daisy, Ganglion, Galea; g.tec Unicorn; Muse 2 and S; Neurosity Crown; BrainBit; Mentalab Explore; FreeEEG32; any other one in [its list](https://brainflow.readthedocs.io/en/stable/SupportedBoards.html), by its name there | the COM port of its dongle or cable, if it has one |
| **Lab Streaming Layer** | every amplifier with a program that gives such a stream ([list](https://labstreaminglayer.readthedocs.io/info/supported_devices.html)): Brain Products, BioSemi, ANT Neuro, EGI, TMSi, Neuroelectrics and more | the name of the stream; nothing if there is only one of type EEG |
| **BrainVision Recorder** | those that Recorder of Brain Products records: actiCHamp, BrainAmp, LiveAmp and others | the computer on which Recorder runs. In Recorder, *Remote Data Access* has to be on and the monitor has to run |

*New setup*, then the amplifier under *Electrodes*. The electrodes have the usual places of the device; on the page *Channels*, **Usual channels** takes over what the
connected amplifier tells. `EEG1`, `EEG2` ... are its electrodes, `AUX1`, `AUX2` ... all else that it sends (trigger, light sensor, acceleration), each with its unit.
Reference and ground are entered in Settings, *Person*; they go into the files.

## Stimuli from pyRIS

pyRIS shows pictures and gives sounds to the person, on **a flat screen or projector** or in **a VR headset** (Meta Quest 3), and writes each trial into the EEG
recording. Choose the screen or headset and the sound card in *New setup* beside the amplifier, or later in Settings, *Stimuli for a person*. The setup then has the page
**Sensory stimuli**, for trials or for a [virtual reality](#virtual-reality). None of it has been tried in front of a person yet: go through the checks for the first use.

**Before anybody looks: ask about epilepsy.** Pictures that flicker between 3 and 60 Hz can start a seizure in people with photosensitive epilepsy. pyRIS says so when a
protocol does that; it does not know the person.

### Protocols

Each one fills in the conditions, their order and their times. All of it can be changed, and is saved with every recording.

| Protocol | What | For |
|---|---|---|
| Checkerboard | black and white change places every 2 to 4 s | the response to a change that cannot be expected |
| Checkerboard, twice a second | 15°, checks of 1°, 2 reversals per second | the usual pattern reversal |
| Left and right half | a checkerboard 7° beside the dot | where in the visual cortex |
| Gratings, contrast | 5 to 80 % | the dependence on contrast |
| Movement with halts | a grating that moves for 10 to 15 s and stands still for 0.5 s | halts of visual flow |
| Sound oddball | 1000 Hz, and 1200 Hz in 10 % of the trials, after at least 5 standards | mismatch negativity |
| Visual oddball | two directions, 20 % rare | P300 |

### Virtual reality

*Virtual reality, as for the mice* on the page **Sensory stimuli** has the stimuli of the [virtual reality of the mice](auxiliary-and-vr.md), drawn for the eyes of a person: tunnel, 2D tunnel with a target, tunnel with
patches that stand still (LFM), gratings on the walls, on the screen and in patches, sparse noise and stripes. They have the same options, except those of the ball and its water, and the same number gives the same order.

**Projection.** On a flat screen each pixel shows what lies behind it, seen from the viewing distance, so the screen is a window into the tunnel. In the headset each eye gets its own picture
from its own place. All angles are true in both. The world is made so large that its floor is
where the feet are, from *Height of the eyes*; *A unit is* makes it smaller or larger. Patches and gratings keep their angles, whatever the size of the person.

**What moves the world:**

| | In the headset | Flat screen |
|---|---|---|
| **The person walks** | the place of the head, measured by the headset: 1 m in the room is 1 m in the tunnel, times the *gain* | no |
| **The person leans** | the farther the person leans, the faster they go | no |
| **The person moves the thumbstick** | of a controller, in the direction in which they look | no |
| **By itself, steadily** | yes | yes |
| **As recorded before** | a recorded way once more, without the control of the person (open loop) | yes |

A flat screen does not know where the person is, so pyRIS refuses the first three there. To compare closed and open loop, record while the person walks, and then choose the `_walk.csv` of that recording for *As recorded before*, in the headset or on the screen.

**Mismatches** stop the visual flow, or leave a part of it, for one of several durations, if you wish only while the person moves, and if you wish the turning too. The **gain** can change between several values. Both come at random intervals.
In the headset they are worked out in the headset, so that the picture follows the head with the next frame, whatever the network does.

**Before the person stands up:** a world that stops or does not fit the own movement can make people dizzy or fall. Somebody has to stand beside them, or let them sit. Enter the *Free space around the start*: farther out
the world is replaced by grey. pyRIS only counts from where the person was at the start, and does not know the walls and the furniture; draw the boundary of the headset too. The number of metres that a tunnel needs is told
before the start if the free space is too small for it.

### Viewing distance and size

All sizes and places are in degrees of the visual field, from the place straight ahead of the eyes, where the fixation dot is. For a screen this needs three measures:
the **viewing distance** from the eyes to the picture, and its **width and height**, measured on the screen, not taken from the data sheet. pyRIS shows nothing before they are
entered. If the eyes are not in front of the middle, enter that too. The distance has to stay as it is: use a chin rest, or measure it again for each person.
In a headset the sizes follow from its lenses. *Distance of the picture* is how far away it seems; *held to the head* keeps the picture at the same place of the
visual field, *in the room* lets the person look around.

### Luminance

The contrast is that of Michelson, around the grey between the trials. For a true contrast the **gamma** of the screen has to be right: measure black, grey and white with a luminance
meter, and change the gamma until the grey is halfway. Switch off what the screen or projector does to improve pictures. The brightest luminance is only written into the files.

### Sound

Levels are in dB SPL at the ear, so they need a **calibration**: play a quiet tone, measure it at the headphones, and enter in *Level at full scale* what it would be at the largest value.
Before that pyRIS plays nothing. Leave the volume of the computer as it is afterwards. Nothing above *Not louder than* is played, 85 dB at first and never more than 100 dB.

### When a picture is really there

The markers have the time at which the computer gave the picture to the screen, or at which the headset says that it shows it. The screen itself is later, by some 10 to 50 ms, which no program can know.
For exact times:

- **Light sensor:** *Field for a light sensor* is a corner that is white during each trial. Put a photodiode on it, and its signal to an auxiliary input of the amplifier.
- **Pulse in the sound:** the right channel of the sound card can give a pulse with each event, for an input of the amplifier. The person then hears the left channel only.
- Pictures that came late are counted, shown on the page and written into the log.

The stimuli run in a process of their own, so neither the window nor the recording can delay them, and the recording goes on if they fail.

### The headset

The page shows an address and a code. Open the address in the browser of the headset, enter the code, put it on the person and let them press *Begin*. No app is needed. Both have
to be in the same network, or be connected by a USB cable. The headset gets the whole plan before the first trial and shows it by its own clock, which is compared with that of the computer again and again; the
page says how well it is known. The strap presses on electrodes at the back of the head: look at the signals before you begin.

### Together with a recorder and a behaviour camera

In *New setup*, choose electrodes as what the setup mainly records, and add the auxiliary recorder and the behaviour camera. The EEG then starts the recordings of all of them, and all
get the same stack ID. For the start signal such a setup needs an NI board: *Digital lines*, with **pyRIS start trigger out** wired to the Shutter channel of the recorder and the start input of the camera.
What the person does on a keypad, a pedal or a treadmill is recorded at the inputs of the auxiliary recorder. *Sync pulse* of the same board, at an auxiliary input of the amplifier and at the recorder, lines up both files.

## Events of the stimuli from another program

There are two ways. Use both when milliseconds matter.

- **A line into the amplifier:** the sound itself, a light sensor at the screen or the marker output of the stimulus computer, at an input of the amplifier. It is in the
  same samples as the EEG, so nothing between the stimulus program and the amplifier can shift it. For an OpenBCI Cyton enter `/2` in *Commands before the start*:
  its analog inputs then come instead of the acceleration.
- **Markers in words** through the Lab Streaming Layer, from PsychoPy, Psychtoolbox, Unity, Presentation and others: in Settings, *Person*, *Marker stream*, the name
  of the stream or `*` for all. They are put at the sample that was taken at that time. How exact that is depends on the amplifier:
  with its own time stamps in the Lab Streaming Layer about a millisecond; with BrainFlow the samples have the time at which the computer got them, some 10 ms
  late and not evenly. BrainVision Recorder sends its own markers with the sample at which the trigger came.

When a program says that it shows a picture, the screen does not show it yet. Measure that delay once with a light sensor, for each screen and headset, and again after each change of the
computer.

## Start and end

Such an amplifier has no input for the start signal of pyRIS, so its recordings are started in pyRIS (*Main*). If one of its channels gets the start signal, choose that
channel on the page *Channels*; the recordings then begin and end with it.

## Files

For the stack ID 350012, beside the other parts of the recording:

| File | What |
|---|---|
| `S1-T350012_EEG.dat` | the samples as the amplifier gives them, unfiltered: 32-bit floating point numbers, all channels of one sample after each other |
| `S1-T350012_EEG.npy`, `.oebin` | number of each sample, and the description, as for other electrodes, with `sample_format: float32`, reference and ground |
| `S1-T350012_EEG.vhdr`, `.vmrk` | the same recording in the format of BrainVision, on the same `.dat`. MNE, EEGLAB, FieldTrip and BrainVision Analyzer open the `.vhdr` |
| `S1-T350012_EEG_events.csv` | in the folder for the details of recordings: all events with sample and time. A marker has its text in *name* and its kind in *unit* |
| `S1-T350012_EEG_walk.csv` | after a virtual reality, a line for each picture: time in the recording; place of the head in m from the start (right, ahead), height of the eyes, turned to the left in degrees; place and direction in the world; way of the visual flow in m; number of the mismatch (0: none); gain. The mismatches are markers in the EEG too |

In MNE: `mne.io.read_raw_brainvision("S1-T350012_EEG.vhdr")`. The three files of BrainVision name each other, so rename them only together. The Data viewer, the
combined file take these recordings as they take those of other electrodes; in [NWB](files.md#photons-fibre-photometry-and-the-eeg-of-people) they keep the labels of the
electrodes, the reference and the ground.

**Lost samples:** where the amplifier numbers its samples (most in BrainFlow, blocks of Recorder) or gives their times (Lab Streaming Layer), missing ones are filled with the last value, so that
all later ones keep their time, and counted. A rate that is wrong in the settings ends listening after 20 s with the measured one.
