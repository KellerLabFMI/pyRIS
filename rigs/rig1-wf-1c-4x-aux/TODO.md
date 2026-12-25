# rig1-wf-1c-4x-aux: to do

The four VR controllers (`engine: vrcontrol`, units A to D) have only run with simulated devices. The LabVIEW program (project HAS,
VR_controller_platform.vi, four copies of it) stays in use until this list is done.

Known, from the settings files of the LabVIEW programs:

| Setup | Encoder | Perturbation, visual flow | Running | Playback trigger | Inputs of the auxiliary recorder |
|---|---|---|---|---|---|
| A | Dev1/ai0 | Dev1/ao0, ao1 | Dev2/ao0 | Dev1/PFI0 | Dev2/ai0 to ai6 |
| B | Dev3/ai0 | Dev3/ao0, ao1 | Dev4/ao0 | Dev3/PFI0 | Dev4/ai0 to ai6 |
| C | Dev5/ai0 | Dev5/ao0, ao1 | Dev6/ao0 | Dev5/PFI0 | Dev6/ai0 to ai6 |
| D | Dev7/ai0 | Dev7/ao0, ao1 | Dev8/ao0 | Dev7/PFI0 | Dev8/ai0 to ai6 |

- In front of each mouse stand two flat LCD displays that meet in a V (told on 24 December 2026), not a dome. This program does not draw: it gives
  the visual flow as a voltage to the program that does

**To find out**

- [ ] **Are the boards of the VR controllers in the imaging computer, or in an auxiliary one?** Not confirmed (24 December 2026). The settings files of
      the LabVIEW programs point to the imaging computer, and pyRIS assumes it (`vr` in `../rig1-wf-1c-4x/rig.yaml`):
      - This rig has one settings file for everything. Rigs with an auxiliary computer (rig1-wf-2c, rig2-wf-1c) have two, one for each computer
      - In it, Dev1 (Dev3, Dev5, Dev7) has the LED and the start signal of the imaging and also the encoder and two outputs of the VR controller
      - The stack ID is read from a local drive. The files of the auxiliary computers read it over the network
      - The old LabVIEW project has the imaging, the VR controllers and the auxiliary recorders together

      To check: open NI MAX on the imaging computer. If Dev1 to Dev8 are all listed there, tick this. If not, find the computer that lists them and
      write `aux` instead of `imaging` in `vr`. Then the imaging computer needs its own lines for the LEDs and the start signal
- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] Do Dev1 and Dev2 belong to A, Dev3 and Dev4 to B, and so on, in NI MAX and at the cables too?
- [ ] Can these boards give two analog outputs each, while the recorder samples the inputs of the second one? Their exact model is not known
- [ ] Voltage of each encoder with the ball at rest, for `ball.dead_band_v` in `A/rig.yaml` to `D/rig.yaml` (now 0.02 V, a guess), and whether a running
      animal gives a positive voltage
- [ ] Calibrate each of the four balls, each on its own page
- [ ] **Running of the played recording:** LabVIEW names Dev2/ao1 (Dev4, Dev6, Dev8) for it, but the trigger comes to the other board, and one board
      cannot start another one here. pyRIS leaves this output out. If it is needed: the trigger to a PFI input of the second board as well. Visual flow
      and perturbation are played without that
- [ ] The program that draws (VR_HAS, see [the list of the displays](vr/TODO.md)) reads one voltage for each setup, the visual flow, on a board of
      its own computer. Is the cable the one of the first output of each controller?
- [ ] The auxiliary recorders of the four setups have no `rig.yaml` yet. Each has to read the settings file of its own setup (`vr_controller_file`,
      `data/A/vr_controller.json` and so on)

**To check with the real devices**

- [ ] Each setup alone: forward running moves running and visual flow in the same direction as with the LabVIEW program, and as far (speed gain 1)
- [ ] All four together, with imaging and the auxiliary recorders: *Longest delay* on the overview stays below a few ms in each, while the window is
      moved and used
- [ ] Stop, start or unplug one: the signals of the other three go on, seen in their recordings
- [ ] The signals are 0 V after Stop, after closing the window, and after an encoder is unplugged
- [ ] A playback starts with the shutter signal of its own setup only
