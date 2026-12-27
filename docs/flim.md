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
| Becker & Hickl SPC-150, also N, NX, NXX, SPC-140 and SPC-160 | 1 | about 4 ps | PCI card | SPCM-DLL |
| Becker & Hickl SPC-180N, also NX, NXX | 1 | about 4 ps | PCIe card | SPCM-DLL |

Each needs the maker's driver for Windows and its library, which come with the unit. They may not be part of pyRIS. Choose the unit in **New setup**, or enter it in the
rig file (`hardware.lifetime`), and the inputs and levels in Settings, *Photon timing unit*.

## Cables

1. **Sync**: the pulses of the laser, from its photodiode output.
2. **Inputs**: one for each detector. Lifetimes need a detector that counts single photons, through a preamplifier or discriminator that fits the input.
3. **Marker 1**: the same line pulses that move the y galvo, one for each line, in both directions. TTL.
4. **Marker 2** (not needed): one pulse at the start of each frame, to correct the lines if pulses were lost at the very beginning.

**Becker & Hickl** count their markers from 0, pyRIS from 1. Their usual cable has the lines at their Marker 1 and the frames at their Marker 2: enter 2 and 3. Laser
pulses and photons have to be negative pulses. One board has one input; a router in front of it makes several, and then the inputs are its channels, from 1 on.

Do not connect a detector to the digitizer and the unit with a T piece: split its signal with an amplifier or splitter that is made for it.

## Resonant scanning: what is different

- A pixel lasts about 20 ns with 12 kHz, the laser pulses come every 12.5 ns. A photon belongs to the pixel in
  which its laser pulse came, not to the one in which it arrived: else the lifetimes would be too short at one edge of each cell and too long at the other.
- The unit knows the line pulse only to one laser pulse. pyRIS finds its exact time from the lines around it. Without that, some pixels would always get two
  laser pulses and others one: fixed stripes of 13 %.
- Most pixels get no photon in one scan. The live image has the photons of the last seconds, and each pixel can be averaged with those around it. ROIs have enough much earlier.
- A missing line pulse does not shift the image: lines are numbered by time. The status line says how many were missing.
- Pixels last equally long, as in the .bin files, so that ROIs fit on both. **Places as the mirror moves** makes straight images instead.
- The units cannot time any number of laser pulses: less than 40 million per second with a TimeHarp 260, 78 with a MultiHarp 150, 81 with a PicoHarp 330. pyRIS
  sets their divider for it (4, 2 and 1 with an 80 MHz laser) and folds the times into one period.
- If the laser pulses fail for a time, the clock of the unit stands still. pyRIS says it; a frame pulse (marker 2) puts the lines back in their places.
- The unit's line pulse comes over another cable than the digitizer's: **Align lines** once, on bright cells.

## Several boards at once

One board for each detector counts more photons than a router. In Settings, *Photon timing unit*, give each detector the number of its board, and each board its serial
number. **Each board needs the pulses of the laser and of the lines**, by a splitter for the laser pulses and a T piece for the TTL lines.

- Up to four boards of the same kind. All start before the scanner, and if one does not open, none is used.
- Each writes a file of its own: `<name>_photons.ptu`, `<name>_photons_2.ptu`, ... **Open file** reads them together, whichever is chosen.
- Each board numbers the lines by its own clock, so that the boards need no common one. A line pulse that only one of them missed at the very start would shift its
  image by lines: a frame pulse (marker 2) corrects it.

## Depths with a TAG lens

A TAG lens moves the focus up and down some 100,000 times per second, while the mirrors scan as always. Connect the sync output of its controller to a marker input of the
unit and enter this input in Settings, *Photon timing unit*. pyRIS then finds the depth of each photon from the time since the last pulse of the lens.

1. Measure with beads how far the focus travels at the voltage that you use, and enter it as **Travel ±** in the window *Lifetimes*.
2. Go to a place with cells at different depths, start the live view and press **Align depths**: pyRIS finds where the lens turns round, because it sees the same depths
   before and after. If the depths are too much alike, pyRIS says so and changes nothing.
