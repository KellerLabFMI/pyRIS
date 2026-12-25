# rig8-wf-2c-aux: to do

Planned (told on 25 December 2026): the auxiliary computer beside [rig8-wf-2c](../rig8-wf-2c/TODO.md). Only one device of it is known, the XDAQ for the
electrodes: its setup is [xdaq-lfp](../xdaq-lfp/TODO.md), and `ephys` in `../rig8-wf-2c/rig.yaml` puts it on this computer. There is no `rig.yaml` here
yet, because nothing is known about an auxiliary recorder or a VR controller, so this setup is not in the start window.

**To find out**

- [ ] The PC: it needs Thunderbolt 3 or USB4 for the XDAQ. Its Windows name goes into `rig.computers` of xdaq-lfp in the lab's private settings
- [ ] Is it the PC of rig8-fiber?
- [ ] Auxiliary recorder: which NI board, and which signal is on which input? Then `rig.yaml` here, as in `../rig4-2p-aux`
- [ ] VR controller: is there one, with which sensor at the ball, and what shows the picture? Then a part in the folder `vrcontrol`
- [ ] Start trigger of rig8-wf-2c to the XDAQ (`trigger.channel` of xdaq-lfp) and to the auxiliary recorder
