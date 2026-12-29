# rig1-wf-2c: to do

Two pco.edge 4.2 CL, LED 470 and LED 565, NI board. The software was built for this setup, but so far it has only run with simulated devices. The numbers are those of section 9 in `docs/specification.md`.

**Wiring: now, and planned for pyRIS** (now: settings file of the LabVIEW program, March 2026)

Decided on 24 December 2026: the LEDs leave the Arduino for the NI board, and LED 565 (Solis 565D) takes the line of the 561 nm laser
shutter. The lines of LED 470 and of the camera triggers are a proposal.

The 561 nm laser is in `devices/cobolt-561.yaml`, in case it comes back: its power goes over a COM port, and its physical shutter needs a
TTL line of its own. Measure the opening and closing time of the shutter and enter them (`laser.shutter_open_ms`, `shutter_close_ms`).

| Line | Now | Planned (`rig.yaml`) |
|---|---|---|
| Dev1/port0/line0 | output, start signal of a recording (`loSt.trigger_line`) | pyRIS start trigger out: the same signal, sent by pyRIS |
| Dev1/port0/line1 | shutter of the 561 nm laser (`wid.561laser_shutter`) | LED 565 |
| Dev1/port0/line2 | **input**, the shutter signal that starts a recording (`wid.trigger`) | LED 470 |
| Dev1/port0/line3 | not in the settings file: check | trigger of camera 1 (ch525) |
| Dev1/port0/line4 | not in the settings file: check | trigger of camera 2 (ch610) |
| Dev1/port0/line5 | not in the settings file: check | acquisition active |
| Dev1/port0/line7 | LED on before a recording (`wid.pre_recording_LEDon`) | not used |
| Dev2/PFI1 | source of that trigger (`wid.trigger_source`) | not used |

The LEDs are on an Arduino on COM5 now (its sketch has 470 nm on pin 3 and 565 nm on pin 7).

**Before the first start with hardware**

- [ ] Unplug the shutter signal from line2, and the 561 nm laser shutter from line1. pyRIS sets all lines of port0 as outputs, also those it
  does not use: nothing that sends a signal may stay plugged into port0
- [ ] LED 470 to line2, the TTL input of the DC22 (LED 565) to line1, camera triggers to line3 and line4
- [ ] pyRIS start trigger out: pyRIS sends it on line0, high during a recording, and the auxiliary recorder follows (told on 24 December 2026). The cable from
  line0 to line2 goes, the one to the auxiliary computer stays
- [ ] Copies of line2 (LED 470) and line1 (LED 565) to ai8 and ai9 of the auxiliary computer, which records them. Its own LED output for 470 nm
  must not stay plugged into the LED driver: [rig1-wf-2c-aux](../rig1-wf-2c-aux/TODO.md)
- [ ] `ready: true` in `rig.yaml` once it is rewired; until then only simulated devices
- [x] The settings file names two boards, Dev1 and Dev2. Both are PCIe-6363, which play port0 from a hardware clock (NI MAX, 26 December 2026). All planned lines fit on Dev1
- [ ] Dev2 has a red mark in NI MAX: usually a board that is entered but not found. pyRIS does not use it. Is it still in the computer? The LabVIEW program starts a
  recording from its PFI1
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings
- [ ] Check every line in `rig.yaml` (`leds`, `board`) against the cables
- [ ] `stack_id_folder`: the lab's folder on the NAS, in the lab's private settings
- [ ] Serial numbers of both cameras into `cameras` (channel ch525 first)
- [x] NI board model: PCIe-6363, in `devices/ni-pcie-6363.yaml`, so that a wrong board is refused
- [ ] The name the camera gives itself: does it contain "edge 4.2"? (otherwise change `match` in `devices/pco-edge-42-cl.yaml`)
- [ ] LED 565 (Thorlabs SOLIS-565D on a DC22): install Thorlabs' "DC22 and DC40" software 1.2, connect the DC22 over USB, its
  TTL input to `port0/line1`, close Thorlabs' program. pyRIS then sets TTL mode at 80 % at the start. Check with a real DC22:
  mode light on TTL, about 3.2 A shown on the Devices page, dark until the board switches it on, no flash at the start
