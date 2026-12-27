# rig2-wf-1c-aux, behaviour camera: to do

The camera is a DMK 22BUC03 (NI MAX, 26 December 2026). It has only run with a simulated camera.

- [ ] Its name in NI MAX: `camera.name` in the lab's private settings
- [ ] **Which input has the start signal?** The LabVIEW settings (GK_RIG02_WFX.ini) name two inputs, Dev1/port0/line9 (left eye) and line3 (right eye). Not checked at the cables, so none is entered. Enter it as `trigger.line`; until then recordings are started by hand
- [ ] Look at *Settings, Main and Listeners* on this computer: the running stack ID comes from the Main's shared folder ([how](../../../docs/setups-and-devices.md#main-and-listeners-on-several-computers))
- [ ] The name of its exposure in NI MAX, Camera Attributes: `camera.exposure_attribute`, and its unit
- [ ] What it looks at, the eye or the body: `save.ending`, and the network in `tracking.model`
- [ ] Everything under *To check with the real camera* in the [general list](../../behaviour-camera/TODO.md)
- [ ] `ready: true` in `rig.yaml` here
