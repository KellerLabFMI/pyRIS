# rig8-wf: to do

Widefield engine. Number of cameras not known yet; `rig.yaml` has the program's default of two.

- [ ] One or two cameras; opto stimulation or not (`cameras`, `hardware.opto`)
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` (is it the PC of rig8-fiber?)
- [ ] Imaging camera: maker, model, interface, serial number. If it is not in `devices/`: a device file, and a driver if the maker is new
- [ ] Light sources: names, wavelengths, how they are switched (TTL line), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to which camera, LED, shutter and trigger
- [ ] Save folder and stack ID file
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
