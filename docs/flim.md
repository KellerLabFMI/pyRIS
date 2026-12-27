# Fluorescence lifetimes (FLIM)

For new two-photon setups with a resonant scanner and a photon timing unit (TCSPC). The present setups of the lab have none, and pyRIS shows nothing of it there.
**Not tried with a real unit yet**: the drivers were tested against a stand-in for the library of the maker.

## What it does

The unit measures along with every scan, live or recorded. The button **Lifetimes** above the images opens a window with

- the image: the colour of a pixel is its lifetime, its brightness the number of photons;
- a table of the ROIs (the same ones as in the images) with photons, lifetime, and the result of a fit;
- the decay of the ROI that is chosen, with a fit of one or two lifetimes. For a FRET sensor enter both lifetimes: the bound share is then much more exact;
- the phasors of all ROIs, and the lifetime over time, which can be saved as a .csv file.

A recording gets one more file, `<name>_photons.ptu`, with every photon as the unit gave it. **Open file** makes the same images and decays from it again, with the
ROIs that are there now. Other programs that read .ptu files can open it too. If the unit fails, the images go on, and the recording says that photons are missing.

## Devices

| Unit | Inputs | Steps | Connection | Library on the computer |
|---|---|---|---|---|
| PicoQuant TimeHarp 260 PICO / NANO, version DUAL | 2 | 25 ps / 250 ps | PCIe card | TH260Lib |
| PicoQuant MultiHarp 150 | 4, 8, 16 | 5 ps (P), 80 ps (N) | USB 3 | MHLib |
| PicoQuant PicoHarp 330 | 1 to 4 | 1 ps | USB 3 | PH330Lib |

Each needs PicoQuant's driver for Windows and its library, which come with the unit. They may not be part of pyRIS. Choose the unit in **New setup**, or enter it in the
rig file (`hardware.lifetime`), and the inputs and levels in Settings, *Photon timing unit*.

## Cables

1. **Sync**: the pulses of the laser, from its photodiode output.
2. **Inputs**: one for each detector. Lifetimes need a detector that counts single photons, through a preamplifier or discriminator that fits the input.
3. **Marker 1**: the same line pulses that move the y galvo, one for each line, in both directions. TTL.
4. **Marker 2** (not needed): one pulse at the start of each frame, to correct the lines if pulses were lost at the very beginning.

Do not connect a detector to the digitizer and the unit with a T piece: split its signal with an amplifier or splitter that is made for it.

## Resonant scanning: what is different

- A pixel lasts about 20 ns with 12 kHz, the laser pulses come every 12.5 ns. So photons are placed by their whole time after the line pulse, not by counted pixels.
- The line pulse itself is only known to one laser pulse: an edge is blurred by up to 12.5 ns, about half a pixel.
- Most pixels get no photon in one scan. The live image has the photons of the last seconds, and each pixel can be averaged with those around it. ROIs have enough much earlier.
- A missing line pulse does not shift the image: lines are numbered by time. The status line says how many were missing.
- Pixels last equally long, as in the .bin files, so that ROIs fit on both. **Places as the mirror moves** makes straight images instead.
- The TimeHarp 260 times at most 40 million laser pulses per second. pyRIS lets it time every second pulse of an 80 MHz laser and folds the times into one period.
- The unit's line pulse comes over another cable than the digitizer's: **Align lines** once, on bright cells.

## Calibration

A lifetime is counted from when the light of a pulse arrives, which depends on cables and detector. Fill the field with a dye whose lifetime you know, enter it, and press
**Dye of this lifetime**. **Take from the fit** needs no dye, but is less exact. Again after any change of cables, detectors, trigger levels or the wavelength.

Keep the photon rate of each detector below 5 % of the laser pulses (4 million per second with 80 MHz); the status line warns above. More light makes lifetimes too short.
How exact a lifetime is depends on the number of photons: about 0.03 ns for 2.6 ns with 18,000 photons.

## First steps with a real unit

1. Compare the rates of laser pulses and photons in pyRIS with those in the program of PicoQuant.
2. Set the trigger levels there and enter them in pyRIS. Close that program: only one can use the unit.
3. Live view of bright beads: do they lie at the same places as in the image of the digitizer? Then **Align lines**.
4. Measure a dye that is known, then a second one, and compare.

With a PicoHarp 330 also check that pyRIS stops with a message when there is far too much light (its flags are taken to be those of the MultiHarp).
