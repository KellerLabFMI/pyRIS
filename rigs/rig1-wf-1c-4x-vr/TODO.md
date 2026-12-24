# rig1-wf-1c-4x-vr: to do

The virtual reality (`engine: vr`, units A to D) has only run with simulated devices. The present program stays in use until this list is done.

Known, from the present program (VR_HAS of the lab's VirtualReality code, state of September 2025):

- Two flat LCD displays in front of each mouse, which meet in a V ahead of it
- One computer draws all eight displays, at 120 pictures per second if the displays can. It must be another one than that of the VR controllers: both have a Dev1
  and use its outputs for different signals
- Visual flow: Dev1/ai0 to ai3 for A to D, against ground (RSE). All four are on one board, so pyRIS reads them in one process for all
- Which grating is shown: Dev1/ao0, Dev1/ao1, Dev2/ao0, Dev2/ao1 for A to D, 0 V for grey, 1.5 V for up and 0.5 V more for each 45 degrees clockwise
- Width of a display: 21.6 cm
- Stimuli: upright stripes that move with the visual flow (`stripes`), and drifting gratings (`screen_gratings`), both drawn evenly on the glass. pyRIS has
  the same, with the values that were measured on the pictures of that program
- Displays by their Windows names, right and left: A 1 and 4, B 3 and 2, C 5 and 8, D 6 and 7. That program warns that they can change when the computer
  was off

Different from the present program:

- Each setup has its own sequence of gratings; there all four show the same grating at the same time
- A slow movement is not lost: there a change of less than 0.013 V from picture to picture is left out, here it counts once it has added up

**To enter or measure, for each of the four** (page Stimulus and Settings, or `screen`)

- [ ] Numbers of the two displays among the screens of the computer. The two of a setup have to stand side by side on the desktop of Windows, with the same
      resolution and rate
- [ ] Width of the visible part of one display: is it 21.6 cm?
- [ ] What is not visible where they meet, both frames together, for the gratings. The present program says about 0.5 cm, but leaves out 1.7 cm of the grating

Only for the tunnel, gratings all around and patches, which are drawn for the eye of the mouse:

- [ ] Height of the visible part of one display
- [ ] Angle between the two displays
- [ ] From the eye of the mouse straight ahead to the edge where the displays meet
- [ ] Height of the eye above the lower edge of the visible part

**To find out**

- [ ] Windows name of the computer that draws: `rig.computers` in the lab's private settings
- [ ] The catalogue describes the recorded grating (`StimulusID`) with 0 to 4 V, the present program gives 0 and 1.5 to 5 V. Which one does the analysis use?
- [ ] `position.units_per_volt`: how far the tunnel moves for one volt. The value here is that of rig 4
- [ ] Is the graphics card fast enough for all eight displays at once?

**To check with the real devices**

- [ ] Both displays of a setup change with the same picture, without a line that runs through them. If not: let the graphics card join them into one screen
- [ ] The horizontal lines go on from one display to the other without a step, seen from the place of the eye
- [ ] Brightness: LCD displays look darker from the side. Are both the same at the eye, and is the grey between two gratings their mean?
- [ ] No late pictures in the overview over half an hour, with all four on and all other programs of this PC running
- [ ] Time from the voltage to the light, with the photodiode
- [ ] Stop or restart one: the other three go on
- [ ] One reading of the four inputs takes less than 2 ms, and the outputs of one board can be set by two processes (A and B, C and D)
- [ ] Turn the ball by a known way: the stripes move as far as with the present program, 0.75 cm for each volt, in the same direction
