# xdaq-lfp: to do

Recording from electrodes with the XDAQ (`engine: electrodes`). It has only run with simulated devices; the driver was tried with the maker's
package pyxdaq against an imitation of the device. **It only records so far.** Stimulation follows as a module of the page Stim (issue #116).

**To find out**

- [ ] On which rig it is used first, and its PC: it needs Thunderbolt 3 or USB4, Windows, and the maker's driver. Its Windows name goes into
      `rig.computers` in the lab's private settings
- [ ] Which HDMI port the headstage is on (`channels`: 1-7 is electrode 7 at port 1)
- [ ] Which electrode of the array is at which input of the headstage: names and order of `channels`
- [ ] Where the ground and the reference of the headstage go
- [ ] Digital input for "pyRIS start trigger in" (`trigger.channel`): voltage that it takes
- [ ] `current_stack_id_file` in the lab's private settings: the same path as for the other programs of the rig

- [ ] The micromanipulator of the electrodes: is it a Luigs & Neumann with SM-5, as in the lab's protocol for patch clamp? Then as in
      [rig4-ephys](../rig4-ephys/TODO.md#micromanipulator)

**To check with the real device, first without a mouse**

- [ ] `uv sync --extra xdaq` on that PC, and `xdaq-diagnosis` of the maker finds the device and the headstage
- [ ] A sine from a generator at one electrode: right electrode, right size, at 1, 10, 100, 1000 and 5000 Hz
- [ ] Impedances of known resistors
- [ ] A recording of an hour: no message about samples that were left out
- [ ] Stop and Listen again; the program ended in the Task Manager and started again; the cable pulled out while listening
