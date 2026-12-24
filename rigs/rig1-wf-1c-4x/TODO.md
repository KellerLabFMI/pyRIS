# rig1-wf-1c-4x: to do

Widefield engine, four times on one computer: setups A, B, C and D, started together or one by one.

Known:

- Per setup: one pco.panda sCMOS camera, one NI board on USB, one LED 470 nm, one channel
- Each camera gets its own stack ID

Present wiring, from the settings file of the LabVIEW program (GK_RIG01_PIX.ini in the Iris repository, confirmed on 24 December 2026;
until March 2026 its name was GK_RIG02_WID.ini). Boards and LED lines are entered in the `rig.yaml` files:

| Setup | Board | LED (`rms.led_shutter`) | Start signal to the auxiliary recorder | Playback trigger (input) | Virtual reality (outputs) |
|---|---|---|---|---|---|
| A | Dev1 | Dev1/port0/line1 | Dev1/port0/line0 | Dev1/PFI0 | Dev1/ao0, ao1; Dev2/ao0, ao1 |
| B | Dev3 | Dev3/port0/line1 | Dev3/port0/line0 | Dev3/PFI0 | Dev3/ao0, ao1; Dev4/ao0, ao1 |
| C | Dev5 | Dev5/port0/line1 | Dev5/port0/line0 | Dev5/PFI0 | Dev5/ao0, ao1; Dev6/ao0, ao1 |
| D | Dev7 | Dev7/port0/line1 | Dev7/port0/line0 | Dev7/PFI0 | Dev7/ao0, ao1; Dev8/ao0, ao1 |

To do:

- [ ] **VR controller of the four setups.** Each has a rotary encoder at its ball: Dev1/ai0, Dev3/ai0, Dev5/ai0, Dev7/ai0 for A to D (`rms.AI_rotary_decoder`).
      pyRIS has the driver (`devices/rotary-encoder.yaml`), but its VR controller runs only one setup at a time, and these need four. Until then LabVIEW does
      it. The outputs are in the table above: perturbation and visual flow on ao0 and ao1 of the first board, running and running in playback on ao0
      and ao1 of the second; speed gain 1, mean interval 15 s
- [ ] **The camera runs without a trigger input** (told on 24 December 2026), so it runs at its own rate (`board.frames_started_by: camera`). The
      LED stays on during a recording, so nothing has to come back from the camera. Then only the computer's clock says when a frame was made. If
      the frames must be aligned to other signals: exposure output of the camera to a PFI input, entered as `board.camera_exposure_in`.
      The auxiliary recorder has this signal already (channel `CamExp`), so its trace gives the frame times too
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings
- [ ] pco.panda: 4.2 (entered), 4.2 bi or 26?
- [ ] Serial number of each camera into `A/rig.yaml` to `D/rig.yaml`. Without them the program does not start with hardware: nothing else tells the four apart
- [ ] **NI boards: exact model.** It must play digital lines from a hardware clock (for example USB-6343, USB-6353, USB-6363). USB-6001 to 6009 and USB-6210 to 6218 cannot; the program says so and refuses them. Then the triggers have to be made in another way
- [ ] NI boards: do Dev1, Dev3, Dev5 and Dev7 belong to A, B, C and D in NI MAX too?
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
