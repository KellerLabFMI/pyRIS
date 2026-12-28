# Three-photon imaging

Deeper than two photons reach, with a laser that gives about one strong pulse per µs in place of 80 weak ones. The window is the one of [two-photon](two-photon.md); this page says what is different.

> **Never on hardware.** Tested with simulated devices and stand-ins for the boards, the laser and the stage controllers. It is for new setups: rig2-2p and rig4-2p cannot do it by a change of settings.

Three things change beside the optics: the detectors have to be read in step with the pulses, the energy of each pulse needs a limit, and frames are slow.

| Section | |
|---|---|
| [What you need](#what-you-need) | laser, scanner, board or card |
| [Set it up](#set-it-up) | cables and settings |
| [First light](#first-light) | the first time, without an animal |
| [Energy of a pulse](#energy-of-a-pulse) | the limit that protects the tissue |
| [Read in step with the laser](#read-in-step-with-the-laser) | what pyRIS does, and when it stops |
| [Faster frames](#faster-frames), [z on a controller of its own](#z-on-a-controller-of-its-own) | |
| [Not possible](#not-possible) | |

## What you need

Press *New setup* in the start window and choose:

| | Device | Notes |
|---|---|---|
| **Laser** | *Light Conversion CRONUS-3P*, or one that is run by hand: *Opera-F*, *Orpheus-F*, *Spirit-NOPA*, *White Dwarf* | needs a TTL output with one pulse for each pulse of light. pyRIS tunes only the CRONUS-3P, over its program Light Composer |
| **Laser power** | a modulator, a half-wave plate in a rotation mount, or the *Attenuator in the CRONUS-3P* | a modulator has to take this wavelength and this pulse energy |
| **Scanner** | *Two galvos on an NI board* | resonant and MEMS mirrors have a clock of their own, so the laser cannot be it |
| **Digitizer** | *Analog inputs of the scanner's NI board*, or *AlazarTech digitizer, for each pulse of the laser* | see below |
| **Detectors** | PMTs, or *Detectors that are switched by hand* | hybrid detectors, for example |
| **Power meter** | a thermal sensor, such as the Thorlabs S401C | silicon sensors such as the S121C end at 1,100 nm and would show too little. pyRIS refuses to measure with a sensor outside of its range |

### Which way to read the detectors

| | NI board | AlazarTech card |
|---|---|---|
| For each pulse | one sample | many samples, added up |
| Amplifier | slow, 1 to 4 MHz: it stretches the light of a pulse to about 100 ns or more | fast: the card sees the pulse itself |
| What the detector gives without light | stays in the image | is taken away, pulse by pulse |
| For 1 MHz | about 1 to 3 MS/s | about 1 GS/s |
| More to buy | nothing | the card. The board of the galvos can then be a slower one |

- **With an NI board, a faster amplifier is worse:** the signal is over after some nanoseconds, and the board mostly reads nothing.
- **The board of the galvos** needs two analog outputs and two free counters. To read the detectors too, it needs one fast input for each, all read at the same moment. *New setup* says for each board whether it is fast enough: a PCIe-6374, PCIe-6376 or PXIe-6386 is for 1 MHz, a PCIe-6363 is not with two detectors.

## Set it up

### Cables

| From | To |
|---|---|
| Clock output of the laser, one TTL pulse for each pulse of light (CRONUS-3P: *RA*) | a PFI terminal of the board of the galvos |
| Detectors, behind their amplifiers | analog inputs of that board, or inputs of the AlazarTech card |
| Only with the AlazarTech card: output of the first counter (PFI12 for ctr0 on most boards) | trigger input of the card |

> **The clock must go on while the shutter of the laser is closed,** because a scan starts with the shutter closed.

### Settings

| Settings | What to enter |
|---|---|
| *Digitizer*, *The inputs are read* | *Once for each pulse of the laser*. With the AlazarTech card it is always so |
| *Pulses of the laser: terminal*, *Two free counters for these pulses* | for example `/Dev1/PFI0`, and `ctr0, ctr1` |
| *From such a pulse to the sample* | 0.1 µs at first, then the value with the brightest image. With the AlazarTech card longer only if the light comes before the trigger |
| *Imaging laser*, *A molecule is excited by* | *Three photons*: for the page [Optics](optics.md) and the size of the focus |
| *Pulses of light at the sample (MHz)* | behind the pulse picker. If it lets every second pulse of 1 MHz through: 0.5 |
| *Highest energy of a pulse at the surface (nJ)* | see [below](#energy-of-a-pulse). Without it the laser cannot be the clock |

If a pulse picker lets fewer pulses through than the clock output gives, some samples have no light. Take the output that follows the picker, if the laser has one (CRONUS-3P: *PP_ON*).

## First light

Go through *Try untested devices…* on the page *Devices* first. Then, with a power meter and a fluorescent slide, no animal:

1. **Beam blocked, laser on.** Start *Live*: the mirrors move, and pyRIS says how many MHz it counts.
2. **Pull the cable of the clock.** The shutter has to close at once.
3. **Measure the laser power** at the sample with a thermal sensor, and enter the highest energy of a pulse.
4. **Slide, low power:** change *From such a pulse to the sample* in steps of 0.02 µs until the image is brightest. With the AlazarTech card, look at trigger and detector on an oscilloscope, and enter when the light comes and how long it lasts.
5. **Set the [phase offset](two-photon.md#phase-offset)** on a grid, as with every scanner.

## Energy of a pulse

The mean power divided by the number of pulses: 10 mW at 1 MHz are 10 nJ. The *Laser* panel shows it beside mW, and it is in the files.

> **Measure the power first** (page *Laser power*). As long as it was never measured, nobody knows the energy, and pyRIS gives no light.

| Limit | |
|---|---|
| ***Highest energy of a pulse at the surface*** | what gives more is refused: recordings, z series with more power in the depth, stimulation with the imaging beam, a second laser. Choose it for the shallowest depth that you image |
| ***Highest energy of a pulse at the focus*** (optional) | estimated with the length over which the light falls to 1/e in your tissue. Focus on the surface and press *Surface is here* in the *Laser* panel |

- Until you have pressed *Surface is here*, pyRIS takes the focus to be at the surface, where all the light arrives.
- If the stage goes up during a scan and the limit is passed, the scan stops. A piezo is not counted.
- **What papers say:** at most 2 nJ at the focus ([Hontani et al. 2022](https://doi.org/10.3791/63213)), and damage from about 10 nJ on ([Wang et al. 2020](https://doi.org/10.7554/eLife.53205)). pyRIS enters no value by itself.

## Read in step with the laser

A counter of the board waits a set time after each pulse of the laser and gives a tick. Detectors and both mirrors take their next sample at this tick. So each pixel has a whole number of pulses, and the computer has no part in it.

- **Time for a pixel:** a whole number of pulses, at 1 MHz 1, 2, 3 µs and so on. pyRIS takes the nearest one.
- **Before a scan** pyRIS counts the pulses for 0.2 s. More than 1 % away from what you entered: the scan is refused.
- **During a scan** it goes on counting. If no pulse comes for 30 ms, the mirrors stand still, so the shutter closes and the scan ends with an error.
- The ticks come in steps of 10 ns, so a sample is up to 10 ns early or late. A signal that lasts only some tens of nanoseconds would flicker.

## Faster frames

*Record during this share of the turn* (*Settings, Scanner*) also records while the mirror slows down at the end of a line and gets faster again. The pixels keep their places, and there are up to 1.3 times as many frames.

**The outer pixels get more light** than those in the middle: twice as much with 50 %, five times with 80 %. The energy of a pulse stays the same.

## z on a controller of its own

Many of these microscopes have the objective on a motor of its own. In *Settings, Stage*, enter the *Controller of fine z* and its port. Both controllers then work as one stage: *Stop* goes to both, z first, and if one moves without an order of pyRIS, both are stopped.

There is a driver for the Thorlabs KDC101 and TDC001 with a servo motor, such as a Z812 or a Z9 stage. Enter its counts per µm from its manual, and home it in Kinesis first. This is offered with the stages on a COM port, not with the MCM5000.

## Not possible

- Resonant or MEMS mirrors, or two lasers in turn, with the laser as clock.
- Photon counting.
- Two detectors on an NI board that reads its inputs one after the other: the second would be read too late. Use the AlazarTech card, or a board that reads them together.
- A ThorDAQ or a vDAQ out of the box: their makers do not publish how a program can use them. Whoever has the driver and its description can connect it with a [driver file](developing.md#a-new-device), as `drivers/digitizer/alazar.py` does for AlazarTech. The maker's software is not part of pyRIS.
- Three-photon spectra: few are published. The page *Optics* says at which wavelengths papers have used a dye, and takes a CSV with a column `3p`.
