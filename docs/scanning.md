# Scanning hardware

For those who build or change a two-photon microscope: which mirrors pyRIS can move, how a laser is switched together with them, and how a detector is protected.

> **None of this has run on real hardware.** Block the laser first, and look at all signals on an oscilloscope before any light reaches a sample.

| Section | |
|---|---|
| [Scan mirrors](#scan-mirrors) | resonant, two galvos, MEMS |
| [Two galvos](#two-galvos) | what to enter |
| [Miniscope with a MEMS mirror](#miniscope-with-a-mems-mirror) | MINI2P, UCLA 2P Miniscope |
| [Image distortion](#image-distortion) | straighten the images of a tilted mirror |
| [Imaging laser switched together with the mirrors](#imaging-laser-switched-together-with-the-mirrors) | dark while the mirrors turn, two lasers in turn |
| [PMTs with a gate](#pmts-with-a-gate) | blind while a stimulus is on |

## Scan mirrors

| Mirrors | Speed | Read by |
|---|---|---|
| **Resonant x, galvo y** | 750 x 400 pixels at 60 Hz (12 kHz mirror) | NI 5772 on a FlexRIO card, or an [AlazarTech digitizer](other-boards.md#alazartech) |
| **Two galvos** | 750 x 400 pixels at about 1.5 Hz with 2 µs for a pixel. Smaller fields are faster, in x too | an NI board |
| **MEMS mirror** | 256 lines at 15 to 43 Hz | an NI board |

A two-photon setup that somebody else has wired can forbid other mirrors (`scan.mirror_types` in its `rig.yaml`). They are then grey in *Settings, Scanner*.

## Two galvos

When you [make the setup](new-setup.md), choose *Two galvos on an NI board* as scanner and *Analog inputs of the scanner's NI board* as digitizer. One board moves both mirrors and reads the PMTs. It needs two analog outputs (a third one for a piezo), and one fast analog input for each PMT.

- **Find with an oscilloscope,** laser blocked: how long the mirrors need to turn round at the end of a line, and how late they follow their voltage. The start values are only a guess.
- **Shutter:** the beam would stand still between scans, so the shutter opens only when the mirrors move and closes before they stop. If the board fails, the beam can stand on one place for some tenths of a second.
- **Piezo:** lines are much slower here, 150 of them last 0.3 s. Lower *Piezo goes back, or to the next layer, within* in *Settings, Scanner*.
- **Monitor flicker** is not possible, because its clock is the resonant mirror. The monitor can still be dark.
- **Files** are the same. The `.ini` has in addition `pyris.scan.mirrors`, `pixel_us`, `turn_us` and `mirror_lag_us`.

## Miniscope with a MEMS mirror

Written for the MINI2P (Zong et al. 2022, [doi 10.1016/j.cell.2022.02.017](https://doi.org/10.1016/j.cell.2022.02.017)) and the UCLA 2P Miniscope (Madruga et al. 2025, [doi 10.1038/s41467-025-62534-y](https://doi.org/10.1038/s41467-025-62534-y)), and for others that are built like them. For one-photon miniscopes see [Miniscope](miniscope.md).

| Choose as | MINI2P | UCLA 2P Miniscope | Another one |
|---|---|---|---|
| Scanner | *MINI2P with the large field* or *with the fast mirror* | *Mirror of the UCLA 2P Miniscope* | *MEMS mirror on an NI board* |
| Digitizer | *Analog inputs of the scanner's NI board*, or *of an NI PXIe-6386* | *Analog inputs of the scanner's NI board* | as MINI2P |
| Stage | *Focus lens of a miniscope* | *Varioptic lens of the UCLA 2P Miniscope* | either, or none |
| Detectors | *Hamamatsu H7422 PMTs* | *Silicon detectors on Hamamatsu C11204 supplies* | either |

**Which board?** The faster its inputs, the more pixels fit into a line:

| Mirror | Images | Samples that each input needs |
|---|---|---|
| MINI2P MEMS-L, 2 kHz | 256 lines at 15 Hz | 1.9 MS/s for 256 pixels in a line; at most 142 pixels with 1 MS/s |
| MINI2P MEMS-F, 5.6 kHz | 256 lines at 43 Hz | 5 MS/s for 256 pixels; at most 174 pixels with 3.5 MS/s (NI PCIe-6374, 6376) |
| UCLA, 1.65 kHz | 512 lines at 6 Hz | 1.5 MS/s for 256 pixels; 3 MS/s for 512 |

For 256 pixels with the fast mirror take an **NI PXIe-6386** (14 MS/s for each input; pyRIS runs it at 12.5). It needs a PXI Express chassis with a link to the computer.

> **A mirror that is driven too hard near its resonance breaks.** Frequency and voltages are on the data sheet of each single mirror. Enter them; pyRIS refuses what lies outside. For the two MINI2P mirrors the range of the paper is there already.

> **Silicon detectors: room light off before you switch the supply on.** It puts the voltage on as soon as it has power, until pyRIS connects and switches it off.

<details>
<summary>Mirror and pixels</summary>

- Start and stop are ramps (*Slow start and stop*), so that the mirror does not ring. The shutter opens after the first and closes before the second.
- The mirror moves like a pendulum, so the samples are sorted into pixels of the same width. The ends of each line are left out (*Used share of each line*). *Phase offset (Line)*, or *Measure phase* beside it, brings both directions in line.
- Averaging of lines and monitor flicker are not possible with such a mirror.

</details>

<details>
<summary>Focus lens of the MINI2P</summary>

It is *Fine z*, and *Planes* images several depths in turn. Enter a few measured points of its curve, volt and µm, in *Settings, Stage z*.

</details>

<details>
<summary>UCLA 2P Miniscope: lens, amplifier, filters, detectors</summary>

- **Lens:** an NI USB-8451 or 8452 sets it, not the board of the scanner. It does not move in step with the images, so there are no *Planes*: record a z series. Its curve is in volts. A step of the authors' control program (0 to 1000) is 0.0446 V, and 0 is 24.4 V. pyRIS refuses more than 60 V, the limit on the data sheet of the lens; that is step 799.
- **Amplifier of the mirror:** the same NI USB-845x switches it on (DIO0 on the interface board of the authors), only while the scanner holds the mirror at 0 V. If the adapter is unplugged or the amplifier goes off, pyRIS ends the scan and closes the shutter, because the beam would stand still on the brain.
- **Clocks of the amplifier's filters:** two counters of the NI board, on the two clock inputs of the interface board.
- **Silicon detectors:** 0 % is the breakdown voltage and 100 % the highest voltage that you allow. Both are on the sheet of each detector. pyRIS keeps the gain the same when the temperature changes.

</details>

### Image distortion

The MEMS mirror stands at 45° to the beam, so a square on the sample is not a square in the image. The page *Image distortion* measures this with a grid slide, for example the 50 µm grid of a Thorlabs R1L3S3P on something fluorescent.

1. Put the slide under the microscope, turned or not, and enter the distance of its lines.
2. *Show grid*, and focus.
3. *Take image*. pyRIS finds the crossings and shows the corrected image beside the scanned one. All lines in it have to be straight. Drag a crossing that is wrong, delete it, or double click where one is missing.
4. *Use it*. With a focus lens, repeat this at two or three other focuses.

***Undistort***, above the live images and in the Data viewer, shows the images with or without the correction. **The files stay as they are scanned.** The `.ini` has the numbers of the correction (`pyris.scan.distortion_*`). After a change of the voltages or the frequency of the mirror pyRIS asks for a new measurement.

## Imaging laser switched together with the mirrors

With a Pockels cell or an AOM, the laser can be dark whenever its light is not needed. Choose *The board switches it together with the mirrors* in *Settings, Laser power*. The voltage of the modulator is then played by a board on the clock of the mirrors, not set by the computer.

| Mirrors | Where the modulator is connected | How exact | What it allows |
|---|---|---|---|
| Two galvos | an output of the board that moves them | one pixel | dark while the mirrors turn, two lasers in turn, [stimulation with the imaging beam](two-photon-stimulation.md#stimulation-with-the-imaging-beam) |
| Resonant and galvo | a second NI board that gets the line pulse of the scanner | one line | dark while the galvo returns, two lasers in turn |
| MEMS | not possible yet | | |

- **Another power** set during a scan arrives 0.5 s later, during a time series 2 s later (both can be changed). The voltages wait in the board that long, so that a busy computer cannot interrupt them. *Stop* does not wait.
- **After an error, on *Stop*, and when the clock stops,** the modulator goes to its voltage with the least light. With two galvos the shutter closes too.

### Before you connect a modulator

- **Its input.** An output of an NI board gives at most 5 mA, which is 0.25 V into 50 Ω: too little for nearly all modulators. Set the input to 1 kΩ if it can be switched, or put an amplifier between them.
- **Its voltages** with the least and the most light. Measure them behind the modulator. They depend on the wavelength, and for a Pockels cell on its bias. pyRIS refuses what lies outside the limits of its data sheet.

Conoptics amplifiers and the AOM drivers of AA Opto-Electronic, Gooch & Housego, IntraAction and Isomet are in the list with the numbers of their makers. Anything else with a control voltage is *Pockels cell or AOM on an NI board*.

### Two lasers in turn

Two wavelengths in one recording, for two indicators that need them, or for [FRET](fret-frap.md#two-lasers-the-acceptor-that-is-excited-directly). Both lasers go through one scan path, each behind its own modulator on the same board. Choose *A second imaging laser on the same path* in *Settings, Laser power*. The panel *Laser* then has *Two lasers in turn* and the power of the second one.

![Panel Laser with the second laser](screenshots/twophoton_two_lasers.png)

- One frame with the first laser, the next with the second, so each has half of the frame rate. With a piezo both lasers image a depth before it moves on.
- They are saved as layers in the same file. The layer list has the wavelengths.
- pyRIS controls only the modulator of the second laser. Enter its wavelength and its power at the sample in *Settings*.

## PMTs with a gate

A gate makes a PMT blind while a stimulation light is on. In *Settings, Detectors*, give each such PMT the digital line of its gate and the level that closes it, both from its data sheet. The lines are on the board that gives the light, so they switch with it.

- Closed from 10 µs before the light until 10 µs after it. Both can be changed.
- *Closed at most (longer is refused, ms)*: enter it from the data sheet. The Hamamatsu H11706, for example, allows 10 ms.
- Some modules are open without a voltage, others closed. pyRIS cannot tell, and refuses a gate without this answer.
- PMTs without a gate stay on. pyRIS says so before a bleach.
