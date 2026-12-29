# rig4-2p: to do

The two-photon engine and its window work with simulated devices. The drivers for the real ones are written from the
lab's present program (Iris) and from manuals. **Only the FPGA card and the resonant scanner have run**, in the card test of
2026-12-23, without light. What the program does not know it
refuses to guess: the device then stays "not found", with the missing setting in words.

**Before the first real recording**

- [ ] `mouse_folder`: replace the dummy (`data/mice_dummy_server` in `rig.yaml`, a folder on this PC) by the real folder with the mice on the NAS, in the
      lab's private settings. It has one folder per user, and in it one per mouse. Until then places, ROIs and reference images are only on this PC,
      and the window warns of it. First delete the mice that were only made for trying, in `data/mice`: everything in there is copied to the NAS

**To confirm**

- [ ] A time series in two short files (`scanner.restart_for_each_file`): two auxiliary files with the right stack IDs, in each as many movements of the galvo as
      images or a few more at the end, and the galvo at rest in the second before the shutter opens
- [ ] The first image of a file belongs to the first movement of the galvo in the auxiliary file: a flash of light that the images and the auxiliary recorder both see
- [x] Resonant scanner: 12 kHz. The card test counted 12018 periods and 24038 lines per second (2026-12-23)
- [x] Imaging laser: a Mai Tai eHP DS (lab wiki), controlled by a laptop of its own. Decided (2026-12-29): pyRIS does not control it. Its wavelength is
      entered on the page Imaging (`hardware.imaging_laser: laser-by-hand`), and the panel has a button for the shutter of the microscope, during Live
- [x] Laser power: an AllMotion rotation stage on COM4, by the settings file of Iris (`com_ch.rot_stage`, `D_allMotionRotStage.vi`), not a Pockels cell. pyRIS turns
      it in steps as Iris does (`hardware.power: waveplate-by-steps`). Half- or quarter-wave plate: makes no difference to pyRIS, which finds its places by the light
- [ ] Opto laser: its answer to `*IDN?` has to contain 637 (`devices/obis-637.yaml`), and its TTL input has to be in use
- [x] Opto laser: no scan head, it lights the whole field (2026-12-24)
- [x] Opto trigger: stays where it is, on the board of the auxiliary computer (`hardware.opto_from: aux`, 2026-12-24): `Dev2/ao3` of
      **that computer** (`rms.AO_opto` in its settings file of March 2026). Not the Dev2 of this PC, whose ao3 is the piezo.
      The gate that keeps its light out of the pixels is there already, as far as is known. The items about opto pulses from the scanner's board below only
      matter if the line is moved to it (`imaging`); its `ao1` is in neither the settings file of Iris nor `rig.yaml`
- [ ] The gate of the opto laser: what drives it on this setup? The settings file of Iris has no second flicker output (`monitor.flickerer.DO2`), as rig2-2p has.
      If it is a line of this PC's board, enter it as `flicker.second_line`. With an oscilloscope: light only in the turn-round
- [ ] Power of the opto laser: pyRIS neither sets nor records it now. Which program does?
- [ ] Filters: primary dichroic, infrared blocker, splitter and emission filters of the PMTs, on the Optics page (now an example).
      Methods of the lab's papers (for example [eLife 85111](https://doi.org/10.7554/eLife.85111)) name a Chroma ZT775sp-2p, a Semrock F38-555SG,
      525/50 and 607/70: are they in this microscope? 607/70 (572 to 642 nm) would let light of a 637 nm laser through.
      Also where the opto laser is coupled in
- [ ] Windows of the PC: Server 2016, build 14393 (read on 2026-12-23). The window of pyRIS (PyQt6 6.12) most likely does not start there: Qt from
      6.8 on needs Windows 10 / Server 2019 (1809) or newer. The card test below works without the window
- [ ] Windows name of the PC into `rig.computers` in the lab's private settings
- [ ] Lines and ports in `rig.yaml` are those of the settings file. The devices with these names exist (list of the PC, 2026-12-23): Dev2 is a
      PXIe-6363 (4 analog outputs, 48 digital lines, 5 counters), PMTCrtl a USB-6001, COM3 is named Thorlabs B-Scope, COM4 a CP210x USB bridge. What hangs
      on each line was only seen for ao2 (resonant scanner) and PFI0. NI MAX also has a simulated device, SimDev1: never use it
