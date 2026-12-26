# rig1-wf-1c-4x: to do

Widefield engine, four times on one computer: setups A, B, C and D, started together or one by one.

Known:

- Per setup: one pco.panda sCMOS camera, one NI board on USB, one LED 470 nm, one channel
- Each camera gets its own stack ID
- The computer (NI MAX, 26 December 2026): eight NI USB-6001, Dev1 to Dev8; four behaviour cameras DMK 22BUC03.
  SimDev1 in NI MAX is a simulated board and stands for no hardware

Present wiring, from the settings file of the LabVIEW program (GK_RIG01_PIX.ini in the Iris repository, confirmed on 24 December 2026;
until March 2026 its name was GK_RIG02_WID.ini). Boards and LED lines are entered in the `rig.yaml` files:

| Setup | Board | LED (`rms.led_shutter`) | Start signal to the auxiliary recorder | Playback trigger (input) | Virtual reality (outputs) |
|---|---|---|---|---|---|
| A | Dev1 | Dev1/port0/line1 | Dev1/port0/line0 | Dev1/PFI0 | Dev1/ao0, ao1; Dev2/ao0, ao1 |
| B | Dev3 | Dev3/port0/line1 | Dev3/port0/line0 | Dev3/PFI0 | Dev3/ao0, ao1; Dev4/ao0, ao1 |
| C | Dev5 | Dev5/port0/line1 | Dev5/port0/line0 | Dev5/PFI0 | Dev5/ao0, ao1; Dev6/ao0, ao1 |
| D | Dev7 | Dev7/port0/line1 | Dev7/port0/line0 | Dev7/PFI0 | Dev7/ao0, ao1; Dev8/ao0, ao1 |

To do:

- [ ] **VR controllers of the four setups:** [rig1-wf-1c-4x-aux](../rig1-wf-1c-4x-aux/TODO.md), one window with four independent controllers.
      Until its list is done LabVIEW does it
- [ ] **The camera runs without a trigger input** (told on 24 December 2026), so it runs at its own rate (`board.frames_started_by: camera`). The
      LED stays on during a recording, so nothing has to come back from the camera. Then only the computer's clock says when a frame was made. If
      the frames must be aligned to other signals: exposure output of the camera to a PFI input, entered as `board.camera_exposure_in`.
      The auxiliary recorder has this signal already (channel `CamExp`), so its trace gives the frame times too
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings
- [ ] pco.panda: 4.2 (entered), 4.2 bi or 26?
- [ ] Serial number of each camera into `A/rig.yaml` to `D/rig.yaml`. Without them the program does not start with hardware: nothing else tells the four apart
- [x] The NI boards are USB-6001 (NI MAX, 26 December 2026), which cannot play digital lines from a hardware clock. pyRIS sets the two lines of each setup by software (pull request 453): LED on
      during the recording, and the start signal, whose edges may come some milliseconds early or late; the auxiliary recorder has the true times. Two LEDs in turn would need a board with a clock
- [ ] **Is the memory enough for four cameras?** One full frame has 8.4 MB, so 40 Hz are 0.34 GB per second and camera, and what has to wait for the disk fills the memory quickly. Close other programs, use binning or a smaller
      region, or give the computer more memory (64 GB or more would be safe).
- [ ] NI boards: Dev1, Dev3, Dev5 and Dev7 are there. Do they belong to A, B, C and D at the cables too? In NI MAX, *Flash LED* or a line that is switched by hand shows it
- [ ] **pyRIS start trigger out**: pyRIS sends it on line0 of each board, high during a recording, and the auxiliary recorder follows (told on 24 December
      2026; `board.recording_trigger_line`). Check that the auxiliary recorder starts and ends with each of the four setups. Its line rises
      before the first frame, by a time that is not constant as long as the exposure output does not come to the board
- [ ] StartWidefieldExp.vi and VR_controller.vi must not run together with pyRIS (told on 24 December 2026): pyRIS takes all lines of port0
- [ ] Is a shutter or another program on lines that the settings file does not name?
- [ ] USB: four cameras at full frame and 40 Hz send 1.3 GB/s together. Each camera needs its own USB 3 controller, not only its own socket
- [ ] Disk: 1.3 GB/s is more than one drive of 1 GB/s writes. Use binning, a smaller region, a lower rate, or a folder on another drive for two of the setups
- [ ] LED: does line1 switch it directly (TTL), or a shutter in front of it (`led_shutter`)?
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now

**Virtual reality (page VR controller)**

- [x] Which computer has the boards of the four VR controllers? This one: Dev1 to Dev8 are all in it (NI MAX, 26 December 2026), as `vr` in `rig.yaml` says
- [ ] Which computer draws the eight displays? Not known; see [the list of the displays](../rig1-wf-1c-4x-aux/vr/TODO.md)
- [ ] Can one computer record four cameras and draw eight displays at the same time? Record all four with the pictures on, and compare lost frames and late pictures

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] ECT and TMS: no line in the LabVIEW settings of this setup, so both are **placeholders** ("line not set", never driven). They can be brought here:
      ECT to an auxiliary computer with the start trigger; TMS as well, or to the imaging board if its pulses have to fall between frames
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux
- [ ] On the imaging board these modules are not possible yet, because the camera runs at its own rate (issue #52). Until then: auxiliary computer
- [ ] The four setups start one by one or together: an auxiliary computer that stimulates needs the start trigger of the setup with that animal
      (line0 of Dev1, Dev3, Dev5 or Dev7) on a PFI input of its board, or one board for each
- [ ] The auxiliary computer has no auxiliary recorder in pyRIS yet (like that of `rig4-2p-aux`): it is needed before its Stim page can be used