- [x] Without galvos the digital outputs run on their own clock: the PCIe-6363 is an X series board, which has one (10)

**Filters** (Optics page, saved as `optics.yaml` here)

- [x] Main dichroic: Semrock FF395/495/610-Di01-25x36 (told on 27 December 2026; bands from the [data sheet](https://photonics.laser2000.co.uk/products/light-delivery-and-control/microscopy-filters/individual-filters/all-microscopy-filters/395-495-610-nm-brightline-triple-edge-standard-epi-fluorescence-dichroic-beamsplitter/))
- [ ] It reflects 570-596 nm, and at 565 nm it is on an edge that the data sheet does not give: import its measured curve
- [x] Excitation filter of LED 565: passes 553.8-581.2 nm (half maximum), measured with a spectrometer. Its part number is not known
- [ ] Excitation filter of LED 470, camera splitter, emission filters: still an example

**Measure on the rig**

- [ ] Test outputs, one after the other (11)
- [ ] pco: region with binning 2 and 4, real line time, trigger delay, shortest time between triggers (1)
- [ ] pco: pull the camera's data cable during a test recording. pyRIS should say within seconds that the camera sends no frames, and the file until then must be readable. The maker's package does not raise an error for it, so pyRIS sees only that no frames come
- [ ] pco: exposure output on an oscilloscope: high once for each image, for as long as the exposure (`exposure output` in the log at the start says which signal is set). Older firmware may not let pyRIS set it
- [ ] pco: temperature that the camera is set to, on the Devices page, against the one in the maker's program
- [ ] NI board: end pyRIS in the Task Manager during a test recording with the light blocked: LED lines, camera trigger and start trigger must go low
- [ ] NI board: is the first exposure edge found at its place (first sample of the counter at tick 0 or 1)? Wrong by one tick (10 µs) does no harm, but the log must not name unexpected exposures
- [ ] 100 kHz output without underflow while the PC is busy (2)
- [ ] LED rise and fall times against the 1 ms guard (3)
- [ ] Write speed of the data drive (6)
- [ ] Camera exposure outputs to PFI0 and PFI1, then `board.camera_exposure_in` (8)
- [ ] Does the auxiliary program see the 10 ms drop of the start trigger between files? (9)
- [ ] A long recording at full rate: no lost frames
- [ ] Same scene with the LabVIEW program: compare the `.wid` and `.wii` files (7)

**If the opto laser and the galvos come back** (taken out for now, December 2026)

- [ ] `opto: true` in `rig.yaml`; their settings are still there. The laser needs another line than line4 (camera 2)
- [ ] OBIS: found by itself on its USB port, digital modulation mode, commands (4)
- [ ] Galvo scale, limits, park position; then a calibration with the fluorescent slide (5)

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] ECT: `Dev1/port0/line7` of the **auxiliary computer** (`ECT_trig.DOout` in its LabVIEW settings). Recommended place: there, with the start trigger. Confirm
      the line, and that high fires the shock
- [ ] ECT: no line for the EEG relay is named here. **Placeholder**: does this setup have a relay, and on which line?
- [ ] TMS: `Dev1/port0/line0` of the auxiliary computer. This is only the default of `TMS_stim.vi`, not in a settings file. The newer
      rTMS programs (`rTMS_stim.vi`, `rTMS_sweep.vi`, `aiTBS.vi`) use `Dev1/ao3`, without saying on which setup. Confirm which line it is here. The auxiliary computer
      is enough, unless the pulses have to fall between frames: then a free line of the imaging board (port0 from line6 on), chosen on the Stim page
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux
- [ ] Opto is switched off on this setup (`hardware.opto`). If it comes back, it should be on the imaging board, with the galvos
- [ ] Is the start trigger of the recording on `/Dev1/PFI0` of the auxiliary computer's board (`rms.trigger_playback` in its LabVIEW settings)? Its edge starts
      the pulses there (`pulse_out.start_in`)
- [ ] The setup of the auxiliary computer is [rig1-wf-2c-aux](../rig1-wf-2c-aux/TODO.md): its inputs are entered; stack ID file and
      stimulation lines have to be confirmed before its Stim page can be used
