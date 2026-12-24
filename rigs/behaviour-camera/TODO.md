# behaviour-camera: to do

The behaviour camera (`engine: behaviour`, experimental) has only run with a simulated camera and with recordings that were played. The LabVIEW
program eye_monitor stays in use until this list is done. How it works: `docs/behaviour-camera.md`.

**To find out**

- [ ] On which computer the camera is, and its Windows name: `rig.computers` in the lab's private settings
- [ ] Which camera it is (The Imaging Source DMK 22BUC03 on USB?) and its name in NI MAX: `camera.name`. Does NI MAX show it?
- [ ] Its present size and kind of image, and images per second, in NI MAX. They are used as they are set there
- [ ] The name of its exposure in NI MAX, Camera Attributes: `camera.exposure_attribute`, and its unit
- [ ] Board and digital input with the start signal: `trigger.device`, `trigger.line`. Without a signal, recordings are started by hand
- [ ] `current_stack_id_file` in the lab's private settings: the file that the leader writes, in a folder that both computers reach
- [ ] A network for the body parts of this setup, trained in DeepLabCut: `tracking.model`

**To check with the real camera** (marked CHECK in `drivers/behaviour_camera/imaqdx.py`)

- [ ] The image is not upside down, its size and grey values are those of eye_monitor
- [ ] It records for an hour while the imaging runs: no image lost, and the same number of images as in the file of eye_monitor for the same signal
- [ ] The numbers of the images go up by one: does the driver count them, so that lost ones are seen?
- [ ] With the tracking on, nothing changes in the recording of this computer (auxiliary recorder: no lost samples)
- [ ] calliopy reads the .eye files (`load_eye_monitor_data`), also one that was made of a video (`--to-eye`)
- [ ] MATLAB reads the videos (`VideoReader`), with the same grey values as pyRIS
- [ ] A bright background behind the whiskers, if they are to be followed: in front of a dark one they are hardly seen
- [ ] The stack ID is that of the leader, for several recordings in a row, and for one with several files
