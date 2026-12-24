# rig1-wf-2cx: to do

The auxiliary recorder of rig1-wf-2c, on the auxiliary computer. It has only run with simulated devices. The LabVIEW program AuxRec stays in use until
this list is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings. The page *Auxiliary recorder* is then open on this computer only, and
      the page *Imaging* only on the one of rig1-wf-2c
- [ ] Name and model of the board with the inputs (`analog_in.device`). Dev1 is the board of the ECT line in GK_RIG01_2CX.ini
- [ ] Which input has which signal. Any newer `.ach` file of this setup has the physical inputs (`auxrec.channel0.physical_channel`, ...).
      Enter them on the page *Channels*; the two channels there now are only an example
- [ ] Is `terminal: RSE` right for all inputs?
- [ ] `current_stack_id_file` in the lab's private settings: the file that rig1-wf-2c writes, in a folder that both computers reach

**To check with the real board**

- [ ] The board samples for some hours without an error, also while the window is moved and used
- [ ] The same shutter signal recorded by AuxRec and by pyRIS: same channels, same values in volts
- [ ] The stack ID is that of the leader, for several recordings in a row, and for one with several files

**Stimulation (Stim page)**

- [ ] No line is entered yet. What is known about ECT, TMS and the start trigger on this computer is in the [list of rig1-wf-2c](../rig1-wf-2c/TODO.md)
