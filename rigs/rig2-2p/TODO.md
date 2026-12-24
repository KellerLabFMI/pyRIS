# rig2-2p: to do

The two-photon engine and its window work with simulated devices. The drivers for the real ones are written from the
lab's present program (Iris) and from manuals; **none of them has run on hardware yet**. What the program does not know it
refuses to guess: the device then stays "not found", with the missing setting in words.

**To confirm**

- [ ] Resonant scanner: 12 kHz (follows from the 60 Hz frame rate that was given). Compare the rate with the real line trigger
      (`scan.resonance_hz`)
- [ ] Imaging laser: Mai Tai or InSight. Either is found by itself, only its port is needed (`imaging_laser.com_port`)
- [ ] Laser power: rotation stage with half-wave plate (`hardware.power: waveplate`) or Pockels cell (`pockels-cell`)
- [ ] Opto laser: its answer to `*IDN?` has to contain 637 (`devices/obis-637.yaml`), and its TTL input has to be in use
- [x] Opto laser: no scan head, it lights the whole field (2026-12-24)
- [ ] Opto trigger, present wiring: it comes from the auxiliary computer, `Dev2/ao0` of **that computer** (`rms.AO_opto` in its settings file of
      March 2026; `rms.AO_opto2` is `Dev2/ao1`). Not the Dev2 of this PC, whose ao0 is the y galvo. To see on the setup: which of the two goes to
      the 637 nm laser? The same file gives `Dev2/ao0` to the gain of the visual flow as well (`vr.velM_scaling`)
