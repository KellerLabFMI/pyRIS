# rig2-wf-1c-aux, behaviour camera: to do

The camera is a DMK 22BUC03 (NI MAX, 26 December 2026). It has only run with a simulated camera.

- [ ] Its name in NI MAX: `camera.name` in the lab's private settings
- [ ] The start signal comes from the channel *Shutter* of the auxiliary recorder on this computer, without a wire of its own. **Its input is not known yet** ([list of the recorder](../TODO.md)); until then recordings are started by hand. Then check with a recording: the video begins with the images, and has the same length. The recorder has to be listening.
      The LabVIEW settings (GK_RIG02_WFX.ini) name two digital inputs for eye_monitor, Dev1/port0/line9 (left eye) and line3 (right eye): not needed any more
- [ ] `current_stack_id_file` in the lab's private settings: the file that the Main writes
- [ ] The name of its exposure in NI MAX, Camera Attributes: `camera.exposure_attribute`, and its unit
- [ ] What it looks at, the eye or the body: `save.ending`, and the network in `tracking.model`
- [ ] Everything under *To check with the real camera* in the [general list](../../behaviour-camera/TODO.md)
- [ ] `ready: true` in `rig.yaml` here
