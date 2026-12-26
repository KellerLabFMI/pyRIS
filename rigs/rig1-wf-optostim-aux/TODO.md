# rig1-wf-optostim-aux: to do

The VR controller (`engine: vrcontrol`) has only run with simulated devices. VR_controller.vi stays in use until this list
is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] The encoder: is its analog input free? The board samples its analog inputs for only one program at a time, so it must not be the board of
      the auxiliary recorder's inputs
- [ ] Voltage of the encoder with the ball at rest, for `ball.dead_band_v` (now 0.02 V, a guess), and whether a running animal gives a positive voltage
- [ ] Calibrate the ball. A LabVIEW program had 25.42 cm/s per volt, which is not confirmed: 1000 counts here are 1 V for 1 s, so *Per 1000 counts*
      in the calibration should then show 25.42 cm
- [ ] Are the lines in `rig.yaml` still those in the settings file on the PC (GK_RIG01_STM.ini), and those of the cables?
- [ ] This program runs on the imaging computer (told on 26 December 2026). Its outputs are on Dev6, which also plays the LEDs of pyRIS: do the two
      get in each other's way?
- [ ] If the galvos move to Dev6, the outputs of this program move to Dev2 and Dev3: see "One board for all" in [rig1-wf-optostim](../rig1-wf-optostim/TODO.md)
- [ ] The auxiliary recorder of this setup has no `rig.yaml` yet: which signal is on which input? Its settings file names the signals but not the
      inputs. Each signal has a file `devices/signal-*.yaml`

**To check with the real devices**

- [ ] Forward running moves running and visual flow in the same direction as with VR_controller.vi, and as far
- [ ] The signals are 0 V after Stop, after closing the window, and after the sensor is unplugged
- [ ] A playback starts with the shutter signal, and the recorded visual flow is that of the file
- [ ] The settings are in the `.ach` file, with `VR_controller.pyris_running_cm_per_V` after a calibration
- [ ] Longest delay in the footer stays below a few ms while the window is moved and used
