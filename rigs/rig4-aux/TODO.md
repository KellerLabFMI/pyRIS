# rig4-aux: to do

The auxiliary recorder (`engine: auxrec`) has only run with simulated devices. The LabVIEW program AuxRec stays in use until
this list is done.

**To find out**

- [ ] Windows name of the PC into `rig.computers` (settings file of AuxRec: keller-rig4-aux)
- [ ] Which input has which signal. The names are in the order of AuxRec's settings file; the inputs ai0 to ai6 are a guess from
      that order. The physical inputs are in any newer `.ach` file of this setup (`auxrec.channel0.physical_channel`, ...)
- [ ] Channels 8 to 12 of the settings file (AirPuff, Control LED, Opto ON, LED ON, OPTO PB): are they wired, and to which inputs?
- [ ] Name of the board (Dev2 in the settings file) and its model. Is `terminal: RSE` right for all inputs?
- [ ] `current_stack_id_file` on the Settings page: the file that the leader writes, in a folder that both computers reach. pyRIS on
      rig4-2p has to write to the same file (`current_stack_id_file` there)

**To check with the real board**

- [ ] The board samples for some hours without an error, also while the window is moved and used
- [ ] The same shutter signal recorded by AuxRec and by pyRIS: same channels, same values in volts, 1 s before and after
- [ ] The stack ID is that of the leader, for several recordings in a row, and for one with several files
- [ ] Leader not reachable (network cable out): the recording is kept as `aux_...`, with a message
- [ ] callioPY and calliope read the files (`load_lvd`, `parse_ach`, `load_exp`)
