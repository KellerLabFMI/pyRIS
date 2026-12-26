# rig1-wf-2c-aux, VR controller: to do

The VR controller (`engine: vrcontrol`) has only run with simulated devices. VR_controller.vi stays in use until this list
is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] VISA name of the sensor at the ball into `ball.resource` (tab Hardware, MouseSensor in VR_controller.vi). NI MAX shows one, a Logitech G500,
      `USB0::0x046D::0xC068::<serial number>::1::RAW`: enter it in Settings on the PC, because the serial number does not belong into this repository
- [ ] Calibrate the ball (Control, *Calibrate the ball*): measure its diameter, and turn it by hand
- [ ] Are the lines in `rig.yaml` still those in the settings file on the PC (GK_RIG01_2CX.ini), and those of the cables?
- [ ] Dev1/port0/line15 is in the settings file twice: input of the perturbation gate, and **output** of the liquid reward. Which one is it?
- [ ] Rotation is byte 5 of the sensor's report here and byte 4 on all other setups: another mouse, or a mistake? It is another
      model than on rig2-2p (G500, there G502 HERO), so both may be right: turn the ball about its vertical axis and look. It has no effect while the
      rotation gain is 0

**To check with the real devices**

- [ ] Forward running moves running and visual flow in the same direction as with VR_controller.vi, and as far
- [ ] The signals are 0 V after Stop, after closing the window, and after the sensor is unplugged
- [ ] A playback starts with the shutter signal, and the recorded visual flow is that of the file
- [ ] The settings are in the `.ach` file, with `VR_controller.pyris_running_cm_per_V` after a calibration
- [ ] Longest delay in the footer stays below a few ms while the window is moved and used
