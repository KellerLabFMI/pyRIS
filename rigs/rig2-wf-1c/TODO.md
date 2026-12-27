# rig2-wf-1c: to do

Widefield engine, one camera with two light sources, recorded frame by frame in turn.

Known:

- Camera: pco.edge 4.2 on Camera Link, the same as on rig1-wf-2c
- Light: LED 470 nm and LED 405 nm; the 405 nm one is for the hemodynamic response (`HR_LED` in the LabVIEW program)
- Two computers: one for imaging, where pyRIS runs (settings file GK_RIG02_WFI.ini, earlier GK_RIG01_WID1.ini), and one auxiliary computer
  (GK_RIG02_WFX.ini, earlier GK_RIG02_WAX.ini). Both files are from the Iris repository, read on 24 December 2026

**Plan** (decided on 24 December 2026): the LEDs move from the auxiliary computer to the imaging computer, so that pyRIS switches them. The
imaging computer's board gets a copy of the camera's exposure output. The auxiliary computer gets a copy of each LED signal, so that the
auxiliary recorder keeps recording the traces.

| Signal | Now | Planned |
|---|---|---|
| LED 470 | auxiliary computer, output Dev1/port0/line2 | imaging computer, output Dev3/port0/line1; copy to the auxiliary recorder (channel `470_LED`) |
| LED 405 | auxiliary computer, output Dev1/port0/line4 | imaging computer, output Dev3/port0/line2; copy to the auxiliary recorder (channel `HR_LED`) |
| Exposure output of the camera | auxiliary computer, input Dev1/port0/line6 | stays there; copy to the imaging computer, input Dev3/PFI0 |
| Start signal of a recording | auxiliary computer, output Dev1/port0/line1; the imaging computer reads it on Dev3/port0/line0 (`wid.trigger`) | imaging computer, output Dev3/port0/line0; the auxiliary recorder follows |

The lines on Dev3 are those that GK_RIG02_WFI.ini already names for these signals (`wid.470LED_out`, `wid.HR_LED_out`,
`wid.cam_exp_cntEdges`). Whether they are wired is not known.

Other lines of the imaging computer's board in that file: Dev3/port0/line0 (**input**: exposure output, also `wid.trigger`), line3 (shutter of
a 561 nm laser), PFI1 (`wid.trigger_source`), and an Arduino on COM3.

Other lines of the auxiliary computer's board Dev1, which stay as they are:

| What | Line |
|---|---|
| LED on before a recording | port0/line11 |
| Air puff | port0/line0 |
| Liquid reward (until now also the start signal) | port0/line1 |
| Eye camera triggers | port0/line9 (also screen off), line3 (also `twr.trigger_output`, `twp.reward_output`) |
| Laser trigger of another program (`ccls.trigger_line`) | port0/line5 |
| ECT trigger and disconnection, EEG trigger | port0/line8, line12, line10 |
| Playback triggers | PFI0, PFI1 |
| Virtual reality: perturbation, visual flow, running, running in playback (outputs) | ao0 to ao3 |

To do:

- [x] The auxiliary recorder, the EEG and the behaviour camera are on the auxiliary computer, [rig2-wf-1c-aux](../rig2-wf-1c-aux/TODO.md); this one has only the
      imaging (told on 26 December 2026)
- [ ] **The camera runs without a trigger input** (told on 24 December 2026), so it runs at its own rate and its exposure output switches the
      LEDs (`board.frames_started_by: camera`). For this the exposure output must be on a PFI input of the board that has the LEDs.
      The settings file names Dev3/PFI0 for it (`wid.cam_exp_cntEdges`), and it is entered in `rig.yaml`
- [ ] Move the LEDs as planned above. Take their cables off line2 and line4 of the auxiliary computer: these are outputs of the LabVIEW program,
      so two outputs would drive one LED. The copies go to the inputs of the auxiliary recorder, not to line2 and line4
- [ ] pyRIS sets all lines of port0 as outputs, also those it does not use: nothing that sends a signal may stay plugged into port0 of Dev3. The
      exposure output must not go to line0, only to PFI0
- [ ] **Check: is it on purpose that the auxiliary computer sends the start signal?** Today it comes from its Dev1/port0/line1 (`loSt.trigger_line`
      in GK_RIG02_WFX.ini; the file of the imaging computer names no such output, only the input `wid.trigger`). Find out why, and whether
      anything else on that computer depends on it, before the cable is moved
- [ ] **pyRIS start trigger out**, after that check: pyRIS sends it, high during a recording, and the auxiliary recorder follows (told on
      24 December 2026; `board.recording_trigger_line`). Take the cable off line1 of the auxiliary computer first, otherwise two outputs drive
      one line. Line0 of Dev3 was chosen here, because the shared line seems to end there: check
