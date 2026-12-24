# rig2-wf-1c: to do

Widefield engine, one camera with two light sources, recorded frame by frame in turn.

Known:

- Camera: pco.edge 4.2 on Camera Link, the same as on rig1-wf-2c
- Light: LED 470 nm and LED 405 nm; the 405 nm one is for the hemodynamic response (`HR_LED` in the LabVIEW program)
- Two computers: one for imaging (settings file GK_RIG02_WID.ini) and one auxiliary computer (GK_RIG02_WAX.ini; told on 24 December 2026)

Present wiring **on the auxiliary computer**, from its settings file (March 2026), all on its board Dev1. pyRIS runs on the imaging computer:

| What | Line |
|---|---|
| LED 470 | port0/line2 |
| LED 405 | port0/line4 |
| Exposure output of the camera (**input**) | port0/line6 |
| LED on before a recording | port0/line11 |
| Air puff | port0/line0 |
| Start of an experiment, liquid reward | port0/line1 |
| Eye camera triggers | port0/line9 (also screen off), line3 (also `twr.trigger_output`, `twp.reward_output`) |
| Laser trigger of another program (`ccls.trigger_line`) | port0/line5 |
| ECT trigger and disconnection, EEG trigger | port0/line8, line12, line10 |
| Virtual reality: perturbation, visual flow, running, running in playback (outputs) | ao0 to ao3 |

To do:

- [ ] **The camera runs without a trigger input** (told on 24 December 2026), so it runs at its own rate and its exposure output switches the
      LEDs (`board.frames_started_by: camera`). For this the exposure output must be on a PFI input of the board that has the LEDs. PFI0 is
      planned in `rig.yaml`: check that it is free
- [ ] **LEDs and exposure output are on the auxiliary computer's board.** pyRIS switches the LEDs from the imaging computer: has it an NI board of its
      own? Then these three signals must move there. The lines in `rig.yaml` are the program's defaults until then
- [ ] The settings file of the imaging computer does not fit this setup: it has four setups A to D with a pco.panda camera, and neither a pco.edge nor
      these LEDs. Nothing was taken from it. Is it outdated?
- [ ] The file of the auxiliary computer also lists a 565 nm LED and the exposure of a second camera: from another time, or still there?
- [ ] Windows name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings (is it the PC of rig2-2p?)
- [ ] Camera serial number
- [ ] File suffix of the 405 nm channel: `ch405` was chosen here, because both channels may have the same emission
- [ ] 405 nm for the hemodynamic response: is no other emission filter needed?
- [ ] LEDs: which line switches which one (TTL), highest switching rate
- [ ] Filters and dichroics (Optics page, saved as `optics.yaml` here)
- [ ] NI board: exact model, name in NI MAX, and the wiring: which line goes to camera, LEDs, shutter and trigger
- [ ] Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings
- [ ] `ready: true` in `rig.yaml`, start with hardware, and go through Test outputs on the Devices page
- [ ] First recording: compare frame count, brightness and `.wid` file with the program used until now
