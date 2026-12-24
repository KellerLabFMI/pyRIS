# rig1-wf-1c-4x: to do

Widefield engine, four times on one computer: setups A, B, C and D, started together or one by one.

Known:

- Per setup: one pco.panda sCMOS camera, one NI board on USB, one LED 470 nm, one channel
- Each camera gets its own stack ID

To do:

- [ ] **The camera runs without a trigger input** (told on 24 December 2026), so it runs at its own rate (`board.frames_started_by: camera`). The
      LED stays on during a recording, so nothing has to come back from the camera. Then only the computer's clock says when a frame was made. If
      the frames must be aligned to other signals: exposure output of the camera to a PFI input, entered as `board.camera_exposure_in`
- [ ] Wiring: no settings file of the LabVIEW program is known for this setup. `GK_RIG02_WID.ini` also has four setups A to D with pco.panda cameras,
      but belongs to the imaging computer of rig2-wf-1c (told on 24 December 2026)
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings
- [ ] pco.panda: 4.2 (entered), 4.2 bi or 26?
- [ ] Serial number of each camera into `A/rig.yaml` to `D/rig.yaml`. Without them the program does not start with hardware: nothing else tells the four apart
- [ ] **NI boards: exact model.** It must play digital lines from a hardware clock (for example USB-6343, USB-6353, USB-6363). USB-6001 to 6009 and USB-6210 to 6218 cannot; the program says so and refuses them. Then the triggers have to be made in another way
- [ ] NI boards: name in NI MAX (now Dev1 to Dev4) and which one belongs to which setup
- [ ] Wiring of each board: which line goes to the LED, shutter and other programs
- [ ] USB: four cameras at full frame and 40 Hz send 1.3 GB/s together. Each camera needs its own USB 3 controller, not only its own socket
- [ ] Disk: 1.3 GB/s is more than one drive of 1 GB/s writes. Use binning, a smaller region, a lower rate, or a folder on another drive for two of the setups
- [ ] LEDs: which line switches which one (TTL), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
