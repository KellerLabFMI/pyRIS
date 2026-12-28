# rig2-wf-1c, part eeg: to do

EEG on Listener 1 of rig2-wf-1c (rig2-wf-1c-aux), not on the computer with the images (told on 26 December 2026; it replaces what was told the day
before). Earlier it was a setup of its own here, rig2-eeg.

EEG with the present Open Ephys acquisition board, without Open Ephys (`engine: electrodes`). It has only run with simulated devices. The driver
gives the same numbers as the Open Ephys plugin when both talk to the same imitation of the board; a real board has not been tried.

Known, from pictures of Open Ephys 0.6.7 and HACER-MAN and from the LabVIEW settings, 24 December 2026:

- Board with Open Ephys's own FPGA (plugin "OE FPGA Acquisition Board" 0.2.7), one headstage with 32 electrodes at port A, 30 kHz, 0.09 to 7603.8 Hz,
  offset filter 0.58 Hz, analog inputs on, accelerometer off
- The sync pulse is high for 0.5 to 1 s and low for 0.5 to 1 s, each time by chance: measured in the channel EEGsync of one recording

- HACER-MAN started Open Ephys when the widefield program told it so inside LabVIEW, not by a signal on a wire (as far as the program can be read). **pyRIS
  needs a cable** with "pyRIS start trigger out" of the imaging computer

**To find out**

- [ ] **The NI lines of the EEG.** `lines` in `rig.yaml` has Dev2/port0/line0 and line1 from the LabVIEW settings of the auxiliary computer, and Dev2 is there in NI MAX of
      Listener 1 (USB-6001, picture of 26 December 2026). To check: are the two cables still on these lines?
- [ ] The cable for the start trigger: best to the first digital input of the board (then `trigger.channel: TTL1`), because it is read there on the clock of
      the samples. Entered now is the line `eeg.trigger_line` of the LabVIEW settings (Dev2/port0/line1); they also have `eeg.trigger` (Dev1/port0/line10)
- [ ] Nothing else uses Dev2/port0/line0 and line1 while pyRIS runs (HACER-MAN is closed)
- [ ] Share the folder of the Main (rig2-wf-1c) once in Windows and look at *Settings, Main and Listeners* on this computer: [how](../../../../docs/setups-and-devices.md#main-and-listeners-on-several-computers)

**Stimulation (Stim page)**

- This board only records. ECT and the other stimulators are controlled on the auxiliary computer or the imaging computer.

**In line with the images**

- [ ] The files are on another computer than the images: enter its folder for the data viewer of rig2-wf-1c (`ephys_folders`)
- [ ] A light that is seen by the camera and by an input of this board, at the start and at the end of a long recording: are both at the same time in the data viewer?
      Once with the imaging as main, and once with this program (*Main: EEG, listener: Imaging*). The cable of the start trigger is needed
      in both cases

**To check with the real board**

- [ ] The version of its FPGA program (shown at the bottom of the window). The driver knows 0.3 to 1.x and refuses newer ones
- [ ] The libraries of Open Ephys are found (`%LOCALAPPDATA%\Open Ephys`), otherwise `electrodes.library`
- [ ] Before any mouse: the same signal of a generator recorded with Open Ephys and then with pyRIS, at an electrode and at ADC1. Same size, same
      sign, same offset
- [ ] Impedances (tab *Impedances*) of known resistors, or of the same electrodes with Open Ephys and with pyRIS. The signal of the generator is the same
      before and after
- [ ] Shunts (tab *Impedances*): a wire between two of these resistors. Only these two are red, each with the name of the other one. The wire away: none is red
- [ ] `load_EEG.m` reads the files, and finds the sync pulses in channel 33
- [ ] An EEG and the auxiliary recorder aligned by the sync pulse: same shift from the first pulse to the last
- [ ] A recording of an hour: no message about samples that were left out
- [ ] Stop and Listen again; the program ended in the Task Manager and started again; the USB cable pulled out while listening
