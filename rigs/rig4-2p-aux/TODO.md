# rig4-2p-aux: to do

The auxiliary recorder (`engine: auxrec`) has only run with simulated devices. The LabVIEW program AuxRec stays in use until
this list is done.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [x] Which input has which signal: from two `.ach` files that AuxRec wrote on this setup in December 2026. They have the nine channels of
      `rig.yaml`, on Dev2 at 1000 Hz and 10 V. The other three of AuxRec's settings file (Opto ON, LED ON, OPTO PB) are not recorded
- [ ] Opto (ai6) and Control LED (ai9) had no signal in these two recordings: see each of them once with the light on
- [x] GratingID: the voltages in `rig.yaml` are those of `movgrating_VR.py` in `VR_core` (revision 627), the lab's main version: 0° is 3.5 V.
      Only the copy in `VR_EEG`, for the EEG setup, puts out 0.5 V less
- [ ] Model of the board (its name is Dev2). Is `terminal: RSE` right for all inputs? The `.ach` files do not say it
- [ ] `current_stack_id_file` in the lab's private settings: the file that the main program writes, in a folder that both computers reach. The same
      path for rig4-2p, which writes it, and for this setup, which reads it

**To check with the real board**

- [ ] The board samples for some hours without an error, also while the window is moved and used
- [ ] The same shutter signal recorded by AuxRec and by pyRIS: same channels, same values in volts, 1 s before and after
- [ ] The stack ID is that of the main program, for several recordings in a row, and for one with several files
- [ ] Main program not reachable (network cable out): the recording is kept as `aux_...`, with a message
- [ ] Channels page: is the highest sampling rate that of the board's data sheet, divided by the number of channels?
- [ ] callioPY and calliope read the files (`load_lvd`, `parse_ach`, `load_exp`)

**Training (Training page)**

Valves and air puff act on the animal. No line is entered here, and pyRIS opens nothing before one is. The driver (`drivers/valves/ni.py`) has not run on a board.

- [ ] Input of the lick detector, and its voltages without and with a lick. It is none of the nine channels of `rig.yaml`
- [ ] Line of the water valve. `Dev2/port0/line1` is named for the reward in the LabVIEW settings, but also as a line that starts recordings (`loSt.trigger_line`). Which is true?
- [ ] Line of the air puff. Is it a line that can be timed by the board (a counter, or port0 of an X Series board)?
- [ ] Does the 2D tunnel of the virtual reality give the reward on a line of its own? One line is only driven by one program
- [ ] With an oscilloscope, no animal: length of the openings, all lines low after an opening, after *Stop training*, when the program is closed, when it is ended by force in the middle of an
      opening, and while the computer starts
- [ ] Time from a lick to the opening (expected: up to 0.1 s)
- [ ] Volume of one drop for the time that is entered: *Test* with 100 openings, and weigh the water

**Stimulation (Stim page)**

The pulses are played by Dev2 and started by the start trigger. The driver (`drivers/pulse_out/ni.py`) has not run on a board.

- [ ] Which NI board is Dev2? For pulses on port0 it needs a clock of its own for digital lines (X Series, 63xx). *Requirements and limits…* on the Stim page asks the board. Without
      it only the analog outputs can give pulses
- [ ] Steps of 10 µs, with an oscilloscope: a pulse of 10 µs, the delay from the start trigger to the first pulse, and a pattern longer than 20 s (it is loaded in pieces): no gap, nothing twice
- [ ] The same while the recorder saves all channels: neither the recording nor the pulses may suffer
- [ ] Opto trials by chance: is there a control light, and on which line? Which line of Dev2 goes to the VR controller for mismatches (`stim_lines.opto.control`, `mismatch`)?
- [ ] Opto power by voltage: does the laser on `Dev2/ao3` have an analog input, and how many volts are its full power? The VR controller sets ao0 to ao2 of the same board by software: does that go on while
      the pulses play? If not, put the laser on a digital line
