# Boards for electrodes

Which board for [electrodes](electrodes.md) fits, how to connect it, and what its inputs are called in pyRIS.

> **No board was tried with a real unit yet.** The drivers follow the published code of the makers and of Open Ephys, and were tried with imitations. What to check first is at the top of each driver in `src/pyris/drivers/electrodes/`.

## Which one?

| Board | Current through electrodes | Impedances | Good for a closed loop of 1 ms |
|---|---|---|---|
| [Open Ephys acquisition board](#open-ephys-and-xdaq) | no | yes | hardly |
| [XDAQ of KonteX](#open-ephys-and-xdaq), with a headstage for stimulation | yes | yes | yes, at a Thunderbolt port |
| [Neuropixels](#neuropixels-probes) at a basestation, OneBox or XDAQ | no | no | |
| [SpikeGadgets Main Control Unit](#spikegadgets) | with the maker's stimulation unit | yes | |
| [Intan controller](#intan-through-rhx), through RHX | no | in RHX | no, the signals take a longer way |
| [Blackrock Cerebus, NeuroPort, Gemini](#blackrock) | no | no | |
| [ONIX](#onix) with a headstage-64 | no | no | |

What to install is under [Installing](installing.md#electrophysiology). An NI board gives and takes the lines beside them: start signal and sync pulse.

Choose the board when you make a [new setup](new-setup.md), or in *Settings, Board*. *Usual channels* on the page *Channels* enters all inputs of a board at once.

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

Only the maker's *Stimulation Headstage Combiner Unit* with its stimulation headstages can give current. Everything is entered as [above](electrodes.md#stimulation-through-electrodes), with the same limits. What is different:

- **The unit plays each train to its end by itself.** *Stop* ends it at once, but if the network cable comes off or the computer fails in the middle, it goes on until the train is over. So keep trains short, and switch the unit off if in doubt.
- The unit plays trains of equal pulses. Bursts need at least 0.1 s between them, because pyRIS then starts each one. Quicker ones are refused.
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

## Please cite

**Open Ephys**: [Siegle et al. 2017](https://doi.org/10.1088/1741-2552/aa5eea). **ONIX**: [Newman et al. 2024](https://doi.org/10.1038/s41592-024-02521-1). **Neuropixels**: [Jun et al. 2017](https://doi.org/10.1038/nature24636) and [Steinmetz et al. 2021](https://doi.org/10.1126/science.abf4588). More: [Built on](built-on.md).
