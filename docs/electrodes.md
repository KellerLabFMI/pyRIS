# Electrodes

EEG, LFP, tetrodes and silicon probes. Part of [Ephys](ephys.md); how to record and what the files contain is described there.

> **No board was tried with a real unit yet,** only with imitations.

| Section | |
|---|---|
| [Choose a board](#choose-a-board) | and connect it |
| [Look at the signals](#look-at-the-signals) | pause, filter, reference |
| [Impedances and shunts](#impedances-and-shunts) | is the electrode good? |
| [Stimulation through electrodes](#stimulation-through-electrodes) | DBS and transcranial |
| [Movable tetrodes](#movable-tetrodes) | a log of every turn |

## Choose a board

[Boards for electrodes](electrode-boards.md) compares them, and says how each one is connected: Open Ephys, XDAQ, Neuropixels, SpikeGadgets, Intan, Blackrock and ONIX. Choose yours when you make a [new setup](new-setup.md), or in *Settings, Board*. *Usual channels* on the page *Channels* enters all its inputs at once.

## Look at the signals

All electrodes stand under each other, the other inputs below. Beside them is the spectrum of one electrode, or the sorted spikes.

- ***Pause*** stops the picture. Zoom with the wheel and drag, up to 57 s back. The recording goes on.
- ***Signals*** chooses which ones are drawn. A channel keeps its colour.
- **Filter for the picture:** *Drawn from* and *to*. For spikes 300 and 6000 Hz. *Negative upwards* turns the signals over, as is usual for an EEG.
- ***Downsample to*** says how many samples are drawn. The lowest and highest of each stretch are kept, so no spike is left out.

### Reference

The mean of all electrodes, or of those that you enter, can be taken off for the display, the detectors and the closed loop. **The file always has what the headstage gives,** so you can choose another reference later.

*Headstage reference (as recorded)* is each electrode against the reference input of its headstage. That is a ground reference only if this input is connected to ground.

### Messages

- **At the end of the range:** names each electrode whose signal was cut off within the last 2 s, in the file too.
- **Lost samples:** the boards number their samples. A gap is filled with the last value, so the times after it stay right, and a message says how many.
- **Band and offset filter** are set in the headstage, which knows only certain steps. The page shows what it really is.

## Impedances and shunts

Tab *Impedances*, button *Measure*. A small current goes through one electrode after the other, some seconds for 32 of them. Listening stops meanwhile. The values are saved with all recordings after that.

![Impedances, with two electrodes that touch each other](screenshots/ephys_impedances.png)

| Colour | Meaning |
|---|---|
| green | below your *Upper limit* |
| not green | rest the mouse on the row: above the limit, nothing connected (broken wire, loose plug), or not measured |
| red, at the top | **shunt:** two electrodes are connected, for example by moisture at a connector, and record nearly the same. *Shunted with* names the other one. *Ground* there means less than 100 Ω to ground or reference |

A shunt makes the impedance look *good*, so look for red first.

- **Many red at once?** Look at the ground first. Without a good contact there, all electrodes show the same.
- Only electrodes of the same chip can be compared: up to 64 of a headstage at the Open Ephys board, 16 with the XDAQ. Two count as connected if more than half of the voltage at one is also at the other.
- With only two electrodes, a poor ground and a shunt between them look alike.

## Stimulation through electrodes

With an XDAQ and a headstage for stimulation, any electrode can give current while the others go on recording. On the page [Stimulation](stimulation.md) it is the module *DBS* or *Transcranial*. Both work in the same way; the name goes into the files.

> **Before an animal is connected, measure the current into a resistor.** [What to check](../keller-lab-setups/rigs/xdaq-lfp/TODO.md)
>
> **If the whole computer hangs or the cable is pulled out, switch the XDAQ off.** It may go on alone.
>
> **Two settings can give too many pulses if the computer stands still for a moment:** single pulses in trains of more than 256, and bursts with less than 0.1 s between them. The headstage goes on with these until pyRIS switches it off, which it can only do once the computer goes on.

1. **Limits first:** *Settings, Stimulator*, the highest current and the highest charge of a phase. Without them a real headstage gives nothing.
2. **Measure the [impedances](#impedances-and-shunts).** A current is refused if the electrode would need more than the 7 V of the headstage.
3. Press the module, then *Add electrode*. Up to 8 electrodes or pairs can be used at once. For each choose:

   | | |
   |---|---|
   | **Back through** | *Ground* is unipolar. A second electrode is bipolar: it gets the same current the other way round |
   | **Current** | two phases of the same length and opposite current, with a gap between them if needed. Either one can be first |
   | **Times** | frequency, bursts, trains, and the first pulse after the start of the recording |
   | **Starts** | with the recording, or [at events](ephys-signals.md#current-at-events) |

4. Press *Arm*. The next recordings give the pulses, until *Disarm*, *Stop* or a new setting.

It ends with the recording, or with *Stop stimulation*, which leaves the recording running.

<details>
<summary>How exact, how it is watched</summary>

- **Steps:** at 30 kHz a phase is a multiple of 33.3 µs. Currents go in steps that all electrodes of a headstage chip share, and are rounded down by at most 1 %. The page shows what is really given.
- **Times:** within a burst, and in a train of single pulses, every pulse is exact to one sample. The start of a train, and of each burst if there is at least 0.1 s between them, is given by the program: with a simulated board 0.4 ms after the start trigger (slowest 0.5 ms), and within 0.1 ms of its time if it begins later. For this the start trigger has to be at an input of the XDAQ, not at an NI board beside it.
- **Late starts are told:** if the computer is busy just when a train or a burst is due, it begins later, and the next ones are put off too. So no pause between them is shorter than planned by more than 5 ms. More than 10 ms (`late_ms` under `recorder`) are told at the end of the recording and in its details. `_estim.csv` has the true times in any case.
- **What was given** is read back from the stimulator, not taken from the plan. *Given* counts the pulses, and `S1-T350012_LFP_estim.csv` lists them.
- **It is watched:** a pulse that is missing, too many or at another time ends all current. What the headstage plays in one go (a burst, or a train of up to 256 single pulses) begins with the edge of its trigger, so no second one follows, even if the computer stands still. If the electrode needs more voltage than the headstage has, the current is lower than set, and the recording says in how many pulses.
- If the part of the program that reads the board dies while something is armed, the board is opened again at once, which ends any current.
- The electrode that gives current does not record well meanwhile, and electrodes near it see the pulses, too.

</details>

## Movable tetrodes

For a drive on the head whose tetrodes are moved by turning screws. You turn them, and pyRIS keeps how far each one was turned, for each mouse over all days. **It moves nothing.** Switch it on in *Settings, Movable tetrodes*; the page then has the tab *Depth*.

1. Enter the *Subject ID* and press *Open log*.
2. For a new mouse enter how many tetrodes there are, the pitch of the screws, and the depth at which they are now. Press *Begin the log*.
3. After you have turned a screw, click its tetrode, choose the *Turns* or type them (`1/8`, `1 1/4`, `0.25`), and press *Turned deeper* or *Turned back up*. Ctrl or Shift chooses several.
4. [*Learn units again*](ephys-signals.md#spike-sorting) for this tetrode: its units have other shapes now.

> **The depth is computed from the turns.** The brain can be pushed along for a while and come back later, and a screw can have play. *Set depth…* if you know better, for example from what it records.

<details>
<summary>Corrections, files</summary>

- **A wrong entry:** choose it in *Log* and press *Take back*. It stays in the log, marked, but does not count.
- **The electrodes** of *Tetrode 3* are those of the detector with this name (tab *Events*), or else the third four in the order of the page *Channels*.
- **With each recording:** `tetrodes` in `S1-T350012_tetrode_ephys.json` has the mouse, and turns and depth of each tetrode at the start and at the end. If no log is open, or that of another mouse than the one on the Imaging page, the recording is made without them, and a message says so.
- **The log** is in the folder of the mouse, `<user>/<mouse>/pyRIS/<date>_<setup>_tetrodes.json`, one file for each day and setup. It is written on this computer first and then copied to the server. A file of an earlier day is never changed.

</details>
