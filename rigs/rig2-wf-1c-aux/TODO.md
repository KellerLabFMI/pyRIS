# rig2-wf-1c-aux: to do

The VR controller (`engine: vrcontrol`) has only run with simulated devices. VR_controller.vi stays in use until this list
is done.

**To find out**

- [ ] **Which computer has the auxiliary recorder?** The EEG is on the computer of rig2-wf-1c (told on 25 December 2026), and in a recording of 8 December
      2026 the EEG and the auxiliary recorder name the same computer. So the recorder is probably there too. If so, write `imaging` instead of `aux` for
      `vr` in `../rig2-wf-1c/rig.yaml`. See the first point of [the EEG](../rig2-wf-1c/eeg/TODO.md)
- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [x] Sensor at the ball: a rotary encoder (told on 24 December 2026), although the settings file also has the bytes of an optical mouse
- [ ] The encoder: is its analog input free? The board samples its analog inputs for only one program at a time, so it must not be the board of
      the auxiliary recorder's inputs
- [ ] Voltage of the encoder with the ball at rest, for `ball.dead_band_v` (now 0.02 V, a guess), and whether a running animal gives a positive voltage
- [ ] Calibrate the ball. A LabVIEW program had 25.42 cm/s per volt, which is not confirmed: 1000 counts here are 1 V for 1 s, so *Per 1000 counts*
      in the calibration should then show 25.42 cm
- [ ] Are the lines in `rig.yaml` still those in the settings file on the PC (GK_RIG02_WFX.ini), and those of the cables?
- [ ] The same file names Dev1/ao0, ao2 and ao3 also for x, y and heading in the virtual reality (`rms.AO_X`, `AO_Y`, `AO_angle`), of another program.
      It must not run together with the VR controller
- [ ] The auxiliary recorder of this setup has no `rig.yaml` yet: which signal is on which input? Its settings file names the signals but not the
      inputs. Each signal has a file `devices/signal-*.yaml`

**To check with the real devices**

- [ ] Forward running moves running and visual flow in the same direction as with VR_controller.vi, and as far
- [ ] The signals are 0 V after Stop, after closing the window, and after the sensor is unplugged
- [ ] A playback starts with the shutter signal, and the recorded visual flow is that of the file
- [ ] The settings are in the `.ach` file, with `VR_controller.pyris_running_cm_per_V` after a calibration
- [ ] Longest delay in the footer stays below a few ms while the window is moved and used
