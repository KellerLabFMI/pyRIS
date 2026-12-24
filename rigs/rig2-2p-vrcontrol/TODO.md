# rig2-2p-vrcontrol: to do

The VR controller (`engine: vrcontrol`) has only run with simulated devices. VR_controller.vi stays in use until this list
is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] VISA name of the sensor at the ball into `ball.resource` (tab Hardware, MouseSensor in VR_controller.vi)
- [ ] Calibrate the ball (Control, *Calibrate the ball*): measure its diameter, and turn it by hand
- [ ] Are the lines in `rig.yaml` still those in the settings file on the PC (GK_RIG02.ini), and those of the cables?
- [ ] Two signals have the same output in the settings file: Dev1/ao0 is perturbation and rotation of running, Dev1/ao3 is running of a playback and
      rotation of the visual flow. Which of them are wired?
- [ ] Dev2/ao3 is entered for the rotation (`rms.AO_rotation`): is it the one that the virtual reality reads?
- [ ] The auxiliary recorder of this setup has no `rig.yaml` yet: which signal is on which input? Its settings file names the signals but not the
      inputs. Each signal has a file `devices/signal-*.yaml`

**To check with the real devices**

- [ ] Forward running moves running and visual flow in the same direction as with VR_controller.vi, and as far
- [ ] The signals are 0 V after Stop, after closing the window, and after the sensor is unplugged
- [ ] A playback starts with the shutter signal, and the recorded visual flow is that of the file
- [ ] The settings are in the `.ach` file, with `VR_controller.pyris_running_cm_per_V` after a calibration
- [ ] Longest delay in the footer stays below a few ms while the window is moved and used
