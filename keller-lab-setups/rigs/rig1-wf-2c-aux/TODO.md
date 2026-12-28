# rig1-wf-2c-aux: to do

The auxiliary recorder of rig1-wf-2c, on the auxiliary computer. It has only run with simulated devices. The LabVIEW program AuxRec stays in use until
this list is done.

**Inputs** (from the `.ach` file of a recording that AuxRec made on this computer in autumn 2026, 10 kHz per channel;
ai16 and ai19 as told on 24 December 2026)

| Input of Dev1 | Signal | After the rewiring of [rig1-wf-2c](../rig1-wf-2c/TODO.md) |
|---|---|---|
| ai0 | Shutter | pyRIS start trigger out (line0 of the imaging board), as well as to PFI0 for the stimulation |
| ai1 | CamExp | the same: exposure output of a camera |
| ai2, ai3, ai4 | PerturbationLFM, VisualFlow, Running | the same: ao0, ao1, ao2 of this board (VR controller) |
| ai5 | AirPuff | the same |
| ai6 | StimulusID | the same |
| ai7 | ScreenPhotodiode | the same |
| ai8 | 470_LED | copy of line2 of the imaging board |
| ai9 | 565_LED | copy of line1 of the imaging board, no longer of the 561 nm laser |
| ai13 | Sync_LED | the same |
| ai16 | rTMS_stim | the same |
| ai19 | hallEffect_sensor | the same |

**To find out**

- [ ] **ECT_stim: on which input is it?** It is named in the settings file of the LabVIEW program, but was not recorded in that file. Then enter it on the page *Channels* or in `rig.yaml`
- [ ] Is it wired like this today? Compare the cables with the table
- [ ] Windows name of the PC: `rig.computers` in the lab's private settings. The page *Auxiliary recorder* is then open on this computer only, and
      the page *Imaging* only on the one of rig1-wf-2c
- [x] Model of the board Dev1: PCIe-6363 (NI MAX, 26 December 2026). The 13 inputs at 10 kHz, the four outputs of the VR controller and the ECT trigger fit on it
- [ ] There is also a USB-6001, Dev2, that the settings do not name: what is it for?
- [ ] **Where to save.** `save_folder: data` is a folder of the program, so usually on the drive of Windows, which has little room. The recorder needs about 4 GB per hour,
      the behaviour camera at full size (1920 x 1200, 30 images per second) by estimate 25 GB per hour. Is there another drive? Enter its folder (`save_folder`) in the lab's private settings before the first recording,
      for the recorder and for the behaviour camera
- [ ] Behaviour camera: FLIR Blackfly BFLY-U3-23S6M (`devices/blackfly-23s6m.yaml`). More in the [list of the behaviour camera](../behaviour-camera/TODO.md)
- [ ] `terminal: RSE` for all inputs? The file does not say it. ai8, ai9 and ai13 have signals of their own, so ai0, ai1 and ai5 cannot be differential.
      hallEffect_sensor (ai19): with RSE its second wire must not be on ai27, but on the ground of the board
- [ ] StimulusID: the key begins with 0 V for the direction 0, which cannot be told from no grating. Which volts does the present program send?
- [ ] Share the folder of the Main (rig1-wf-2c) once in Windows and look at *Settings, Main and Listeners* on this computer: [how](../../../docs/setups-and-devices.md#main-and-listeners-on-several-computers)

**Lines that the LabVIEW settings of this computer name twice, or that clash with the plan of rig1-wf-2c**

- [ ] `port0/line2` (LED 470) and `port0/line4` (`wid.HR_LED_out`) of **this** computer are outputs for LEDs in the settings file, and line6 an input for the
      camera exposure. pyRIS switches LED 470 from the imaging computer: only one of the two may be plugged into the LED driver
- [ ] `port0/line2` is the air puff as well as LED 470; `port0/line15` the liquid reward as well as the gate of the mismatch; `ao3` the noise as well as the
      playback of running. Which is plugged in?
- [ ] `port0/line1` sends a start signal of its own (`loSt.trigger_line`). With pyRIS only the imaging computer sends it: unplug it here

**To check with the real board**

- [ ] The board samples for some hours without an error, also while the window is moved and used
- [ ] The same shutter signal recorded by AuxRec and by pyRIS: same channels, same values in volts
- [ ] The stack ID is that of the main program, for several recordings in a row, and for one with several files

**Stimulation (Stim page)**

- [ ] ECT: `Dev1/port0/line7`. Confirm the line, and that high fires the shock. More about ECT, TMS and the other modules is in the
      [list of rig1-wf-2c](../rig1-wf-2c/TODO.md)
- [ ] Does the start trigger arrive on `/Dev1/PFI0` (`pulse_out.start_in`)?

**Triggers and behaviour events** (nothing of this has run on a board; first without an animal)

- [ ] The same checks as in `rigs/rig4-2p-aux/TODO.md`: the delay from a trace to the pulse with an oscilloscope, reading every 5 ms for an hour, two modules with triggers of their own
- [ ] Reading 10 kHz per channel every 5 ms: does the board keep up while everything is recorded?
- [ ] Which lines have the air puff and the water spouts? None is entered until somebody knows
