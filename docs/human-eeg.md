# EEG of people

pyRIS records the EEG of a person with amplifiers that are sold or built for people, on the page Electrophysiology, together with the other parts of a setup:
auxiliary recorder, behaviour cameras, stimulation. All of it has only run with imitations of the amplifiers, not with a real one.

**pyRIS is for research. It is no medical device.** It only listens to the amplifier: it sends no current and measures no impedances; for these use the maker's
program before you begin. The amplifier has to be one that its maker made for people, on its battery or isolated from the mains. Nothing else at the mains
may touch the person. The checks for the first use of a device begin with these points.

    uv sync --extra human-eeg      # BrainFlow and the Lab Streaming Layer

## Amplifiers

| Way | Amplifiers | What you enter in Settings |
|---|---|---|
| **BrainFlow** | OpenBCI Cyton, Cyton with Daisy, Ganglion, Galea; g.tec Unicorn; Muse 2 and S; Neurosity Crown; BrainBit; Mentalab Explore; FreeEEG32; any other one in [its list](https://brainflow.readthedocs.io/en/stable/SupportedBoards.html), by its name there | the COM port of its dongle or cable, if it has one |
| **Lab Streaming Layer** | every amplifier with a program that gives such a stream ([list](https://labstreaminglayer.readthedocs.io/info/supported_devices.html)): Brain Products, BioSemi, ANT Neuro, EGI, TMSi, Neuroelectrics and more | the name of the stream; nothing if there is only one of type EEG |
| **BrainVision Recorder** | those that Recorder of Brain Products records: actiCHamp, BrainAmp, LiveAmp and others | the computer on which Recorder runs. In Recorder, *Remote Data Access* has to be on and the monitor has to run |

*New setup*, then the amplifier under *Electrodes*. The electrodes have the usual places of the device; on the page *Channels*, **Usual channels** takes over what the
connected amplifier tells. `EEG1`, `EEG2` ... are its electrodes, `AUX1`, `AUX2` ... all else that it sends (trigger, light sensor, acceleration), each with its unit.
Reference and ground are entered in Settings, *Person*; they go into the files.

## Events of the stimuli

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

In MNE: `mne.io.read_raw_brainvision("S1-T350012_EEG.vhdr")`. The three files of BrainVision name each other, so rename them only together. The Data viewer, the
combined file and NWB take these recordings as they take those of other electrodes.

**Lost samples:** where the amplifier numbers its samples (most in BrainFlow, blocks of Recorder) or gives their times (Lab Streaming Layer), missing ones are filled with the last value, so that
all later ones keep their time, and counted. A rate that is wrong in the settings ends listening after 20 s with the measured one.
