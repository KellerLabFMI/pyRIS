# rig1-wf-optostim: to do

Widefield engine, one camera with two light sources recorded in turn, and an opto laser with galvos.

Known:

- Camera: pco.edge 4.2 CLHS (Camera Link HS, fibre optic cable; confirmed 22 December 2026)
- Light: 470 nm and 530 nm
- Laser: Coherent OBIS, aimed by a Thorlabs galvo scan head
- The computer (NI MAX, 26 December 2026): NI USB-6001 Dev1, Dev2 and Dev3, USB-6211 Dev4, PCIe-6363 Dev6, no Dev5; behaviour cameras FLIR Blackfly S BFS-U3-16S2M and
  DMK 22BUC03
- One computer has everything, there is no Listener (told on 26 December 2026). Where a line below speaks of an auxiliary computer, it is the
  same computer

Present wiring, from the settings file of the LabVIEW program (GK_RIG01_STM.ini in the Iris repository, 7 December
2026; earlier GK_RIG01_BE1.ini):

| What | Line |
|---|---|
| LED (one line, no wavelength given) | Dev6/port0/line2 |
| Galvo X, Y | Dev2/ao0, Dev2/ao1 |
| Laser power, 0 to 5 V; 5 V is the power set in Coherent Connection | Dev3/ao0 |
| Laser trigger: analog output, and the input that reads it | Dev3/ao1, Dev3/ai0 |
| Exposure output of the camera (input) | Dev6/port0/line9 |
| Start signal of a recording (output), shutter signal that starts a recording (**input**) | Dev6/port0/line0, line1 |
| LED on before a recording (`wid.pre_recording_LEDon`) | Dev6/port0/line3 |
| Eye camera triggers | Dev6/port0/line6, line7 |
| Playback trigger (input) | Dev6/PFI0 |
| Virtual reality: visual flow, running, perturbation (outputs) | Dev6/ao0, ao1, ao3 |
| Fibre photometry on the same computer: OBIS 405 nm and 561 nm | Dev4/ao0, Dev4/ao1 |
| Arduino | COM5 |

To do:

- [ ] The fibre photometry on this computer (OBIS 405 and 561 nm, Newport 2151 detector) is a setup of its own, `rig1-wf-optostim-photometry`, with its
      own list. Is it still in use?
- [ ] **The camera runs without a trigger input** (told on 24 December 2026), so it runs at its own rate and its exposure output switches the
      LEDs (`board.frames_started_by: camera`). For this the exposure output must be on a PFI input of the board that has the LEDs.
      PFI1 of Dev6 is planned in `rig.yaml`, because PFI0 is the playback trigger: check that PFI1 is free
