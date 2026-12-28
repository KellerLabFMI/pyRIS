# rig2-2p-aux: to do

The VR controller (`engine: vrcontrol`) has only run with simulated devices. VR_controller.vi stays in use until this list
is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] VISA name of the sensor at the ball into `ball.resource`. NI MAX shows one, a Logitech G502 HERO, `USB0::0x046D::0xC08B::<serial number>::1::RAW`: enter it in Settings on the PC, because
      the serial number does not belong into this repository. `forward_byte` and `rotation_byte` are those of the LabVIEW program: check them with this mouse
- [ ] Calibrate the ball (Control, *Calibrate the ball*): measure its diameter, and turn it by hand
- [ ] Are the lines in `rig.yaml` still those in the settings file on the PC, and those of the cables?
- [ ] Two signals have the same output in the settings file: Dev1/ao0 is perturbation and rotation of running, Dev1/ao3 is running of a playback and
      rotation of the visual flow. Which of them are wired?
- [ ] **Rotation** (`rms.AO_rotation`): the settings file says Dev2/ao3, but Dev2 is a PCIe-6321 (NI MAX, 26 December 2026), which has only ao0 and ao1, and these switch the opto lasers. So it is empty in
      `rig.yaml`. Does the virtual reality read a rotation, and from which output? Dev1 (PCIe-6363) has four: ao0 to ao2 are in use, ao3 is named twice (above)
- [ ] Dev4 (opto trigger) and Dev5 (reset of the virtual reality) are in the settings file, but not in this computer: are they still needed?
- [ ] The auxiliary recorder of this setup has no `rig.yaml` yet: which signal is on which input? Its settings file names the signals but not the
      inputs. Each signal has a file `keller-lab-setups/devices/signal-*.yaml`

**To check with the real devices**

- [ ] Forward running moves running and visual flow in the same direction as with VR_controller.vi, and as far
- [ ] The signals are 0 V after Stop, after closing the window, and after the sensor is unplugged
- [ ] A playback starts with the shutter signal, and the recorded visual flow is that of the file
- [ ] The settings are in the `.ach` file, with `VR_controller.pyris_running_cm_per_V` after a calibration
- [ ] Longest delay in the footer stays below a few ms while the window is moved and used
