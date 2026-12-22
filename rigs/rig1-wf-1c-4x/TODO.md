# rig1-wf-1c-4x: to do

Widefield engine, one camera. Read as: one camera with a 4x objective.

- [ ] Is "4x" the objective? Then: pixel size on the sample
- [ ] How it differs from rig1-wf-2c: same PC, same board? Which of the two cameras?
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers`
- [ ] Imaging camera: maker, model, interface, serial number. If it is not in `devices/`: a device file, and a driver if the maker is new
- [ ] Light sources: names, wavelengths, how they are switched (TTL line), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to which camera, LED, shutter and trigger
- [ ] Save folder and stack ID file
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
