# rig4-eye: to do

The eye tracker (`engine: eyetracker`) has only run with simulated devices.

**To find out**

- [ ] Windows name of the PC: `rig.computers` in the lab's private settings
- [ ] Camera: model, its name in NI MAX (`camera.name`), size and kind of its images. 8-bit mono, YUY2 and UYVY can be used
- [ ] One eye or both? The LabVIEW program had a second one for the right eye (`.eyeR`). One window is for one eye
- [ ] Shutter signal: Dev2/port0/line2 comes from the settings file of the LabVIEW programs
- [ ] `current_stack_id_file` in the lab's private settings: the same path as for rig4-aux
- [ ] Attribute of the exposure time in NI MAX, and its unit. The LabVIEW program used `CameraAttributes::Exposure::Value`, in seconds

**To check with the real camera**

- [ ] The image is not upside down or mirrored compared with the LabVIEW program
- [ ] Images are counted without gaps for an hour, also while the window is moved and used. Does the number of the driver jump when
      an image is lost?
- [ ] One `.eye` file per shutter opening, with the stack ID of the leader; callioPY and calliope read it (`load_eye_monitor_data`,
      `find_saccades`)
- [ ] The auxiliary recorder runs on the same board at the same time without an error

**Before only the values are saved** (`save.images: check`)

- [ ] Run `pyris-eye` on recorded `.eye` files of several mice and compare with the offline analysis: position, diameter, and the part of
      images without a pupil. Look at the images where the two differ
      (`pupil_diam` of `find_saccades` is the radius, `pupil_diameter` of pyRIS the diameter: a factor of 2)
- [ ] The same for the whisker pad
