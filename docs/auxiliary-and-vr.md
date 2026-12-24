# The auxiliary recorder

For the signals that belong to a recording but are not images: running, visual flow, perturbations and so on. It takes the place of
the LabVIEW program AuxRec, and runs beside whatever starts the recordings (the leader: two-photon or widefield imaging, an EEG
or ephys recorder), on the same computer or on another one. Not yet run on a real board.

    uv run pyris --rig rig4-aux --simulate

![Auxiliary recorder](screenshots/auxrec_record.png)

- It listens to all channels all the time. When "pyRIS start trigger in" rises it records, from 1 s before that moment until 1 s after the
  signal has fallen. Both times are set in the window. The channels are on the Channels page.
  In the `.ach` file the trigger channel keeps its name (`shutter`), because the analysis programs look for it.
- Files: `S1-T<stack ID>.lvd` and `.ach`, as AuxRec wrote them.
- The stack ID is the one of the leader, read from its file (`current_stack_id_file`, see [Stack IDs](files.md#stack-ids)). If there is no
  new number, the recording is kept as `aux_<date>_<time>`, with a message that stays until it is acknowledged.
- Each rise of the signal is one recording, so each file of a long widefield recording gets its own auxiliary file. The seconds
  before and after overlap; nothing is missing between them.

# The VR controller

It takes the place of the LabVIEW program VR_controller: it reads the sensor at the ball and gives running, visual flow and
perturbations as voltages to the computer of the virtual reality and to the auxiliary recorder. It runs on the computer of the
auxiliary recorder. Nothing is saved here. Not yet run with a real sensor or board.

    uv run pyris --rig rig4-vrcontrol --simulate

![VR controller](screenshots/vrcontrol.png)

- Feedback: what the animal runs moves the virtual reality, with perturbations if they are switched on.
- Arm playback: the visual flow of an earlier recording is shown, started by the trigger of the next recording. Feedback follows.
- Its settings go into the `.ach` file of each recording, through a small file that both programs name (`vr_controller_file`).
