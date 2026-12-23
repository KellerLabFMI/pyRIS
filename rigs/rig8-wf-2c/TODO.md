# rig8-wf-2c: to do

Planned setup. Widefield engine, two channels on one camera, recorded frame by frame in turn.

Known:

- Camera: Photometrics Prime 95B, 1200 x 1200 pixels, 16 bit

To do:

- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings (is it the PC of rig8-fiber?)
- [ ] The two light sources: names and wavelengths. 470 and 565 nm are only the program's defaults
- [ ] `uv sync --extra photometrics`, and the PVCAM runtime of Photometrics
- [ ] The camera cannot expose while it reads out (24.7 ms for the full frame), so two channels are slow at full frame: about 8 Hz with 9 ms light in minimal crosstalk, 14 Hz in sequential. Choose the region and the mode
- [ ] Check on the camera: frames started by the board (tried by neither program yet), shortest time between triggers, region steps
- [ ] One emission filter for both channels: does it pass both emissions?
- [ ] Opto stimulation or not (`hardware.opto`)
- [ ] LEDs: which line switches which one (TTL), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to camera, LEDs, shutter and trigger
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
