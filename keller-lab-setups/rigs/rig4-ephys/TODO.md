# rig4-ephys: to do

**Planned, not installed yet** (told on 26 December 2026): there is no patch clamp on rig 4 now, but this is the rig for it. Until then no computer of rig 4 shows
the page (2026-12-29). When it is installed: enter `ephys: {rig4-ephys: aux}` (or `imaging`) in `../rig4-2p/rig.yaml` and `../rig4-2p-aux/rig.yaml`, add `ephys` to
the modules of that computer under `machines` in the first, and take `planned` out of `rig.yaml`.

The ephys page (`engine: ephys`) has only run with simulated devices. No LabVIEW program for patch clamp was in use on rig 4; the
one of the repository is for rig 2, and is where the signals of this file come from.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] The board: `patch.device`. It needs at least 7 analog inputs, 1 analog output, 1 counter and 1 digital line. rig4-2p-aux samples on Dev2 of the
      auxiliary computer and the VR controller of rig4-2p-aux uses its outputs ao0 to ao2; a board samples its inputs for one program only, so this needs another board
- [ ] The amplifier: is it the MultiClamp 700B? Then its program MultiClamp Commander has to run on the same computer, and pyRIS gets mode, gains and
      sensitivities from it. Which channel (`amplifier.channel`), and which outputs go to which inputs (`amplifier.primary`, `amplifier.secondary`)?
      Any other one: `hardware.amplifier: none`, and enter the units per volt of its outputs (`per_volt` of Vm and Im), the gain that is used, and the
      sensitivity of its command input (`command.pa_per_v`, `command.mv_per_v`). Until these are entered, no board is opened
- [ ] Limits of the command (`command.limit_pa`, `command.limit_mv`): the presets 1000 pA and 150 mV are a guess
- [ ] The wiring: ai0 to ai6 are a proposal. Running, VisualFlow and Perturbation are copies of the outputs of the VR controller of rig4-2p-aux
- [ ] Which signal starts a recording: "pyRIS start trigger out" of rig4-2p (`started_by: trigger`, this program is a listener), or is this program main?
      (`started_by: here`, `patch.start_line`). The cable from rig4-2p to the channel *start trigger* is needed in both cases: it says where the images begin
- [ ] Lining up with the images of rig4-2p: how long before the first saved image does the start signal rise? Record both with the auxiliary recorder. Then
      enter the two folders of this program there (Settings, General, *Folders with the ephys recordings*)
- [ ] Running and VisualFlow of the VR controller of rig4-2p-aux are positions, not speeds: a rule that waits for the mouse to run needs the speed, which is not made yet
- [ ] Light: which laser or LED, and its input for pulses (`pulse_outputs`)
- [ ] Share the folder of the Main (rig4-2p) once in Windows and look at *Settings, Main and Aux* on this computer: [how](../../../docs/setups-and-devices.md#main-and-aux-on-several-computers)

- [ ] The old patch clamp program of rig 2 had: command at Dev2/ao0, amplifier at Dev1/ai0 to ai2, start of the auxiliary recorder at Dev1/port0/line5 to
      line7, opto trigger at line8, air puff or mismatch trigger at line3 and line4 (LabVIEW settings of rig 2). Only a hint for the wiring here

**Hardware of the lab's protocol for whole-cell recordings** ([Jordan 2021](https://doi.org/10.1016/j.xpro.2021.100347)). Is it the same on rig 4?

- [ ] Amplifier MultiClamp 700B with headstage CV-7B (see below)
- [ ] Micromanipulator Luigs & Neumann Mini 25, four axes, control box SM-5 with its hand control
- [ ] The Micro1401 with Spike2 is replaced by the NI board: it has no driver here

**Stimulation (Stim page)**

- [ ] Patch clamp is the only module here. Its output is `command.output`, above. ECT, TMS, DBS and transcranial are controlled on the auxiliary computer
      (rig4-2p-aux), opto on the imaging computer (rig4-2p); light for the closed loop comes from `pulse_outputs`
- [ ] A protocol against an oscilloscope, before it goes to the amplifier: size, times, 0 V before and after

<a id="micromanipulator"></a>**Micromanipulator**

- [ ] Serial port of the SM-5 (`manipulator.com_port`); 38400 baud
- [ ] Number of each axis in the control box (`manipulator.axes.<axis>.unit`), and in which direction the count of z and of the approach axis goes on the way
      into the brain (`deeper`: 1 up, -1 down). Without a pipette
- [ ] Does the hand control work while the PC is connected ("Connection to PC is established" in the display)? And after *Leave to the hand*?
- [ ] Stop during a way; the serial cable pulled out during a way; the program ended in the Task Manager during a way: it stands still within one small step
- [ ] The serial cable pulled out and put back: *Take control* brings it back without a restart of pyRIS
- [ ] Does the control box disturb the recording? Noise of Vm and Im with a model cell in three cases: pyRIS has control, the hand control has it, the box is off
- [ ] A step of 2 µm and a way of 500 µm at 30 µm/s: size and time. The slow speed that is set at the box is the upper limit
- [ ] Limits: 1000 µm deep, 50 µm/s inwards, 200 µm/s otherwise are a guess (`manipulator`)

**MultiClamp 700B, with a model cell**

- [ ] The outputs in the Commander: membrane current and membrane potential at the primary and the secondary output, in both modes
- [ ] pyRIS shows the mode, the gains and the sensitivity that the Commander shows, and follows within about 0.1 s when one is changed
- [ ] Vm and Im stay the same when a gain is changed, also that of the secondary output, and when the mode is changed
- [ ] A command of 100 pA and of 10 mV, measured at the model cell
- [ ] The Commander closed and started again while pyRIS listens: it says so, and follows again

**To check with the real board, first with a model cell in place of the mouse**

- [ ] The internal channel that reads the command back exists (`_ao0_vs_aognd`), and shows the seal test without a shift between the channels
- [ ] The command is at 0 V after Stop, after closing the program, and after the program was ended in the Task Manager (there it may not be)
- [ ] With a holding value and a seal test: end only the reading process in the Task Manager. Listening begins again by itself (simulated: after 1.6 s), the command
      is at the holding value. What is it in between? The same with the cable of a USB board pulled out and put back
- [ ] A change of the holding value during a seal test, and at the end of a protocol: no jump to 0 in the recorded command
- [ ] Seal test and resistances against the known values of the model cell, in both modes
- [ ] A protocol of ten minutes together with a recording, no samples lost
- [ ] Delay of the closed loop, from the perturbation to the light, on a second recorder. The program shows its own measure, which does not know about
      the time inside the board
- [ ] Closed loop with an acceptable delay of 1 ms and of 0.5 ms: what the panel says at *Reached* and *Start of the output*, and how busy the processor is.
      If it is too slow: does the board allow the other way of waiting (`_wait` in `src/pyris/drivers/patch/ni.py`), and with USB, is it faster with a smaller
      `ai_usb_xfer_req_size`?
- [ ] The pulses have the right width and number (boards of the M series need a second counter for more than one pulse)
- [ ] Vm and Im recorded by this program and by another one at the same time: same values
- [ ] The stack ID is that of the main program, for several recordings in a row