- [ ] Opto laser and power meter: neither was in the list of devices of this PC. Switched off, not plugged in, or on another computer?

**To find out or measure**

- [ ] `digitizer.bitfile` in the lab's private settings (`pyris/rigs/rig4-2p/rig.yaml`): enter the path. Without it the FPGA card is not opened, and
      the Devices page says so. Copies of `no-stage.yaml` have the path in themselves
- [ ] FPGA (PXIe-7975R with NI 5772): whether the licence of the bitfile (CC BY-SA 3.0) and its authors allow its use here. The bitfile
      ending in v0 is the one in use (signature in `devices/`)
- [ ] FPGA: packing, samples per pixel, start-up delay, filter and `digitizer.data_scaling` (1000) were read from the source of Iris. Compare an
      image, and its brightness, with one of Iris. In the dark they agree: largest value 63 and 264 in pyRIS, 64 and 271 as
      the upper ends of Iris' automatic contrast (channel 1, 2; 2026-12-23)
- [x] First test of the card, without light: `tools/card_test.py`, 2026-12-23. 496 frames in 10 s, 60.12 per second. The dark frame had noise in both
      channels, in channel 2 about twice that of channel 1
- [ ] The first frame came 1.79 s after the start of the FPGA card. It is as long in Iris (Georg). Shorten it later: a smaller `digitizer.startup_delay`, or
      a card that runs on between scans. Do line pulses come before the first frame? If not, the y galvo stands still so long
- [x] First image (brain slice, 600 frames, 2026-12-23): cells and vessels are sharp, the scan directions are 0.5 pixels apart (`acquisition.line_offset`
      1 would take it away). Channel 1 shows the green label, channel 2 only noise; the slice has no red label. In the dark, PMT 2 gives
      single pulses once it is on (2026-12-23, new bitfile), so it works; not yet seen with red light
- [ ] The same place of a sample with pyRIS and with Iris, at the same power and PMT %: orientation, brightness, size of the field
- [ ] Channel 2 has noise that is alike in neighbouring pixels, and a short pulse at pixels 7 to 20 of every line, scanned from its start: electrical
- [x] Line pulses (`scanner.line_clock_in`): /Dev2/PFI0 has one per line (24038 per second). PFI1 and PFI2 have one per period (12018 each); Iris
      connects them inside the board, for the flicker
- [ ] Look at the first lines of an image taken with `scanner.galvo_delay_lines` 4: is line 15 now the first good one? Without it, lines 15 to 18 were wrong
- [x] Lines that the y galvo needs to fly back (`scan.flyback_lines`). Iris goes from -1.75 V up to 1.72 V, and back within the last 4 lines of a frame
      (`AO_LineFrame.vi`); pyRIS goes from -1.75 to 1.75 V and takes the first 14 lines for the way back
- [ ] Opto pulses: a hardware timed digital line of the scanner's board to the TTL input of the OBIS (`scanner.opto_line`), and two
      free counters (`scanner.opto_counters`) for light in the turn-round only. The present
      auxiliary program gives its opto signal on Dev2/ao3
- [ ] Piezo: compare the steady movement with *Stand still at each layer* (`acquisition.piezo_movement: steps`) on the setup: vibration and distortion of
      the image, and the last 150 lines of the last layer. Then decide whether the steps stay in pyRIS
- [ ] **MCM5000: the control box sends on the same serial line as this PC** (confirmed 2026-12-24). Two that send at once garble each other's
      commands, which have no checksum. pyRIS therefore does not open the stage (`stage.shared_line: true`), and the lab's present program
      must not be used together with the box either. Needed: a switch or a small filter device that lets only one of them send, first measured
      which pins the box uses and whether it needs the controller's answers. Then `shared_line: false`
