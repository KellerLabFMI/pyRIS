# rig1-wf-optostim, fibre photometry: to do

Fibre photometry with two lasers in turn and one detector (`engine: photometry`). It has only run with simulated devices.

Known, from the settings file of the LabVIEW programs (GK_RIG01_STM.ini, revision 687):

| What | Line |
|---|---|
| OBIS 405 nm (control), digital modulation, 0 or 5 V | Dev4/ao0, recorded as `Laser405` |
| OBIS 561 nm (excitation of PinkyCaMP), digital modulation, 0 or 5 V | Dev4/ao1, recorded as `Laser561` |
| Newport 2151, DC mode, emission around 600 nm | recorded as `FiberPhotometry` |

**To find out**

- [x] Is this photometry still in use? It stays (told on 27 December 2026). Who does not need it takes it out in *Settings, Computers*
- [ ] How long was each laser on, how long dark, and in which order? No program or note with it was found. `on_ms: 10` and `gap_ms: 5` are start values
- [ ] Board of the recorder (`analog_in.device`) and the input of each channel: `ai0` to `ai4` in `rig.yaml` only count up. An `.ach` file of an earlier
      photometry recording shows them
- [ ] Which other channels should be recorded (visual flow, perturbation, camera exposure)? Each has a file `devices/signal-*.yaml`
- [x] Exact model of Dev4: USB-6211 (NI MAX, 26 December 2026). Its two analog outputs have a clock, up to 250 kS/s
- [ ] Is power set in Coherent Connection, or should pyRIS set it? Then `device: obis-405` and `device: obis-561` with the `com_port` of each. A laser answers only
      one program at a time
- [ ] Highest power of each laser that is allowed at the fibre (`max_power_mw`, now 50 mW)
- [ ] `current_stack_id_file` in the lab's private settings of rig1-wf-optostim, below `parts:` under `photometry:`

**To check with the real devices**

- [ ] First with the lasers' keys off: an oscilloscope at Dev4/ao0 and ao1 shows one after the other, never both, and 0 V after Lights off, Stop listening, closing
      the window, and **after the program was ended in the Task Manager**
- [ ] Both lasers are in digital modulation mode: no light at 0 V
- [ ] The detector is quicker than `settle_ms`: look at one pulse at a high sampling rate
- [ ] The detector stays below 10 V with both lasers
- [ ] No light of the 470 and 530 nm LEDs or of the opto laser gets into the detector while the widefield camera runs; if it does, the dark gap cannot take it away
- [ ] Unplug the copy of one laser: the lights go off by themselves after 2 s
- [ ] `ready: true` in `rig.yaml`; compare a first recording with an earlier one

**Stimulation (Stim page)**

This program records the auxiliary channels, so it can give the pulses for ECT, TMS and other stimulators, started by the start trigger of the recording. No line
for any of them is in the settings file: all are **placeholders** ("line not set", never driven).

- [ ] Is anything stimulated from this computer? If so: which board, which free lines, and on which PFI input is the start trigger (`pulse_out.start_in`)?
- [ ] Not an analog output of Dev4: its clock switches the two lasers
- [ ] The opto laser of rig1-wf-optostim is on the boards of that setup, and is controlled there
