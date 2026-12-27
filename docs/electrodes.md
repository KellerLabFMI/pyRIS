# Electrodes

EEG, LFP, tetrodes and silicon probes. Part of [Ephys](ephys.md); how to record and what the files contain is described there.

> **No board was tried with a real unit yet.** The drivers follow the published code of the makers and of Open Ephys, and were tried with imitations. What to check first is at the top of each driver in `src/pyris/drivers/electrodes/`.

| Section | |
|---|---|
| [Boards](#boards) | which one, what to install |
| [Look at the signals](#look-at-the-signals) | pause, filter, reference |
| [Impedances and shunts](#impedances-and-shunts) | is the electrode good? |
| [Stimulation through electrodes](#stimulation-through-electrodes) | DBS and transcranial |
| [Movable tetrodes](#movable-tetrodes) | a log of every turn |
| [Micromanipulator](#micromanipulator) | |
| Each board | [Open Ephys and XDAQ](#open-ephys-and-xdaq) · [Neuropixels](#neuropixels-probes) · [SpikeGadgets](#spikegadgets) · [Intan](#intan-through-rhx) · [Blackrock](#blackrock) · [ONIX](#onix) |

## Boards

| Board | Current through electrodes | Impedances | Good for a closed loop of 1 ms |
|---|---|---|---|
| Open Ephys acquisition board | no | yes | hardly |
| XDAQ of KonteX, with a headstage for stimulation | yes | yes | yes, at a Thunderbolt port |
| Neuropixels at a basestation, OneBox or XDAQ | no | no | |
| SpikeGadgets Main Control Unit | with the maker's stimulation unit | yes | |
| Intan controller, through RHX | no | in RHX | no, the signals take a longer way |
| Blackrock Cerebus, NeuroPort, Gemini | no | no | |
| ONIX with a headstage-64 | no | no | |

What to install is under [Installing](installing.md#electrophysiology). An NI board gives and takes the lines beside them: start signal and sync pulse.

Choose the board when you make a [new setup](new-setup.md), or in *Settings, Board*. *Usual channels* on the page *Channels* enters all inputs of a board at once.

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

> **Before an animal is connected, measure the current into a resistor.** [What to check](../rigs/xdaq-lfp/TODO.md)
>
> **If the whole computer hangs or the cable is pulled out, switch the XDAQ off.** It may go on alone.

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
- **Times:** within a train every pulse is exact to one sample. The start of a train is given by the program: with a simulated board 0.4 ms after the start trigger (slowest 0.5 ms), and within 0.1 ms of its time if it begins later. For this the start trigger has to be at an input of the XDAQ, not at an NI board beside it.
- **Late starts are told:** more than 10 ms (`late_ms` under `recorder`) are told at the end of the recording and in its details. `_estim.csv` has the true times in any case.
- **What was given** is read back from the stimulator, not taken from the plan. *Given* counts the pulses, and `S1-T350012_LFP_estim.csv` lists them.
- **It is watched:** a pulse that is missing, too many or at another time ends all current. If the electrode needs more voltage than the headstage has, the current is lower than set, and the recording says in how many pulses.
- If the part of the program that reads the board dies while something is armed, the board is opened again at once, which ends any current.
- The electrode that gives current does not record well meanwhile, and electrodes near it see the pulses, too.

</details>

## Movable tetrodes

For a drive on the head whose tetrodes are moved by turning screws. You turn them, and pyRIS keeps how far each one was turned, for each mouse over all days. **It moves nothing.** Switch it on in *Settings, Movable tetrodes*; the page then has the tab *Depth*.

1. Enter the *Mouse ID* and press *Open log*.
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

## Micromanipulator

It holds the pipette or the electrodes. The panel is on the page *Stimulation*, beside the patch clamp or the stimulation through electrodes. pyRIS knows [Luigs & Neumann](#luigs--neumann) with SM-5 and SM-10, [Sensapex](#sensapex-ump) uMp-3 and uMp-4, and [Scientifica](#scientifica) PatchStar, MicroStar and IVM.

> **Try it without a pipette first,** the direction of each axis and *Stop* above all.

1. Enter in *Settings, Micromanipulator*: the port, which axis is which, and in which direction its count goes on the way into the brain. Also how fast, how deep and how far it may go; more is refused.
2. Press *Take control*. Before that, and after *Leave to the hand*, the hand control has it and pyRIS moves nothing.
3. When the tip touches the brain, press *Surface is here*. From then on the panel shows the depth, and **nothing moves sideways while the tip is inside.** The surface is forgotten when the tip is out, because the next pipette has another length.
4. Each press of an arrow is one step. *Go to depth* counts from the surface.

***Stop* comes before everything else,** and what was still waiting is not done any more.

<details>
<summary>What else ends a movement, and what pyRIS does then</summary>

- A way ends when the hand control is used meanwhile, when an axis does not arrive, and when the cable or the program fails. It is gone in small steps, each at most a tenth of a second long.
- **The control box does not answer:** the window goes on, and an order that it answers too late is not done. If it says that a stop was not confirmed, look at the tip and stop it at the control box. After the cable was out: *Take control*, or *Connect* first.
- **During a recording** the box is asked for the positions only every 2 s while nothing moves, because its messages might be heard in the signals. *Leave to the hand* ends them altogether.
- Steps, *Go* and *Take out* use the slow speed of the control box, at most the speed that is entered.
- `S1-T350012_patch_ephys.json` has the position and the depth at the start and at the end of the recording.

</details>

### Luigs & Neumann

The **SM-10** is at a COM port through its USB socket. It counts the axes of all that is connected to it: a stage can have 1 to 3 and the manipulator 7 to 9, for example. Close the maker's program LNconfig first. The speed is the slow positioning speed that is set at the box.

With the **SM-5**, pyRIS knows the Mini 25, as in the lab's [protocol for whole-cell recordings](https://doi.org/10.1016/j.xpro.2021.100347).

### Sensapex uMp

Manipulator and computer are in one network with the control unit. Allow pyRIS in the firewall. One manipulator can be used at a time.

- **Axes:** enter the number that the manipulator has at its control unit, and which of its axes X, Y, Z and D is which. *Approach* is D in a uMp-4. In a uMp-3 it is X, tilted by hand; leave *x* at *Not used* then.
- **Take pipettes and probes off before a calibration** of zero or load at the control unit: it drives every axis to its end.

<details>
<summary>Speed, accuracy, light</summary>

- It keeps to the speed that is entered in the panel. A way is gone in pieces of 0.25 s. Longer ones, up to 5 s, move more smoothly, for example for a silicon probe. But if the computer or the cable fails, the tip goes on to the end of the piece. *Stop* works at any time.
- Below 1 µm/s there are pauses, because a lower speed can crash the manipulator.
- It can miss a place by about half a micrometre. The order is then sent again, up to five times, before the way ends with an error. Another distance can be entered.
- Also in the settings: group and address of the network, highest acceleration, soft start, the maker's custom slow speed. What is left empty stays as it is at the control unit.
- The position sensors in the axes shine red (manual, 5.5), and the lamp at the back is green while it moves. The brightness that is set at the control unit does not dim the sensors.

</details>

### Scientifica

At a COM port with their Motion Card, version 2 or 3. Close LinLab first.

**Along a tilted pipette:** choose *X and Z together* for *Approach*, leave *z* at *Not used*, and enter the angle of the pipette above the horizontal and whether the counts of X and Z go the same way along it. pyRIS then moves both motors in pieces of a few µm. *x* in the panel is where the line of the pipette meets the zero of Z, so it stays the same on the way in. Try without a pipette that this way follows it over some millimetres.

Within a piece the speed is the one set in LinLab or at the hand control. pyRIS never changes it.

## Open Ephys and XDAQ

Close the Open Ephys program before pyRIS listens.

| Input | What |
|---|---|
| `A1-7` | electrode 7 of the first headstage at port A of the Open Ephys board (`A2-7`: the second one there) |
| `1-7` | electrode 7 of the headstage at HDMI port 1 of the XDAQ, one for stimulation and recording (RHS2116). Those that only record are not known yet |
| `1-7dc` | the same, unfiltered |
| `ADC1` | analog input 1 of the board |

## Neuropixels probes

| System | Probes | Needed on the computer |
|---|---|---|
| PXIe basestation of imec | 1.0; 2.0 with one or four shanks; Opto at its own basestation | Windows, the driver of the PXIe chassis, Open Ephys with its plugin *Neuropixels PXI* (it brings imec's library) |
| OneBox of imec | 1.0; 2.0 with one or four shanks | Windows, Open Ephys with the same plugin, the driver for the OneBox's USB chip (FTDI D3XX) |
| XDAQ of KonteX with ports for Neuropixels | 2.0 with one or four shanks | `uv sync --extra electrodes-xdaq`, and the maker's driver |

1. Install what is in the table. Open Ephys shows whether the probe answers, and can bring its firmware up to date. Then close it.
2. **Calibration:** imec sends files with each probe (`<serial number>_gainCalValues.csv`, for 1.0 and Opto also `_ADCCalibration.csv`, for Opto also `_optoCalibration.csv`). Put them into the folder `CalibrationInfo/<serial number>` of Open Ephys, or enter their folder in *Settings*. Without them pyRIS does not use the probe, unless you tick *Use it without calibration*.
3. Choose the board. A new setup gets all 384 channels.
4. **Which electrodes?** *Settings, Neuropixels probe* takes ranges, counted from 0 at the tip: `384-767`, or for four shanks `1:0-95, 2:0-95, 3:0-95, 4:0-95`. Two electrodes with the same channel cannot be recorded together; pyRIS then names them.

| Input | What |
|---|---|
| `P1-7` | channel 7 of the 384 |
| `P1-7lfp` | the LFP band of the same channel, of a probe 1.0 or Opto. A probe 2.0 gives one signal with everything |
| `TTL1` | start trigger: the SMA socket of the basestation or OneBox, or digital input 1 of the XDAQ |

<details>
<summary>More about the files and the Opto probe</summary>

- Each channel also has its shank, electrode and place on the probe in µm (in the `.oebin`), for spike sorters.
- The LFP band has 2500 values per second, so each is in the file 12 times.
- **Opto:** *Site for blue light* and *Site for red light* lead the light to one of 14 sites each. The lasers are not part of the probe: pyRIS switches them like any other light. The page shows how much of the light the site lets through, from the calibration.

</details>

<details>
<summary>What is not possible</summary>

- more than one probe at a time in one setup: each headstage has a clock of its own
- impedances, and current through the electrodes. An XDAQ has one mode at a time: with a Neuropixels probe it does not stimulate and reads no other headstage
- probes 1.0 at an XDAQ: the maker's package for Python has no function that loads the calibration of their converters
- to look back 57 s in the live view: with 384 channels it keeps the last 8 s. The file has everything
- the analog inputs of the OneBox: they run on another clock
- other probes (NHP, Ultra, 2.0 quad base, 3.0): pyRIS names the probe that it found and does not use it

</details>

## SpikeGadgets

The Main Control Unit (MCU) with a headstage at its cable, up to 1024 electrodes. pyRIS reads it directly; the maker's program Trodes does not run beside it. **First record the same signal with Trodes and with pyRIS, and compare.**

1. **Network:** connect the unit to a network card of its own, not to the building's network. Address of the card `192.168.0.2`, mask `255.255.255.0`, jumbo packets and buffers as the [maker describes](https://docs.spikegadgets.com/en/latest/basic/Install.html). The firewall has to let pyRIS receive at UDP port 8200.
2. **Headstage:** set it in Trodes: 30 or 20 kHz, and automatic settling off if you want the signal as it is. pyRIS changes nothing on it. Close Trodes.
3. **pyRIS:** choose *SpikeGadgets Main Control Unit* and enter the same sampling rate. Once the unit is connected, *Usual channels* on the page *Channels* enters all that the headstage has.

**At the USB socket:** choose *SpikeGadgets Main Control Unit at USB*. It needs the [D2XX driver of FTDI](https://ftdichip.com/drivers/d2xx-drivers/) and cannot stimulate. Take Ethernet for many electrodes.

<details>
<summary>Inputs</summary>

| Input | What |
|---|---|
| `H1-1` to `H1-1024` | the electrodes. `H1-1` is hardware channel 0 of Trodes, so each number is one higher than there |
| `TTL1` to `TTL6` | digital inputs 1 to 6 of the MCU. The usual place for the start trigger is `TTL1` |
| `TTL7`, `TTL8` | its sockets Aux 1 and Aux 2 |
| `TTL9` to `TTL16` | digital inputs 1 to 8 of the Environmental Control Unit (ECU), if one is connected |
| `ADC1` to `ADC8` | analog inputs of the ECU, -10 to 10 V. The maker does not publish how many volts one step is. Until it is entered in *Settings, SpikeGadgets*, pyRIS does not record them |
| `DIN9` to `DIN32` | digital inputs 9 to 32 of the ECU, each a channel of its own with 0 and 1 |
| `ACCX`, `ACCY`, `ACCZ` | acceleration of the headstage in g, if this sensor is switched on in Trodes |
| `GYROX`, `GYROY`, `GYROZ` | how fast it turns, in degrees per second |
| `MAGX`, `MAGY`, `MAGZ` | magnetometer, in steps: the maker does not say what one step is |
| `P1-1` to `P3-384` | channels of up to three Neuropixels probes instead of `H1` |
| `P1-1lfp` | the LFP band of the same channel, of a probe 1.0 |

Motion sensors give about 500 values per second. Each one stays in the file until the next one comes.

</details>

<details>
<summary>Good to know</summary>

- **The headstage does not answer,** for example because its plug is loose: a message says so, and the recording goes on. If no data come at all for 3 s, listening ends.
- If another program has the UDP port, for example Trodes, a message names it.
- **Band and offset filter** are not told by the headstage, so the page shows a dash, and those in *Settings* have no effect.
- **Impedances** are measured at 1,000 Hz, at most 150 electrodes at once. Phase and shunts are not told by this unit. The headstage needs a firmware that can do it.
- It cannot take a signal from loggers without a cable while they record.

</details>

<details>
<summary>Neuropixels, Pixie384 and Kodama at a SpikeGadgets headstage</summary>

Probes 1.0 and 2.0. Set the electrodes, reference and gains in Trodes and look at the signals there, then close it: pyRIS reads these settings and changes none. The gains are counted in. imec's calibration of each probe is not, so the size of the signals can be off by some percent. For a probe 1.0 the description of the raw data names the electrode of each channel; for a 2.0 note it in Trodes.

**Pixie384 and Kodama** have the chip of a probe 1.0, with tetrodes or other electrodes at it. `P1-1` to `P1-384` are the channels of the chip, `P1-1lfp` their LFP band. Which electrode is at which channel depends on your board: take it from the maker's map. If the map has Trodes's hardware channels, note that Trodes counts in the order in which the chip sends: its channels 0, 1, 2, 3 are `P1-1`, `P1-2`, `P1-25`, `P1-26`. The description of the raw data names this number for each channel as `trodes_channel`. Channels without an electrode carry only noise, leave them out. Trodes uses these:

| Headstage | Channels of the chip with electrodes |
|---|---|
| Kodama128 | 1–104, 121–128, 145–152, 169–176 |
| Kodama256 | 15–24, 39–48, 63–72, 87–96, 103–120, 127–144, 151–168, 175–192, 195–210, 219–234, 243–258, 267–282, 289–296, 301–320, 325–344, 349–368, 373–384 |
| Pixie384 | depends on the board at it; all 384 with the largest |

</details>

<details>
<summary>Current through electrodes at a SpikeGadgets headstage</summary>

> **Nobody has tried this with pyRIS.** It is off until somebody switches on *The headstage may give current* in *Settings, SpikeGadgets*. Before an animal, look at the current with a resistor on an oscilloscope: its size, which phase comes first, and that *Stop* ends it.

Only the maker's *Stimulation Headstage Combiner Unit* with its stimulation headstages can give current. Everything is entered as [above](#stimulation-through-electrodes), with the same limits. What is different:

- **The unit plays each train to its end by itself.** *Stop* ends it at once, but if the network cable comes off or the computer fails in the middle, it goes on until the train is over. So keep trains short, and switch the unit off if in doubt.
- A train consists of equal pulses. Several bursts in one train are refused.
- All electrodes have the same step of the current, from 10 nA to 10 µA. Currents that do not fit one step together are refused.
- One electrode against the ground always begins with the negative phase.
- While an electrode gives current, the unit puts the steps of the current into its samples instead of the voltage.

</details>

## Intan through RHX

The recording controllers (RHD) and stimulation/recording controllers (RHS). Intan's program RHX runs on the same computer and hands the signals to pyRIS. RHX can make signals itself (its demonstration mode), so you can try the connection without a controller.

1. Start RHX and choose the sampling rate. Open *Network*, *Remote TCP Control*, and press *Connect* under *Commands*. RHX must not run or record.
2. Choose *Intan recording or stimulation/recording controller, through RHX* as the board, and enter the same sampling rate.
3. *Listen* in pyRIS starts RHX, *Stop* stops it. Do not press Run or Stop in RHX meanwhile.

| Input | What |
|---|---|
| `A1-1` to `H1-128` | the electrodes at the ports A to H. `A1-1` is `A-000` in RHX, so each number is one higher than there |
| `A1-1dc` | the same, unfiltered, only from a controller for stimulation |
| `ADC1` to `ADC8` | `ANALOG-IN-1` to `8`, -10.24 to 10.24 V |
| `TTL1` to `TTL16` | `DIGITAL-IN-01` to `16` |

pyRIS sets the band and the offset filter in RHX, and switches its notch filter off. A reference that is chosen in RHX is refused, because the file has to have what the headstage gives.

## Blackrock

Cerebus and NeuroPort (NSP), Gemini NSP and Gemini Hubs, over the network. Central, the maker's program, may run beside pyRIS or not. The driver uses [CereLink](https://github.com/CerebusOSS/CereLink). A file played by nPlay goes the same way, so you can try it without an instrument.

1. Give the network card the address that Blackrock names for the computer that records.
2. Choose *Blackrock Cerebus, NeuroPort or Gemini* as the board, and in *Settings, Blackrock*, which instrument it is.

| Input | What |
|---|---|
| `H1-1` to `H1-256` | its electrodes |
| `ADC1` to `ADC16` | its analog inputs. A Gemini Hub has none |
| `TTL1` to `TTL16` | the digital input port. All are taken as low until the first of them changes |

- **Sampling rate:** 30 kHz raw, or filtered by the instrument if you choose it; 500, 1,000, 2,000 and 10,000 Hz are always filtered. The band is that of the instrument, so those in *Settings* have no effect.
- **What pyRIS changes:** channels that the instrument does not send at this rate yet, and the digital port if it is off. Both are put back when pyRIS closes. An electrode is sent raw or filtered at 30 kHz, not both, so look at what Central records if both run.
- One instrument in a setup.

## ONIX

The ONIX system of Open Ephys (PCI Express card and breakout board) with one headstage-64.

> **The wrong voltage breaks a headstage.** First measure the voltage at the port with no headstage connected. Never enter headstage-64 for another headstage: the voltage is on before pyRIS can ask who is there.

1. Install the driver of the card, and Bonsai with *OpenEphys.Onix1*. Enter the folder with `liboni` in *Settings, Folder with the maker's libraries*. Close Bonsai.
2. Choose *Open Ephys ONIX with a headstage-64* as the board, and enter the port and the headstage.

pyRIS gives a port no voltage until this is entered. It then looks for the voltage that your cable needs, asks the headstage who it is, and switches the port off if it is another one, after an error and when it closes. If pyRIS is ended by force, the port keeps its voltage until pyRIS or Bonsai is started again.

| Input | What |
|---|---|
| `A1-1` to `A1-64` | the electrodes of the headstage at port A; `B1-1` to `B1-64` at port B |
| `ADC1` to `ADC12` | analog inputs of the breakout board. All are set as inputs, with the range from *Settings* |
| `TTL1` to `TTL8` | its digital inputs 0 to 7 |

It always takes 30,000 samples per second. The stimulators for current and light on the headstage are switched off and not used.
