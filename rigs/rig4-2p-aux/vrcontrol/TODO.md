# rig4-2p-aux, VR controller: to do

The VR controller (`engine: vrcontrol`) has only run with simulated devices. VR_controller.vi stays in use until this list
is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] VISA name of the sensor at the ball into `ball.resource` (tab Hardware, MouseSensor in VR_controller.vi)
- [ ] Is the LabVIEW program on the PC the one of revision 687, and are the lines in its settings file those in `rig.yaml`?
- [ ] Rotation and the running of a playback have no line in the settings file. Are they wired?
- [ ] Which digital input is free for a signal that starts mismatches (`outputs.start`), and which analog output for the factor of the visual flow (`outputs.gain`)?
- [ ] Usual range of the interval and duration of perturbations on this setup (only the mean interval is in the settings file)

**To check with the real devices**

- [ ] Forward running moves running and visual flow in the same direction as with VR_controller.vi, and as far
- [ ] The auxiliary recorder records without an error while feedback, perturbations and a playback run
- [ ] A signal of 100 ms at `outputs.start` starts a mismatch every time; its delay in the recording
- [ ] A playback starts with the shutter signal, and the recorded visual flow is that of the file
- [ ] Running is still given out during a playback (outputs set by software and by the clock on one board)
- [ ] The signals are 0 V after Stop, after closing the window, and after the sensor is unplugged
- [ ] The settings are in the `.ach` file: `vr_controller_file` is the same here and in ../rig.yaml
- [ ] Longest delay in the footer stays below a few ms while the window is moved and used
- [ ] Time from turning the ball to the moving picture, with a photodiode: LabVIEW and pyRIS