- [ ] Opto trigger, proposed: from the board that runs the scan, because then pulses and images share one clock. `ao1` of this PC's Dev2 is in
      neither the settings file of Iris nor `rig.yaml`; an analog output is the one that can go together with the monitor flicker (#33). Before the cable is
      moved: nothing is plugged into ao1, the board has it, and 5 V suit the TTL input of the laser. Then a second cable from ao1 to the input on which
      the auxiliary recorder has the opto signal now, so that it stays in the `.lvd`. Until then `scanner.opto_line` stays empty
- [ ] Is opto also started by what the animal does (running, mismatch, virtual reality)? pyRIS only plays pulses at times planned before the
      recording. Once the cable is moved, the auxiliary computer cannot fire the laser any more; that would need an input of the scanner's board
      on which it asks for a pulse (not written)
- [ ] Where does `Dev2/port0/line12` of this PC go? Iris has it as a second output of its flicker (`monitor.flickerer.DO2`), used by the variant
      `monitor_flickerer_optoctrl.vi`. By that name it may already gate the opto laser to the turn-round; this is a guess. If so, keep that
      circuit in mind when the cable is moved
- [ ] Filters: primary dichroic, infrared blocker, splitter and emission filters of the PMTs, on the Optics page (now an example).
      Methods of the lab's papers (for example [eLife 85111](https://doi.org/10.7554/eLife.85111)) name a Chroma ZT775sp-2p, a Semrock F38-555SG,
      525/50 and 607/70: are they in this microscope? 607/70 (572 to 642 nm) would let light of a 637 nm laser through.
      Also where the opto laser is coupled in
- [ ] Windows name of the PC into `rig.computers` in the lab's private settings
- [ ] Lines and ports in `rig.yaml` are still those of the old settings file

**To find out or measure**

- [ ] FPGA (PXIe-7965R with NI 5772): path of the bitfile, and whether its licence (CC BY-SA 3.0) and authors allow its use here.
      Is it still the one of Iris r289 (June 2020)? The program compares its signature. If it is a newer one: a new signature, and
      check packing, samples per pixel, start-up delay and filter in `devices/` against its source
- [ ] FPGA: packing, samples per pixel, start-up delay and filter were read from the source of Iris (`Drivers/FPGA/5772_DFT_2ch.vi` and
      `D_FPGA_5772_2ch.vi`), not measured. First test with the laser shutter closed: 750 pixels should take 15 µs of a line
- [ ] Terminal of the NI board that gets the line pulses (`scanner.line_clock_in`). Iris names /Dev2/PFI1 and
      /Dev2/PFI2 and connects one to the other; which one clocks the galvo was not settled from its code
- [ ] Volts of the y galvo at the first and last line (`scanner.galvo_v`; the settings file only has an amplitude of 3.5) and
      the lines it needs to fly back (`scan.flyback_lines`)
- [ ] Opto pulses: a hardware timed digital line of the scanner's board to the TTL input of the OBIS (`scanner.opto_line`), and two
      free counters (`scanner.opto_counters`) for light in the turn-round only. Present flicker unit: Dev2,
      counter 2, lines 10 to 12; the present auxiliary program gives its opto signal on Dev2/ao0
- [ ] Piezo: µm per volt (`piezo.um_per_v`) and its limits (`piezo.limit_v`, now 0 to 10 V). Is the amplitude of the present
      program (9 V) the way from the first to the last layer, as pyRIS takes it? Its code does not say. It has no offset
- [ ] MCM5000: for each axis the motor number, counts per µm (rotation: per degree), direction and allowed travel
      (`stage.axes`). Try the direction of z first, with small steps and nothing under the objective
- [ ] Rotation stage: counts per degree and the angle with the least light (`power.zero_deg`); whether it finds its zero again
      after it was switched off
- [ ] Power at the sample: measure it on the Laser power page. Without it the program can only show and limit percent, not mW. The limit
      is 75 mW for now (`power.max_power_mw`)
- [ ] Power meter: a Thorlabs PM100D, most likely with the sensor S121C. Read the name on the sensor: `power_meter.sensor_max_mw` is 500 mW for
      the S121C, an S120C takes only 50 mW. Is it found (Thorlabs Optical Power Monitor installed, meter in the
      driver mode TLPM), and is the reading the one on its display?
- [ ] Size of a pixel and direction of the stage axes: press *Calibrate* on the Acquire page (load any ROIs with a reference
      image first), it measures both. Compare the pixel size it writes into the log with a grid
- [ ] Play of the stage: the last part of a go-to (`stage.backlash_um`, now 10 µm) has to be longer. And does coarse z count
      right after a long way up and down? If not, a kept z is wrong by as much

**To check with the real devices**

- [ ] Images: both scan directions in line (*Line offset* on the Acquire page, then into
      `digitizer.start_delay`), also when the offset is changed in live view, first line at the start of the frame, no lost frames
      over a long recording
- [ ] Shutter closes with Stop, at the end, and when the program is closed; PMTs off and power at 0 after closing
- [ ] Opto pulses with an oscilloscope and a power meter: first pulse at the right line, light only in the turn-round (from
      `digitizer.start_delay` and `scanner.turn_margin_us`), dark after Stop, after an error and when the program is closed; the
      mean power that the page shows
- [ ] *Find reference* in real tissue: move the stage by a known way and compare. It was only tested on simulated tissue
- [ ] Zoom for the PSF: does the field get smaller in proportion to `scanner.resonant_amplitude_v` (8 x zoom is 0.56 V)? Compare the measured size of
      a pixel on the PSF page with that of the full field divided by the zoom, at zoom 4 and 8
- [ ] The two scan directions in line at that zoom: the phase of a resonant scanner can change with its amplitude (*Line offset*)
- [ ] Does the FPGA program make pixels of equal width along a line, or of equal time? With equal time they are narrower near the ends
- [ ] Fine z in steps of 0.5 µm: does it make even steps, and how much does its reading vary at rest?
- [ ] From which signal on is the digitizer cut off (the PSF page leaves out beads above 70 % of the 16 bit range)?
- [ ] Monitor flicker (`flicker:` in `rig.yaml`, from the settings file of Iris): the line really goes to the monitor, and high is lit; /Dev2/PFI2 gets one pulse per
      period without Iris, which connects PFI1 and PFI2 inside the board (if not: PFI1).
      The times 9, 18, 23, 20 µs are those of Iris; its shift of 0 before them was left out. With a photodiode or an oscilloscope: dark while pixels are recorded, the same brightness with
      and without a scan, lit after the program was closed. Not while Iris runs its flicker: both would use counter 2 and the same line
- [ ] `load_bin` and `readini` read a new recording
- [ ] Auxiliary program: it reads the stack ID from `ExpIDlocal\ExpID.txt` now; pyRIS writes
      `current_stack_id_file` (json) and stack IDs from the lab's new folder

- [ ] `scanner.resonant_start_ms` (500, a guess): how long the resonant scanner needs to swing fully, before the shutter opens
- [ ] `scanner.shutter_open_ms` (20, a guess): how long the blade needs to open and to close
- [ ] NI board: a digital line set by software (shutter) works while another line of the same port is clocked (opto pulses)
- [ ] MCM5000: a new target while an axis still moves is accepted

**Not in the program yet**

- [ ] Monitor flicker together with opto pulses: the NI board has only one timing for digital outputs, so pyRIS refuses it. Iris has a variant
      for it (`monitor_flickerer_optoctrl.vi`, a second line `monitor.flickerer.DO2`), whose code was not readable
- [ ] Monitor flicker: the monitor turned dark by an external signal, with a probability and for a set time (`monitor.flickerer.dark.trigger`)
- [ ] A scan head for the opto laser (none now). The page, the plan, the files and the simulated scanner know it
      (`hardware.opto_scan_head: true`); its driver is not written. The calibration to the two-photon field is, but was only tried in the
      simulation: with the real one, find power and time per spot on a fluorescent slide, then *Check aim* at three depths.
      Specification, Two-photon engine, *A scan head for the opto laser*
- [ ] Imaging regions that are not in the middle of a line (x): the FPGA driver refuses them until the scan direction is checked
