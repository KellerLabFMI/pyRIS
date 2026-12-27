# behaviour-camera: to do

The behaviour camera (`engine: behaviour`) has only run with a simulated camera and with recordings that were played. The LabVIEW
program eye_monitor stays in use until this list is done. How it works: `docs/behaviour-camera.md`.

**To find out**

- [ ] On which computer the camera is, and its Windows name: `rig.computers` in the lab's private settings
- [ ] Which camera it is (The Imaging Source DMK 22BUC03 on USB?) and its name in NI MAX: `camera.name`. Does NI MAX show it?
      Seen in NI MAX on 26 December 2026: rig1-wf-1c-4x has four DMK 22BUC03, rig1-wf-optostim a FLIR Blackfly S BFS-U3-16S2M and a DMK 22BUC03,
      the auxiliary computer of rig1-wf-2c a FLIR Blackfly BFLY-U3-23S6M, the auxiliary computer of rig2-2p two DMK 22BUC03 and a Logitech camera, that of rig2-wf-1c a DMK 22BUC03. The imaging computers of rig1-wf-2c, rig2-2p and rig2-wf-1c have none
- [ ] Its present size and kind of image, and images per second, in NI MAX. They are used as they are set there
- [ ] The name of its exposure in NI MAX, Camera Attributes: `camera.exposure_attribute`, and its unit
- [ ] Board and digital input with the start signal: `trigger.device`, `trigger.line`; or, on a computer with the auxiliary recorder, its trigger channel (`trigger_in: recorder-start-signal`), without a wire. Without a signal, recordings are started by hand
- [ ] Digital inputs that get a copy of the stimulation, and their names: `stimulation.inputs`, or on the page Settings, Stimulation. A T junction at the
      line that the Main computer drives, on lines of port0 of the same board, so that short pulses are not missed. The pulses need more than 2.2 V
- [ ] `current_stack_id_file` in the lab's private settings: the file that the Main computer writes, in a folder that both computers reach
- [ ] `training.folder`: the folder that this computer and the one with the graphics card share. It is entered in the window and stays in the profile
- [ ] A network for the body parts of this setup: does one of `models/behaviour/` fit, or has one to be trained? `tracking.model`
- [ ] Whether the camera is to be triggered by the imaging. The manual of the colour twin of the DMK 22BUC03 (DFK 22BUC03) lists a trigger input (optocoupler, 3.3
      to 24 V) in its 4-pin connector. pyRIS does not use it yet: the images follow the clock of the camera, at 76 per second at most with 744 x 480 pixels

**To check with the real camera** (marked CHECK in `drivers/behaviour_camera/imaqdx.py`)

- [ ] The image is not upside down, its size and grey values are those of eye_monitor
- [ ] It records for an hour while the imaging runs: no image lost, and the same number of images as in the file of eye_monitor for the same signal
- [ ] The numbers of the images go up by one: does the driver count them, so that lost ones are seen?
- [ ] With the tracking on, nothing changes in the recording of this computer (auxiliary recorder: no lost samples)
- [ ] calliopy reads the .eye files (`load_eye_monitor_data`), also one that was made of a video (`--to-eye`)
- [ ] MATLAB reads the videos (`VideoReader`), with the same grey values as pyRIS
- [ ] A bright background behind the whiskers, if they are to be followed: in front of a dark one they are hardly seen
- [ ] The stack ID is that of the Main computer, for several recordings in a row, and for one with several files
- [ ] The pulses of the stimulation: as many, and at the same times, as in the `_stim.csv` of the Main computer; also the shortest ones. The laser or
      stimulator still gets its full voltage with the T junction (CHECK in `drivers/pulse_in/ni.py`)
