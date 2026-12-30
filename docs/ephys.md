# Ephys

Record from cells and from the brain: patch clamp, EEG, LFP, spikes of tetrodes and silicon probes. Alone, or in step with the images.

> **It has only run with simulated devices,** never with a real board. Try it: `uv run pyris --rig rig4-ephys --simulate` (patch clamp) or `uv run pyris --rig xdaq-lfp --simulate` (electrodes).

| I want to | |
|---|---|
| understand the page and record | this page |
| patch a cell | [Patch clamp](patch-clamp.md) |
| look at electrodes, check impedances, stimulate through them | [Electrodes](electrodes.md) |
| choose and connect a board for electrodes | [Boards for electrodes](electrode-boards.md) |
| move a pipette or probe | [Micromanipulator](micromanipulator.md) |
| find events and spikes, react to them within 1 ms, look at signals beside the images | [Events, spikes and closed loop](ephys-signals.md) |
| record a human EEG | [Human EEG](human-eeg.md) |

## The first recording

1. Open the page *Electrophysiology*. The board **listens** at once: signals run through the window, and nothing is saved yet.
2. Choose at the left *What is recorded*: EEG, LFP or tetrodes. It decides the name of the files; the samples are the same.
3. Press *Record*. Images, if there are any, and all boards record together.

The raw file always has **everything that the headstage gives**: the whole band, without filter or other reference. What you choose for the screen changes only the screen.

## Where the page is

It is a page of the widefield, the two-photon and the auxiliary recorder programs. A setup for ephys alone has the same in a window of its own.

![The ephys page in the window of the imaging](screenshots/ephys_page.png)

- **A button for each board:** *EEG*, *Patch clamp*, *LFP* or *Tetrodes*. All boards record at the same time. A button only chooses which one you see.
- **A board on another computer** has its button too, locked, and it says where the board is controlled. *Boards* on that page says which board is where.
- **Save folder:** at the left below the tabs, for this source alone. Empty it to use that of the program.
- **Two boards of one page** cannot record the same kind, because their files would have the same names. Patch clamp needs an NI board of its own.