- [ ] Is the 561 nm laser shutter still on Dev3/port0/line3, and what does the Arduino on COM3 do? Until March 2026 the file
      was called GK_RIG01_WID1.ini, so parts of it may be from an earlier setup
- [ ] The file of the auxiliary computer also lists a 565 nm LED and the exposure of a second camera: from another time, or still there?
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings (is it the PC of rig2-2p?)
- [ ] Camera serial number
- [ ] File suffix of the 405 nm channel: `ch405` was chosen here, because both channels may have the same emission
- [ ] 405 nm for the hemodynamic response: is no other emission filter needed?
- [ ] LEDs: highest switching rate (TTL)
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [x] NI board of the imaging computer: Dev3 is a USB-6009 (NI MAX, 26 December 2026). Dev1 (USB-6002) and Dev2 (USB-6001) have a red mark there: usually boards that are entered but not found
- [x] The USB-6009 cannot switch the two LEDs in turn: all its digital lines are set by software only, and its one counter only counts. One LED that stays on is possible with it (pull request
      453). For both in turn the PCIe-6363 of the auxiliary computer switches them, timed by the exposures of the camera (pull request 458, with the list of the cables)
- [ ] What makes the two LEDs change with the frames today? The settings file of the auxiliary computer has the lines, and there is an Arduino program of the lab for it (`Widefield/LED_driver/LED_driver.ino`
      in the Iris repository: exposure output in, LEDs out). Look where the cables of the two LED drivers go
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now

**Stimulation (Stim page)**

Where a line should be: on the imaging board only if the pulses have to fall at a known place in a frame. Otherwise an auxiliary computer is
enough, started by the start trigger of the recording; then the times are exact to a sample of that board.

- [ ] Photoconversion: `Dev1/port0/line5` of the auxiliary computer (`ccls.trigger_line` in GK_RIG02_WFX.ini, the laser trigger of another program). Still in use?
- [ ] Photoconversion: which laser is on this line, is it 405 nm, does its TTL input switch it, and how many mW reach the brain? In the lab's paper
      (O'Toole, Oyibo and Keller 2023): 405 nm, 100 mW, spot of 3 mm, 1 s of light. pyRIS does not set the power
- [ ] ECT: `Dev1/port0/line8` of the **auxiliary computer**, and `Dev1/port0/line12` for the relay that disconnects the EEG (`ect.trigger_line` and
      `ect.disconnection_line` in GK_RIG02_WFX.ini). Recommended place: there, with the start trigger, because the EEG and the relay are there too
- [ ] EEG relay: is high = disconnected? pyRIS sets it from 200 ms before to 200 ms after the shock, as in the settings file
- [ ] TMS: `Dev1/ao3` of the auxiliary computer (lab book of 28 May 2026 and `TMS_screen.vi`: 5 V pulses;
      `rTMS_stim.vi`, `rTMS_sweep.vi` and `aiTBS.vi` name the same output, but no setup). The settings file uses the same output for the
      running speed in playback (`rms.AO_running_Playback`), so both cannot be used together: confirm it or choose another line
- [ ] DBS and transcranial: no line in any LabVIEW settings file, so both are **placeholders** ("line not set", never driven). Recommended: an auxiliary
      computer with the start trigger, or the computer of the stimulator. Name the stimulator, its trigger input and a free line
- [ ] tTIS and tDCS: both are **placeholders** (outputs, mA for one volt and highest current not set, never driven). They come from analog outputs of an auxiliary
      computer's board. What it needs is in the to-do list of rig4-2p-aux
- [ ] On the imaging board these modules are not possible yet, because the camera runs at its own rate (issue #52). Until then: auxiliary computer
- [ ] Is the start trigger of the recording on `/Dev1/PFI0` of the auxiliary computer's board (`rms.trigger_playback` in its LabVIEW settings)? Its edge starts
      the pulses there (`pulse_out.start_in`)
- [ ] The auxiliary computer has no auxiliary recorder in pyRIS yet (like that of `rig4-2p-aux`): its inputs, stack ID file and stimulation lines have to be entered before
      its Stim page can be used
- [ ] Sound: on which computer is the sound card (NI PCI-6738, amplifier TDT SA1, speaker TDT MF1)? The LabVIEW programs name `Dev4/ao14`,
      but no setup. **Placeholder** until then. It needs a start trigger on a PFI input of the card (`sound_out.start_in`)
- [ ] Sound: volts of each tone at the wanted level. The calibration tables (`FIR_tonotopy.csv`, 2022) have three levels, but do not say which. Calibrate with the
      microphone (PCB 378C01), and set `sound_out.highest_v` to what amplifier and speaker take
- [ ] Sound: T junction from the sound output to an input of the auxiliary recorder (which one?). At 1000 samples per second 4, 8, 16 and 32 kHz can look like a flat
      line there: another rate, for example 1100 Hz, shows when a sound was on