- [ ] **Opto stimulation and galvo calibration with this camera** (issue #52): both are refused in this mode for now, because their times are
      counted from the board's camera triggers. It needs a design of its own, together with the boards (below)
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings
- [ ] Laser: wavelength and highest power, then a file in `devices/` if it is not the OBIS 594. Until then the program refuses any other OBIS
- [ ] **One board for all.** pyRIS plays camera, LEDs, galvos and laser from one board; here they are on Dev2, Dev3 and Dev6. Several boards on one clock are not possible: a USB-6001
      (Dev2, Dev3) cannot take the clock of another board, and has none for its digital lines. So these cables have to move. **Proposal**, without buying anything:
      - Dev6 (PCIe-6363): galvo X on ao0, galvo Y on ao1, laser power on ao2, laser trigger on a line of port0, beside the LEDs
      - Dev2: visual flow on ao0, perturbation on ao1, playback trigger on PFI0; the rotary encoder stays on ai0
      - Dev3: running on ao0

      The signals of the VR controller are set by software, so a USB-6001 is enough for them; a playback runs there at up to 5000 samples per second.
      Until this is decided `rig.yaml` has the present lines
- [ ] pyRIS sets all lines of port0 as outputs: line1 and line9 of Dev6 are inputs now, so move their signals first. pyRIS's own default
      for LED 530 also meets a line in use: line3
- [ ] **pyRIS start trigger out**: pyRIS sends it on line0, high during a recording, and the auxiliary recorder follows (told on 24 December 2026;
      `board.recording_trigger_line`). StartWidefieldExp.vi must not run together with pyRIS
- [ ] The eye camera triggers are on line6 and line7: what sends them when pyRIS has all of port0?
- [ ] Laser power: how many mW is 5 V? Then `laser.analog_v_per_mw` and `analog_line`
- [ ] The laser is switched by an analog output now (Dev3/ao1). pyRIS switches it with a digital line (`board.laser_line`)
- [ ] Exposure output of the camera: move it from port0/line9 to the PFI input
- [ ] Galvo scan head: model, volts per degree, limits, park position outside the field of view
- [ ] Shutter: is there one, on which line?
- [ ] Serial number of the camera
- [ ] File suffix of the 530 nm channel: `ch610` was chosen here, as for the red channel of rig1-wf-2c
- [ ] One emission filter for both channels: does it pass both emissions?
- [ ] Galvo calibration with the fluorescent slide
- [ ] Measure the laser power at the sample for a few settings
- [ ] LEDs: is port0/line2 the 470 or the 530 nm one, and what switches the other (the Arduino on COM5?); highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [x] **NI boards: exact models of Dev2, Dev3 and Dev6**: USB-6001, USB-6001 and PCIe-6363. The three cannot share one clock (see "One board for all")
- [ ] Dev1 (USB-6001) is not in the LabVIEW settings: what is connected to it?
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] Photoconversion: this setup has the laser with mirrors of the LabVIEW program (`cameraControlledLaserStim_photoConversion.vi`), but on two boards of the
      imaging computer: mirrors Dev2/ao0 and ao1, laser trigger Dev3/ao1, power Dev3/ao0. pyRIS needs all lines on one board, and light at events needs
      the inputs of the auxiliary recorder. So it is a **placeholder** on the auxiliary computer: bring the three lines to its board, then enter them
- [ ] Photoconversion: is the OBIS 405 nm (`Dev4/ao0`, now fibre photometry) the laser for it, and does it go through the mirrors? Power at the brain; in the lab's
      paper (O'Toole, Oyibo and Keller 2023) 100 mW, spot of 3 mm, 1 s of light
- [ ] Photoconversion: volts of the two places. The LabVIEW program had them from clicks in the camera image; pyRIS takes them as numbers for now
- [ ] Opto: on the imaging computer, where it has to be (aimed by galvos, in time with the frames). Not possible in pyRIS yet: issue #52
- [ ] ECT and TMS: no line in the LabVIEW settings of this setup, so both are **placeholders** ("line not set", never driven). They can be brought here:
      ECT to an auxiliary computer with the start trigger; TMS as well, or to the imaging board if its pulses have to fall between frames
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux
- [ ] On the imaging board these modules are not possible yet, because the camera runs at its own rate (issue #52). Until then: auxiliary computer
- [ ] Is the start trigger of the recording on a PFI input of the auxiliary computer's board (which one?)? Its edge starts
      the pulses there (`pulse_out.start_in`)
- [ ] The auxiliary computer has no auxiliary recorder in pyRIS yet (like that of `rig4-2p-aux`): its inputs, stack ID file and stimulation lines have to be entered before
      its Stim page can be used
- [ ] Sound: on which computer is the sound card (NI PCI-6738, amplifier TDT SA1, speaker TDT MF1)? The LabVIEW programs name `Dev4/ao14`,
      but no setup. Not in this one: here Dev4 is a USB-6211
      with the lasers of the fibre photometry. **Placeholder** until then. It needs a start trigger on a PFI input of the card (`sound_out.start_in`)
- [ ] Sound: volts of each tone at the wanted level. The calibration tables (`FIR_tonotopy.csv`, 2022) have three levels, but do not say which. Calibrate with the
      microphone (PCB 378C01), and set `sound_out.highest_v` to what amplifier and speaker take
- [ ] Sound: T junction from the sound output to an input of the auxiliary recorder (which one?). At 1000 samples per second 4, 8, 16 and 32 kHz can look like a flat
      line there: another rate, for example 1100 Hz, shows when a sound was on
