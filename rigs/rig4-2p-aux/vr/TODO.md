# rig4-2p-aux, virtual reality: to do

The virtual reality (`engine: vr`) has only run with simulated devices. The present Panda3D programs stay in use until this list is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] Number of the projector among the screens of the PC into `screen.monitor`, and its resolution and rate in Windows
- [ ] Are the lines still those in `rig.yaml`? The present programs name `Dev1`, the VR controller gives the visual flow on `Dev2`
- [ ] Does the ring fill the projector's picture as with the present programs (their window may not be over the whole screen)?
      Otherwise `screen.inner_radius`, `outer_radius`, `centre_x`, `centre_y`

**To check with the real devices**

- [ ] The same tunnel and the same grating side by side with the present programs, on the toroidal screen
- [ ] Running forward moves the tunnel towards the animal, as far as with the present program (`position.units_per_volt`)
- [ ] Noise of the visual flow input: show the tunnel, hold the ball still, wait 5 s, note "varied by" in the footer. `position.dead_band_v`
      has to be above it. Then turn the ball very slowly: the tunnel has to move, and stand still when the ball does
- [ ] The auxiliary recorder, the VR controller and this program use the boards at the same time without an error
- [ ] The marker voltage in the recording is that of the grating that is shown
- [ ] No late pictures in the footer over half an hour, with all programs of this PC running; otherwise a larger `screen.margin_ms`
- [ ] Time from the voltage to the light, with a photodiode: present program and pyRIS
