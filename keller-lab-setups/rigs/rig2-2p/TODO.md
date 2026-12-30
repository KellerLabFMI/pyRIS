# rig2-2p: to do

The two-photon engine and its window work with simulated devices. The drivers for the real ones are written from the
lab's present program (Iris) and from manuals; **none of them has run on hardware yet**. What the program does not know it
refuses to guess: the device then stays "not found", with the missing setting in words.

**Before the first real recording**

- [ ] `mouse_folder`: replace the dummy (`data/mice_dummy_server` in `rig.yaml`, a folder on this PC) by the real folder with the mice on the NAS, in the
      lab's private settings. It has one folder per user, and in it one per mouse. Until then places, ROIs and reference images are only on this PC,
      and the window warns of it. First delete the mice that were only made for trying, in `data/mice`: everything in there is copied to the NAS

**To confirm**

- [ ] **Names of the NI boards.** NI MAX on this PC (26 December 2026) shows Dev1: PCIe-6363, Dev2: USB-6001, Dev3: USB-6001 with a red mark (usually a board that is entered but not found), and a
      chassis PXIe-1073 whose modules are not known yet. `rig.yaml` has the names of the settings file of May 2020: scanner on Dev2, PMTs on Dev3. A USB-6001 cannot be the scanner's board: it has 2
      analog outputs, port0 ends at line7, and its digital lines have no clock. Most likely the names moved by one, so that the scanner is on **Dev1** and the PMTs are on **Dev2**. Not
      confirmed: unfold `PXIChassis1` in NI MAX (a PXIe board may be the scanner's), and read `Dev` in the settings file that Iris uses now. Then change `scanner.device`,
      `flicker.clock_in` and `detectors` in `rig.yaml`. Until then every *Dev2* and *Dev3* of this PC in this list is the old name
- [ ] **Connector panels** (photo of 26 December 2026): two BNC-2090A, both with the label *2PI Dev1*. Together they fit to one PCIe-6363, upper panel = connector 0, lower panel = connector 1. On the lower one
      NI's labels mean other lines: AO0 is ao2, AO1 is ao3, P0.0 to P0.7 are port0/line8 to line15, PFI0 is port0/line16 (PFI0 is told so by NI's forum; check the others with NI's pinout).

      | Seen on the photo | Fits to |
      |---|---|
      | Upper AO0: cable; upper AO1: free | y galvo on ao0 |
      | Lower AO0 and AO1: a cable each, one with the label *PIEZO* | amplitude of the resonant scanner on ao2, piezo on ao3 |
      | Upper panel: red wires from USER1 to PFI1 and from PFI2 to USER2 (by position, not readable), with cables at both USER sockets | line pulses on PFI1 and PFI2 |
      | Lower panel: three wires side by side at P0.1 to P0.3 or P0.2 to P0.4 | flicker on line10, line11 and line12 |
      | Lower panel: cable *SHT* at USER2, and its PFI0 socket is free | **does not fit**: `shutter_line` is line16. Where does the wire of USER2 go? |

      Needed: photos from close by of both green terminal strips, with the black tape at their right ends lifted, and of the sockets AO0, AO1, PFI0, USER1 and USER2 of both panels
- [ ] Resonant scanner: 12 kHz (follows from the 60 Hz frame rate that was given). Compare the rate with the real line trigger
      (`scan.resonance_hz`)
- [ ] Imaging laser: Mai Tai or InSight. Either is found by itself, only its port is needed (`imaging_laser.com_port`)
- [ ] Laser power: rotation stage with half-wave plate (`hardware.power: waveplate`) or Pockels cell (`pockels-cell`)
- [ ] Opto laser: its answer to `*IDN?` has to contain 637 (`devices/obis-637.yaml`), and its TTL input has to be in use
- [x] Opto laser: no scan head, it lights the whole field (2026-12-24)
- [x] Opto trigger: stays where it is, on the board of the auxiliary computer (`hardware.opto_from: aux`, 2026-12-24): `Dev2/ao0` of
      **that computer**, a second one on `Dev2/ao1` (`rms.AO_opto`, `rms.AO_opto2` in its settings file of March 2026). Not the Dev2 of this PC, whose ao0 is the y galvo.
      The gate that keeps its light out of the pixels is there already, as far as is known. The items about opto pulses from the scanner's board below only
      matter if the line is moved to it (`imaging`); its `ao1` is in neither the settings file of Iris nor `rig.yaml`
- [ ] **Confirm the second flicker line**, `Dev2/port0/line12` of this PC (`flicker.second_line`). It is `monitor.flickerer.DO2` in the settings file of
      Iris of May 2020, which does not say what it is for; most likely it is the gate of the opto laser. Is it still in the settings file on
      the PC, and does the cable go to the laser's gate?
- [ ] With an oscilloscope at the laser's TTL input, while the auxiliary computer gives a long pulse: light only in the turn-round with *Flicker*
      and with *Dark*. Is high = light allowed? Without either of them pyRIS leaves the line high, so the gate is open all the time, and before the first use
      of the flicker it does not touch the line
- [ ] Power of the opto laser: pyRIS neither sets nor records it now. Which program does?
- [ ] Filters: primary dichroic, infrared blocker, splitter and emission filters of the PMTs, on the Optics page (now an example).
      Methods of the lab's papers (for example [eLife 85111](https://doi.org/10.7554/eLife.85111)) name a Chroma ZT775sp-2p, a Semrock F38-555SG,
      525/50 and 607/70: are they in this microscope? 607/70 (572 to 642 nm) would let light of a 637 nm laser through.
      Also where the opto laser is coupled in
- [ ] Windows name of the PC into `rig.computers` in the lab's private settings
- [ ] Lines and ports in `rig.yaml` are still those of the old settings file

**Opto laser: cable and lines** (told on 26 December 2026: the cable is probably not connected now)

In the LabVIEW programs the light is given by the **auxiliary computer** (Aux), not by this one. The settings file of its programs (March 2026) has `rms.AO_opto` = `Dev2/ao0`
and `rms.AO_opto2` = `Dev2/ao1`; its Dev2 is a PCIe-6321 (NI MAX, 26 December 2026), which has exactly these two analog outputs. The programs of `Optogenetics`, `Project_AxA` and `Project_CAT` use
them. The settings of Iris on this computer name no opto output, only a second flicker line, `Dev2/port0/line12`, most likely the gate. So pulses come from the Aux computer, and at most the gate from here.

- [ ] Follow the cable with the label *OPTO*. On the photo it is in the top row of the unlabelled panel with numbered sockets above the two *2PI Dev1* panels, by position socket 8. That panel is no NI
      connector: its terminals 1 to 16 are wired on, some by green wires to the digital lines (P0) of the upper *2PI Dev1* panel. Which terminal belongs to the *OPTO* socket, and where does its wire go?
      If to a digital line of this computer, it is the gate and not the pulses
- [ ] Where is its other end: at the laser (TTL or analog input?), or loose?
- [ ] Is the laser itself connected and switched on: its USB or serial cable, key, interlock, fibre to the microscope?
- [ ] Connect `Dev2/ao0` of the Aux computer to the input of the laser that the programs used. TTL or analog modulation? An analog input makes less light below 5 V
- [ ] Is `Dev2/ao1` a second laser, or an LED? One label in that settings file is `Opto_led`
- [ ] The same file also has `Dev2/ao0` for `vr.velM_scaling`, of another program. It must not run together with opto
- [ ] Copy of the opto signal to an input of the auxiliary recorder (`rms.opto_channel` is 7 there; `rms.AI_opto_trigger` is on Dev4, which is no longer in the computer)
- [ ] Before the light goes to an animal: pulse from the Aux computer, with an oscilloscope at the laser's input and a power meter at the objective; dark after Stop and when the program is closed

**To find out or measure**

- [ ] FPGA (PXIe-7965R with NI 5772): path of the bitfile, and whether its licence (CC BY-SA 3.0) and authors allow its use here.
      Is it still the one of Iris r289 (June 2020)? The program compares its signature. If it is a newer one: a new signature, and
      check packing, samples per pixel, start-up delay and filter in `devices/` against its source
- [ ] FPGA: packing, samples per pixel, start-up delay and filter were read from the source of Iris (`Drivers/FPGA/5772_DFT_2ch.vi` and
      `D_FPGA_5772_2ch.vi`), not measured. First test with the laser shutter closed: 750 pixels should take 15 µs of a line
- [ ] Terminal of the NI board that gets the line pulses (`scanner.line_clock_in`). Iris names /Dev2/PFI1 and
      /Dev2/PFI2 and connects one to the other; which one clocks the galvo was not settled from its code
- [ ] `digitizer.dark_ms` in `devices/ni5772-7965r.yaml`: when does its first frame come? Until then the beam must not stand on one line; rig4 has 100
- [ ] Volts of the y galvo at the first and last line (`scanner.galvo_v`; the settings file only has an amplitude of 3.5) and
      the lines it needs to fly back (`scan.flyback_lines`)
- [ ] Opto pulses: a hardware timed digital line of the scanner's board to the TTL input of the OBIS (`scanner.opto_line`), and two
      free counters (`scanner.opto_counters`) for light in the turn-round only. Present flicker unit: Dev2,
      counter 2, lines 10 to 12; the present auxiliary program gives its opto signal on Dev2/ao0
- [ ] **MCM5000: the control box and this PC can both move the stage.** They do not share one RS232 line, as was written here before: the PC is
      connected with a USB cable (2026-12-29). What the controller does if both order a move at once is not known, and the commands have no checksum. pyRIS
      therefore never moves the stage (`stage.shared_line: true`) and only shows its position (`stage.read_while_locked: true`). In the lab's present program do not move
      it while somebody uses the box. To be found out before `shared_line: false`: what happens if both send, and where the cable in the socket *Control Box* of the
      MCM5000 leads. This was seen on photos of one MCM5000, and which rig it belongs to is not noted: look whether the one here is connected in the same way
- [ ] MCM5000: for each axis the motor number, counts and steps per µm (rotation: per degree), direction and allowed travel
      (`stage.axes`), with Settings, *Stage x, y, rotation* and *Stage z*, *Measure by moving it by hand*. Try the direction of z first, with small steps and nothing under the objective
      Motors, from their labels (2026-12-26): three Lin Engineering 4418S-51D-02RO, 1 A (likely x, y, fine z), one 5718L-01P-RO, 2.8 A (likely coarse z), one Lin
      Engineering motor on a 7:1 gearbox, label not readable (likely the rotation). Both types have 200 full steps per turn. The numbers per µm, in Iris and the
      same in Thorlabs' own program: x and y 2 counts of the encoder and 25.6 steps, fine z 10 and 25.6. z series that Iris recorded fit: fine z arrives within about 0.1 µm.
      Rotation, per degree: 873 counts in both, and 23728.1 steps as at Thorlabs (Iris: 23571). Not entered: coarse z, 1 count and 5 steps per µm in Iris; Thorlabs has none.
      Direction: *Up* in Iris makes the number of fine z larger on both rigs, in pyRIS larger is deeper, so `invert: true` is entered. To be confirmed before
      pyRIS moves it: with the objective up, the number of *Fine* z in pyRIS gets smaller
- [ ] MCM5000, zero of the controller: x and y need a travel that begins at least 2 mm from it, and for fine z it has to lie at least 2 mm deeper than the travel. If not, set
      the zero at one end of the axis (fine z: the deepest place that is safe) and measure the travel again
- [ ] MCM5000: how fast do x, y and fine z go when pyRIS or Iris orders a move of a few mm? pyRIS counts on less than about 6 mm/s to notice a new zero in time (Thorlabs' program sets 5.8 mm/s)
- [ ] MCM5000, with the objective far away from everything: set a new zero at the controller while an axis moves. Does it go on, or stop?
- [ ] Rotation: which way does the number grow, and do 10 degrees arrive as 10 degrees?
- [ ] Rotation stage: counts per degree and the angle with the least light (`power.zero_deg`); whether it finds its zero again
      after it was switched off
- [ ] Power at the sample: measure it on the Laser power page. Without it the program can only show and limit percent, not mW. The limit
      is 75 mW for now (`power.max_power_mw`)
- [ ] Power meter: a Thorlabs PM100D, most likely with the sensor S121C. Read the name on the sensor: `power_meter.sensor_max_mw` is 500 mW for
      the S121C, an S120C takes only 50 mW. Is it found (Thorlabs Optical Power Monitor installed, meter in the
      driver mode TLPM), and is the reading the one on its display?
- [ ] Size of a pixel and direction of the stage axes: press *Calibrate* in Settings, Stage, with cells
      or other structure in the image; it measures both. Compare the pixel size it writes into the log with a grid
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
- [ ] Lists of Iris: do x, y and z count in the same direction in Iris and in pyRIS? Needed only for reading these lists; until it is entered, none is read.
      Nothing under the objective. In Iris, move one axis by a small step; note which way the stage goes and if its number gets larger. Close Iris (one
      program at a time can use the stage), move it the same way in pyRIS, and enter *same* or *opposite* in Settings, *Subject folder*.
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
      The times 9, 18, 23, 20 µs are those of Iris; its shift of 0 before them was left out. With a photodiode or an oscilloscope: dark while pixels are recorded, the same brightness with
      and without a scan, lit after the program was closed. Not while Iris runs its flicker: both would use counter 2 and the same line
- [ ] `load_bin` and `readini` read a new recording
- [ ] Auxiliary program: it reads the stack ID from `ExpIDlocal\ExpID.txt` now; pyRIS writes
      it into the shared folder of the Main (docs/setups-and-devices.md), and takes stack IDs from the lab's new folder

- [ ] `scanner.resonant_start_ms` (500, a guess): how long the resonant scanner needs to swing fully, before the shutter opens
- [ ] `scanner.shutter_open_ms` (20, a guess): how long the blade needs to open and to close
- [ ] NI board: a digital line set by software (shutter) works while another line of the same port is clocked (opto pulses)
- [ ] MCM5000: a new target while an axis still moves is accepted
- [ ] MCM5000: does it still count from the same zero after it was off? If not, saved places and `min`/`max` are wrong by as much
- [ ] MCM5000: movement that pyRIS did not order stops the stage (`stage.unexpected_um`, 10 µm). By how much does it overshoot, and how much
      do readings vary? Try it with the control box, with the objective off

**Not in the program yet**

- [ ] Monitor flicker together with opto pulses: the NI board has only one timing for digital outputs, so pyRIS refuses it. This only
      matters with `opto_from: imaging`; pulses of the auxiliary computer go through the gate (`flicker.second_line`)
- [ ] Monitor flicker: the monitor turned dark by an external signal, with a probability and for a set time (`monitor.flickerer.dark.trigger`)
- [ ] A scan head for the opto laser (none now). The page, the plan, the files and the simulated scanner know it
      (`hardware.opto_scan_head: true`); its driver is not written. The calibration to the two-photon field is, but was only tried in the
      simulation: with the real one, find power and time per spot on a fluorescent slide, then *Check aim* at three depths.
      Specification, Two-photon engine, *A scan head for the opto laser*
- [ ] Imaging regions that are not in the middle of a line (x): the FPGA driver refuses them until the scan direction is checked

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] Opto: stays on the auxiliary computer (`Dev2/ao0`, second output `Dev2/ao1`; the settings
      file of 2024 still says `Dev1/ao3`: confirm). Better on the scanner's board only if single pulses have to begin at a known
      line of a frame (`hardware.opto_from: imaging`, see above). pyRIS knows one opto line per computer: is the second one used?
- [ ] ECT: the settings file only names a recorded channel (`ECTstim`), no output. The lab book says that the air puff line was used for it. **Placeholder**:
      give it a line of its own on the auxiliary computer
- [ ] TMS: no line, **placeholder**. Recommended: the auxiliary computer. Its pulses were recorded in the channel `ECTstim`: use a channel of its own
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux
- [ ] The start trigger is named on `/Dev1/PFI0`, the opto line on Dev2. pyRIS needs both on one board: bring the start trigger to a PFI input of Dev2
- [ ] The scanner's board cannot play ECT, TMS, DBS or transcranial pulses in pyRIS: these modules are refused if they are set to the imaging
      computer. To be written only if a setup needs it
- [ ] The auxiliary computer has no auxiliary recorder in pyRIS yet (like that of `rig4-2p-aux`): it is needed before its Stim page can be used
- [ ] Sound: on which computer is the sound card (NI PCI-6738, amplifier TDT SA1, speaker TDT MF1)? The LabVIEW programs name `Dev4/ao14`,
      but no setup. **Placeholder** until then. It needs a start trigger on a PFI input of the card (`sound_out.start_in`)
- [ ] Sound: volts of each tone at the wanted level. The calibration tables (`FIR_tonotopy.csv`, 2022) have three levels, but do not say which. Calibrate with the
      microphone (PCB 378C01), and set `sound_out.highest_v` to what amplifier and speaker take
- [ ] Sound: T junction from the sound output to an input of the auxiliary recorder (which one?). At 1000 samples per second 4, 8, 16 and 32 kHz can look like a flat
      line there: another rate, for example 1100 Hz, shows when a sound was on

## Piezo, rig2-2p

Controller: Physik Instrumente E-665 (confirmed, 2026-12-28). Piezo: most likely P-726, as in the lab's papers ([2022](https://doi.org/10.7554/eLife.71476), [2025](https://doi.org/10.7554/eLife.104914), [2026](https://doi.org/10.7554/eLife.110827)).
In pyRIS (values of Iris): amplitude 9 V with 4 layers, 2.25 V apart, about 16 µm; this uses 7.1 µm per volt, an estimate from a note in Iris of 2015 (`piezo.um_per_v_estimate`). pyRIS only shows it as an estimate; recordings say "not measured". By the manual of the E-665 it would be 10 with servo on and a P-726. The layers should be 15 µm apart, as in the papers.

- [ ] pyRIS takes the amplitude of the present program (9 V) as that of rig 4 does: the volts of a steady movement over one whole round of layers. Is it the same here? It has no offset
- [ ] Photo of the label on the piezo (model, serial number)
- [ ] Photo of the label and of the front of the controller, with its switches
- [ ] Note where the switch *SERVO* on the front stands (on or off), and where the knob *DC-OFFSET* stands. The knob adds up to 10 V to what pyRIS sends, so the limits in pyRIS hold only with the knob at 0. If it is not at 0: first find out why, because the present recordings may count on it
- [ ] With **nothing under the objective**: one layer, raise the offset by 0.5 V. Does the objective go deeper or higher? Enter it (`piezo.more_volts`)
- [ ] With a thin layer of beads: focus, change the offset by 1 V, turn fine z until it is sharp again. The way of fine z is the µm per volt (`piezo.um_per_v`); do it at 1, 5 and 8 V
- [ ] If the layers are then not 15 µm apart: decide which distance is wanted. Amplitude = volts between layers x number of layers
- [ ] Only 0 to 10 V are ever sent (`piezo.limit_v`). Iris went back to this [in 2015](https://sourceforge.net/p/iris-scanning/code/259/), because the piezo bears -2 to 12 V only for short periods
- [ ] Is the socket *Sensor monitor* of the controller free? It gives the measured position; pyRIS could read it later and notice an obstruction

Not certain (the entries above settle most of it):
- **µm per volt.** 7.1 rests on one note in Iris (r253, 2015), "around 75 um between layer 1 and 4", and on the reading that the amplitude was 14 V then. With the other reading it is about 6.5; with servo on and a P-726 it is 10. So the layers may be 15 to 22.5 µm apart (2.25 V between them).
- **The piezo itself.** P-726 comes from the papers, which do not say which rig they used. Iris also names a PIFOC 725.4CD, with another travel.
- **Direction, servo and DC-OFFSET.** In none of the papers, Iris files or manuals.
- **Distance of the layers.** 15 µm in most of the papers, about 40 µm in one (2022).
- **Amplitude.** 9 V with 4 layers is from the newest Iris file (r288, 2020). A newer file on the rig PC was not seen.
