# Auxiliary recorder, VR controller and virtual reality

Three programs that run beside the imaging, on the auxiliary computer or, for the virtual reality, on one of its own. None has run with a real
board, sensor or projector yet.

## Auxiliary recorder

It records the signals that belong to a recording but are not images: running, visual flow, perturbations and so on. It takes the place of
the LabVIEW program AuxRec.

    uv run pyris --rig rig4-aux --simulate

![Auxiliary recorder](screenshots/auxrec_record.png)

It follows a **leader**, the program that starts the recordings: two-photon or widefield imaging, an EEG or an ephys recorder. The leader can
run on the same computer or on another one.

- **When it records:** it listens to all channels all the time. When "pyRIS start trigger in" rises, it records, from 1 s before that moment
  until 1 s after the signal has fallen. Both times are set in the window.
- **One file per rise:** each file of a long widefield recording gets its own auxiliary file. The seconds before and after overlap; nothing
  is missing between them.
- **Files:** `S1-T<stack ID>.lvd` and `.ach`, as AuxRec wrote them.
- **Stack ID:** the one of the leader, read from its file (`current_stack_id_file`, see
  [Files](files.md#for-an-auxiliary-program)). If there is no new number, the recording is kept as `aux_<date>_<time>`, with a message that
  stays until it is acknowledged.
- **Channels** are on the Channels page. In the `.ach` file the trigger channel keeps its name (`shutter`), because the analysis programs look
  for it.

## VR controller

It reads the sensor at the ball and gives running, visual flow and perturbations as voltages to the computer of the virtual reality and to
the auxiliary recorder. It takes the place of the LabVIEW program VR_controller, and runs on the computer of the auxiliary recorder.

    uv run pyris --rig rig4-vrcontrol --simulate

![VR controller](screenshots/vrcontrol.png)

- **Feedback:** what the animal runs moves the virtual reality, with perturbations if they are switched on.
- **Arm playback:** the trigger of the next recording starts the visual flow of an earlier recording. Feedback follows.
- **Nothing is saved here.** Its settings go into the `.ach` file of each recording, through a small file that both programs name
  (`vr_controller_file`).

## Virtual reality

It draws the picture for the projector, which a spherical mirror throws onto the toroidal screen. It takes the place of the Panda3D programs
`infinite_tunnel.py`, `movgrating_VR.py` and `localGratings_VR.py`.

    uv run pyris --rig rig4-vr --simulate

![Virtual reality](screenshots/vr.png)

- **Tunnel:** has no end. It moves with the visual flow signal of the VR controller.
- **Gratings all around** and **grating patches:** one of the conditions in the table is shown at a time, with grey or the next grating
  standing still in between. Each condition has a voltage on the marker outputs, so that the recording says what was shown.
- **Own settings:** save them as a profile. That replaces the sections with initials in the settings files of the present programs.
- **Ring on the projector:** place and size of the ring, changed on the projector at once.
- **Late pictures** are counted in the footer. More than a few: see `margin_ms` on the Settings page.
