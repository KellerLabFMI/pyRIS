# Three-photon imaging

[Two-photon](two-photon.md) · [Setups and devices](setups-and-devices.md) · [AlazarTech](other-boards.md#alazartech)

For new setups only: no setup of the lab has it, and rig2-2p and rig4-2p cannot do it by a change of settings. Tested with simulated devices and stand-ins for
the boards, the laser and the stage controllers, **never on hardware**. The window is the two-photon one.

A laser for three photons gives about one strong pulse per µs in place of 80 weak ones. That changes three things beside the optics: the detectors have to be read in step
with these pulses, the energy of each pulse needs a limit, and frames are slow.

[What you need](#what-you-need) · [Cables](#cables) · [Settings](#settings) · [Read in step with the laser](#read-in-step-with-the-laser) · [Energy of a pulse](#energy-of-a-pulse) ·
[Faster frames](#faster-frames) · [z on a controller of its own](#z-on-a-controller-of-its-own) · [First light](#first-light) · [Not possible](#not-possible)

## What you need

In the start window press *New setup* and choose:

| | Device | Notes |
|---|---|---|
| Laser | *Light Conversion CRONUS-3P*, or one that is run by hand: *Opera-F*, *Orpheus-F*, *Spirit-NOPA*, *White Dwarf* | It needs a TTL output with one pulse for each pulse of light. pyRIS tunes only the CRONUS-3P, over its program Light Composer |
| Laser power | A modulator that takes this wavelength and this pulse energy, a half-wave plate in a rotation mount, or the *Attenuator in the CRONUS-3P* | |
| Scanner | *Two galvos on an NI board* | Resonant and MEMS mirrors have a clock of their own, so the laser cannot be it |
| Digitizer | *Analog inputs of the scanner's NI board*, or *AlazarTech digitizer, for each pulse of the laser* | See below |
| Detectors | PMTs, or *Detectors that are switched by hand* (hybrid detectors, for example) | |
| Power meter | A thermal sensor, such as the Thorlabs S401C | Silicon sensors such as the S121C end at 1,100 nm and would show too little. pyRIS refuses to measure with a sensor outside of its range |

The board of the galvos needs two analog outputs and two free counters, and for the first way to read the detectors one fast input for each of them, read at the same moment.
The window says for each NI board whether it is fast enough: a PCIe-6374, PCIe-6376 or PXIe-6386 is for 1 MHz, a PCIe-6363 is not with two detectors.

**Which way to read the detectors?**

| | NI board | AlazarTech card |
|---|---|---|
| For each pulse | one sample | many samples, added up |
| Amplifier | slow, 1 to 4 MHz: it has to stretch the light of a pulse to about 100 ns or more | fast: the card sees the pulse itself |
| What the detector gives without light | stays in the image | is taken away, pulse by pulse |
| For 1 MHz | about 1 to 3 MS/s | about 1 GS/s |
| More to buy | nothing | the card. The board of the galvos can then be a slower one |

With an NI board, a faster amplifier is not a better one: the signal of a pulse is then over after some nanoseconds, and the board mostly reads nothing.

## Cables

| From | To |
|---|---|
| Clock output of the laser, one TTL pulse for each pulse of light, also while its shutter is closed (CRONUS-3P: *RA*) | a PFI terminal of the board of the galvos |
| Detectors, behind their amplifiers | analog inputs of that board, or inputs of the AlazarTech card |
| Only with the AlazarTech card: output of the first counter (PFI12 for ctr0 on most boards) | trigger input of the card |

The clock must not stop with the shutter of the laser: a scan starts with the shutter closed.

## Settings

| Settings | What to enter |
|---|---|
| *Digitizer*, *The inputs are read* | *Once for each pulse of the laser*. With the AlazarTech card it is always so |
| *Pulses of the laser: terminal*, *Two free counters for these pulses* | `/Dev1/PFI0`, and `ctr0, ctr1`, for example |
| *From such a pulse to the sample* | start with 0.1 µs, then the value with the brightest image. With the AlazarTech card: 0.1 µs, longer only if the light comes before the trigger |
| *Imaging laser*, *A molecule is excited by* | *Three photons*: for the Optics page and the size of the focus |
| *Pulses of light at the sample (MHz)* | behind the pulse picker. If it lets every second pulse of 1 MHz through: 0.5 |
| *Highest energy of a pulse at the surface (nJ)* | see [below](#energy-of-a-pulse). Without it the laser cannot be the clock |

If a pulse picker lets fewer pulses through than the clock output gives, half of the samples have no light. Take the output that follows the picker, if the laser has one (CRONUS-3P: *PP_ON*).

## Read in step with the laser

One counter of the board waits a set time after each pulse of the laser and gives a tick. The inputs, or the trigger of the AlazarTech card, and the outputs for both mirrors take the
next sample at this tick. So a pixel has a whole number of pulses, sample and place of the mirrors stay together for as long as the scan runs, and the computer has no part in it.

- **Time for a pixel** is a whole number of pulses: at 1 MHz 1, 2, 3 µs and so on. pyRIS takes the nearest one.
- **Before a scan** the second counter counts the pulses for 0.2 s. More than 1 % away from what is entered: the scan is refused.
- **During a scan** it goes on counting. If no pulse comes for 30 ms, the mirrors stand still, so the shutter closes and the scan ends with an error.
- The ticks come in steps of 10 ns, so the sample is up to 10 ns early or late. A signal that lasts only some tens of nanoseconds would flicker.

## Energy of a pulse

The mean power divided by the number of pulses is the energy of each: 10 mW at 1 MHz are 10 nJ. The *Laser* panel shows it beside mW, and it is in the files.

- **At the surface** (*Highest energy of a pulse at the surface*): what gives more is refused, for recordings, z series with more power in the depth, stimulation with the imaging beam, and a second laser. Choose it for
  the shallowest depth that you image.
- **At the focus** (*Highest energy of a pulse at the focus*, optional): estimated with the length over which the light falls to 1/e in your tissue. Focus on the surface and press *Surface is here* in the *Laser* panel. Until then pyRIS takes the
  focus to be at the surface, where all the light arrives. If the stage goes up during a scan and the limit is passed, the scan stops. A piezo is not counted.
- **Measure the power first** (page *Laser power*). As long as it was never measured, nobody knows the energy, and pyRIS gives no light.

What papers say: at most 2 nJ at the focus ([Hontani et al. 2022](https://doi.org/10.3791/63213)), and damage from about 10 nJ on ([Wang et al. 2020](https://doi.org/10.7554/eLife.53205)). pyRIS enters no value by itself.

## Faster frames

*Record during this share of the turn* (Settings, *Scanner*) also records while the mirror slows down at the end of a line and gets faster again. The pixels keep their places. A line takes less time then: up to 1.3 times as many frames.
The outer pixels get more light than those in the middle, twice as much with 50 % and five times with 80 %; the energy of a pulse stays the same. `.ini`: `pyris.scan.turn_recorded_us`.

## z on a controller of its own

Many of these microscopes have the objective on a motor of its own. In *Settings*, *Stage*, enter the *Controller of fine z* and its port. Both controllers then work as one stage: *Stop* goes to both, z first, and if one of them moves without an
order of pyRIS, both are stopped. There is a driver for the Thorlabs KDC101 and TDC001 with a servo motor, such as a Z812 or a Z9 stage: enter its counts per µm from its manual, and home it in Kinesis first.

## First light

Go through *Try untested devices…* on the page *Devices* first. Then, with a power meter and a fluorescent slide, no animal:

1. Beam blocked, laser on. Start the live view: the mirrors move, and pyRIS says how many MHz it counts.
2. Pull the cable of the clock. The shutter has to close at once.
3. Measure the laser power at the sample with a thermal sensor, and enter the highest energy of a pulse.
4. Slide at low power: change *From such a pulse to the sample* in steps of 0.02 µs until the image is brightest. With the AlazarTech card, look at the trigger and the detector on an oscilloscope and enter when the light comes and how long it lasts.
5. Set *Phase offset (Line)* on a grid, as with every scanner.

## Not possible

- Resonant or MEMS mirrors, or two lasers in turn, with the laser as clock.
- Photon counting.
- Two detectors on an NI board that reads its inputs one after the other: the second would be read too late. Use the AlazarTech card, or a board that reads them together.
- A ThorDAQ or a vDAQ out of the box: their makers do not publish how a program can use them. Whoever has the driver and its description can connect it to pyRIS with a
  [driver file](setups-and-devices.md#adding-a-device), as `drivers/digitizer/alazar.py` does for AlazarTech. The maker's software is not part of pyRIS.
- Three-photon spectra: few are published. The Optics page says at which wavelengths papers have used a dye, and takes a CSV with a column `3p`.
