# rig2-eeg: to do

EEG with the present Open Ephys acquisition board, without Open Ephys (`engine: electrodes`). It has only run with simulated devices. The driver
gives the same numbers as the Open Ephys plugin when both talk to the same imitation of the board; a real board has not been tried.

Known, from pictures of Open Ephys 0.6.7 and HACER-MAN and from the LabVIEW settings, 24 December 2026:

- Board with Open Ephys's own FPGA (plugin "OE FPGA Acquisition Board" 0.2.7), one headstage with 32 electrodes at port A, 30 kHz, 0.09 to 7603.8 Hz,
  offset filter 0.58 Hz, analog inputs on, accelerometer off
- The sync pulse is high for 0.5 to 1 s and low for 0.5 to 1 s, each time by chance: measured in the channel EEGsync of one recording

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] Which line has the start trigger. The LabVIEW settings have `eeg.trigger` (Dev1/port0/line10) and `eeg.trigger_line` (Dev2/port0/line1); the
      second one is entered as the input. A digital input of the board itself would be better, because it is read on the clock of the samples: then
      `trigger.channel: TTL1`
- [ ] Nothing else uses Dev2/port0/line0 and line1 while pyRIS runs (HACER-MAN is closed)
- [ ] `current_stack_id_file` in the lab's private settings: the same path as for the other programs of rig 2

**To check with the real board**

- [ ] The version of its FPGA program (shown at the bottom of the window). The driver knows 0.3 to 1.x and refuses newer ones
- [ ] The libraries of Open Ephys are found (`%LOCALAPPDATA%\Open Ephys`), otherwise `electrodes.library`
- [ ] Before any mouse: the same signal of a generator recorded with Open Ephys and then with pyRIS, at an electrode and at ADC1. Same size, same
      sign, same offset
- [ ] `load_EEG.m` reads the files, and finds the sync pulses in channel 33
- [ ] An EEG and the auxiliary recorder aligned by the sync pulse: same shift from the first pulse to the last
- [ ] A recording of an hour: no message about samples that were left out
- [ ] Stop and Listen again; the program ended in the Task Manager and started again; the USB cable pulled out while listening
