# behaviour-camera: to do

The behaviour camera (`engine: behaviour`) has only run with a simulated camera and with recordings that were played. The LabVIEW
program eye_monitor stays in use until this list is done. How it works: `docs/behaviour-camera.md`.

**To find out**

- [ ] On which computer the camera is, and its Windows name: `rig.computers` in the lab's private settings. A camera on the auxiliary computer of a setup is
      best a part of that one, as on rig 4: `rigs/rig4-2p-aux/behaviour`
- [ ] Which camera it is (The Imaging Source DMK 22BUC03 on USB?) and its name in NI MAX: `camera.name`. Does NI MAX show it? If it does, but the camera
      cannot be opened: Windows, Settings, Privacy, Camera has to allow desktop apps to use it
- [ ] Its present size and kind of image, and images per second, in NI MAX. They are used as they are set there
- [ ] The name of its exposure in NI MAX, Camera Attributes: `camera.exposure_attribute`, and its unit
- [ ] Board and digital input with the start signal: `trigger.device`, `trigger.line`. Without a signal, recordings are started by hand. In the settings
      files of the LabVIEW programs (`eyemonitor.trigger1`, revision 687) it is:

      | Computer | Input |
      |---|---|
      | rig4-2p-aux | `Dev2`, `port0/line2` |
      | rig2-2p-aux | `Dev1`, `port0/line1`, which is also the input of the shutter (`rms.DI_shutter`) |
      | rig2-wf-1c-aux | `Dev1`, `port0/line9`. The air puffer has the same line (`airpuffer.screen_off`) |
      | rig1-wf-optostim-aux | `Dev6`, `port0/line6` |
      | rig1-wf-2c-aux | none |

- [ ] Digital inputs that get a copy of the stimulation, and their names: `stimulation.inputs`, or on the page Settings, Stimulation. A T junction at the
      line that the Main computer drives, on lines of port0 of the same board, so that short pulses are not missed. The pulses need more than 2.2 V
- [ ] `current_stack_id_file` in the lab's private settings: the file that the Main computer writes, in a folder that both computers reach
- [ ] `training.folder`: the folder that this computer and the one with the graphics card share. It is entered in the window and stays in the profile
- [ ] A network for the body parts of this setup: does one of `networks/` fit, or has one to be trained? `tracking.model`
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

**Before only some of the images are saved** (*Saved are*: one every few seconds)

- [ ] Measure the pupil in recorded files of several mice again (`uv run pyris-track S1-T1234.eye --pupil`) and compare with the present offline analysis: place,
      diameter, and in how many images no pupil was found. Look at the images where the two differ. `pupil_diam` of `find_saccades` is the
      radius, `pupil_diameter` of pyRIS the diameter: a factor of 2
- [ ] The same for the whisker pad (`--pad`)
