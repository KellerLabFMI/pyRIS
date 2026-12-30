# Ephys

The EEG of people has a page of its own: [EEG of people](human-eeg.md).

Electrophysiology in pyRIS: patch clamp, and electrodes (EEG, LFP, spikes), with stimulation through some of them. All of it has only run with
simulated devices, never with a real board (issue #116).

    uv run pyris --rig rig4-ephys --simulate   # patch clamp
    uv run pyris --rig "rig2-wf-1c eeg" --simulate   # EEG with the acquisition board of Open Ephys
    uv run pyris --rig xdaq-lfp --simulate     # electrodes with an XDAQ

It is also a page of the imaging programs and of the auxiliary recorder, see [below](#as-a-page-of-the-imaging-program).

**On this page:** [As a page](#as-a-page-of-the-imaging-program) · [Devices](#devices-and-wiring) · [Patch clamp](#patch-clamp) · [Electrodes](#electrodes) · [Micromanipulator](#micromanipulator) · [Recording](#recording) ·
[Events](#events) · [Spike sorting](#spike-sorting) · [Movable tetrodes](#movable-tetrodes) · [Neuropixels probes](#neuropixels-probes) · [SpikeGadgets](#spikegadgets) · [Intan](#intan-through-rhx) · [Blackrock](#blackrock) · [ONIX](#onix) · [Closed loop](#closed-loop) · [Around an event](#around-an-event) · [Files](#files) · [What comes from Open Ephys](#what-comes-from-open-ephys)

## As a page of the imaging program

The page *Electrophysiology* of the widefield program, the two-photon program and the auxiliary recorder has everything that the program of an ephys setup of its own has,
with the same settings and files.

- **What is recorded:** a button for each board of the setup, *EEG*, *Patch clamp*, *LFP* or *Tetrodes*. **All of them listen and record at the same time**; a button only
  chooses which one you see. One press of *Record* records them all with the images. A board on the other computer has its button too, locked, and it says where it is controlled.
- **EEG, LFP or tetrodes?** A board for electrodes can record each of them: *What is recorded*, at the left below the tabs, between two recordings. It is for the names of
  the files (`_EEG`, `_LFP`, `_tetrode`) and their save folder. The samples are the same for all three, the whole band of the headstage, so a recording of tetrodes has
  the LFP too. Two boards of one page cannot have the same kind, because their files would have the same names. Patch clamp needs an NI board of its own.
- **On either computer.** *Boards* on that page lists the ephys setups. Choose for each if its board is on the imaging or on the auxiliary computer, or not used with
  this setup. The program of that computer controls it; the other one says where that is. In `rig.yaml`: `ephys: {rig4-ephys: aux}`. A change needs a new start of pyRIS.
- **One Record.** The board waits for the start trigger of the imaging, on a wire also when both are on one computer, and takes the stack ID of that
  recording. The top bar shows on every page what it does. If the images record and the board does not, a message says so within about 2 s.
- **Main and listener:** one program is *main* and starts every recording, the others are *listeners*, which wait for it and record along. The choice is beside *Record*, also
  at the left of this page, below the tabs. [How it works](#main-and-listener)
- **Ephys without images:** untick all channels on the page of the imaging and press *Record without images*. Start trigger and stack ID are given as
  usual, so the board, the auxiliary recorder and the stimulation follow; no image is saved. [More](window.md#which-channels-are-saved)
- **Save folder:** at the left below the tabs, for this source alone (EEG, LFP, tetrodes or patch clamp). It is that of the program until you enter another one; empty it to
  go back. A change counts from the next recording on. The space on the disk is checked for images and ephys together before a recording starts.
- **Raw data come first.** The board is read by a process of its own, with a higher priority than the window. A slow window cannot stop it.
- **Stimulation** with the board (patch clamp, DBS, transcranial) is on the page [Stimulation](stimulation.md) of the program, together with the other modules.

## Devices and wiring

The page *Devices* (a tab, if the ephys is a page of another program) has every device of the setup: the board, the NI board for the lines, the amplifier, the
micromanipulator.

- **State** of each: running, connected, or why it does not answer. *Connect all* looks again for what is missing.
- **Wires:** below each device, which line or input of it is used for what, as entered in `rig.yaml`. *not entered* has to be entered before the real device can be
  used. The inputs of the channels are on the page *Channels*.
- **Test outputs**, to check the wires with a scope or by eye: start trigger, sync pulse and pulse outputs. Press *Stop* first, because this is only possible while the
  board is not read. A line stays high until you switch it off, a pulse output gives one pulse of 0.1 s. With the
  [function generator](window.md#devices-and-test-outputs) a pulse output gives a train of 1 minute, up to 1000 Hz and timed by the board; the sync pulse goes up to
  5 Hz and the start trigger to 1 Hz, both timed by the computer. All go off when you leave the page, and before the
  program listens again. A start trigger given by hand starts the other programs as a real one does. They are also on the page *Channels*, tab *Outputs*. The tab *Inputs* has *Test inputs*:
  what each input reads now, its lowest and highest value in the last 2 s, and the signal of the one you choose. The inputs are only read while the program listens.
- The command to a cell and the current of electrodes are not among them. For the first use a [seal test](#patch-clamp), for the second a train on the page Stimulation.
- **Log:** what happened, with the time.

## Patch clamp

It needs an NI board and an amplifier with analog outputs and an input for an external command; no particular make. Mode and gains are entered as they are
set at the amplifier. A [MultiClamp 700B](#multiclamp-700b) tells them itself.

- **It listens all the time.** As soon as the board is there, the signals run through the window. Nothing is saved until a recording starts.
- **Holding** is given while the program listens. It is 0 when the program starts and after Stop. A new value counts at once, also during a seal
  test. During a protocol it counts as soon as that is over.
- **Seal test:** a small pulse again and again. The resistance comes from its end, the series resistance from the peak at its start (voltage
  clamp only).
- **Protocol:** steps, ramps or trains of pulses, one sweep after the other, at once or some time after the next start trigger. It is set
  on the page [Stimulation](stimulation.md), which draws it beforehand, and started there or on the page Electrophysiology. *Sweeps* lays the answers of the cell over each other.
  One that starts with a recording also ends with it.
- **Steps of the command:** one sample of the inputs, 50 µs at 20 kHz, or 10 µs, whatever the recording has: a clock of its own on the same board then gives the
  command. Choose it in the bar *Timing* of the page Stimulation, which first says what it needs. A pulse of 10 µs is given as it is set, but the recorded command
  shows it only as well as the inputs are fast; `S1-T350012_patch_estim.csv` has its times, with fractions of a sample.
- **The start of a protocol** is given by the program. With simulated boards it came 0.4 ms after the start trigger (slowest 0.55 ms), and within 0.15 ms of its time if it
  begins later. The bar *Timing* shows what your computer reaches, and the details of the recording have the sample at which the protocol really began.
  If it begins more than 10 ms after its time, a message says so.
- **Limits:** a command beyond the limit (Settings, *Amplifier*) is refused, never cut off.
- **Not known yet:** a sensitivity that is empty is not guessed. A real board is only used once all are entered.

### MultiClamp 700B

Its program MultiClamp Commander has to run on the same computer, started by the same Windows user. pyRIS then gets the mode, the gains, the signals
at both outputs and the sensitivity of the command from it, and follows every change within about 0.1 s. pyRIS changes nothing at the amplifier.

To set in Settings, *Amplifier*: *Molecular Devices MultiClamp 700B*, its channel, and which inputs of the board its primary and its secondary output are
wired to. In the Commander, membrane potential and membrane current have to be at these two outputs, in either order; pyRIS finds which is which.

- **Another mode:** a seal test or a protocol that runs ends, and the command goes to the holding value of the new mode. A closed loop with a command is
  switched off, because its amplitude was meant in the other unit.
- **I = 0:** no command can be given.
- **During a recording** mode and gains may be changed. Vm and Im stay right: the file keeps the scale of its start, and the samples are converted.
  Samples of the 0.1 s before pyRIS knows of the change still have the old scale. `S1-T350012_patch_ephys.json` lists what the amplifier told, and from which sample on.
- **The Commander does not answer:** the page says so. What runs goes on, but no new seal test or protocol can be started.

> **Not tried with an amplifier yet.** [What to check](../keller-lab-setups/rigs/rig4-ephys/TODO.md)

## Electrodes

| Board | Also needed on the PC |
|---|---|
| Open Ephys acquisition board with Open Ephys's own FPGA | the libraries that the Open Ephys program has installed. That program must be closed |
| XDAQ of KonteX | `uv sync --extra electrodes-xdaq`, and the maker's driver |
| Neuropixels probe at a PXIe basestation or a OneBox | see [Neuropixels probes](#neuropixels-probes) |
| Neuropixels 2.0 probe at an XDAQ | the same |
| SpikeGadgets Main Control Unit | see [SpikeGadgets](#spikegadgets) |
| Intan recording or stimulation/recording controller | see [Intan](#intan-through-rhx) |
| Blackrock Cerebus, NeuroPort, Gemini | `uv sync --extra electrodes-blackrock`, see [Blackrock](#blackrock) |
| Open Ephys ONIX with a headstage-64 | see [ONIX](#onix) |
| for the lines below: any NI board | NI-DAQmx |

- **Display:** all electrodes under each other, the other inputs below. Beside them the spectrum of one electrode, or the sorted spikes. What is chosen for
  the display changes nothing in the file, the detectors or the closed loop:
  - *Signals*: which ones are drawn. A channel keeps its colour.
  - *Pause* (button at the right): the picture stands still. The wheel of the mouse zooms and dragging moves, up to 57 s back. The recording and everything
    else go on. The same button goes back to the live view.
  - *Drawn from*, *to* (panel *Reference and view*): a filter for the electrodes in the picture only. *Negative upwards* turns them over, as is usual for an EEG.
- **At the end of the range:** the window names each electrode that reached the largest number that the file can hold within the last 2 s. Its signal is cut
  off there, in the file, too.
- **Band and offset filter** are set in the headstage, which only knows certain steps. The page shows what it really is.
- **Reference:** the mean of all electrodes, or of those that you enter, can be taken off, for the display, the detectors and the closed loop. **The file
  always has what the headstage gives,** so another reference can be chosen later, too. *Headstage reference (as recorded)* is each electrode against the
  reference input of its headstage: a ground reference only if this input is connected to ground.
- **Impedances** have a tab beside *Electrodes*. *Measure* sends a small current through one electrode after the other, some seconds for 32 of them, with
  both boards. Listening stops meanwhile. They are written into the details of the recordings after that. *Upper limit* is the highest impedance that you
  want: the names of the electrodes below it are green, and the others come first. It is kept with your settings and changes nothing else.
  Rest the mouse on a row that is not green, and it says what the issue is: above the limit, as high as with nothing connected (a broken wire, a loose
  plug), a shunt, or not measured.
- **Shunts between channels** are found by the same measurement: while one electrode gets the current, all others of that headstage chip are read, too. If more
  than half of its voltage is also at another electrode, the two are connected, for example by moisture at a connector or by wires that touch, and record nearly
  the same. Their names are red, at the very top and never green, whatever the impedances are: that of two connected electrodes is lower, and looks good.
  *Shunted with* names the other one, and the mouse on the row tells how much of the voltage is at both. *Ground* there means less than 100 Ω to the ground or
  the reference. The log and the details of the recordings name the shunts, too.
  - Only electrodes of the same chip can be compared: up to 64 of a headstage at the Open Ephys board, 16 with the XDAQ.
  - Are many red at once, look at the ground first. Without a good contact there, all electrodes show the same. With only two electrodes, a poor ground and a
    shunt between them look alike.
- **Sync pulse:** a line of an NI board goes high and low for random times (0.5 to 1 s each) while the program listens. Recorded by this board
  and by the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder), it tells afterwards which sample of one belongs to which of the other.
- **Lost samples:** the boards number their samples. If some got lost, their place is filled with the last value and a message says how many, so the
  times after that stay right.

Inputs, as they are entered on the page *Channels*:

| Input | What |
|---|---|
| `A1-7` | electrode 7 of the first headstage at port A of the Open Ephys board (`A2-7`: the second one there) |
| `1-7` | electrode 7 of the headstage at HDMI port 1 of the XDAQ, one for stimulation and recording (RHS2116). Those that only record are not known yet |
| `1-7dc` | the same, unfiltered |
| `P1-7` | channel 7 of the 384 of a [Neuropixels probe](#neuropixels-probes) |
| `P1-7lfp` | the LFP band of the same channel, of a probe 1.0 or Opto |
| `H1-7` | electrode 7 of the headstage at a [SpikeGadgets](#spikegadgets) unit |
| `ADC1` | analog input 1 of the board |

Intan, Blackrock and ONIX have their own lists of inputs [below](#intan-through-rhx).

## Neuropixels probes

> **Not tried with a probe yet.** The drivers were written from the makers' and Open Ephys's published code, and tried with imitations of their libraries. What to
> check with a real one is at the top of each driver.

| System | Probes | Needed on the PC |
|---|---|---|
| PXIe basestation of imec | 1.0; 2.0 with one or four shanks; Opto at its own basestation | Windows, the driver of the PXIe chassis, Open Ephys with its plugin *Neuropixels PXI* (it brings imec's library) |
| OneBox of imec | 1.0; 2.0 with one or four shanks | Windows, Open Ephys with the same plugin, the driver for the OneBox's USB chip (FTDI D3XX) |
| XDAQ of KonteX with ports for Neuropixels | 2.0 with one or four shanks | `uv sync --extra electrodes-xdaq`, and the maker's driver |

1. Install what is in the table. Open Ephys shows whether the probe answers, and can bring its firmware up to date. Close it before pyRIS listens.
2. Put the calibration of the probe, which imec sends with it (`<serial number>_gainCalValues.csv`, for 1.0 and Opto also `_ADCCalibration.csv`, for Opto also
   `_optoCalibration.csv`), into the folder `CalibrationInfo/<serial number>` of Open Ephys, or enter its folder in *Settings*. Without these files
   pyRIS does not use the probe, unless *Use it without calibration* is ticked.
3. Choose the board when you make a [new setup](setups-and-devices.md), or in *Settings*, *Board*. A new setup gets all 384 channels; in one that is there
   already, use *Usual channels* on the page *Channels*. If only one probe is connected, nothing else has to be entered.

- **Electrodes:** the probe has more of them than channels. *Settings*, *Neuropixels probe* takes ranges, counted from 0 at the tip: `384-767`, or for four shanks
  `1:0-95, 2:0-95, 3:0-95, 4:0-95`. Two electrodes with the same channel cannot be recorded together; pyRIS then names them.
- **In the file** each channel also has its shank, electrode and place on the probe in µm (in the `.oebin`), for spike sorters.
- **LFP:** a probe 2.0 gives one signal with everything. A probe 1.0 or Opto gives two; add the LFP band as inputs like `P1-7lfp`. It has 2500 values per
  second, so each is in the file 12 times.
- **Start trigger:** into the SMA socket of the basestation or OneBox, or digital input 1 of the XDAQ. It is `TTL1`.
- **Opto:** *Site for blue light* and *Site for red light* lead the light to one of 14 sites each. The lasers are not part of the probe: pyRIS switches them like any other
  light. The page shows how much of the light the site lets through, from the calibration.

What is not possible:

- more than one probe at a time in one setup: each headstage has a clock of its own
- impedances, and current through the electrodes. An XDAQ has one mode at a time: with a Neuropixels probe it does not stimulate and reads no other headstage
- probes 1.0 at an XDAQ: the maker's package for Python has no function that loads the calibration of their converters
- to look back 57 s in the live view: with 384 channels it keeps the last 8 s. The file has everything
- the analog inputs of the OneBox: they run on another clock
- other probes (NHP, Ultra, 2.0 quad base, 3.0): pyRIS names the probe that it found and does not use it

## SpikeGadgets

The Main Control Unit (MCU) with a headstage at its cable, for example for tetrodes, up to 1024 electrodes. pyRIS reads it directly; Trodes, the maker's program, does not run beside it.

> **Not tried with a real unit yet.** The driver was written from the published source of Trodes 2.8.5 and tried with an imitation of the unit. What to check with a real one is
> at the top of `src/pyris/drivers/electrodes/spikegadgets.py`; first of all, record the same signal with Trodes and with pyRIS.

1. Connect the unit to a network card of its own, not through the building's network. Give the card the address `192.168.0.2` with the subnet mask `255.255.255.0`, and set jumbo
   packets and its buffers as the [maker describes](https://docs.spikegadgets.com/en/latest/basic/Install.html). The firewall has to let pyRIS receive at UDP port 8200, the port to which
   the unit always sends. pyRIS opens it only at the network card of the unit. If another program has it, for example Trodes, a message names that program.
2. Set the headstage in Trodes: 30 or 20 kHz, and automatic settling off if you want the signal as it is. pyRIS changes nothing on it. Close Trodes.
3. Choose *SpikeGadgets Main Control Unit* when you make a [new setup](setups-and-devices.md), or in *Settings*, *Board*, and enter the same sampling rate. It begins with 32 electrodes.
   Once the unit is connected, *Usual channels* on the page *Channels* enters all that the headstage has.

| Input | What |
|---|---|
| `H1-1` to `H1-1024` | the electrodes. `H1-1` is hardware channel 0 of Trodes, so each number is one higher than there |
| `TTL1` to `TTL6` | digital inputs 1 to 6 of the MCU. The usual place for the start trigger is `TTL1` |
| `TTL7`, `TTL8` | its sockets Aux 1 and Aux 2 |
| `TTL9` to `TTL16` | digital inputs 1 to 8 of the Environmental Control Unit (ECU), if one is connected |
| `ADC1` to `ADC8` | analog inputs of the ECU, -10 to 10 V |
| `DIN9` to `DIN32` | digital inputs 9 to 32 of the ECU, each a channel of its own with 0 and 1 |
| `ACCX`, `ACCY`, `ACCZ` | acceleration of the headstage in g, if this sensor is switched on in Trodes |
| `GYROX`, `GYROY`, `GYROZ` | how fast it turns, in degrees per second |
| `MAGX`, `MAGY`, `MAGZ` | magnetometer, in steps: the maker does not say what one step is |
| `P1-1` to `P3-384` | channels of up to three [Neuropixels probes](#neuropixels-probes-at-a-spikegadgets-headstage) instead of `H1` |
| `P1-1lfp` | the LFP band of the same channel, of a probe 1.0 |

- **Analog inputs:** the maker does not publish how many volts one step is. Until it is entered in *Settings*, *SpikeGadgets*, pyRIS does not record them.
- **The headstage does not answer**, for example because its plug is loose: a message says so, and it is written into the details of the recording, which goes on. If no
  data come at all for 3 s, listening ends with a message.
- **Band and offset filter** are not told by the headstage, so the page shows a dash, and those in *Settings* have no effect.

- **Motion sensors** give about 500 values per second. Each one stays in the file until the next one comes.
- **Impedances:** the tab *Impedances* measures them at 1,000 Hz (*Settings*, *Impedances are measured at*), at most 150 electrodes at once. The phase and shunts between
  electrodes are not told by this unit. The headstage needs a firmware that can do it.

### At the USB socket

Choose *SpikeGadgets Main Control Unit at USB* as the board. It needs the [D2XX driver of FTDI](https://ftdichip.com/drivers/d2xx-drivers/), which Trodes needs, too. The unit cannot
stimulate this way. Take Ethernet for many electrodes.

### Neuropixels probes at a SpikeGadgets headstage

Probes 1.0 and 2.0. Set the electrodes, reference and gains in Trodes and look at the signals there, then close it: pyRIS reads these settings and changes none. The gains are counted in.
imec's calibration of each probe is not, so the size of the signals can be off by some percent. For a probe 1.0 the description of the raw data names the electrode of each channel; for a 2.0
note it in Trodes.

**Pixie384 and Kodama** have the chip of a probe 1.0, with tetrodes or other electrodes at it. `P1-1` to `P1-384` are the channels of the chip, `P1-1lfp` their LFP band. Which electrode
is at which channel depends on your board: take it from the maker's map. If the map has Trodes's hardware channels, note that Trodes counts in the order in which the chip sends: its channels
0, 1, 2, 3 are `P1-1`, `P1-2`, `P1-25`, `P1-26`. The description of the raw data names this number for each channel as `trodes_channel`. Channels without an electrode carry only noise, leave them out.
Trodes uses these:

| Headstage | Channels of the chip with electrodes |
|---|---|
| Kodama128 | 1–104, 121–128, 145–152, 169–176 |
| Kodama256 | 15–24, 39–48, 63–72, 87–96, 103–120, 127–144, 151–168, 175–192, 195–210, 219–234, 243–258, 267–282, 289–296, 301–320, 325–344, 349–368, 373–384 |
| Pixie384 | depends on the board at it; all 384 with the largest |

### Current through electrodes at a SpikeGadgets headstage

> **Nobody has tried this with pyRIS.** It is off until somebody switches on *The headstage may give current* in *Settings*, *SpikeGadgets*. Before an animal, look at the current with a resistor on
> an oscilloscope: its size, which phase comes first, and that Stop ends it. The list is at the top of the driver.

Only the maker's *Stimulation Headstage Combiner Unit* with its stimulation headstages can give current. Sites are entered as [below](#stimulation-through-electrodes), with the same upper limits for
current and charge. What is different from the XDAQ:

- The unit plays trains of equal pulses. Bursts are possible only if there is at least 0.1 s between them, because pyRIS then starts each one. Quicker ones are refused.
- All electrodes have the same step of the current, from 10 nA to 10 µA. Currents that do not fit one step together are refused.
- One electrode against the ground always begins with the negative phase.
- The unit plays each train to its end by itself. Stop ends it at once, but if the network cable comes off or the computer fails in the middle of a train, the unit goes on until the train is over.
  So keep trains short, and switch the unit off if in doubt.
- While an electrode gives current, the unit puts the steps of the current into its samples instead of the voltage.

What is not possible: a signal from loggers without a cable while they record.

## Intan through RHX

The recording controllers (RHD) and stimulation/recording controllers (RHS) of Intan. Intan's program RHX runs on the same computer and hands the signals to pyRIS.

> **Not tried with a real controller yet.** The driver was written from the published source of RHX 3.5.2 and tried with an imitation. RHX can make signals itself (its
> demonstration mode), so the connection can be tried without a controller. What to check is at the top of `src/pyris/drivers/electrodes/intan_rhx.py`.

1. Start RHX and choose the sampling rate. Open *Network*, *Remote TCP Control*, and press *Connect* under *Commands*. RHX must not run or record.
2. Choose *Intan recording or stimulation/recording controller, through RHX* as the board, and enter the same sampling rate.
3. *Listen* in pyRIS starts RHX, *Stop* stops it. Do not press Run or Stop in RHX meanwhile.

| Input | What |
|---|---|
| `A1-1` to `H1-128` | the electrodes at the ports A to H. `A1-1` is `A-000` in RHX, so each number is one higher than there |
| `A1-1dc` | the same, unfiltered, only from a controller for stimulation |
| `ADC1` to `ADC8` | `ANALOG-IN-1` to `8`, -10.24 to 10.24 V |
| `TTL1` to `TTL16` | `DIGITAL-IN-01` to `16` |

- pyRIS sets the band and the offset filter in RHX, and switches its notch filter off. A reference that is chosen in RHX is refused, because the file has to have what the headstage gives.
- Current and impedances stay with RHX: pyRIS does neither through it.
- The signals take a way more than from a board that pyRIS reads itself. For a closed loop of 1 ms, take one of those.

## Blackrock

Cerebus and NeuroPort (NSP), Gemini NSP and Gemini Hubs, over the network. Central, the maker's program, may run beside pyRIS or not.

> **Not tried with a real instrument yet.** The driver uses [CereLink](https://github.com/CerebusOSS/CereLink) and was tried with an imitation of it. What to check is at the top of
> `src/pyris/drivers/electrodes/blackrock.py`; a file played by nPlay goes the same way.

1. Give the network card the address that Blackrock names for the computer that records.
2. Choose *Blackrock Cerebus, NeuroPort or Gemini* as the board, and in *Settings*, *Blackrock*, which instrument it is.

| Input | What |
|---|---|
| `H1-1` to `H1-256` | its electrodes |
| `ADC1` to `ADC16` | its analog inputs. A Gemini Hub has none |
| `TTL1` to `TTL16` | the digital input port. All are taken as low until the first of them changes |

- **Sampling rate:** 30 kHz raw, or filtered by the instrument if you choose it; 500, 1,000, 2,000 and 10,000 Hz are always filtered. The band is that of the instrument, so those in *Settings* have
  no effect.
- **What pyRIS changes:** channels that the instrument does not send at this rate yet, and the digital port if it is off. Both are put back when pyRIS closes. An electrode is sent raw or
  filtered at 30 kHz, not both, so look at what Central records if both run.
- One instrument in a setup. No current and no impedances through pyRIS.

## ONIX

The ONIX system of Open Ephys (PCI Express card and breakout board) with one headstage-64.

> **Not tried with a real one yet.** The driver follows the published source of Open Ephys's package for Bonsai, and was tried with an imitation. What to check is at the top of
> `src/pyris/drivers/electrodes/onix.py`. **First measure the voltage at the port with no headstage connected.**

> **The wrong voltage breaks a headstage.** pyRIS gives a port no voltage until you have entered in *Settings*, *ONIX*, which headstage is there. It then looks for the voltage that your cable
> needs, as the maker's software does, asks the headstage who it is, and switches the port off if it is another one, after an error and when it closes. Never enter headstage-64 for another headstage:
> the voltage is on before pyRIS can ask.

1. Install the driver of the card, and Bonsai with *OpenEphys.Onix1*. Enter the folder with `liboni` in *Settings*, *Folder with the maker's libraries*. Close Bonsai.
2. Choose *Open Ephys ONIX with a headstage-64* as the board, and enter the port and the headstage.

| Input | What |
|---|---|
| `A1-1` to `A1-64` | the electrodes of the headstage at port A; `B1-1` to `B1-64` at port B |
| `ADC1` to `ADC12` | analog inputs of the breakout board. All are set as inputs, with the range from *Settings* |
| `TTL1` to `TTL8` | its digital inputs 0 to 7 |

- It always takes 30,000 samples per second.
- The stimulators for current and light on the headstage are switched off and not used.
- If pyRIS is ended by force, the port keeps its voltage until pyRIS or Bonsai is started again.

## Stimulation through electrodes

With an XDAQ and a headstage for stimulation, any electrode can give current while the others go on recording. It is on the page
[Stimulation](stimulation.md), as the modules *DBS* and *Transcranial*. They work in the same way; the name goes into the files.

> **Not tried on hardware yet.** The driver was run with the maker's package against an imitated device. Before an animal is connected, measure the current
> into a resistor: [list](../keller-lab-setups/rigs/xdaq-lfp/TODO.md).

1. Press the module, then *Add electrode*. Up to 8 electrodes or pairs can be used at the same time.
2. For each one, choose:
   - **Back through:** *Ground* is unipolar. A second electrode is bipolar: it gets the same current the other way round.
   - **Current:** a pulse has two phases of the same length and opposite current, with a gap between them if needed. Either one can be first.
   - **Times:** its own frequency, bursts (pulses in a burst, frequency within the burst, bursts per second), trains (on, off, how many) and
     the first pulse after the start of the recording.
   - **Starts:** with the recording, or at events. Then a rule of the [closed loop](#current-at-events) starts the pulses that are set here, again and again.
3. Press *Arm*. Listening stops for a moment. The next recordings give the pulses, until *Disarm*, *Stop* or a new setting.

- **Limits:** the highest current and the highest charge of a phase are entered in Settings, *Stimulator*. Without them a real headstage gives
  nothing. More is refused, and so is a time that is not possible: at 30 kHz a phase is a multiple of 33.3 µs. Currents go in steps that all
  electrodes of a headstage chip share, and are rounded down by at most 1 %; the page shows what is really given.
- **Impedances first:** a real headstage gives nothing before *Measure* (tab *Impedances*) was pressed. A current is refused if the electrode would need
  more than the 7 V of the headstage, as far as its impedance at one frequency can tell.
- **Times:** within a burst, and in a train of single pulses, every pulse is exact to one sample of the recording, 33.3 µs at 30 kHz. This is the shortest step that the
  headstage has. The start of a train, and of each burst if there is at least 0.1 s between them, is given by the program: with a simulated board it came 0.4 ms after the start trigger (slowest 0.5 ms), and within 0.1 ms of its time if it begins later. For this
  the start trigger has to be at an input of the XDAQ, not at an NI board beside it. The bar *Timing* of the page shows what your computer reaches.
- **Late starts are told:** if something else keeps the computer busy just when a train or a burst is due, it begins later, and the next ones are put off too, so that the pauses
  between them do not get shorter than planned by more than 5 ms. More than 10 ms (`late_ms` under `recorder` in the
  settings) are told at the end of the recording and in its details, with the longest delay; `_estim.csv` has the true times in any case.
- **What was given** is read back from the stimulator, not taken from the plan: *Given* counts the pulses, and `S1-T350012_LFP_estim.csv` lists them.
- **It is watched:** a pulse that is missing, too many or at another time ends all current. What the headstage plays in one go (a burst, or a train of up to 256
  single pulses) begins with the edge of its trigger, so that no second one follows, even if the computer stands still. **Two cases remain:** single pulses in trains of more
  than 256, and bursts with less than 0.1 s between them. There the headstage goes on until pyRIS switches it off, so if the computer stands still at the end of the train, it gives
  too many pulses until the computer goes on, and pyRIS can only end them then. If the electrode needs more voltage than the headstage has,
  the current is lower than set, and the recording says in how many pulses.
- **It ends** with the recording, and with *Stop stimulation*, which leaves the recording running. If the part of the program that reads the board
  dies while something is armed, the board is opened again at once, which ends any current. **If the whole computer hangs or the cable is
  pulled out, switch the XDAQ off:** it may go on alone.
- **The electrode that gives current** does not record well meanwhile, and electrodes near it see the pulses, too.

## Micromanipulator

It holds the pipette or the electrodes. Known so far: the Mini 25 of Luigs & Neumann with the control box SM-5, as in the lab's
[protocol for whole-cell recordings](https://doi.org/10.1016/j.xpro.2021.100347), their manipulators with the present control box SM-10, the [Sensapex uMp-3 and uMp-4](#sensapex-ump), and
[Scientifica](#scientifica) PatchStar, MicroStar and IVM. They have only been tried with imitated ones. The panel is on the page *Stimulation*, beside the patch clamp or the stimulation through electrodes.

- **The hand control has it** until *Take control* is pressed, and again after *Leave to the hand*. Before that pyRIS moves nothing.
- **Surface is here:** press it when the tip touches the brain. From then on the panel shows the depth, *Go to depth* counts from there, and nothing
  moves sideways while the tip is inside. If the tip then moves without an order, also by the wheel, a [critical warning](moving-parts.md) comes and it is left to the hand control. The surface is forgotten when the tip is out, because the next pipette has another length.
- **One step:** each press of an arrow is one step; further presses are added. Steps, *Go* and *Take out* use the slow speed of the control box, at most the
  speed that is entered.
- **Stop** comes before everything else, and what was still waiting is not done any more. A way also ends when the hand control is used meanwhile, when an
  axis does not arrive, and when the cable or the program fails: it is gone in small steps, each at most a tenth of a second long.
- **The control box does not answer:** the rest of the window goes on, and an order that it answers too late is not done. If it says that a stop was not confirmed, look at
  the tip and stop it at the control box; *Stop* can be pressed again. After the cable was out: *Take control*, or *Connect* first.
- **During a recording** the control box is asked for the positions only every 2 s while nothing moves, because its messages might be heard in the signals. *Leave to the
  hand* ends them altogether.
- **Limits** (Settings, *Micromanipulator*): how fast, how deep, how far. More is refused.
- **In the files:** `S1-T350012_patch_ephys.json` has the position and the depth at the start and at the end of the recording.

To enter in the settings: the COM port, the number of each axis in the control box, and in which direction its count goes on the way into the
brain. Try the directions without a pipette.

### Luigs & Neumann SM-10

The box is at a COM port through its USB socket. It counts the axes of all that is connected to it: a stage can have 1 to 3 and the manipulator 7 to 9, for example. Close the
maker's program LNconfig first. The speed is the slow positioning speed that is set at the box.

### Sensapex uMp

The uMp-3 and the uMp-4 are in a network with their control unit; the computer is connected to the control unit or to the same switch. Install pyRIS with
`uv sync --extra manipulator-sensapex`, which brings the maker's library, and allow pyRIS in the firewall. One manipulator can be used at a time.

- **To enter** (Settings, *Micromanipulator*): the number that the manipulator has at its control unit, and which of its axes X, Y, Z and D is which. *Approach* is D in a
  uMp-4. In a uMp-3 it is X, tilted by hand; leave *x* at *Not used* then.
- **Speed:** a uMp keeps to the speed that is entered in the panel. A way is gone in pieces of 0.25 s. Longer ones, up to 5 s, move more smoothly, for example for a silicon
  probe, but if the computer or the cable fails, the tip goes on to the end of the piece. *Stop* works at any time. Below 1 µm/s there are pauses, because
  a lower speed can crash the manipulator.
- **How near it comes:** it can miss a place by about half a micrometre. Its order is then sent again, up to five times, before the way ends with an error. Another distance
  can be entered.
- **Also in the settings:** group and address of the network, highest acceleration, soft start, the maker's custom slow speed. What is left empty stays as it is at the control unit.
- **Only at the control unit:** the calibrations of zero and load, because they drive every axis to its end. Take pipettes and probes off first.
- **Light:** the position sensors in the axes shine red (manual, 5.5), and the lamp at the back is green while it moves. The brightness that is set at the control unit does not dim the sensors.

### Scientifica

The PatchStar, the MicroStar and the IVM are at a COM port with their Motion Card, version 2 or 3. Close LinLab first: only one program can have the port.

- **To enter** (Settings, *Micromanipulator*): the COM port, and which of its axes X, Y and Z is which.
- **Along a tilted pipette:** choose *X and Z together* for *Approach*, leave *z* at *Not used*, and enter the angle of the pipette above the horizontal and whether the
  counts of X and Z go the same way along it. pyRIS then moves both motors in pieces of a few µm. *x* in the panel is where the line of the pipette meets the zero of Z, so
  it stays the same on the way in.
- **Speed:** within a piece it is the one set in LinLab or at the hand control; pyRIS never changes it.
- **Try it without a pipette:** the direction of each axis, and that the way along the pipette follows it over some millimetres.

## Recording

### Main and listener

- **Main** starts every recording: it takes the stack ID and gives the start trigger.
- A **listener** waits for it and records along, with the same stack ID. There can be several. The auxiliary recorder is always one.

The choice is beside *Record* in the imaging programs and at the left of the ephys page, below the tabs. It is kept in the profile.

| Choice, with the board on | What *Record* does |
|---|---|
| **Main: Imaging, listener: EEG** | The board records while "pyRIS start trigger in" is high, with some time before and after, and uses the stack ID of the imaging, as the [auxiliary recorder](auxiliary-and-vr.md#auxiliary-recorder) does |
| **Main: EEG, listener: Imaging**, on the imaging computer | One press starts both: first the board, some tenths of a second later the images. Both have the same stack ID. The start trigger of the imaging still marks the first image in the ephys file, and stimulation and times count from it, as above |
| the same, and no channel is ticked | The button says *Record EEG only*. Only the board records, with a stack ID of its own, until you press *End EEG recording*. *Live* can go on, for example while you patch |
| **Main: EEG, listener: Imaging**, on the auxiliary computer | Set it on both computers. *Record* is then pressed on the auxiliary computer. The button of the imaging says *Listen*: it waits, also with *Live* on, and records with the same stack ID as soon as a new one is written. *Stop* ends the waiting |

- **Record alone**, on the ephys page: only this board, at any time and whichever is main, for example to try something on the auxiliary computer.
  If a recording of the imaging starts meanwhile, that one gets files of its own, and no sample between the two is lost.
- *Record* of an imaging program waits while a board on the same computer is still connecting, so that no recording begins without it, but not longer than 20 s.
  The programs on the auxiliary computer have to listen before *Record* is pressed: they save a recording that runs already from then on, without its stack ID, and
  say so.
- If the two computers do not say the same, the page of the auxiliary computer tells within 2 s that the images record without the board.
- If the imaging is still busy when the next recording is started at the other computer, it says so: there are no images of that one.
- For the start from the auxiliary computer, both use the [shared folder of the Main](setups-and-devices.md#main-and-aux-on-several-computers), and the ephys setup the `stack_id_folder`. The imaging begins some
  tenths of a second after the board, more if *Live* has to stop first. **Keep "pyRIS start trigger in" connected in this case, too:** the ephys files then say
  at which samples the images begin and end. Without it, images and signals can be lined up only roughly, and the *Data viewer* says so.
- A program of an ephys setup of its own has the same choice. When it is main, it also gives "pyRIS start trigger out" on `patch.start_line` or `lines.start_line`.

With electrodes, "pyRIS start trigger in" can come to a digital input of the board (`TTL1`), to a channel, or to a line of an NI board
(`lines.start_in`). The first two are exact to one sample, the last one to about 5 ms, which the sync pulse makes good.

### Long recordings

A recording that lasts longer than 5 min goes on in another file with the next stack ID, like that of the images. **No sample is missing between two files**, and
all that runs goes on: stimulation, protocols and the closed loop. Each pulse is listed in the file in which it began, and *At most in a recording* counts over
all files.

| Main | When the next file begins |
|---|---|
| **Imaging**, or both with one press | with each file of the imaging |
| **Ephys, without images** | after the *Longest file* in Settings, *Storage*. An imaging program has one limit for all that it records |
| **Ephys on the auxiliary computer**, the imaging is a listener | after the *Longest file* that is set there. The images get files of the same length with the same stack IDs. Only a stack of depths stays in one file. With "pyRIS start trigger in" connected, each next file begins with that of the images, however long the recording is |

- *Limit the length of a file* can be switched off. Then a recording is one file, however long it is.
- The next stack ID is taken a minute before it is needed. If there is none, because the file server is away, the recording goes on in the file that it has
  until there is one.
- `recording` in the `_ephys.json` says which file of a long recording it is, and the stack ID of the first one.
- A protocol is in the `_ephys.json` of each file in which it ran. `at_sample` is negative if it began before that file.
- If a program was opened while a recording was running already, the file of that moment has no stack ID, but one of the next files gets one again.

## Events

A detector looks at one channel while the samples come in. There can be any number of them.

| Looks for | Finds |
|---|---|
| Threshold | a crossing upwards, downwards or both, of a fixed value or of a multiple of the noise: action potentials, the start of a perturbation |
| Strength of a frequency band | a band stronger than its mean by some standard deviations, for some time: ripples |
| Phase of an oscillation | any phase, for example the trough of theta, only while the oscillation is strong enough |
| Spikes | of extracellular electrodes, sorted into units |

Detectors that need to know what is usual learn it during the first seconds of listening, anew with each *Listen*. The units of the spikes stay.

**Downsample to**, above the signals here and in the *Data viewer*, says how many of the samples are drawn; 1 % at first, which is the least work for the
computer. The lowest and the highest value of each stretch are kept, so no spike is left out. Files, events and the closed loop have every sample.

## Spike sorting

The units are found by the program from the first spikes (500, *Learns from*); the user only says how many there may be at most. Each spike after
that gets the unit that it fits, or none. *Learn units again* starts anew, for example after the electrode was [moved](#movable-tetrodes). The raw data are always
saved whole, so any other sorting is possible later.

**Tetrodes:** the spikes of four electrodes that see the same cells are sorted together. *Add one for each tetrode* (tab *Events*, if tetrodes are recorded) makes a detector
for electrodes 1 to 4, one for 5 to 8, and so on. If yours are wired in another order, choose *Others…* under *Electrodes* and type them, for example `CH1, CH3, CH5, CH7`; so you can
take two electrodes together, or more than four, too. *Spikes*, below the signals, shows the mean of each unit on its electrodes side by side. To see the spikes in the live view, set
*Drawn from* to 300 Hz and *to* to 6000 Hz.

**One spike, one unit:** *Spikes* has a dot for every spike, and spikes that look alike lie together. Click on a dot: you see the waveform of that spike over the mean of its
unit, with a band of one standard deviation (of about the last 200 spikes of the unit) around the mean, the signal half a second before and after it on the electrode where the unit is largest, with all spikes of the unit in its colour, and the intervals between its spikes. The
mouse wheel zooms into the signal. A click on a line of the table does the same for the newest spike of that unit, and a click beside the dots ends it. The signal is kept
for about a minute, the waveforms of the last 2000 spikes. For an older spike you see the signal around the newest one of its unit, and the plot says so.

**Numbers of each unit**, in the table and, for each recording, in `_units.csv`:

| Number | What it is |
|---|---|
| Spikes, Rate | since the units are known, or since the last *Listen*. In the file: of the recording, from the moment on at which the units were known, or were learned again |
| Last 10 s | the rate of the last 10 s, only in the window |
| Peak | how low the unit goes on the electrode where it is largest. In the window that of the mean waveform, in the file the mean of all its spikes. Of the filtered signal |
| Width | from the lowest value of the mean waveform to the highest one after it. Empty if that comes later than the waveform ends (1 ms, *after_ms*). The filter changes it a little |
| < 2 ms | how many of the intervals between its spikes are shorter than 2 ms. Many mean that the unit has the spikes of several cells. The detector finds no second spike within 1.5 ms (*timeout_ms*), so this number is low also for a bad unit: look at the shortest intervals of the plot, too |

## Movable tetrodes

For a drive on the head whose tetrodes are moved by turning screws. You turn them by hand and enter it; pyRIS keeps how far each one was turned and how deep it is by that, for
each mouse over all days. **It moves nothing.** It is off at first: tick *Log how far each tetrode is turned* in *Settings*, *Movable tetrodes*. The page then has the tab
*Depth*.

1. Enter the *Mouse ID* and press *Open log*. In an imaging program the ID is taken over from the page Imaging.
2. For a new mouse, enter how many tetrodes there are, how far one turn moves them (the pitch of the screws, from the maker of the drive) and the depth at which they are now. Press *Begin the log*.
3. After you have turned a screw, click on its tetrode, choose the *Turns* or type them (`1/8`, `1 1/4`, `0.25`), and press *Turned deeper* or *Turned back up*. With Ctrl or Shift you choose
   several tetrodes that were turned by the same amount.

- **The table** has for each tetrode its electrodes, the turns of today and since the log began, its depth, and when it was turned last.
- **A wrong entry:** choose it in *Log* and press *Take back*. It stays in the log, marked, but does not count.
- **Set depth…** if you know where a tetrode really is, for example from what it records. Later turns count from there.
- **The depth is computed from the turns.** The brain can be pushed along for a while and come back later, and a screw can have play, so the true depth may be another one.
- **The electrodes** of *Tetrode 3* are those of the detector with this name (tab *Events*), or else the third four in the order of the page Channels.
- **After a tetrode was moved**, press [*Learn units again*](#spike-sorting) for it: its units have other shapes now.
- **With each recording:** `tetrodes` in `S1-T350012_tetrode_ephys.json` has the mouse, and turns and depth of each tetrode at the start and at the end. If no log is open, or that of another mouse
  than the one entered on the page Imaging, the recording is made without them, and a message says so.
- **Where the log is:** in the folder of the mouse, `<user>/<mouse>/pyRIS/<date>_<setup>_tetrodes.json`, one file for each day and setup. It is written on this computer first and then copied to
  the server (*Settings*, *Mouse folder*). A file of an earlier day is never changed.

## Closed loop

A rule says: when this detector finds something, give these pulses, on an output for light, as a command to the cell, or as current through an electrode.

- **Only while:** a rule can wait for another channel to be above a value, and for a recording.
- **Control trials:** with a probability below 1, some events are left out by chance. They are written down as `sham`.
- **Virtual reality:** with the signals of the [VR controller](auxiliary-and-vr.md#vr-controller) on inputs of the board, a perturbation can
  start the light or a current.
- It is off whenever the program starts.

### Current at events

An event can start [stimulation through electrodes](#stimulation-through-electrodes), for example DBS at a phase of theta.

1. On the page *Stimulation*, set *Starts* of the electrode to *At events*, and its current and times. Press *Arm*.
2. In *Closed loop*, add a rule and choose the electrode under *Give pulses at*. The delay from the event is set here. Within the train every pulse is exact to
   one sample.

- **Only in a recording,** from its start trigger to its end, and only while it is armed. An event at another time gives nothing.
- **At least between two:** make it longer than the pulses last. An event that comes before they have ended is not answered, and the file says so.
- **The detector sees the stimulation, too.** Use an electrode away from it, or keep *At least between two* long enough that the pulses do not start the next ones.
- **Closed loop off:** nothing more begins, also no pulses that wait for their delay. A train that runs goes on to its end; *Stop stimulation* ends it at once.
- **Limits** are those of the electrode. The rule has *At most in a recording*.

### How quickly it answers

The pulses run on the clock of the board, but their start waits for the program, which has to read the samples and look at them first.

- **Acceptable delay** (*Closed loop*, also in the *Settings* of the page) is the longest delay that your experiment accepts, 1 ms at first. The shorter it
  is, the fewer samples are read at once. **The shortest possible is 0.5 ms:** less is refused, because every sample goes through the computer.
- **The live view gives way.** From 1 ms on a recording has the full live view, below it is drawn twice per second. If the computer does not reach the
  delay, pyRIS draws less and less, for the images as well: twice per second, then only a progress bar. A line below the field tells it. If that is not
  enough either, it says what is reached. All raw data are saved in any case. Switch the closed loop off and on to begin with the full view again.
- **Detectors without a rule** get the samples after the answers, one after the other, within 5 ms. So you can sort the spikes of eight tetrodes beside a
  quick answer to something else.
- **The values below the field:** *Delay* and *Longest delay* of the answers that were given, *Too late* counts those beyond the acceptable delay, *Reached* is
  measured all the time, also without events, and *Start of the output* is the part that the board of the output needs.
- **Measured** on a cloud computer with 4 processors, simulated boards, two cameras (170 MB/s) and 40 channels of EEG at 30 kHz, all recorded: half of the
  answers within 0.4 ms, all of them within 0.7 ms, *Reached* 0.85 ms. Asked for 0.5 ms, that computer reaches 0.6 ms and says so. **No real board has been measured.**
  Large images need more: with two cameras at their full size (419 MB/s) *Reached* is 1.45 ms with the full live view, 1.1 ms with two images per second, 0.8 ms
  with the progress bar and 0.7 ms without cameras. There the live view goes down to the progress bar by itself. No image and no sample was lost in any of these cases.
  Current through an electrode, 76 events, simulated headstage: half of the first pulses within 0.47 ms of the event, the slowest 1.07 ms. With a delay of 3 ms
  at the rule they came within 0.2 ms of their time, because the program is then ready before.
  The time that the samples need to come from the board is not in these values. To know it, connect the output to an input of the same board: the recorded
  pulses tell the true delay.

What a short delay needs. *Requirements…* beside the field shows this list for your setup, with what pyRIS can check itself; it also opens before a delay of 1 ms or less is
used:

- **The NI board** of the output in a slot of the computer. At a USB cable each start takes longer.
- **The board of the electrodes** at the computer itself, not at a hub: an XDAQ at a Thunderbolt port, the EEG board of Open Ephys at a USB 3 port. For the EEG board
  Open Ephys [measured](https://open-ephys.github.io/acq-board-docs/Tutorials/Measuring-latency.html) 10 to 20 ms from an input back to an output, with their own program:
  1 ms is hardly possible with it.
- **A rule in the list before you press *Listen*:** boards for electrodes get told then to send few samples at once. If one was added later, the log says so.
- **A detector that does not wait itself.** The panel says how long the chosen one waits: *Has to stay so for* comes before the delay, and the unit of a spike is
  known only 1.5 ms after it. A rule for unit 0, every spike, answers as soon as a spike begins.
- **The computer:** at least 4 processors, in Windows the power plan High performance, and no other program that keeps it busy.

## Around an event

The view *Around an event*, below the signals, shows while you record whether something answers to an event: the mean of one signal, with its standard
error as a band, and how often a detector finds something, for example action potentials or spikes, for each unit.

- **The event** is what any detector finds, such as the start of a perturbation, or the pulses of a stimulation. Of a train of pulses only the first one
  counts: a pulse that comes after a pause longer than the time shown after it.
- **It begins with what is in the memory,** up to the last minute, so you can also choose afterwards. The arrow begins anew, and so does another choice, another
  setting of these detectors, another reference or another mode of the amplifier.
- **Electrodes** are shown less the reference, as in the signals above. Nothing of this is saved: the events and the raw data are, so any mean can be made later.

## In line with the images

**In the ephys window**, while it listens:

- **Lightning:** the pulses that this program gives are drawn below the signals: protocols of the patch clamp, closed loop, current through electrodes.
- **Two circles** (patch clamp): another signal over the potential of the cell, for example the injected current. In voltage clamp it is drawn over
  the current of the cell.

**On the page Data viewer** of the imaging program, once a recording has ended. What was recorded on this computer and on the
[linked computers](files.md#recordings-on-the-linked-computers), Main and Aux computers, is found by itself. For any other folder with ephys, auxiliary
recordings, photometry or images of the behaviour camera enter *Folders with ephys and auxiliary recordings* in Settings, *General*, with `;` between them.

| Signals | From |
|---|---|
| EEG, LFP, patch clamp | the ephys program, or Open Ephys. The injected current is the channel `Im` |
| Fibers | the traces that were saved with a fiber recording |
| Auxiliary recorder | the `.lvd` file, with the names in the `.ach` file. Also of the LabVIEW program AuxRec |
| Fibre photometry with a detector | `_photometry.csv`: the ΔF/F of each light, corrected with the control light over the whole recording, and each light in volts |
| Behaviour camera | `_points.csv`: the pupil, x and y of each body part, and its likelihood. Its [images](behaviour-camera.md#in-the-data-viewer) are beside those of the microscope |

| Button | Shows |
|---|---|
| Lightning | all pulses below the image traces, whichever program gave them |
| Wave | digital inputs, events and spikes below the image traces, and the pulses at the inputs of the behaviour camera |
| Spike | the chosen signals below the image traces |
| Two circles, beside *Traces* | the first chosen signal over the image traces |
| Two circles, beside *Over it* | the image traces of the ROIs, or another signal, over the chosen one, if that is one alone |

*Signals* opens the list of all of them. A tick at a device chooses all of its signals. One alone has its axis; several stand under each other: electrodes on one
scale, which the line beside them says, all others each on a scale of its own. **A recording without images of a microscope** begins with all signals; of the
behaviour camera with the diameter of the pupil and the places of the body parts.

*Reference and filter* draws the electrodes less another reference, and the signals of electrodes and of a cell filtered. Only the view changes, never a file:

- **Reference** of the electrodes, as on the page *Electrophysiology*: as recorded, less the mean of all electrodes of the board, or less the mean of those
  that you enter, for example `CH3, CH4`. One alone is the reference itself, and flat then. Leave out electrodes with a bad contact: what they pick up would
  be in all others. The reference is taken off before the filter.
- **Low-pass, high-pass or band-pass,** with the frequencies that you enter, or ready-made for *LFP* (1 to 300 Hz) and *Spikes* (300 to 6000 Hz).
  *50 Hz notch* takes out the hum of the mains, 49 to 51 Hz; its overtones (100, 150 Hz and so on) stay.
- **Each kind of signal has its own:** all electrodes of a board together, the potential of a cell, and its current. The choice is kept for the next recordings.
  Other inputs in volts, fibers, photometry, the auxiliary recorder and the behaviour camera are drawn as they were recorded.
- **It is the filter `filtfilt(butter(2, ...))` of MATLAB.** Half of the amplitude is left at the limits, and nothing is shifted in time, so the signals stay
  in line with the images. For that it looks backwards from later samples too: a sharp event can begin to show a little before it happened. Measure delays
  without a filter.
- The part of a long recording that is on the screen is computed first. 32 signals of five minutes need some seconds, one alone less than one.

What lies over a plot has its axis at the right. Drag and turn the wheel to zoom: from the whole recording down to single samples.

**How the times are lined up:** 0 s is the start trigger of the images, which the ephys board records, also if the ephys has started the recording and the
images came later. The clocks of two boards differ a little, by about 0.1 s after an hour, so the end of the trigger is used too: the signals are stretched
until both ends fit. Without images the first board is the clock for the others. Photometry has the clock of the `.lvd` file with the same name, from which it was
made. The behaviour camera has that of its computer. The line beside the signals says so. If the trigger was high for another time
than the images last, only its start is used, and the line says that. There is a red note if the ephys has started a recording and the trigger of the images did
not come to its board: they then began some tenths of a second after 0 s. Files that Open Ephys wrote do not say when the start trigger came: they are shown from
their first sample on, with a red note, too. In a file of AuxRec the trigger is the channel `shutter`.

**While anything is recorded** on this computer or on a linked one, the data viewer reads no signals: the raw data need the disk.

> On the two-photon setups the shutter line is the start signal. It goes high up to 0.1 s before the first image that is saved. This is not
> corrected yet.

**During the recording** images and ephys cannot be drawn over each other: they come from two processes, often on two computers.

## Files

For the stack ID 350012, the raw data in the save folder, the rest in the folder for the details of recordings. `patch` is `EEG`, `LFP` or `tetrode` if
electrodes are recorded:

| File | Content |
|---|---|
| `S1-T350012_patch.dat` | all channels as int16, side by side, little-endian. Times `bit_volts`: the unit of the channel |
| `S1-T350012_patch.npy` | the time of each sample in s |
| `S1-T350012_patch.oebin` | sample rate, and name, `bit_volts` and unit of each channel (JSON). Under `start_trigger` the samples at which the start trigger went high and low. If the ephys has started the recording, that is its own start, and `start_trigger_of_images` is that of the imaging: `null` if it did not come |
| `S1-T350012_DIs.npy`, `S1-T350012_DIt.npy` | only with electrodes: which digital input changed (1 on, -1 off) and when, in s. Without `EEG` in the name, as before; for others `S1-T350012_LFP_DIs.npy` |
| `S1-T350012_patch_events.csv` | every event, spike, pulse and protocol: sample in the file, time, what it was. For a `rule`, `value` is the sample of the event that it answers |
| `S1-T350012_patch_estim.csv` | every pulse that was given: by which electrode, protocol or rule, its first and last sample from the start trigger on, and its size: `current_ua` in µA, `volts` in voltage clamp, neither for light. Of an electrode it is the first phase. Without the holding value |
| `S1-T350012_LFP_units.csv` | only if spikes were sorted: a line for each unit with its [numbers](#spike-sorting). They can be computed again from `_events.csv`, which has every spike with its unit: leave out those with a negative sample, which came a moment before the file begins |
| `S1-T350012_patch_ephys.json` | all settings, the start trigger, the protocols with the sample at which each really began, `step_us` of the command and `samples_per_sweep`, which has a fraction if a sweep is no whole number of samples |

All but the last three have the format of Open Ephys and the names that the lab gives them, so `load_EEG.m` and other readers of that format can
be used. Before the stack ID is known, they are called `ephys_<date>_<time>_<number>`.

```python
from pyris.engine.ephys.oefile import read
r = read("S1-T350012_patch")  # data, times, rate, channels
vm = r["data"][:, 0] * r["channels"][0]["bit_volts"]
```

**EEG as before:** `rig2-wf-1c eeg` writes the files that Open Ephys and HACER-MAN wrote: the same names, 32 electrodes and 8 analog inputs in the same
order, the same numbers for the same voltage. The sync pulse is in channel 33 (`ADC1`).

### What cannot cost raw data

The raw data come first. Each of these was tried with simulated boards:

| What happens | What pyRIS does |
|---|---|
| The disk is full, or the server cannot be reached | The data wait in memory, up to 1 GB (7 minutes of 32 electrodes at 30 kHz), and are written as soon as it works again. Below 5 GB of free space it warns |
| The folder for the details cannot be written | The raw data are not touched. Events and pulses go beside them |
| A detector, the seal test, a protocol or the sync pulse fails | Only that part ends, with a message |
| The command to a cell cannot be given | The recording goes on, with a message. The command goes to its holding value |
| The board stops in the middle | What there is becomes a complete file, and listening begins again by itself, up to three times. A cell gets its holding value at once, and nothing else: seal test, protocol and closed loop stay off |
| The part of the program that reads ends | The files are completed and get their stack ID, and listening begins again. Until then, about 2 s, the command to a cell may keep its last value |
| The computer went off | The files of that recording are completed at the next Listen |
| The cable of a headstage is out | The recording goes on, with a message after half a second and in the details |
| A call to the board does not come back | A message says where the program stands. A command that comes too late is not done any more |
| Something else keeps the computer busy when a protocol or a train is due | It begins later. More than 10 ms are told, with a message and in the details |

## What comes from Open Ephys

How to talk to its acquisition board is taken from the plugin of that board (GPL-3.0). With both reading the same imitated board, the samples were identical
in seven settings (1 to 30 kHz, one or three headstages). Impedances are computed as the plugin does it: with 28 electrodes made up from resistors and
capacitors, its own code gave the same numbers.

The detectors, the spike sorting and the file format do the work of its plugins Crossing Detector, Ripple Detector, Phase Detector, Spike
Detector, Spike Sorter, Online PSTH, Spectrum Viewer, LFP Viewer, Common Average Reference, Bandpass Filter and Record Node. The code is new. Differences: the
phase is computed instead of guessed from peaks, all times are counted in samples, and units are found by the program instead of drawn by hand.

What HACER-MAN did is part of the program: it names the files with the stack ID, starts with the imaging, gives the sync pulse and shows the time.

Left out, because the lab's recordings do not need it:

- the editor for a chain of plugins, and other people's plugins. A new kind of analysis is written into pyRIS
- several viewers beside each other, and other colours for the signals
- the accelerometer of the headstage
- signals, sound and clock at the outputs of the board, and *TTL settle* and *DSP settle*
- notes that are typed during a recording. Open Ephys can do it, HACER-MAN did not keep them
