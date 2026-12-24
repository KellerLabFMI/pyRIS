# rig2-wf-1c: to do

Widefield engine, one camera with two light sources, recorded frame by frame in turn.

Known:

- Camera: pco.edge 4.2 on Camera Link, the same as on rig1-wf-2c
- Light: LED 470 nm and LED 405 nm

To do:

- [ ] **The camera runs without a trigger input** (told on 24 December 2026). pyRIS starts every frame with a trigger from the board, so it cannot record
      here yet: either it learns to record from a free-running camera, or the camera gets a trigger cable
- [ ] Wiring: no settings file of the LabVIEW program is known for this setup. `GK_RIG02_WAX.ini` also has LEDs of 470 and 405 nm, but is out of use
      (told on 24 December 2026)
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings (is it the PC of rig2-2p?)
- [ ] Camera serial number
- [ ] File suffix of the 405 nm channel: `ch405` was chosen here, because both channels may have the same emission
- [ ] Is 405 nm the isosbestic control for GCaMP? Then no other emission filter is needed
- [ ] LEDs: which line switches which one (TTL), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to camera, LEDs, shutter and trigger
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
