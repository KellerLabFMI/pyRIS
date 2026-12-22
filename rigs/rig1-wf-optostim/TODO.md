# rig1-wf-optostim: to do

Widefield engine, one camera with two light sources recorded in turn, and an opto laser with galvos.

Known:

- Camera: pco.edge 4.2, not Camera Link but a network-type cable
- Light: 470 nm and 530 nm
- Laser: Coherent OBIS, aimed by a Thorlabs galvo scan head

To do:

- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers`; is it the PC of rig1-wf-2c?
- [ ] Laser: wavelength and highest power, then a file in `devices/` if it is not the OBIS 594. Until then the program refuses any other OBIS
- [ ] Laser power over USB, or analog?
- [ ] Galvo scan head: model, volts per degree, limits, park position outside the field of view
- [ ] Shutter: is there one, on which line?
- [ ] Camera: entered as pco.edge 4.2 CLHS (fibre optic cable with LC plugs), because pco lists no pco.edge 4.2 with Ethernet, only USB 3.0, Camera Link and CLHS. Check the plug and the model name on the label. The serial number
- [ ] File suffix of the 530 nm channel: `ch610` was chosen here, as for the red channel of rig1-wf-2c
- [ ] One emission filter for both channels: does it pass both emissions?
- [ ] Galvo calibration with the fluorescent slide
- [ ] Measure the laser power at the sample for a few settings
- [ ] LEDs: which line switches which one (TTL), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to camera, LEDs, shutter and trigger
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS)
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
