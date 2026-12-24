# rig1-wf-1c-4x-vr: to do

The virtual reality (`engine: vr`, units A to D) has only run with simulated devices. The present program stays in use until this list is done.

Known:

- Two flat LCD displays in front of each mouse, which meet in a V ahead of it (told on 24 December 2026)
- The visual flow comes from the VR controller of the same setup: Dev1/ao1, Dev3/ao1, Dev5/ao1, Dev7/ao1 for A to D
- The recorders have a channel for the grating that is shown (`StimulusID`) and one for a photodiode on the left display (`ScreenPhotodiode`)

**To measure, for each of the four** (page Stimulus, or `screen.flat`)

- [ ] Width and height of the visible part of one display
- [ ] Angle between the two displays
- [ ] From the eye of the mouse straight ahead to the edge where the displays meet
- [ ] Height of the eye above the lower edge of the visible part
- [ ] What is not visible where they meet: both frames together

**To find out**

- [ ] Which computer draws, and is it one for all four? Its Windows name: `rig.computers` in the lab's private settings
- [ ] Number of each display among the screens of that computer, its resolution and rate. The two of a setup have to stand side by side on the desktop of
      Windows, with the same resolution and rate
- [ ] Is the graphics card fast enough for all eight displays at once?
- [ ] Which program draws now, and which stimuli? The settings of the LabVIEW programs name drifting gratings in eight directions (0 is up, clockwise)
      with voltages from 0 to 4 V in steps of 0.5 V. Which voltage belongs to which direction? Then `gratings.conditions`
- [ ] On which analog input does the visual flow of each setup arrive? A board gives its inputs to one program only: not the board of an encoder
      (Dev1, 3, 5, 7) or of an auxiliary recorder (Dev2, 4, 6, 8)
- [ ] Which analog output tells the recorder the stimulus?
- [ ] `position.units_per_volt`: how far the tunnel moves for one volt. The value here is that of rig 4

**To check with the real devices**

- [ ] Both displays of a setup change with the same picture, without a line that runs through them. If not: let the graphics card join them into one screen
- [ ] The horizontal lines go on from one display to the other without a step, seen from the place of the eye
- [ ] Brightness: LCD displays look darker from the side. Are both the same at the eye, and is the grey between two gratings their mean?
- [ ] No late pictures in the overview over half an hour, with all four on and all other programs of this PC running
- [ ] Time from the voltage to the light, with the photodiode
- [ ] Stop or restart one: the other three go on