**Ephys without images:** untick all channels on the Imaging page. See [Recording without images](window.md#choose-what-is-saved).

## Main and listener

One program is the **Main** and starts every recording. The others are **Listeners**: they wait for its start signal and use the same stack ID. The choice is beside *Record* in the imaging programs, and at the left of the ephys page.

| Choice, with the board on | What *Record* does |
|---|---|
| **Main: Imaging, Listener: EEG** (usual) | the images start, and the board records from the start signal on, with some time before and after |
| **Main: EEG, Listener: Imaging**, on the imaging computer | one press starts both: first the board, some tenths of a second later the images |
| the same, and no channel is ticked | only the board records, until you press *End EEG recording*. *Live* can go on, for example while you patch |
| **Main: EEG, Listener: Imaging**, on the auxiliary computer | set it on both computers. You press *Record* there. The button of the imaging says *Listen*, and the images follow |

***Record alone*** on the ephys page records only this board, at any time.

> **Always connect the start signal,** *pyRIS start trigger in*, also when ephys is the Main or both boards are in one computer. It says at which sample the images begin. Without it, images and signals can be lined up only roughly.

<details>
<summary>What happens in special cases</summary>

- If the images record and the board does not, a message says so within about 2 s.
- *Record* waits while a board on the same computer is still connecting, but not longer than 20 s. Programs on another computer have to listen before *Record* is pressed. If they come later, they save the rest without its stack ID, and say so.
- If a recording of the imaging starts during *Record alone*, it gets files of its own, and no sample between the two is lost.
- If the imaging is still busy when the next recording is started at the other computer, it says that there are no images of that one.
- To start from the auxiliary computer, both need the [shared folder of the Main](several-computers.md), and the ephys setup the `stack_id_folder`. The imaging begins some tenths of a second after the board, more if *Live* has to stop first.
- With electrodes, the start signal can come to a digital input of the board (`TTL1`), to a channel, or to a line of an NI board (`lines.start_in`). The first two are exact to one sample, the last one to about 5 ms, which the sync pulse makes good.
- If a setup for ephys alone is the Main, it gives *pyRIS start trigger out* on `patch.start_line` or `lines.start_line`.

</details>

## Long recordings

After 5 minutes a recording goes on in another file with the next stack ID, like that of the images. **No sample is missing between two files,** and everything goes on: stimulation, protocols and closed loop.

| Main | When the next file begins |
|---|---|
| Imaging, or both with one press | with each file of the imaging |
| Ephys | after the *Longest file* in *Settings, Storage* |

<details>
<summary>Details</summary>

- *Limit the length of a file* can be switched off. A recording is then one file.
- With ephys on the auxiliary computer as the Main, the images get files of the same length with the same stack IDs. Only a stack of depths stays in one file.
- The next stack ID is taken a minute before it is needed. If the file server is away, the recording goes on in the same file until there is one.
- Each pulse is listed in the file in which it began. *At most in a recording* counts over all files.
- `recording` in the `_ephys.json` says which file of a long recording it is, and the stack ID of the first one. A protocol is in the `_ephys.json` of each file in which it ran; `at_sample` is negative if it began before that file.
- If a program was opened while a recording was running already, the file of that moment has no stack ID, but one of the next files gets one again.

</details>

## Check the wires

The page **Devices** has a card for the board, the NI board for the lines, the amplifier and the micromanipulator.

- **State:** running, connected, or why it does not answer. *Connect all* looks again.
- **Wires:** which line or input is used for what. A real device cannot be used while something says *not entered*. The inputs of the channels are on the page *Channels*.
- ***Test outputs*** switches start trigger, sync pulse and pulse outputs by hand. Press *Stop* first. A pulse output can also give a [train](channels.md#function-generator). All go off when you leave the page. A start trigger given by hand starts the other programs as a real one does.
- ***Test inputs*** shows what each input reads now, its lowest and highest value in the last 2 s, and one signal.

The command to a cell and the current of electrodes are not among the tests. Use a [seal test](patch-clamp.md#seal-test) and a train on the page *Stimulation*.

**Sync pulse.** While the program listens, a line of an NI board goes high and low for random times (0.5 to 1 s each). Recorded by this board and by the [auxiliary recorder](auxiliary-recorder.md), it tells afterwards which sample of one belongs to which of the other.

## Files

The raw data are in the save folder, the rest in the [folder for the details](files.md#where-they-are). `patch` is `EEG`, `LFP` or `tetrode` if electrodes are recorded.

| File | Content |
|---|---|
| `S1-T350012_patch.dat` | all channels as int16, side by side, little-endian. Times `bit_volts`: the unit of the channel |
| `S1-T350012_patch.npy` | the time of each sample in s |
| `S1-T350012_patch.oebin` | sample rate, channels with `bit_volts` and unit, and the samples of the start trigger (JSON) |
| `S1-T350012_DIs.npy`, `_DIt.npy` | with electrodes: which digital input changed (1 on, -1 off) and when, in s |
| `S1-T350012_patch_events.csv` | every event, spike, pulse and protocol: sample, time, what it was |
| `S1-T350012_patch_estim.csv` | every pulse that was given: by what, first and last sample, size |
| `S1-T350012_LFP_units.csv` | with sorted spikes: a line for each unit with its [numbers](ephys-signals.md#numbers-of-each-unit) |
| `S1-T350012_patch_ephys.json` | all settings |

The first five have the **format of Open Ephys**, so its readers work. In Python:

```python
from pyris.engine.ephys.oefile import read
r = read("S1-T350012_patch")  # data, times, rate, channels
vm = r["data"][:, 0] * r["channels"][0]["bit_volts"]
```

<details>
<summary>What stands in them exactly</summary>

- **`.oebin`:** `start_trigger` has the samples at which the start trigger went high and low. If the ephys has started the recording, that is its own start, and `start_trigger_of_images` is that of the imaging: `null` if it did not come.
- **`_DIs.npy`:** the EEG has no `EEG` in the name, as before; others are called `S1-T350012_LFP_DIs.npy`.
- **`_events.csv`:** for a `rule`, `value` is the sample of the event that it answers.
- **`_estim.csv`:** samples count from the start trigger on. Size is `current_ua` in µA, `volts` in voltage clamp, neither for light. Of an electrode it is the first phase. Without the holding value.
- **`_units.csv`** can be computed again from `_events.csv`, which has every spike with its unit. Leave out those with a negative sample, which came a moment before the file begins.
- **`_ephys.json`** also has the protocols with the sample at which each really began, `step_us` of the command, and `samples_per_sweep`, which has a fraction if a sweep is no whole number of samples.
- Before the stack ID is known, files are called `ephys_<date>_<time>_<number>`.
- **EEG as before at the Keller lab:** `rig2-wf-1c eeg` writes the files that Open Ephys and HACER-MAN wrote: the same names, 32 electrodes and 8 analog inputs in the same order, the same numbers for the same voltage. The sync pulse is in channel 33 (`ADC1`).

</details>

## What cannot cost raw data

The board is read by a process of its own with a higher priority than the window. Each of these was tried with simulated boards:

| What happens | What pyRIS does |
|---|---|
| The disk is full, or the server is away | The data wait in memory, up to 1 GB (7 minutes of 32 electrodes at 30 kHz), and are written as soon as it works again. Below 5 GB of free space it warns |
| The folder for the details cannot be written | The raw data are not touched. Events and pulses go beside them |
| A detector, the seal test, a protocol or the sync pulse fails | Only that part ends, with a message |
| The command to a cell cannot be given | The recording goes on, with a message. The command goes to its holding value |
| The board stops in the middle | What there is becomes a complete file, and listening begins again, up to three times. A cell gets only its holding value; seal test, protocol and closed loop stay off |
| The part of the program that reads ends | The files are completed and get their stack ID, and listening begins again. Until then, about 2 s, the command to a cell may keep its last value |
| The computer went off | The files of that recording are completed at the next *Listen* |
| The cable of a headstage is out | The recording goes on, with a message after half a second and in the details |
| A call to the board does not come back | A message says where the program stands. A command that comes too late is not done any more |
| The computer is too busy when a train is due | It begins later. More than 10 ms are told, with a message and in the details |

## If you know Open Ephys

<details>
<summary>What pyRIS took from it, what is different, what is left out</summary>

How to talk to its acquisition board is taken from the plugin of that board (GPL-3.0). With both reading the same imitated board, the samples were identical in seven settings (1 to 30 kHz, one or three headstages). Impedances are computed as the plugin does it: with 28 electrodes made up from resistors and capacitors, its own code gave the same numbers.

The detectors, the spike sorting and the file format do the work of its plugins Crossing Detector, Ripple Detector, Phase Detector, Spike Detector, Spike Sorter, Online PSTH, Spectrum Viewer, LFP Viewer, Common Average Reference, Bandpass Filter and Record Node. The code is new. Differences: the phase is computed instead of guessed from peaks, all times are counted in samples, and units are found by the program instead of drawn by hand.

What HACER-MAN did is part of pyRIS: it names the files with the stack ID, starts with the imaging, gives the sync pulse and shows the time.

Left out:

- the editor for a chain of plugins, and other people's plugins
- several viewers beside each other, and other colours for the signals
- the accelerometer of the headstage
- signals, sound and clock at the outputs of the board, and *TTL settle* and *DSP settle*
- notes that are typed during a recording

</details>