- [ ] MCM5000: motors 1, 2, 3 are x, y and z (counts and steps from Iris, entered in `stage.axes`). To be measured: direction and
      allowed travel (`min`, `max`; without them the stage is not opened), with Settings, *Stage x, y, rotation* and *Stage z*, *Measure by moving it by hand*. Iris has `stage.z.invert` True. Try the direction of z first,
      with small steps and nothing under the objective. Iris also knows motor 4 (rotation) and 5 (coarse z): are they on this rig?
      Motors, from their labels (of rig2-2p, likely the same here): three Lin Engineering 4418S-51D-02RO, 1 A (likely x, y, fine z), one 5718L-01P-RO, 2.8 A (likely coarse z), one Lin
      Engineering motor on a 7:1 gearbox, label not readable (likely the rotation). Both types have 200 full steps per turn. The numbers per µm, in Iris and the
      same in Thorlabs' own program: x and y 2 counts of the encoder and 25.6 steps, fine z 10 and 25.6. z series that Iris recorded fit: fine z arrives within about 0.1 µm.
      Rotation, per degree: 873 counts in both, and 23728.1 steps as at Thorlabs (Iris: 23571). Not entered: coarse z, 1 count and 5 steps per µm in Iris; Thorlabs has none.
      Direction: *Up* in Iris makes the number of fine z larger on both rigs, in pyRIS larger is deeper, so expect `invert: true`
- [ ] MCM5000, zero of the controller: x and y need a travel that begins at least 2 mm from it, and for fine z it has to lie at least 2 mm deeper than the travel. If not, set
      the zero at one end of the axis (fine z: the deepest place that is safe) and measure the travel again
