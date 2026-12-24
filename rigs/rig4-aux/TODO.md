# rig4-aux: to do

The auxiliary recorder (`engine: auxrec`) has only run with simulated devices. The LabVIEW program AuxRec stays in use until
this list is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [x] Which input has which signal: from two `.ach` files that AuxRec wrote on this setup in December 2026. They have the nine channels of
      `rig.yaml`, on Dev2 at 1000 Hz and 10 V. The other three of AuxRec's settings file (Opto ON, LED ON, OPTO PB) are not recorded
- [ ] Opto (ai6) and Control LED (ai9) had no signal in these two recordings: see each of them once with the light on
- [ ] GratingID: the voltages in `rig.yaml` are those of `movgrating_VR.py` in `VR_core` (revision 627) and of almost all its copies: 0° is 3.5 V.
      The copy in `VR_EEG` puts out 0.5 V less (0° is 3 V), and the recordings of December 2026 fit both. Which copy runs on this setup?
- [ ] Model of the board (its name is Dev2). Is `terminal: RSE` right for all inputs? The `.ach` files do not say it
- [ ] `current_stack_id_file` in the lab's private settings: the file that the leader writes, in a folder that both computers reach. The same
      path for rig4-2p, which writes it, and for this setup, which reads it

**To check with the real board**

- [ ] The board samples for some hours without an error, also while the window is moved and used
- [ ] The same shutter signal recorded by AuxRec and by pyRIS: same channels, same values in volts, 1 s before and after
- [ ] The stack ID is that of the leader, for several recordings in a row, and for one with several files
- [ ] Leader not reachable (network cable out): the recording is kept as `aux_...`, with a message
- [ ] callioPY and calliope read the files (`load_lvd`, `parse_ach`, `load_exp`)