3. The photons cannot tell up from down. Move the stage up: the cells have to go to deeper planes. If not, tick **Turn the depths round**.
4. Choose the **Depth** that is shown. The table, the decays and the ROIs follow it.

The file has all photons and the pulses of the lens, so depths, their number and the alignment can be changed later.

- The depths are in the photon images only. The images of the digitizer show all depths in one.
- In one frame each pixel is seen at one or two depths, so an image of one depth fills over many frames. Its brightness can have a fine pattern where lens and mirrors
  beat against each other; lifetimes do not depend on it.
- The planes are equally far apart, but the focus is slowest at both ends: with 10 planes, each of the two at the ends gets 20 % of the light and those in the middle 6 %.
- pyRIS does not switch the lens on or set its voltage: that is done with its controller. Pulses faster than the unit can take are not a danger, but fill its memory: some
  units take a pulse only after a while (the PicoQuant ones wait 400 ns here).

## Calibration

A lifetime is counted from when the light of a pulse arrives, which depends on cables and detector, so each detector has a calibration of its own. Fill the field with a dye whose lifetime you know, enter it, and press
**Dye of this lifetime**: every detector that sees it is calibrated. **Take from the fit** needs no dye, but is less exact, and is for the detector that is shown. Again after any change of cables, detectors, trigger levels or the wavelength.

Keep the photon rate of each detector below 5 % of the laser pulses (4 million per second with 80 MHz); the status line warns above, and also when only the
brightest places have more than 10 %. More light makes lifetimes too short. A TimeHarp 260 PICO is blind for 25 ns after each photon.
How exact a lifetime is depends on the number of photons: about 0.03 ns for 2.6 ns with 18,000 photons.

## First steps with a real unit

1. Compare the rates of laser pulses and photons in pyRIS with those in the program of PicoQuant.
2. Set the trigger levels there and enter them in pyRIS. Close that program: only one can use the unit.
3. Live view of bright beads: do they lie at the same places as in the image of the digitizer? Then **Align lines**.
4. Measure a dye that is known, then a second one, and compare.

With a PicoHarp 330 also check that pyRIS warns when there is far too much light (its flags are taken to be those of the MultiHarp).

With a board of Becker & Hickl:

- Their program SPCM must be closed. pyRIS sets everything itself and does not take over settings from it.
- Compare the images with those of SPCM, above all left and right, and the time axis: a dye that decays has to decay to the right in pyRIS as well.
- The SPC-150 is blind for 100 ns after each photon. Above 1 million photons per second it misses more than 10 %, above all at the brightest places.

With a TAG lens, step the stage through beads in steps of 5 µm: do they go from plane to plane as far as the planes say?

## Compared with FLIMage

[FLIMage](https://github.com/ryoheiyasuda/FLIMage) of the Yasuda laboratory was read for comparison; no code of it is in pyRIS (its licence allows academic use only).

| | FLIMage | pyRIS |
|---|---|---|
| Units | TimeHarp 260, MultiHarp 150, Becker & Hickl SPC-150, several boards | the same, and PicoHarp 330, SPC-180N; up to four boards |
| Place of a photon | whole laser pulses since the line; a pixel lasts a whole number of them, so not for pixels of 20 ns | laser pulses since the exact time of the line |
| Saved | histograms of each frame | every photon |
| Lifetime of a pixel | mean arrival time minus an offset | phasor, which counts the light left from the pulse before |
| Mean of neighbouring pixels | each lifetime counts the same | by photons |
| Fit | least squares with weights from the counts | likelihood of counted photons |
| Missing line pulses | corrected at the next frame pulse, if there is one | corrected at once, and counted |
| Laser pulses that fail | not noticed | said, and written in the file |
| Fast z with a TAG lens | yes | yes; every photon keeps its depth in the file, and the depths can be aligned from the photons |
| Automatic uncaging, drift control | yes | in another pull request (issue 582) |