- [ ] Photoconversion: `Dev2/port0/line7` (`ccls.trigger_line` in GK_RIG04.ini). Is it free, and is a laser connected to it?
- [ ] Photoconversion: which laser is on this line, is it 405 nm, does its TTL input switch it, and how many mW reach the brain? In the lab's paper
      (O'Toole, Oyibo and Keller 2023): 405 nm, 100 mW, spot of 3 mm, 1 s of light. pyRIS does not set the power
- [ ] Photoconversion at a visual onset: which input shows it? `GratingID` is 0 V without a grating and 1.5 V or more with one, so
      it can be used. Until somebody has chosen it, `events.visual.channel` is empty and this choice is refused
- [ ] Photoconversion at mismatch: is `Perturbation` 1 V while the visual flow is halted (`events.mismatch`)?
- [ ] Photoconversion at events needs the running signal in cm per volt: calibrate the ball, then enter it on the Stim page
- [ ] Photoconversion at events: record the laser trigger on an input and measure how long after the event the light comes (expected: up to about 10 ms)
- [ ] Photoconversion with mirrors: no lines are known here (**placeholders**). They would need two analog outputs of Dev2 that the VR controller does not use
- [ ] The start trigger of the recording on `/Dev2/PFI0` (`rms.trigger_playback`), the same signal as the channel `shutter`: is it there?
- [ ] Opto: `Dev2/ao3` (`rms.AO_opto`), 0 or 5 V to the laser's TTL input. Is it a digital input, or does the voltage set the power? In the second case
      pyRIS must not be used for it: it always gives 5 V
- [ ] **Clash with the VR controller**: its playback uses the clock of the analog outputs of the same board. While it plays, an ao line cannot
      stimulate. Better: move the opto line to a free line of port0, which has a clock of its own
- [ ] ECT and TMS: no line in the LabVIEW settings of this setup, so both are **placeholders** ("line not set", never driven). This computer is the
      recommended place for them: choose free lines of port0
- [ ] DBS and transcranial: **placeholders** as well. A line here, or the computer of the stimulator
- [ ] tTIS: **placeholder**. Which two current stimulators? They need an analog input, have to follow 2 kHz with the electrodes connected, and have to be isolated from each
      other and from the board
- [ ] tDCS: **placeholder**. Which current stimulator? It has to follow a steady voltage for many minutes; one for pulses may not
- [ ] tTIS and tDCS: outputs. The VR controller plays on ao0 to ao2 of Dev2 with the clock of its analog outputs, and only one program can use that clock. So a second board
      with at least two analog outputs and the start trigger, or an experiment without the VR controller
- [ ] tTIS and tDCS: enter on the Stimulation page how many mA each stimulator gives for one volt (in the range set at it), and the highest current that is allowed. Look at the current
      through a resistor for the entered value, before the first animal
- [ ] tTIS: in saline, look at both currents and at the beat between the pairs with an oscilloscope
- [ ] tTIS and tDCS: end pyRIS by force (Task Manager) while the current goes through a resistor. The outputs have to go to 0 V within a few seconds
- [ ] tTIS and tDCS: record the current on an input of the auxiliary recorder, if the stimulator has an output for it. At 1000 samples per second the 2 kHz cannot be seen, only that something is on
- [ ] An electrical stimulation output is named in the air puffer's settings (`airpuffer.el_stim_output`, `Dev2/port1/line1`). What is it for? port1 has no clock,
      so pyRIS cannot use it as it is
- [ ] Own modules on an analog output: look at every shape with an oscilloscope. Do the volts and the limits hold, and is the output at 0 V before, between and
      after the pulses, after *Stop stimulation* and when the program is closed?
- [ ] Record each trigger on an input of its own: the trace shows what was really given
- [ ] With an oscilloscope, nothing connected to an animal: first pulse after the start trigger, all lines low after the last pulse, after *Stop stimulation*,
      after an error and when the program is closed; only one run of pulses in a recording of several files
- [ ] Sound: on which computer is the sound card (NI PCI-6738, amplifier TDT SA1, speaker TDT MF1)? The LabVIEW programs name `Dev4/ao14`,
      but no setup. **Placeholder** until then. It needs a start trigger on a PFI input of the card (`sound_out.start_in`)
- [ ] Sound: volts of each tone at the wanted level. The calibration tables (`FIR_tonotopy.csv`, 2022) have three levels, but do not say which. Calibrate with the
      microphone (PCB 378C01), and set `sound_out.highest_v` to what amplifier and speaker take
- [ ] White noise of the air puffer (`airpuffer.noise_output`, `Dev2/ao1`): the VR controller gives the visual flow on this output, so pyRIS does not use it for noise
- [ ] Sound: T junction from the sound output to an input of the auxiliary recorder (which one?). At 1000 samples per second 4, 8, 16 and 32 kHz can look like a flat
      line there: another rate, for example 1100 Hz, shows when a sound was on

**Triggers and behaviour events** (nothing of this has run on a board; first without an animal)

- [ ] Delay: a pulse generator to an input of the recorder, a module that waits for this trace, and its line to an oscilloscope. How long from the edge to the pulse? Expected: up to about 10 ms.
      Compare with the delay that the page shows
- [ ] The same while all channels are recorded and the imaging runs: no sample may be missing in the `.lvd`
- [ ] Reading the inputs every 5 ms: does Dev1 deliver them in time for an hour? If the program falls behind, raise `analog_in.trigger_block_ms`
- [ ] A module on a digital line and one on an analog output of Dev2, each with its own trigger, at the same time: does the board start each one alone?
- [ ] The same module again and again, 1000 times: is each trigger followed by its pulses, and is the line low in between?
- [ ] Behaviour events: which lines have the air puff and the water spouts (same question as for the training)? None is entered until somebody knows
- [ ] Behaviour events: *Give once*, *Stop all events* and closing the program, with the valve connected and by eye
- [ ] Values of Main as triggers (Settings, *Triggers*, on both computers): which network connects them, and do the firewalls let the ports 46711 to 46713 through? Then a ROI as trigger: measure the
      delay from a flash on the detectors to the pulse with an oscilloscope, and compare it with what the table of the script says