- [ ] MCM5000: how fast do x, y and fine z go when pyRIS or Iris orders a move of a few mm? pyRIS counts on less than about 6 mm/s to notice a new zero in time (Thorlabs' program sets 5.8 mm/s)
- [ ] MCM5000, with the objective far away from everything: set a new zero at the controller while an axis moves. Does it go on, or stop?
- [ ] Rotation: which way does the number grow, and do 10 degrees arrive as 10 degrees?
- [ ] Wave plate, first with the shutter closed: one step of 100 counts forwards and back, typed for this. Does the counter follow by 100? Then one of 5000, as in the
      lab's tables of the laser power. Then its checklist (page Devices, *Try untested devices*)
- [ ] Wave plate: can it turn all the way round, or does a cable or a stop end it? *Measure* turns it forwards by more than a whole wave of the light, on rig 2 about
      230000 counts, further than the lab's tables go (160000 to 255000)
- [ ] Wave plate: *Measure* on the Laser power page with the power meter, which finds the places with the least and the most light. Turn it to little light by hand before
- [ ] Wave plate, its controller off and on again: does pyRIS say that the places do not hold any more? By Iris the counter is then at 0, and Iris sets it to 200000
- [ ] Power at the sample: measure it on the Laser power page. Without it the program can only show and limit percent, not mW. The limit
      is 75 mW for now (`power.max_power_mw`)
- [ ] Power meter: a Thorlabs PM100D, most likely with the sensor S121C. Read the name on the sensor: `power_meter.sensor_max_mw` is 500 mW for
      the S121C, an S120C takes only 50 mW. Is it found (Thorlabs Optical Power Monitor installed, meter in the
      driver mode TLPM), and is the reading the one on its display?
- [ ] Size of a pixel and direction of the stage axes: press *Calibrate* in Settings, Stage, with cells
      or other structure in the image; it measures both. Compare the pixel size it writes into the log with a grid
- [ ] Play of the stage: the last part of a go-to (`stage.backlash_um`, now 10 µm) has to be longer. And does coarse z count
      right after a long way up and down? If not, a kept z is wrong by as much
- [ ] Power meter on Dev2/ai0 and the dark trigger on Dev2/ai8: are they used?
- [x] Piezo amplitude: 9 V since 2026-12-28, as on rig2-2p. With the steady movement and 4 layers this is at most 8.16 V, and the layers
      are 2.25 V apart. The LabVIEW program had 11 V: at most 9.97 V, 2.75 V apart

**To check with the real devices**

- [ ] Images: both scan directions in line (*Line offset* on the Acquire page, then into
      `digitizer.start_delay`), also when the offset is changed in live view, first line at the start of the frame, no lost frames
      over a long recording
- [ ] Shutter closes with Stop, at the end, and when the program is closed; PMTs off and power at 0 after closing
- [ ] Opto pulses with an oscilloscope and a power meter: first pulse at the right line, light only in the turn-round (from
      `digitizer.start_delay` and `scanner.turn_margin_us`), dark after Stop, after an error and when the program is closed; the
      mean power that the page shows
- [ ] Lists of Iris: do x, y and z count in the same direction in Iris and in pyRIS? Needed only for reading these lists; until it is entered, none is read.
      Nothing under the objective. In Iris, move one axis by a small step; note which way the stage goes and if its number gets larger. Close Iris (one
      program at a time can use the stage), move it the same way in pyRIS, and enter *same* or *opposite* in Settings, *Subject folder*.
      z may well be opposite: the settings of Iris have `stage.z.invert` True on this setup.
  - [ ] x
  - [ ] y
  - [ ] z (fine)
- [ ] A mouse on two setups: do both show the tissue the same way round, not mirrored? Places are converted from one to the other assuming this
- [ ] *Find reference* in real tissue: move the stage by a known way and compare. It was only tested on simulated tissue
- [ ] Zoom for the PSF: does the field get smaller in proportion to `scanner.resonant_amplitude_v` (8 x zoom is 0.56 V)? Compare the measured size of
      a pixel on the PSF page with that of the full field divided by the zoom, at zoom 4 and 8
- [ ] The two scan directions in line at that zoom: the phase of a resonant scanner can change with its amplitude (*Line offset*)
- [ ] Does the FPGA program make pixels of equal width along a line, or of equal time? With equal time they are narrower near the ends
- [ ] Fine z in steps of 0.5 µm: does it make even steps, and how much does its reading vary at rest?
- [ ] From which signal on is the digitizer cut off (the PSF page leaves out beads above 70 % of the 16 bit range)?
- [ ] Monitor flicker (`flicker:` in `rig.yaml`, from the settings file of Iris): the line really goes to the monitor, and high is lit; /Dev2/PFI2 gets one pulse per
      period without Iris, which connects PFI1 and PFI2 inside the board (if not: PFI1).
      The inverted one, for a projector, is port0/line9 (Shreyas, 2026-12-23).
      Times: 12, 30, 37, 27 µs in one of them only fit an 8 kHz scanner, so pyRIS calculates them. With a photodiode or an oscilloscope: dark while pixels are recorded, the same brightness with
      and without a scan, lit after the program was closed. Not while Iris runs its flicker: both would use counter 2 and the same line
- [ ] `load_bin` and `readini` read a new recording
- [ ] Auxiliary program: it reads the stack ID from `TempData\ExpIDlocal\ExpID.txt` now; pyRIS writes
      it into the shared folder of the Main (docs/setups-and-devices.md), and takes stack IDs from the lab's new folder

- [ ] `stack_id_folder`: `StackIDs` on the lab's NAS. It is empty (2026-12-23), the first number is 350000. Enter it in the lab's private settings when the full setup
      passed its tests; until then pyRIS uses test numbers
- [ ] `scanner.resonant_start_ms` (500, a guess): how long the resonant scanner needs to swing fully when it is turned on
- [ ] `scanner.shutter_open_ms` (20, a guess): how long the blade needs to open and to close
- [ ] NI board: a digital line set by software (shutter) works while another line of the same port is clocked (opto pulses)
- [ ] MCM5000: a new target while an axis still moves is accepted
- [ ] MCM5000: does it still count from the same zero after it was off? If not, saved places and `min`/`max` are wrong by as much
- [ ] MCM5000: movement that pyRIS did not order stops the stage (`stage.unexpected_um`, 10 µm). By how much does it overshoot, and how much
      do readings vary? Try it with the control box, with the objective off

**Not in the program yet**

- [ ] Monitor flicker together with opto pulses: the NI board has only one timing for digital outputs, so pyRIS refuses it. Iris has a variant
      for it (`monitor_flickerer_optoctrl.vi`, a second line `monitor.flickerer.DO2`), whose code was not readable
- [ ] Monitor flicker: the monitor turned dark by an external signal, with a probability and for a set time (`monitor.flickerer.dark.trigger`)
- [ ] A scan head for the opto laser (none now). The page, the plan, the files and the simulated scanner know it
      (`hardware.opto_scan_head: true`); its driver is not written. The calibration to the two-photon field is, but was only tried in the
      simulation: with the real one, find power and time per spot on a fluorescent slide, then *Check aim* at three depths.
      Specification, Two-photon engine, *A scan head for the opto laser*
- [ ] Imaging regions that are not in the middle of a line (x): the FPGA driver refuses them until the scan direction is checked

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] Photoconversion: `Dev2/port0/line7` of the auxiliary computer (`ccls.trigger_line`), so it is controlled on the Stim page of `rig4-2p-aux`; open points there.
      Violet light also reaches the detectors: is there a shutter, or are the PMTs off while it is on?
