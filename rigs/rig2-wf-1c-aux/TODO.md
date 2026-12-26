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

## LEDs of the imaging computer

The board Dev1 (PCIe-6363) switches the LEDs 470 and 405 nm with the exposures of the camera (`led_switch` in `rig.yaml`). Only tried with simulated devices.

**Cables**, all at Dev1. Do this with the LEDs switched off at their drivers.

| Signal | Now (LabVIEW) | For pyRIS |
|---|---|---|
| LED 470 | output port0/line2 to the LED driver | output **PFI14** to the LED driver, and with a T-piece to port0/line2, now an input |
| LED 405 | output port0/line4 to the LED driver | output **PFI15** to the LED driver, and with a T-piece to port0/line4, now an input |
| Exposure output of the camera | input port0/line6 | stays there, and with a T-piece to **PFI2** |
| Nothing | | **PFI12 and PFI13 stay empty**: they give pulses that the counters need |

- [ ] **The LabVIEW program must not run with these cables**: it makes line2 and line4 outputs, which would then work against PFI14 and PFI15
- [ ] Are PFI2, PFI12, PFI13, PFI14 and PFI15 free, and where are they on the connector panel? On some panels they are only screw or spring terminals
- [ ] Does another program use a counter of Dev1? pyRIS needs all four for two LEDs in turn
- [ ] Exposure output of the pco.edge: which signal is on this cable? It must be high once for each image (settings of the camera's output, *exposure*). Level 3.3 or 5 V
- [ ] The LEDs are off when the computer starts, before pyRIS is open and after it is closed
- [ ] LED drivers: input TTL, high = on? pyRIS gives 5 V logic for a few milliseconds per frame
- [ ] `current_stack_id_file`: the same file for both computers, in the lab's private settings. Both must be able to write to its folder
- [ ] Imaging without pyRIS on this computer: it is refused, and the message says that the Listener does not answer
- [ ] With an oscilloscope or the auxiliary recorder: exposure output, LED 470 and LED 405. The first exposure has 470, the light starts after the readout and ends before the next exposure
- [ ] One recording of 10 minutes: no message about the light, and in `_acq.json` under `board.leds_seen_by_listener` nothing `unseen`, `extra` or `wrong`
- [ ] Cover one LED: only the file of its channel becomes dark
- [ ] Pull out the network cable of one computer during a test recording: LEDs and files go on
- [ ] The same with the VR controller, the recorder and an ECT test pulse (no animal) at the same time
