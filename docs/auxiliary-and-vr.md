# Auxiliary recorder and VR controller

Two programs that run beside the imaging, usually on the same auxiliary computer. Neither has run with a real board or sensor yet.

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
- **Sampling rate:** in Settings, *Board*. Above 10,000 Hz per channel a tip works out for your board and channels what that means: the fastest possible rate, the time between two
  inputs, crosstalk, and the size of the file.

- **Stimulation:** the page *Stim* gives the pulses for ECT, TMS, opto and so on, started by the start trigger: see [Stimulation](stimulation.md).

## VR controller

It reads the sensor at the ball and gives running, visual flow and perturbations as voltages to the computer of the virtual reality and to
the auxiliary recorder. It takes the place of the LabVIEW program VR_controller, and runs on the computer of the auxiliary recorder.

    uv run pyris --rig rig4-vrcontrol --simulate

![VR controller](screenshots/vrcontrol.png)

- **Feedback:** what the animal runs moves the virtual reality, with perturbations if they are switched on.
- **Arm playback:** the trigger of the next recording starts the visual flow of an earlier recording. Feedback follows.
- **Nothing is saved here.** Its settings go into the `.ach` file of each recording, through a small file that both programs name
  (`vr_controller_file`).
