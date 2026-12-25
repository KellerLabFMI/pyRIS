# rig4-2p-aux, virtual reality: to do

The virtual reality (`engine: vr`) has only run with simulated devices. The present Panda3D programs stay in use until this list is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] Number of the projector among the screens of the PC into `screen.monitor`, and its resolution and rate in Windows
- [ ] **Which lines do the present VR programs use on this computer?** The only settings file in the repository of the VR programs (revision 627) is that of a
      computer of its own that is no longer used, so none of its lines is taken over. The programs read a file in their folder `Variables` that has the name of
      the PC: the one on this computer has the answer, for the visual flow, the grating's marker, the turning, the reward and the two signals of the LFM tunnel
- [ ] The lines must be free: the LabVIEW settings of this setup (GK_RIG04.ini, revision 687) use Dev1/ao0 to ao3 and Dev2/ao0 to ao3 for outputs of the VR controller,
      and Dev1/port0/line0 as its **input** that allows perturbations while it is high (`rms.DI_MMenable`, `gate` in ../vrcontrol/rig.yaml)
- [ ] Does the ring fill the projector's picture as with the present programs (their window may not be over the whole screen)?
      Otherwise `screen.inner_radius`, `outer_radius`, `centre_x`, `centre_y`

- [ ] 2D tunnel: the recorder needs x, y, heading and perturbation as analog signals, and the reward from its digital line (decided 2026-12-25). Are **four analog outputs** free on this computer? Enter them in `tunnel_2d.outputs` (across, along,
      heading, perturbation), and the inputs of the recorder that they are connected to in ../rig.yaml. The marker of the gratings can share one of them
- [ ] LFM tunnel: where does the VR controller take the signal that the next patch can come? Perhaps at its input for the perturbations, Dev1/port0/line0. Then it
      needs an output of its own, connected to that input. It is on most of the time, so **never on the line of a reward valve**
- [ ] Which line opens the reward valve? The LabVIEW settings say Dev2/port0/line1 (`airpuffer.liquid_reward_line`), but the same line is there the start signal of
      a recording (`loSt.trigger_line`)

**To check with the real devices**

- [ ] The same tunnel and the same grating side by side with the present programs, on the toroidal screen
- [ ] Running forward moves the tunnel towards the animal, as far as with the present program (`position.units_per_volt`)
- [ ] 2D tunnel: running forward goes to the target (the present program has the opposite sign of the endless tunnel, `tunnel_2d.units_per_volt`), and turning
      the ball to one side turns the view to the right side
- [ ] 2D tunnel: the reward of one picture opens the valve as with the present program
- [ ] 2D tunnel: a recording has its `.vrd` file, and the runs in it are those of the recorded reward signal
- [ ] LFM tunnel: the patch is on the wall that the VR controller means, seen on the toroidal screen
- [ ] Noise of the visual flow input: show the tunnel, hold the ball still, wait 5 s, note "varied by" in the footer. `position.dead_band_v`
      has to be above it. Then turn the ball very slowly: the tunnel has to move, and stand still when the ball does
- [ ] The auxiliary recorder, the VR controller and this program use the boards at the same time without an error
- [ ] The marker voltage in the recording is that of the grating that is shown
- [ ] No late pictures in the footer over half an hour, with all programs of this PC running; otherwise a larger `screen.margin_ms`
- [ ] Time from the voltage to the light, with a photodiode: present program and pyRIS
