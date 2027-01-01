# rig4-2p-aux, behaviour camera: to do

The camera is a DMK 22BUC03. It has only run with a simulated camera.

- [ ] Its name in NI MAX: `camera.name` in the lab's private settings
- [ ] The start signal comes from the channel *shutter* of the auxiliary recorder on this computer, without a wire of its own. The recorder has to be
      listening, and should read shorter blocks than an image lasts: `analog_in.block_ms: 20` in its rig.yaml, as at the other setups with a camera.
      Then check with a recording: the video begins with the images, and has the same length
- [ ] The name of its exposure in NI MAX, Camera Attributes: `camera.exposure_attribute`, and its unit
- [ ] The network for the live tracking in `tracking.model`: until then it finds the brightest spot
- [ ] Everything under *To check with the real camera* in the [general list](../../behaviour-camera/TODO.md)
- [ ] `ready: true` in `rig.yaml` here