- [ ] Opto: stays on the auxiliary computer (`rig4-2p-aux`), where it is now controlled on the Stim page. Better on the scanner's board only if single pulses
      have to begin at a known line of a frame (`hardware.opto_from: imaging`, see above)
- [ ] ECT and TMS: no line in the LabVIEW settings of this setup, so both are **placeholders** ("line not set", never driven). Recommended: `rig4-2p-aux`
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux
- [ ] The scanner's board cannot play ECT, TMS, DBS or transcranial pulses in pyRIS: these modules are refused if they are set to the imaging
      computer. To be written only if a setup needs it

## Piezo, rig4-2p

Controller: Physik Instrumente E-665 (confirmed, 2026-12-28). Piezo: most likely P-726, as in the lab's papers ([2022](https://doi.org/10.7554/eLife.71476), [2025](https://doi.org/10.7554/eLife.104914), [2026](https://doi.org/10.7554/eLife.110827)).
In pyRIS: amplitude 9 V since 2026-12-28 (before: 11 V) with 4 layers, 2.25 V apart, about 16 µm; this uses 7.1 µm per volt, an estimate from a note in Iris of 2015 (`piezo.um_per_v_estimate`). pyRIS only shows it as an estimate; recordings say "not measured". By the manual of the E-665 it would be 10 with servo on and a P-726. The layers should be 15 µm apart, as in the papers.

Movement: Iris moves the piezo steadily through all layers and back within the last 150 lines (`AO_LineFrame.vi`). pyRIS does the same since 2026-12-26.

- [ ] Photo of the label on the piezo (model, serial number)
- [ ] Photo of the label and of the front of the controller, with its switches
- [ ] Note where the switch *SERVO* on the front stands (on or off), and where the knob *DC-OFFSET* stands. The knob adds up to 10 V to what pyRIS sends, so the limits in pyRIS hold only with the knob at 0. If it is not at 0: first find out why, because the present recordings may count on it
- [ ] With **nothing under the objective**: one layer, raise the offset by 0.5 V. Does the objective go deeper or higher? Enter it (`piezo.more_volts`)
- [ ] With a thin layer of beads: focus, change the offset by 1 V, turn fine z until it is sharp again. The way of fine z is the µm per volt (`piezo.um_per_v`); do it at 1, 5 and 8 V
- [ ] If the layers are then not 15 µm apart: decide which distance is wanted. Amplitude = volts between layers x number of layers
- [ ] Only 0 to 10 V are ever sent (`piezo.limit_v`). Iris went back to this [in 2015](https://sourceforge.net/p/iris-scanning/code/259/), because the piezo bears -2 to 12 V only for short periods
- [ ] Is the socket *Sensor monitor* of the controller free? It gives the measured position; pyRIS could read it later and notice an obstruction

Not certain (the entries above settle most of it):
- **µm per volt.** 7.1 rests on one note in Iris (r253, 2015), "around 75 um between layer 1 and 4", and on the reading that the amplitude was 14 V then. With the other reading it is about 6.5; with servo on and a P-726 it is 10. So the layers may be 14.6 to 22.5 µm apart (2.25 V between them).
- **The piezo itself.** P-726 comes from the papers, which do not say which rig they used. Iris also names a PIFOC 725.4CD, with another travel.
- **Direction, servo and DC-OFFSET.** In none of the papers, Iris files or manuals.
- **Distance of the layers.** 15 µm in most of the papers, about 40 µm in one (2022).
- **Amplitude.** 9 V as on rig2-2p; the LabVIEW program had 11 V (settings file of 2026-12-23), the newest Iris file on SourceForge has 8 V with 1 layer (r276, 2019).
