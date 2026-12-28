# Boards that are not from NI

LabJack, Measurement Computing, Bpod and CED 1401 can take the place of the NI board of the [auxiliary recorder](auxiliary-recorder.md). AlazarTech digitizers read the detectors of a two-photon microscope.

**None of them can be the clock of an imaging setup.** That needs an NI board. See also [Microcontrollers](microcontrollers.md), [Harp](harp.md), and [boards for electrodes](electrode-boards.md).

> **Untested on real boards.** Before a mouse is there, measure each output with an oscilloscope: the length of a pulse, and that it is low after a pulse, after *Stop* in the middle of one, when the program is ended by force, and when the cable is pulled.

| Board | Water, air puffs, events | Analog inputs |
|---|---|---|
| [LabJack T4, T7, T8](#labjack) | `LabJack/DIO2`, up to 400 s | 4, 14 or 8 |
| [Measurement Computing USB-1808X](#measurement-computing) | `MCC/TMR0`, `MCC/TMR1`, up to 20 s | 8 at the same moment |
| [Bpod State Machine r0.7 to 2+](#bpod) | `Bpod/Valve1`, `BNC1`, `Wire1`, `PWM1`, and so on, up to an hour | not used |
| [CED Power1401, Micro1401](#ced-1401) | not offered | 16 or 4, more with an expansion |

1. [Install](installing.md#signals-valves-running) what it needs.
2. Choose the board when you [make the setup](new-setup.md), or in *Settings* under *Training*, *Board with the timed outputs* (valves) and *Board* (inputs).
3. Enter its serial number or port in *Settings, Other boards*.
4. Enter the line on the [*Training*](training.md) page.

**The board itself ends each opening,** so a program that stands still leaves no valve open. No output can drive a valve: it needs a valve driver, except for the valve ports of a Bpod.

<details>
<summary>In a rig file written by hand</summary>

`hardware: {valves: labjack-outputs, analog_in: labjack-inputs}`. The others are `mcc-outputs`, `mcc-inputs`, `ced-inputs` and `bpod-outputs`.

</details>

## LabJack

- Only some lines can time a pulse: `DIO6` and `7` of a T4, `DIO0` and `2` to `5` of a T7, `DIO2` to `8`, `11` and `12` of a T8. pyRIS refuses the others.
- The lines share one clock, so one opening comes after the other.
- Put a resistor to ground at the input of the valve driver: while the board starts, its lines are inputs.
- A T8 takes *Differential* for its inputs, a T4 *Against ground*.
- If samples are lost, the recorder stops with an error. A file never has a gap that nobody knows of.

## Measurement Computing

- Written for the USB-1808X, and the USB-1808 with 50,000 instead of 200,000 samples a second. Another board with timers or analog inputs may work; what it cannot do, its library refuses.
- Its digital lines are refused. They are set by software only, so nothing would close a valve if the program stood still.
- If you use inputs that are far apart, those in between are read as well. Choose neighbours for high rates.

## Bpod

- Close the Bpod software first: only one program can use the port.
- pyRIS does not run Bpod protocols. It uses the Bpod as a board whose outputs are timed in steps of 0.1 ms. Other lengths are refused.
- One opening at a time, one after the other.
- `PWM1` to `8` are the lights of the ports, with full brightness.
- Its inputs are not read. Take them to the board of the recorder.

## CED 1401

Analog inputs only. Written for the Power1401 (all three) and the Micro1401 (the first, mk II and -3); not for the older 1401 and 1401plus.

> **Enter the range of its inputs** (*Settings, Other boards*): 5 or 10 V, as set in the 1401 itself with CED's program Try1401. pyRIS cannot read it, and a wrong one gives wrong volts.

- Close Spike2 and Signal first: only one program can use a 1401.
- A newer 1401, such as the Micro1401-4, needs the frequency of its clock H as well. pyRIS compares the clock with the computer's after 3 s and stops if it is wrong.
- The inputs are read one after the other, evenly spread. With several inputs a Power1401 mk II or -3 can do 1 MS/s together, a Micro1401 mk II or -3 half of it.
- If samples are lost, the recorder stops with an error.
- It opens no valves: how a 1401 ends a pulse by itself differs between the models, and that could not be checked.

## AlazarTech

A digitizer (ATS9440, ATS9350, ATS9352, ATS9360 and others with PCI Express) that reads the detectors of a [two-photon microscope](scanning.md) with a resonant mirror, in place of an FPGA card. The NI board of the scanner stays: it moves the galvo, and one of its counters makes the line clock. With two galvos the NI board reads the detectors, except for [three photons](#two-galvos-and-a-laser-for-three-photons).

```mermaid
flowchart LR
    P[Detectors and<br/>amplifiers] -->|inputs A, B, ...| A[AlazarTech card]
    R[Resonant scanner] -->|pulse, one per period| N[NI board<br/>PFI input]
    N -->|output of the counter<br/>PFI12 for ctr0 on most X Series| A
```

**In the settings**

- *Digitizer*: the pulse of the scanner (`/Dev1/PFI0`), the counter (`ctr0`), range, rate, samples of a pixel, and the re-arm time of the card in samples, from its data sheet.
- *Scanner*: the line pulse has to be the counter itself, `/Dev1/Ctr0InternalOutput`. pyRIS refuses anything else, because the galvo could then stand still under the beam.

> **A lost trigger is not noticed.** The image would stand two lines lower from then on. pyRIS makes sure before the scan that there is enough time between the triggers. Check a long recording of a slide that does not move.

<details>
<summary>Samples, timing, clock</summary>

- **Samples of a pixel:** at 8 kHz and 125 MS/s half a period has 7,812 samples. For 750 pixels, 6 to 7 of them fit into the used part of a line.
- **When the pulse comes:** both lines of a period have to follow one pulse, with time left for the card to get ready again. If the pulse of your scanner comes in the middle of a line, pyRIS says that the lines do not fit. Then enter a delay and a second counter.
- **Clock from the laser:** choose *from outside* at *Sample clock*, and enter its frequency as the rate.
- **Monitor flicker and opto pulses** work as with an FPGA card.
- **If the computer is too slow,** the scan ends with an error. In a test without a card, two channels at 125 MS/s took less than half of the time that there is.

</details>

### Two galvos and a laser for three photons

Choose *AlazarTech digitizer, for each pulse of the laser*. The card records a short time after each pulse, about 1 per µs, adds up the samples with the light, and takes away what the detector gives just before them. The NI board of the galvos then needs no analog inputs, only two outputs and two counters.

| From | To |
|---|---|
| Detectors, behind fast amplifiers | inputs A, B, ... of the card |
| Clock output of the laser, one pulse for each pulse of light | a PFI input of the NI board |
| Output of the first counter (PFI12 for ctr0 on most X Series boards) | trigger input of the card |

- **Rate:** a record takes at least 256 samples, and the card needs some time after it. For 1 MHz that is about 1 GS/s (ATS9371, for example); 500 MS/s are enough for 0.9 MHz. pyRIS refuses what does not fit.
- **When the light comes:** enter from when to when, in ns after the trigger, as an oscilloscope shows it. Take 20 ns more than the signal lasts, because the trigger comes in steps of 10 ns.
- **Range:** if a sample of a pulse is at the end of the range, the pulse counts as the brightest, so that too much light is seen.
- **A lost trigger is not noticed** here either. The image would stand one pulse to the side from then on.

All else for such a laser: [Three-photon imaging](three-photon.md).
