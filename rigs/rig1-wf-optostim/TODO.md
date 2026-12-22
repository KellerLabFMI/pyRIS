# rig1-wf-optostim: to do

Widefield engine, with laser and galvos.

- [ ] How it differs from rig1-wf-2c: same PC, same board, same wiring? One or two cameras?
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers`
- [ ] Laser: model, wavelength, highest power allowed, power over USB or analog; a file in `devices/` if it is not the OBIS 594
- [ ] Galvo scan head: model, volts per degree, limits, park position outside the field of view
- [ ] Shutter: is there one, on which line?
- [ ] Imaging camera: maker, model, interface, serial number. If it is not in `devices/`: a device file, and a driver if the maker is new
- [ ] Light sources: names, wavelengths, how they are switched (TTL line), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to which camera, LED, shutter and trigger
- [ ] Save folder and stack ID file
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
- [ ] Galvo calibration with the fluorescent slide
- [ ] Measure the laser power at the sample for a few settings
