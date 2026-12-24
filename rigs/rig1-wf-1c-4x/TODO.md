# rig1-wf-1c-4x: to do

Widefield engine, four times on one computer: setups A, B, C and D, started together or one by one.

Known:

- Per setup: one pco.panda sCMOS camera, one NI board on USB, one LED 470 nm, one channel
- Each camera gets its own stack ID

Present wiring, from the settings file of the LabVIEW program (GK_RIG02_WID.ini, March 2026). It says rig 2 and lists four setups A to D
with pco.panda 4.2 cameras:

| | A | B | C | D |
|---|---|---|---|---|
| Start of an experiment (output) | Dev1/port0/line0 | Dev3/port0/line0 | Dev5/port0/line0 | Dev7/port0/line0 |
| LED (`rms.led_shutter`) | Dev1/port0/line1 | Dev3/port0/line1 | Dev5/port0/line1 | Dev7/port0/line1 |
| Perturbation, visual flow (outputs) | Dev1/ao0, ao1 | Dev3/ao0, ao1 | Dev5/ao0, ao1 | Dev7/ao0, ao1 |
| Running, running in playback (outputs) | Dev2/ao0, ao1 | Dev4/ao0, ao1 | Dev6/ao0, ao1 | Dev8/ao0, ao1 |
| Wheel (input) | Dev1/ai0 | Dev3/ai0 | Dev5/ai0 | Dev7/ai0 |
| Trigger of the playback (input) | Dev1/PFI0 | Dev3/PFI0 | Dev5/PFI0 | Dev7/PFI0 |

To do:

- [ ] **The camera runs without a trigger input** (told on 24 December 2026), so it runs at its own rate (`board.frames_started_by: camera`). The
      LED stays on during a recording, so nothing has to come back from the camera. Then only the computer's clock says when a frame was made. If
      the frames must be aligned to other signals: exposure output of the camera to a PFI input, entered as `board.camera_exposure_in` (PFI0 is
      the playback trigger now)
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings
- [ ] pco.panda: 4.2 (entered; the settings file says so too), or 4.2 bi?
- [ ] Serial number of each camera into `A/rig.yaml` to `D/rig.yaml`. Without them the program does not start with hardware: nothing else tells the four apart
- [ ] **NI boards: exact model.** It must play digital lines from a hardware clock (for example USB-6343, USB-6353, USB-6363). USB-6001 to 6009 and USB-6210 to 6218 cannot; the program says so and refuses them. Then the triggers have to be made in another way
- [ ] NI boards: two for each setup. Check the names Dev1, Dev3, Dev5 and Dev7 in NI MAX
- [ ] pyRIS sets all lines of port0 as outputs: line0 starts the experiment now, from another program
- [ ] USB: four cameras at full frame and 40 Hz send 1.3 GB/s together. Each camera needs its own USB 3 controller, not only its own socket
- [ ] Disk: 1.3 GB/s is more than one drive of 1 GB/s writes. Use binning, a smaller region, a lower rate, or a folder on another drive for two of the setups
- [ ] LEDs: does port0/line1 switch the LED itself, or a shutter? Highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
