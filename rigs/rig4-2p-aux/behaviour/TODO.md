# rig4-2p-aux, behaviour camera: to do

The camera at the eye (`engine: behaviour`) has only run with simulated devices. The LabVIEW program eye_monitor stays in use until this list
is done. How it works: `docs/behaviour-camera.md`.

**To find out**

- [ ] Camera: model, its name in NI MAX (`camera.name`), size and kind of its images. 8-bit mono, YUY2 and UYVY can be used
- [ ] One eye or both? The LabVIEW program had a second one for the right eye (`.eyeR`). One window is for one camera; *Settings*, *Storage* says which eye it is
- [ ] Start signal: `Dev2/port0/line2` comes from the settings file of the LabVIEW programs (`eyemonitor.trigger1`). Is it still there?
- [ ] Attribute of the exposure time in NI MAX, and its unit. The LabVIEW program used `CameraAttributes::Exposure::Value`, in seconds
- [ ] Copies of the stimulation: `stimulation.inputs`. The opto pulses of this setup come from this computer (`Dev2/ao3`)

**To check with the real camera**

- [ ] The points for every setup, from *To check with the real camera* on: `rigs/behaviour-camera/TODO.md`
- [ ] Auxiliary recorder, VR controller and this page use Dev2 at the same time without an error
