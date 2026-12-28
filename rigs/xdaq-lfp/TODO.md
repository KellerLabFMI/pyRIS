# xdaq-lfp: to do

Recording from electrodes with the XDAQ (`engine: electrodes`). It has only run with simulated devices; the driver was tried with the maker's
package pyxdaq against an imitation of the device.

**To find out**

- [ ] The PC: planned is the auxiliary computer of rig8-wf-2c, [rig8-wf-2c-aux](../rig8-wf-2c-aux/TODO.md) (told on 25 December 2026). It needs
      Thunderbolt 3 or USB4, Windows, and the maker's driver. Its Windows name goes into `rig.computers` in the lab's private settings
- [ ] The headstage goes to HDMI port 1: an XDAQ CORE2 stimulates only there (`channels`: 1-7 is electrode 7 at port 1). Only the HDMI cables of KonteX
- [ ] A CORE2 with 16 channels for stimulation (R512-SR16) serves one headstage of 16 electrodes. While it can stimulate it has no other headstages
- [ ] Which electrode of the array is at which input of the headstage: names and order of `channels`
- [ ] Where the ground and the reference of the headstage go
- [ ] Digital input for "pyRIS start trigger in" (`trigger.channel`): voltage that it takes. The maker lists 1 and 3 to 8 as inputs, so not 2.
      It is needed also if this program is main: it then says where the images begin
- [ ] Share the folder of the Main (rig8-wf-2c) once in Windows and look at *Settings, Main and Listeners* on this computer: [how](../../docs/setups-and-devices.md#main-and-listeners-on-several-computers)

- [ ] The micromanipulator of the electrodes: is it a Luigs & Neumann with SM-5, as in the lab's protocol for patch clamp? Then as in
      [rig4-ephys](../rig4-ephys/TODO.md#micromanipulator)

**Stimulation (Stim page)**

DBS and transcranial stimulation come out of the headstage itself, so there is no line to enter. ECT, TMS and opto belong to the auxiliary computer. Until the
two limits are entered, nothing is given.

- [ ] Highest current (µA) and highest charge of a phase (nC) for the electrodes that are used, from their maker or from their area and material: Settings,
      *Stimulator* (`stimulator.limit_ua`, `stimulator.limit_nc`)
- [ ] Where the current comes back with *Ground*: a skull screw or another large electrode at the ground of the headstage
- [ ] 10 kΩ between an electrode and the ground, on an oscilloscope: size of both phases, direction (negative first), length, gap, frequency, bursts, trains
- [ ] The same between the two electrodes of a pair, and nothing at an electrode that is not used
- [ ] The edge of the trigger (`ON_EDGE` in `drivers/stim_sequencer.py`), before anything else: one train of 10 pulses gives 10 pulses, at the start trigger, and none when
      it ends. The register is as in Intan's published source; the maker's examples never use it. If more or none come, pyRIS ends the current and says so
- [ ] Bursts, 5 per second, on the oscilloscope: how regular are they? pyRIS starts each one (with simulated devices within 0.1 ms)
- [ ] A rule of the closed loop that starts an electrode: put its first pulse and the event on an oscilloscope, or the electrode's signal beside the event in the
      recording. How long is the delay? With simulated devices it was 0.5 ms
- [ ] Eight electrodes with different frequencies at the same time: no message, `_estim.csv` as on the oscilloscope
- [ ] *Measure* with 1 MΩ, then 20 µA: refused, because it needs about 20 V. Measured with 10 kΩ and then changed to 1 MΩ: the message that the
      voltage did not suffice. 10 kΩ throughout: no message
- [ ] *Stop stimulation* during a train, *Stop*, the end of the recording: no current any more
- [ ] The two processes of pyRIS ended in the Task Manager during a train, one after the other: when does the current end? Then start pyRIS and press Listen:
      no current
- [ ] The cable pulled out during a train: does it go on? If so, a note on the device: switch it off
- [ ] How long an electrode beside the one with the current cannot record after a pulse
- [ ] The time that is left after the pulses for the charge (`stimulator.recovery_ms`): is the electrode at 0 V after a train of half an hour?

**To check with the real device, first without a mouse**

- [ ] `uv sync --extra electrodes-xdaq` on that PC, and `xdaq-diagnosis` of the maker finds the device and the headstage. A device that shows "0-0-0" needs the maker's
      Firmware Updater first. The first start in the mode for stimulation can take minutes, because the device loads another program: pyRIS waits 5
- [ ] A sine from a generator at one electrode: right electrode, right size, at 1, 10, 100, 1000 and 5000 Hz
- [ ] Impedances of known resistors
- [ ] Shunts (tab *Impedances*): a wire between two of these resistors. Only these two are red, each with the name of the other one. The wire away: none is red
- [ ] A recording of an hour: no message about samples that were left out
- [ ] Stop and Listen again; the program ended in the Task Manager and started again; the cable pulled out while listening
