# rig8-wf-2c-aux: to do

**Planned, not installed yet**, and this can still change (told on 26 December 2026): Listener 1 beside [rig8-wf-2c](../rig8-wf-2c/TODO.md), with the
electrodes, stimulation (DBS, tDCS, tTIS), VR, behaviour, training and the auxiliary recorder; the Main has only the imaging. Only one device of it is known,
the XDAQ for the electrodes: its setup is [xdaq-lfp](../xdaq-lfp/TODO.md). It has only run with simulated devices.

**To find out**

- [ ] The PC: it needs Thunderbolt 3 or USB4 for the XDAQ. Its Windows name goes into `rig.computers` of xdaq-lfp in the lab's private settings
- [ ] Is it the PC of rig8-fiber?
- [ ] Auxiliary recorder: which NI board, and which signal is on which input? They go into
      `rig.yaml`, as in `../rig4-2p-aux`
- [ ] VR controller: is there one, with which sensor at the ball, and what shows the picture? Then a part in the folder `vrcontrol`
- [ ] Start trigger of rig8-wf-2c to the XDAQ (`trigger.channel` of xdaq-lfp) and to the auxiliary recorder

**Stimulation (Stim page)**

- [ ] DBS, tDCS and tTIS: **placeholders** ("line not set", never driven). Which stimulator, and which outputs of which board? DBS can also come from the XDAQ
- [ ] The start trigger of the recording: on which input? It goes into `pulse_out.start_in`; until then nothing can be armed
